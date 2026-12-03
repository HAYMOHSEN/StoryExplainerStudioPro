"""Bottom timeline: scenes, narration waveforms, captions, music with ducking, playhead."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QScrollBar, QSizePolicy, QVBoxLayout, QWidget

from ..exporter import music_plan
from ..i18n import tr
from ..timeline import duck_factor
from . import theme
from .thumbs import ThumbCache

RULER_H = 22
SCENE_H = 50
NARR_H = 24
CAP_H = 12
MUSIC_H = 14
GAP = 6
LEFT = 10


def fmt_time(t: float, tenths: bool = True) -> str:
    t = max(0.0, t)
    m, s = divmod(t, 60)
    h, m = divmod(int(m), 60)
    if h:
        return f"{h}:{m:02d}:{int(s):02d}"
    return f"{m:02d}:{s:04.1f}" if tenths else f"{m:02d}:{int(s):02d}"


class TimelineCanvas(QWidget):
    seek_requested = Signal(float)
    scene_clicked = Signal(str)

    def __init__(self, doc, engine, thumbs: ThumbCache, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.engine = engine
        self.thumbs = thumbs
        self.pps = 40.0           # pixels per second
        self.offset = 0.0         # scroll offset in pixels
        self.fit = True
        self._drag = False
        self.setMinimumHeight(RULER_H + SCENE_H + NARR_H + CAP_H + MUSIC_H + GAP * 5)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setAccessibleName(tr("timeline.name"))
        thumbs.updated.connect(lambda _p: self.update())
        doc.changed.connect(lambda _k: self._refit())
        doc.selection_changed.connect(lambda _s: self.update())
        engine.position_changed.connect(self._on_pos)

    # ------------------------------------------------------------- geometry
    def total(self) -> float:
        return self.doc.timeline().total

    def content_width(self) -> float:
        return self.total() * self.pps + LEFT * 2

    def _refit(self):
        if self.fit:
            total = self.total()
            if total > 0:
                self.pps = max(2.0, (self.width() - LEFT * 2) / total)
            self.offset = 0.0
        self.parent_changed()
        self.update()

    def parent_changed(self):
        par = self.parent()
        if hasattr(par, "sync_scroll"):
            par.sync_scroll()

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        self._refit()

    def x_of(self, t: float) -> float:
        return LEFT + t * self.pps - self.offset

    def t_of(self, x: float) -> float:
        return max(0.0, (x - LEFT + self.offset) / self.pps)

    def _on_pos(self, t: float):
        x = self.x_of(t)
        if not self.fit and (x < 20 or x > self.width() - 20) and self.engine.playing:
            self.offset = max(0.0, t * self.pps - self.width() * 0.2)
            self.parent_changed()
        self.update()

    def zoom(self, factor: float, anchor_x: float | None = None):
        anchor_x = self.width() / 2 if anchor_x is None else anchor_x
        t_anchor = self.t_of(anchor_x)
        min_pps = max(2.0, (self.width() - LEFT * 2) / max(self.total(), 0.1))
        self.pps = max(min_pps, min(400.0, self.pps * factor))
        self.fit = self.pps <= min_pps + 0.01
        self.offset = max(0.0, t_anchor * self.pps + LEFT - anchor_x)
        self.parent_changed()
        self.update()

    # ------------------------------------------------------------- painting
    def paintEvent(self, _):  # noqa: N802
        t = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(t["surface"]))
        tl = self.doc.timeline()
        project = self.doc.project
        y_scene = RULER_H + GAP
        y_narr = y_scene + SCENE_H + GAP
        y_cap = y_narr + NARR_H + GAP
        y_mus = y_cap + CAP_H + GAP
        self._paint_ruler(p, t, tl.total)
        small = QFont(self.font())
        small.setPixelSize(11)
        p.setFont(small)
        fm = QFontMetrics(small)
        for st in tl.scenes:
            x0, x1 = self.x_of(st.start), self.x_of(st.end)
            if x1 < 0 or x0 > self.width():
                continue
            r = QRectF(x0 + 1, y_scene, max(2.0, x1 - x0 - 2), SCENE_H)
            selected = st.scene.id == self.doc.current_id
            path = QPainterPath()
            path.addRoundedRect(r, 7, 7)
            p.fillPath(path, QColor(t["surface3"]))
            # thumbnail strip
            p.save()
            p.setClipPath(path)
            if st.scene.kind == "title":
                p.fillRect(r, QColor(st.scene.title_bg2))
            elif st.scene.image:
                th = self.thumbs.get(st.scene.image.path, 96, 54)
                if th is not None:
                    tw = SCENE_H * th.width() / max(1, th.height())
                    x = r.x()
                    while x < r.right():
                        p.drawImage(QRectF(x, r.y(), tw, SCENE_H), th)
                        x += tw
                        if r.width() > tw * 6:
                            break
                    p.fillRect(r, QColor(0, 0, 0, 70))
            p.restore()
            label = f"{st.index + 1}"
            title = st.scene.display_title(80)
            if r.width() > 28:
                p.setPen(QColor("#FFFFFF"))
                badge = QRectF(r.x() + 5, r.y() + 5, max(18, fm.horizontalAdvance(label) + 10), 17)
                p.setBrush(QColor(0, 0, 0, 140))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(badge, 8, 8)
                p.setPen(QColor("#FFFFFF"))
                p.drawText(badge, Qt.AlignmentFlag.AlignCenter, label)
                if r.width() > 70 and title:
                    p.drawText(QRectF(r.x() + 6, r.bottom() - 18, r.width() - 12, 16), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                               fm.elidedText(title, Qt.TextElideMode.ElideRight, int(r.width() - 12)))
            pen = QPen(QColor(t["accent"]) if selected else QColor(t["border2"]))
            pen.setWidthF(2.0 if selected else 1.0)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
            # transition marker
            if st.trans_out != "cut" and st.trans_out_dur > 0:
                cx = self.x_of(st.end)
                d = 6
                diamond = QPainterPath()
                cy = y_scene + SCENE_H / 2
                diamond.moveTo(cx, cy - d)
                diamond.lineTo(cx + d, cy)
                diamond.lineTo(cx, cy + d)
                diamond.lineTo(cx - d, cy)
                diamond.closeSubpath()
                p.fillPath(diamond, QColor(t["surface"]))
                p.setPen(QPen(QColor(t["accent"]), 1.5))
                p.drawPath(diamond)
            # narration
            if st.narr_start is not None:
                a, b = self.x_of(st.narr_start), self.x_of(st.narr_end)
                nr = QRectF(a, y_narr, max(2.0, b - a), NARR_H)
                teal = QColor(t["teal"])
                bg = QColor(teal)
                bg.setAlpha(45)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(bg)
                p.drawRoundedRect(nr, 5, 5)
                peaks = self.doc.peaks.get(st.scene.narration.path)
                p.setBrush(teal)
                if peaks:
                    n = len(peaks)
                    step = 2.0
                    k = 0.0
                    while k < nr.width():
                        i0 = int(k / nr.width() * n)
                        i1 = max(i0 + 1, int((k + step) / nr.width() * n))
                        v = max(peaks[i0:i1]) if i0 < n else 0.0
                        h = max(1.0, v * (NARR_H - 6))
                        p.drawRect(QRectF(nr.x() + k, y_narr + NARR_H / 2 - h / 2, 1.2, h))
                        k += step
                else:
                    p.drawRoundedRect(QRectF(nr.x(), y_narr + NARR_H / 2 - 1, nr.width(), 2), 1, 1)
            elif st.scene.narration:
                a = self.x_of(st.start)
                p.setPen(QColor(t["text3"]))
                p.drawText(QRectF(a + 4, y_narr, max(10.0, self.x_of(st.end) - a - 8), NARR_H), Qt.AlignmentFlag.AlignVCenter,
                           fm.elidedText(tr("timeline.measuring"), Qt.TextElideMode.ElideRight, int(max(10.0, self.x_of(st.end) - a - 8))))
        # captions
        amber = QColor(t["amber"])
        for cue in tl.cues:
            a, b = self.x_of(cue.start), self.x_of(cue.end)
            if b < 0 or a > self.width():
                continue
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(amber)
            p.drawRoundedRect(QRectF(a + 1, y_cap + 2, max(2.0, b - a - 2), CAP_H - 4), 3, 3)
        # music with ducking curve
        mp = music_plan(project, tl)
        if mp and tl.total > 0:
            col = QColor(t["accent"])
            base = QRectF(self.x_of(0), y_mus, tl.total * self.pps, MUSIC_H)
            bg = QColor(col)
            bg.setAlpha(36)
            p.setBrush(bg)
            p.drawRoundedRect(base, 4, 4)
            path = QPainterPath()
            path.moveTo(base.x(), base.bottom())
            steps = max(2, min(800, int(base.width() / 3)))
            for i in range(steps + 1):
                tt = tl.total * i / steps
                lvl = 1.0
                if mp.duck_db > 0:
                    lvl -= 0.55 * duck_factor(mp.intervals, tt)
                if mp.fade_in > 0 and tt < mp.fade_in:
                    lvl *= tt / mp.fade_in
                if mp.fade_out > 0 and tt > tl.total - mp.fade_out:
                    lvl *= max(0.0, (tl.total - tt) / mp.fade_out)
                path.lineTo(base.x() + base.width() * i / steps, base.bottom() - lvl * (MUSIC_H - 2))
            path.lineTo(base.right(), base.bottom())
            path.closeSubpath()
            col.setAlpha(170)
            p.fillPath(path, col)
        # playhead
        x = self.x_of(self.engine.t)
        p.setPen(QPen(QColor(t["accent"]), 2))
        p.drawLine(QPointF(x, 2), QPointF(x, self.height() - 2))
        head = QPainterPath()
        head.moveTo(x - 6, 2)
        head.lineTo(x + 6, 2)
        head.lineTo(x + 6, 10)
        head.lineTo(x, 16)
        head.lineTo(x - 6, 10)
        head.closeSubpath()
        p.fillPath(head, QColor(t["accent"]))
        if not tl.scenes:
            p.setPen(QColor(t["text3"]))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, tr("timeline.empty"))

    def _paint_ruler(self, p: QPainter, t: dict, total: float):
        p.setPen(QColor(t["text3"]))
        f = QFont(self.font())
        f.setPixelSize(10)
        p.setFont(f)
        targets = [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600]
        step = next((s for s in targets if s * self.pps >= 70), 600)
        start = math.floor(self.t_of(0) / step) * step
        tt = start
        end = self.t_of(self.width())
        while tt <= min(end, total + step):
            x = self.x_of(tt)
            p.drawLine(QPointF(x, RULER_H - 6), QPointF(x, RULER_H))
            p.drawText(QPointF(x + 3, RULER_H - 8), fmt_time(tt, tenths=step < 1))
            half = self.x_of(tt + step / 2)
            p.drawLine(QPointF(half, RULER_H - 3), QPointF(half, RULER_H))
            tt += step
        p.drawLine(QPointF(0, RULER_H), QPointF(self.width(), RULER_H))

    # ------------------------------------------------------------- input
    def mousePressEvent(self, e):  # noqa: N802
        if e.button() != Qt.MouseButton.LeftButton:
            return
        x, y = e.position().x(), e.position().y()
        tval = self.t_of(x)
        if RULER_H + GAP <= y <= RULER_H + GAP + SCENE_H:
            tl = self.doc.timeline()
            for st in tl.scenes:
                if st.start <= tval < st.end:
                    self.scene_clicked.emit(st.scene.id)
                    break
        self._drag = True
        self.seek_requested.emit(min(tval, max(0.0, self.total() - 0.001)))

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._drag:
            self.seek_requested.emit(min(self.t_of(e.position().x()), max(0.0, self.total() - 0.001)))

    def mouseReleaseEvent(self, e):  # noqa: N802
        self._drag = False

    def wheelEvent(self, e):  # noqa: N802
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom(1.25 if e.angleDelta().y() > 0 else 0.8, e.position().x())
        else:
            delta = e.angleDelta().y() or e.angleDelta().x()
            self.offset = max(0.0, min(max(0.0, self.content_width() - self.width()), self.offset - delta))
            self.parent_changed()
            self.update()
        e.accept()


class TimelineView(QWidget):
    def __init__(self, doc, engine, thumbs, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.canvas = TimelineCanvas(doc, engine, thumbs, self)
        self.bar = QScrollBar(Qt.Orientation.Horizontal)
        self.bar.valueChanged.connect(self._scrolled)
        lay.addWidget(self.canvas)
        lay.addWidget(self.bar)
        self.sync_scroll()

    def sync_scroll(self):
        c = self.canvas
        maxv = max(0, int(c.content_width() - c.width()))
        self.bar.blockSignals(True)
        self.bar.setRange(0, maxv)
        self.bar.setPageStep(max(1, c.width()))
        self.bar.setValue(int(c.offset))
        self.bar.blockSignals(False)
        self.bar.setVisible(maxv > 0)

    def _scrolled(self, v: int):
        self.canvas.offset = float(v)
        self.canvas.update()
