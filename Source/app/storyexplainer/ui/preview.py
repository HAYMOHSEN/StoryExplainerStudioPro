"""Live preview: the export compositor drawn in real time, with narration and music playback."""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import QElapsedTimer, QObject, QPointF, QRectF, QRunnable, QThreadPool, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..compositor import MAX_ZOOM_K, Compositor, ImageStore
from ..exporter import music_plan, narration_gain
from ..model import CANVASES
from ..timeline import duck_factor
from ..i18n import tr
from . import theme

log = logging.getLogger(__name__)

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer
    HAVE_MM = True
except Exception:  # pragma: no cover - multimedia missing
    HAVE_MM = False


def _db_to_volume(db: float) -> float:
    return max(0.0, min(1.0, 10 ** ((db - 4.0) / 20)))


class _Track:
    """A media player that remembers a requested position until the file has loaded."""

    def __init__(self, parent):
        self.player = QMediaPlayer(parent)
        self.output = QAudioOutput(parent)
        self.player.setAudioOutput(self.output)
        self.path = ""
        self.pending_pos: int | None = None
        self.want_play = False
        self.player.mediaStatusChanged.connect(self._status)

    def _status(self, status):
        if status in (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia):
            if self.pending_pos is not None:
                self.player.setPosition(self.pending_pos)
                self.pending_pos = None
            if self.want_play and self.player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
                self.player.play()

    def load(self, path: str):
        if path != self.path:
            self.path = path
            self.player.setSource(QUrl.fromLocalFile(path))

    def play_at(self, path: str, ms: int):
        self.load(path)
        self.want_play = True
        status = self.player.mediaStatus()
        if status in (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia, QMediaPlayer.MediaStatus.EndOfMedia):
            self.player.setPosition(max(0, ms))
            self.player.play()
        else:
            self.pending_pos = max(0, ms)

    def stop(self):
        self.want_play = False
        self.pending_pos = None
        if self.player.playbackState() != QMediaPlayer.PlaybackState.StoppedState:
            self.player.pause()


class PreviewAudio(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.enabled = False
        self.tracks: list[_Track] = []
        self.music: _Track | None = None
        if not HAVE_MM:
            return
        try:
            self.enabled = bool(QMediaDevices.audioOutputs())
        except Exception:
            self.enabled = False
        if not self.enabled:
            return
        self.tracks = [_Track(self), _Track(self)]
        self.music = _Track(self)
        self.music.player.setLoops(QMediaPlayer.Loops.Infinite)
        self.active: tuple[int, int] | None = None  # (scene index, track)
        self.muted = False

    def start(self, doc, t: float):
        if not self.enabled:
            return
        self.active = None
        p = doc.project
        tl = doc.timeline()
        mp = music_plan(p, tl)
        if mp and p.music.media and p.music.media.duration > 0:
            ms = int((t % p.music.media.duration) * 1000)
            self.music.play_at(mp.path, ms)
        else:
            self.music.stop()
        self.sync(doc, t)

    def sync(self, doc, t: float):
        if not self.enabled:
            return
        p = doc.project
        tl = doc.timeline()
        current = None
        for st in tl.scenes:
            if st.narr_start is not None and st.narr_start <= t < st.narr_end:
                current = st
                break
        if current is not None and (self.active is None or self.active[0] != current.index):
            k = 0 if self.active is None else 1 - self.active[1]
            tr_ = self.tracks[k]
            other = self.tracks[1 - k]
            other.stop()
            tr_.output.setVolume(0.0 if self.muted else _db_to_volume(narration_gain(p, current.scene.narration, current.scene.narration_gain_db)))
            tr_.play_at(current.scene.narration.path, int((t - current.narr_start) * 1000))
            self.active = (current.index, k)
            # preload the next narration into the other track
            for st in tl.scenes[current.index + 1:]:
                if st.narr_start is not None:
                    other.load(st.scene.narration.path)
                    break
        elif current is None and self.active is not None:
            self.tracks[self.active[1]].stop()
            self.active = None
        mp = music_plan(p, tl)
        if mp and self.music:
            duck = duck_factor(mp.intervals, t) if mp.duck_db > 0 else 0.0
            fade = 1.0
            if mp.fade_in > 0 and t < mp.fade_in:
                fade = t / mp.fade_in
            if mp.fade_out > 0 and t > tl.total - mp.fade_out:
                fade = min(fade, max(0.0, (tl.total - t) / mp.fade_out))
            vol = _db_to_volume(mp.gain_db - mp.duck_db * duck) * fade
            self.music.output.setVolume(0.0 if self.muted else vol)

    def stop(self):
        if not self.enabled:
            return
        for t in self.tracks:
            t.stop()
        if self.music:
            self.music.stop()
        self.active = None

    def set_muted(self, muted: bool):
        self.muted = muted


class _Prefetch(QRunnable):
    def __init__(self, store: ImageStore, path: str, w: float, h: float):
        super().__init__()
        self.store, self.path, self.w, self.h = store, path, w, h

    def run(self):
        try:
            self.store.get(self.path, self.w, self.h)
        except Exception:  # pragma: no cover
            pass


class PreviewEngine(QObject):
    position_changed = Signal(float)
    playing_changed = Signal(bool)
    frame_ready = Signal(QImage)

    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.t = 0.0
        self.playing = False
        self.canvas_override: str | None = None
        self.size = (960, 540)
        self.store = ImageStore(max_items=80)
        self.comp: Compositor | None = None
        self._comp_key = None
        self.audio = PreviewAudio(self)
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._tick)
        self.clock = QElapsedTimer()
        self.start_t = 0.0
        self._render_pending = QTimer(self)
        self._render_pending.setSingleShot(True)
        self._render_pending.setInterval(15)
        self._render_pending.timeout.connect(self.render_now)
        self.loop_scene = False
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        doc.changed.connect(self._on_changed)
        self.last_render_ms = 0.0

    # ------------------------------------------------------------- setup
    def canvas(self) -> str:
        return self.canvas_override or self.doc.project.canvas

    def render_size(self) -> tuple[int, int]:
        cw, ch = CANVASES[self.canvas()]
        aw, ah = self.size
        s = min(aw / cw, ah / ch)
        s = min(s, 1280 / max(cw, ch) * 1.0 if max(cw, ch) > 1280 else 1.0)
        return max(32, int(cw * s) // 2 * 2), max(32, int(ch * s) // 2 * 2)

    def set_area(self, w: int, h: int, dpr: float):
        self.size = (max(64, int(w * dpr)), max(64, int(h * dpr)))
        self._comp_key = None
        self.request_render()

    def _ensure_comp(self) -> Compositor:
        w, h = self.render_size()
        tl = self.doc.timeline()
        key = (id(tl), w, h, id(self.doc.project))
        if self.comp is None or key != self._comp_key:
            self.comp = Compositor(self.doc.project, tl, w, h, store=self.store, preview=True,
                                   missing_label=tr("preview.missing"), empty_label=tr("preview.no_picture"))
            self._comp_key = key
            self.prefetch_all()
        return self.comp

    def prefetch_all(self):
        w, h = self.render_size()
        need = 1 + MAX_ZOOM_K + 0.03
        for s in self.doc.project.scenes[:60]:
            if s.image and s.image.exists():
                self.pool.start(_Prefetch(self.store, s.image.path, w * need, h * need))

    def _on_changed(self, kind: str):
        self._comp_key = None
        total = self.doc.timeline().total
        if self.t > total:
            self.t = max(0.0, total - 0.001)
            self.position_changed.emit(self.t)
        if self.playing and kind in ("structure", "reset"):
            self.audio.start(self.doc, self.t)
        self.request_render()

    # ------------------------------------------------------------- rendering
    def request_render(self):
        if not self.playing:
            self._render_pending.start()

    def render_now(self):
        comp = self._ensure_comp()
        start = time.perf_counter()
        img = comp.render_image(self.t, reuse=False)
        self.last_render_ms = (time.perf_counter() - start) * 1000
        self.frame_ready.emit(img)

    def frame_at(self, t: float, canvas: str | None = None, full_size: bool = False) -> QImage:
        """A frame for 'save frame as picture' (full export resolution when asked)."""
        canvas = canvas or self.canvas()
        if full_size:
            from ..model import CANVASES as C
            w, h = C[canvas]
        else:
            w, h = self.render_size()
        comp = Compositor(self.doc.project, self.doc.timeline(), w, h, store=self.store)
        return comp.render_image(t, reuse=False)

    # ------------------------------------------------------------- transport
    def play(self):
        tl = self.doc.timeline()
        if not tl.scenes or self.playing:
            return
        if self.t >= tl.total - 0.05:
            self.t = 0.0
        self.playing = True
        self.start_t = self.t
        self.clock.start()
        self.audio.start(self.doc, self.t)
        self.timer.start()
        self.playing_changed.emit(True)

    def pause(self):
        if not self.playing:
            return
        self.playing = False
        self.timer.stop()
        self.audio.stop()
        self.playing_changed.emit(False)
        self.request_render()

    def toggle(self):
        self.pause() if self.playing else self.play()

    def seek(self, t: float):
        tl = self.doc.timeline()
        self.t = max(0.0, min(t, max(0.0, tl.total - 0.001)))
        self.position_changed.emit(self.t)
        if self.playing:
            self.start_t = self.t
            self.clock.restart()
            self.audio.start(self.doc, self.t)
        else:
            self.request_render()

    def seek_scene(self, index: int):
        tl = self.doc.timeline()
        if 0 <= index < len(tl.scenes):
            self.seek(tl.scenes[index].start + (0.001 if index else 0.0))

    def step_scene(self, delta: int):
        tl = self.doc.timeline()
        if not tl.scenes:
            return
        i = tl.scene_at(self.t)
        if delta < 0 and self.t - tl.scenes[i].start > 0.6:
            self.seek_scene(i)
        else:
            self.seek_scene(max(0, min(len(tl.scenes) - 1, i + delta)))

    def _tick(self):
        tl = self.doc.timeline()
        t = self.start_t + self.clock.elapsed() / 1000.0
        if self.loop_scene and tl.scenes:
            st = tl.scenes[tl.scene_at(self.start_t)]
            if t >= st.end:
                self.seek(st.start)
                return
        if t >= tl.total:
            self.t = max(0.0, tl.total - 0.001)
            self.position_changed.emit(self.t)
            self.pause()
            return
        self.t = t
        self.audio.sync(self.doc, t)
        self.position_changed.emit(t)
        self.render_now()


class PreviewWidget(QWidget):
    """Shows frames letterboxed on the stage; optional safe-area guides."""

    files_dropped = Signal(list)
    clicked = Signal()

    def __init__(self, engine: PreviewEngine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.frame: QImage | None = None
        self.show_safe = False
        self.placeholder = ""
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(320, 200)
        self.setAcceptDrops(True)
        self.setAccessibleName("Preview")
        engine.frame_ready.connect(self._on_frame)
        self._drop_hover = False

    def _on_frame(self, img: QImage):
        self.frame = img
        self.update()

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        self.engine.set_area(self.width() - 32, self.height() - 32, self.devicePixelRatioF())

    def frame_rect(self) -> QRectF:
        cw, ch = CANVASES[self.engine.canvas()]
        aw, ah = self.width() - 32, self.height() - 32
        s = min(aw / cw, ah / ch)
        w, h = cw * s, ch * s
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def paintEvent(self, _):  # noqa: N802
        t = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor(t["bg"]))
        r = self.frame_rect()
        # shadow
        for i, a in enumerate((40, 24, 12)):
            g = 2 + i * 3
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, a))
            p.drawRoundedRect(r.adjusted(-g, -g + 3, g, g + 3), 10, 10)
        clip = QPainterPath()
        clip.addRoundedRect(r, 6, 6)
        p.save()
        p.setClipPath(clip)
        if self.frame is not None and not self.frame.isNull():
            p.drawImage(r, self.frame)
        else:
            p.fillRect(r, QColor(t["stage"]))
        p.restore()
        if self.show_safe:
            pen = QPen(QColor(255, 255, 255, 120))
            pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r.adjusted(r.width() * 0.05, r.height() * 0.05, -r.width() * 0.05, -r.height() * 0.05))
            p.drawRect(r.adjusted(r.width() * 0.1, r.height() * 0.1, -r.width() * 0.1, -r.height() * 0.1))
            if r.height() > r.width() * 1.2:  # vertical: areas social apps cover with buttons
                p.fillRect(QRectF(r.x(), r.bottom() - r.height() * 0.13, r.width(), r.height() * 0.13), QColor(255, 107, 129, 40))
                p.fillRect(QRectF(r.right() - r.width() * 0.16, r.y() + r.height() * 0.45, r.width() * 0.16, r.height() * 0.42), QColor(255, 107, 129, 40))
        if self._drop_hover:
            pen = QPen(QColor(t["accent"]))
            pen.setWidthF(3)
            p.setPen(pen)
            p.setBrush(QColor(124, 108, 255, 40))
            p.drawRoundedRect(r, 6, 6)

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton and self.frame_rect().contains(e.position()):
            self.clicked.emit()

    def dragEnterEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._drop_hover = True
            self.update()

    def dragLeaveEvent(self, e):  # noqa: N802
        self._drop_hover = False
        self.update()

    def dropEvent(self, e):  # noqa: N802
        self._drop_hover = False
        self.update()
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            e.acceptProposedAction()
            self.files_dropped.emit(paths)
