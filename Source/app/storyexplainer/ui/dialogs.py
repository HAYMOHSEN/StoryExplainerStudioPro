"""Dialogs: export, script import, recording, relink, settings, about, shortcuts, welcome, recovery, check."""
from __future__ import annotations

import datetime
import logging
import os
import shutil
import tempfile
import threading
import time

from PySide6.QtCore import QRectF, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QGuiApplication, QPainter
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QStackedWidget,
                               QTextBrowser, QVBoxLayout, QWidget)

from .. import APP_NAME, SUPPORT_EMAIL, __version__
from ..captions import chapter_warnings
from ..exporter import (ExportError, ExportJob, ExportRequest, Issue, estimate_bytes, preflight)
from ..ffmpeg import FFmpegError
from ..fileutil import is_writable_dir, safe_filename
from ..i18n import fmt_bytes, fmt_seconds, tr
from ..importer import split_script
from ..model import EXPORT_PRESETS
from ..paths import default_export_dir, logs_dir, resource_dir
from . import icons, theme
from .widgets import Card, Segmented, ToggleSwitch, label, push_button

log = logging.getLogger(__name__)

PRESET_ORDER = ["landscape_1080", "vertical_1080", "square_1080", "portrait_1080", "landscape_720", "landscape_2160"]


def open_folder(path: str):
    QDesktopServices.openUrl(QUrl.fromLocalFile(path if os.path.isdir(path) else os.path.dirname(path)))


def open_file(path: str):
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))


class BaseDialog(QDialog):
    def __init__(self, parent, title: str, width: int = 560):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.resize(width, 10)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(22, 20, 22, 18)
        self.lay.setSpacing(14)

    def buttons(self, *btns, stretch_first=True) -> QHBoxLayout:
        row = QHBoxLayout()
        if stretch_first:
            row.addStretch(1)
        for b in btns:
            row.addWidget(b)
        self.lay.addLayout(row)
        return row


def issue_text(doc, issue: Issue) -> str:
    name = os.path.basename(issue.path) if issue.path else ""
    scene = tr("issue.scene", n=issue.scene + 1) if issue.scene >= 0 else tr(f"issue.role.{issue.role}") if issue.role else ""
    return tr(f"issue.{issue.code}", scene=scene, name=name)


def error_text(doc, err) -> str:
    if isinstance(err, ExportError):
        if err.code == "preflight":
            return "\n".join("• " + issue_text(doc, i) for i in err.issues[:12])
        if err.code == "disk":
            try:
                need, free = (int(x) for x in err.detail.split("|"))
                return tr("err.disk", need=fmt_bytes(need), free=fmt_bytes(free), folder=err.path)
            except ValueError:
                return tr("err.disk_simple", folder=err.path)
        return tr(f"err.{err.code}", path=err.path, name=os.path.basename(err.path or ""))
    if isinstance(err, FFmpegError):
        if err.code == "unreadable" and err.path:
            return tr("err.unreadable_file", name=os.path.basename(err.path))
        return tr(f"err.ffmpeg_{err.code}") if err.code in ("missing", "timeout", "disk") else tr("err.ffmpeg_failed")
    return tr("err.internal")


# ======================================================================== export
class ExportDialog(BaseDialog):
    def __init__(self, parent, doc, settings, encoder_pref: str):
        super().__init__(parent, tr("export.title"), 920)
        self.doc = doc
        self.settings = settings
        self.encoder_pref = encoder_pref
        self.job: ExportJob | None = None
        self.result = None
        self.stack = QStackedWidget()
        self.lay.addWidget(self.stack)
        self._build_setup()
        self._build_progress()
        self._build_done()
        self._build_failed()
        self.stack.setCurrentIndex(0)
        self._update_summary()

    # ------------------------------------------------------------- pages
    def _build_setup(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addWidget(label(tr("export.title"), "H1"))
        lay.addWidget(label(tr("export.subtitle"), "Muted", wrap=True))
        p = self.doc.project
        cols = QHBoxLayout()
        cols.setSpacing(14)
        left = QVBoxLayout()
        right = QVBoxLayout()
        cols.addLayout(left, 1)
        cols.addLayout(right, 1)
        lay.addLayout(cols)

        fmt_card = Card(tr("export.formats"), icon_name="video")
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(7)
        self.checks: dict[str, QCheckBox] = {}
        for i, key in enumerate(PRESET_ORDER):
            _, w, h = EXPORT_PRESETS[key]
            cb = QCheckBox(tr(f"preset.{key}"))
            cb.setChecked(key in p.export.presets)
            cb.toggled.connect(self._update_summary)
            self.checks[key] = cb
            res = label(f"{w}×{h}", "Faint")
            res.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            grid.addWidget(cb, i, 0)
            grid.addWidget(res, i, 1, Qt.AlignmentFlag.AlignRight)
        fmt_card.add(grid)
        fmt_card.add(label(tr("export.reframe_hint"), "Faint", wrap=True))
        self.quality = Segmented([("standard", tr("quality.standard")), ("high", tr("quality.high")), ("maximum", tr("quality.maximum"))])
        self.quality.set_value(p.export.quality)
        self.quality.changed.connect(lambda _k: self._update_summary())
        fmt_card.add(label(tr("export.quality"), "Section"))
        fmt_card.add(self.quality)
        left.addWidget(fmt_card)
        left.addStretch(1)

        files = Card(tr("export.extras"), icon_name="document_text")
        self.cb_srt = QCheckBox(tr("export.srt"))
        self.cb_vtt = QCheckBox(tr("export.vtt"))
        self.cb_embed = QCheckBox(tr("export.embed"))
        self.cb_chapters = QCheckBox(tr("export.chapters"))
        self.cb_srt.setChecked(p.export.srt)
        self.cb_vtt.setChecked(p.export.vtt)
        self.cb_embed.setChecked(p.export.embed_subtitles)
        self.cb_chapters.setChecked(p.export.chapters_file)
        for cb in (self.cb_srt, self.cb_vtt, self.cb_embed, self.cb_chapters):
            files.add(cb)
            cb.toggled.connect(self._update_summary)
        self.burn_note = label("", "Faint", wrap=True)
        files.add(self.burn_note)
        right.addWidget(files)

        out = Card(tr("export.output"), icon_name="folder")
        row = QHBoxLayout()
        self.folder = QLineEdit(p.export.folder or self.settings.get("export_dir") or str(default_export_dir()))
        self.folder.textChanged.connect(self._update_summary)
        browse = push_button(tr("common.browse"), "folder_open")
        browse.clicked.connect(self._browse)
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        out.add(row)
        self.name = QLineEdit(p.export.basename or safe_filename(p.title or tr("export.default_name"), tr("export.default_name")))
        self.name.textChanged.connect(self._update_summary)
        out.add(label(tr("export.file_name"), "Section"))
        out.add(self.name)
        right.addWidget(out)
        right.addStretch(1)

        self.summary = label("", "Muted", wrap=True)
        self.warn = label("", "Warn", wrap=True)
        lay.addWidget(self.summary)
        lay.addWidget(self.warn)
        cancel = push_button(tr("common.cancel"))
        cancel.clicked.connect(self.reject)
        self.start_btn = push_button(tr("export.start"), "arrow_export_ltr", "primary")
        self.start_btn.clicked.connect(self._start)
        self.start_btn.setDefault(True)
        self.start_btn.setMinimumWidth(130)
        row2 = QHBoxLayout()
        row2.addStretch(1)
        row2.addWidget(cancel)
        row2.addWidget(self.start_btn)
        lay.addLayout(row2)
        self.stack.addWidget(page)

    def _build_progress(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(14)
        lay.addStretch(1)
        lay.addWidget(label(tr("export.working"), "H1"))
        self.p_step = label("", "Muted", wrap=True)
        lay.addWidget(self.p_step)
        self.p_bar = QProgressBar()
        self.p_bar.setRange(0, 1000)
        self.p_bar.setFixedHeight(10)
        lay.addWidget(self.p_bar)
        row = QHBoxLayout()
        self.p_pct = label("", "Faint")
        self.p_eta = label("", "Faint")
        row.addWidget(self.p_pct)
        row.addStretch(1)
        row.addWidget(self.p_eta)
        lay.addLayout(row)
        lay.addWidget(label(tr("export.keep_working"), "Faint", wrap=True))
        lay.addStretch(1)
        self.cancel_btn = push_button(tr("export.cancel"), "dismiss")
        self.cancel_btn.clicked.connect(self._cancel)
        r2 = QHBoxLayout()
        r2.addStretch(1)
        r2.addWidget(self.cancel_btn)
        lay.addLayout(r2)
        self.stack.addWidget(page)

    def _build_done(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(12)
        head = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(icons.pixmap("checkmark_circle_filled", "green", 36, self.devicePixelRatioF()))
        head.addWidget(ic)
        head.addWidget(label(tr("export.done"), "H1"), 1)
        lay.addLayout(head)
        self.d_info = label("", "Muted", wrap=True)
        lay.addWidget(self.d_info)
        self.d_list = QListWidget()
        self.d_list.setMinimumHeight(150)
        self.d_list.itemDoubleClicked.connect(lambda it: open_file(it.data(Qt.ItemDataRole.UserRole)))
        lay.addWidget(self.d_list, 1)
        row = QHBoxLayout()
        folder = push_button(tr("export.show_folder"), "folder_open")
        folder.clicked.connect(lambda: open_folder(self.result.videos[0]) if self.result and self.result.videos else None)
        play = push_button(tr("export.play"), "play")
        play.clicked.connect(lambda: open_file(self.result.videos[0]) if self.result and self.result.videos else None)
        close = push_button(tr("common.done"), None, "primary")
        close.clicked.connect(self.accept)
        row.addWidget(folder)
        row.addWidget(play)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self.stack.addWidget(page)

    def _build_failed(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setSpacing(12)
        head = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(icons.pixmap("error_circle_filled", "rose", 36, self.devicePixelRatioF()))
        head.addWidget(ic)
        self.f_title = label(tr("export.failed"), "H1")
        head.addWidget(self.f_title, 1)
        lay.addLayout(head)
        self.f_text = label("", None, wrap=True)
        self.f_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.f_text)
        self.f_details = QPlainTextEdit()
        self.f_details.setReadOnly(True)
        self.f_details.setVisible(False)
        self.f_details.setMinimumHeight(140)
        lay.addWidget(self.f_details)
        lay.addStretch(1)
        row = QHBoxLayout()
        det = push_button(tr("export.details"), "info", "ghost")
        det.clicked.connect(lambda: self.f_details.setVisible(not self.f_details.isVisible()))
        back = push_button(tr("export.back"))
        back.clicked.connect(lambda: self.stack.setCurrentIndex(0))
        close = push_button(tr("common.close"))
        close.clicked.connect(self.reject)
        row.addWidget(det)
        row.addStretch(1)
        row.addWidget(back)
        row.addWidget(close)
        lay.addLayout(row)
        self.stack.addWidget(page)

    # ------------------------------------------------------------- logic
    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, tr("export.output"), self.folder.text())
        if d:
            self.folder.setText(d)

    def selected_presets(self) -> list[str]:
        return [k for k in PRESET_ORDER if self.checks[k].isChecked()]

    def output_paths(self) -> list[tuple[str, str]]:
        presets = self.selected_presets()
        base = safe_filename(self.name.text().strip() or tr("export.default_name"), "video")
        folder = self.folder.text().strip()
        out = []
        for key in presets:
            suffix = "" if len(presets) == 1 else " - " + tr(f"preset_file.{key}")
            out.append((key, os.path.join(folder, f"{base}{suffix}.mp4")))
        return out

    def _sidecar(self, ext: str) -> str:
        base = safe_filename(self.name.text().strip() or tr("export.default_name"), "video")
        return os.path.join(self.folder.text().strip(), base + ext)

    def _update_summary(self, *_):
        p = self.doc.project
        tl = self.doc.timeline()
        presets = self.selected_presets()
        has_cues = bool(tl.cues)
        self.cb_srt.setEnabled(has_cues)
        self.cb_vtt.setEnabled(has_cues)
        self.cb_embed.setEnabled(has_cues)
        self.cb_chapters.setEnabled(bool(tl.chapters))
        self.burn_note.setText(tr("export.burn_on") if p.captions.burn and has_cues else tr("export.burn_off") if has_cues else tr("export.no_captions"))
        req = ExportRequest(project=p, outputs=[(k, "") for k in presets], quality=self.quality.value() or "high")
        size = estimate_bytes(req, tl.total) if presets else 0
        self.summary.setText(tr("export.summary", n=len(presets), dur=fmt_seconds(tl.total, long=True), scenes=len(p.scenes), size=fmt_bytes(size)))
        warns = []
        if not presets:
            warns.append(tr("export.pick_format"))
        if self.cb_chapters.isChecked() and tl.chapters:
            for w in chapter_warnings(tl.chapters, tl.total):
                if w != "first_not_zero":
                    warns.append(tr(f"chapters.{w}"))
        pending = self.doc.pending_count()
        if pending:
            warns.append(tr("export.measuring", n=pending))
        self.warn.setText("\n".join(warns))
        self.start_btn.setEnabled(bool(presets) and bool(self.folder.text().strip()))

    def _start(self):
        presets = self.selected_presets()
        folder = self.folder.text().strip()
        if not presets:
            return
        if not is_writable_dir(folder):
            QMessageBox.warning(self, tr("export.title"), tr("err.folder", path=folder))
            return
        issues = preflight(self.doc.project)
        if issues:
            QMessageBox.warning(self, tr("export.cannot_start"), tr("export.fix_first") + "\n\n" + "\n".join("• " + issue_text(self.doc, i) for i in issues[:12]))
            return
        outputs = self.output_paths()
        srt = self._sidecar(".srt") if self.cb_srt.isChecked() and self.cb_srt.isEnabled() else ""
        vtt = self._sidecar(".vtt") if self.cb_vtt.isChecked() and self.cb_vtt.isEnabled() else ""
        chap = self._sidecar(" - " + tr("export.chapters_suffix") + ".txt") if self.cb_chapters.isChecked() and self.cb_chapters.isEnabled() else ""
        existing = [p for _, p in outputs if os.path.exists(p)] + [x for x in (srt, vtt, chap) if x and os.path.exists(x)]
        if existing:
            names = "\n".join(os.path.basename(x) for x in existing[:8])
            ans = QMessageBox.question(self, tr("export.overwrite_title"), tr("export.overwrite", names=names),
                                       QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if ans != QMessageBox.StandardButton.Yes:
                return
        # remember choices in the project and settings
        q = self.quality.value() or "high"

        def remember(p):
            p.export.presets = presets
            p.export.quality = q
            p.export.srt = self.cb_srt.isChecked()
            p.export.vtt = self.cb_vtt.isChecked()
            p.export.embed_subtitles = self.cb_embed.isChecked()
            p.export.chapters_file = self.cb_chapters.isChecked()
            p.export.folder = folder
            p.export.basename = self.name.text().strip()

        self.doc.edit(tr("undo.export_settings"), remember)
        self.settings.set("export_dir", folder)
        req = ExportRequest(project=self.doc.project.clone(), outputs=outputs, quality=q, srt_path=srt, vtt_path=vtt,
                            chapters_path=chap, embed_subtitles=self.cb_embed.isChecked() and self.cb_embed.isEnabled(),
                            encoder_preference=self.encoder_pref, intro_label=tr("export.intro_chapter"))
        self.job = ExportJob(req, self)
        self.job.progress.connect(self._progress)
        self.job.succeeded.connect(self._done)
        self.job.failed.connect(self._failed)
        self.job.was_cancelled.connect(self._cancelled)
        self.job.media_measured.connect(self._measured)
        self.p_bar.setValue(0)
        self.p_step.setText(tr("export.step.measure"))
        self.p_eta.setText("")
        self.cancel_btn.setEnabled(True)
        self.stack.setCurrentIndex(1)
        self._t0 = time.monotonic()
        self.job.start()

    def _measured(self, path, duration, loudness):
        self.doc.media_cache[path] = (0, 0.0, duration, loudness)
        try:
            st = os.stat(path)
            self.doc.media_cache[path] = (st.st_size, st.st_mtime, duration, loudness)
        except OSError:
            pass

    def _progress(self, info: dict):
        overall = float(info.get("overall", 0.0))
        self.p_bar.setValue(int(overall * 1000))
        self.p_pct.setText(f"{overall * 100:.0f} %")
        phase = info.get("phase")
        if phase == "video":
            n, total = info.get("job_index", 0) + 1, info.get("job_count", 1)
            fmt = tr(f"preset.{info.get('preset')}")
            self.p_step.setText(tr("export.step.video", fmt=fmt, i=n, n=total, f=info.get("frame", 0), frames=info.get("frames", 0)))
            eta = info.get("eta")
            elapsed = time.monotonic() - self._t0
            if eta is not None and total == 1:
                self.p_eta.setText(tr("export.eta", t=fmt_seconds(eta, long=True)))
            elif overall > 0.05:
                remaining = elapsed / overall * (1 - overall)
                self.p_eta.setText(tr("export.eta", t=fmt_seconds(remaining, long=True)))
        elif phase:
            self.p_step.setText(tr(f"export.step.{phase}"))

    def _done(self, result):
        self.result = result
        self.d_list.clear()
        for path in result.videos + result.sidecars:
            it = QListWidgetItem(icons.icon("video" if path.lower().endswith(".mp4") else "document_text"), os.path.basename(path))
            it.setData(Qt.ItemDataRole.UserRole, path)
            it.setToolTip(path)
            self.d_list.addItem(it)
        enc = tr("encoder.system") if result.encoder == "h264_mf" else tr("encoder.software")
        self.d_info.setText(tr("export.done_info", dur=fmt_seconds(result.duration, long=True), secs=fmt_seconds(result.seconds, long=True), enc=enc, folder=os.path.dirname(result.videos[0])))
        self.stack.setCurrentIndex(2)
        QGuiApplication.instance().alert(self.window(), 0)

    def _failed(self, err):
        self.f_title.setText(tr("export.cannot_start") if isinstance(err, ExportError) and err.code == "preflight" else tr("export.failed"))
        self.f_text.setText(error_text(self.doc, err))
        self.f_details.setPlainText(getattr(err, "detail", "") or str(err))
        self.stack.setCurrentIndex(3)

    def _cancelled(self):
        self.stack.setCurrentIndex(0)
        self._update_summary()

    def _cancel(self):
        if self.job and self.job.isRunning():
            self.cancel_btn.setEnabled(False)
            self.p_step.setText(tr("export.cancelling"))
            self.job.cancel()

    def is_running(self) -> bool:
        return bool(self.job and self.job.isRunning())

    def reject(self):
        if self.is_running():
            ans = QMessageBox.question(self, tr("export.title"), tr("export.confirm_cancel"),
                                       QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if ans != QMessageBox.StandardButton.Yes:
                return
            self.job.cancel()
            self.job.wait(30000)
        super().reject()

    def closeEvent(self, e):  # noqa: N802
        if self.is_running():
            e.ignore()
            self.reject()
        else:
            super().closeEvent(e)


# ======================================================================== script
class ScriptDialog(BaseDialog):
    def __init__(self, parent):
        super().__init__(parent, tr("script.title"), 640)
        self.lay.addWidget(label(tr("script.title"), "H1"))
        self.lay.addWidget(label(tr("script.intro"), "Muted", wrap=True))
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText(tr("script.placeholder"))
        self.text.setMinimumHeight(260)
        self.text.textChanged.connect(self._update)
        self.lay.addWidget(self.text)
        self.mode = Segmented([("paragraphs", tr("script.by_paragraph")), ("lines", tr("script.by_line")), ("sentences", tr("script.by_sentence"))])
        self.mode.set_value("paragraphs")
        self.mode.changed.connect(lambda _k: self._update())
        self.lay.addWidget(label(tr("script.split"), "Section"))
        self.lay.addWidget(self.mode)
        self.title_first = ToggleSwitch(tr("script.title_first"))
        self.lay.addWidget(self.title_first)
        self.info = label("", "Faint")
        self.lay.addWidget(self.info)
        cancel = push_button(tr("common.cancel"))
        cancel.clicked.connect(self.reject)
        self.ok = push_button(tr("script.create"), "slide_add", "primary")
        self.ok.clicked.connect(self.accept)
        self.buttons(cancel, self.ok)
        self._update()

    def parts(self) -> list[str]:
        return split_script(self.text.toPlainText(), self.mode.value() or "paragraphs")

    def _update(self):
        n = len(self.parts())
        self.info.setText(tr("script.count", n=n))
        self.ok.setEnabled(n > 0)
        rtl = any("؀" <= ch <= "ۿ" for ch in self.text.toPlainText()[:200])
        self.text.setLayoutDirection(Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight)


# ======================================================================== record
class LevelMeter(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.level = 0.0
        self.peak = 0.0
        self.setFixedHeight(12)

    def set_level(self, v: float):
        self.level = v
        self.peak = max(v, self.peak * 0.96)
        self.update()

    def paintEvent(self, _):  # noqa: N802
        t = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t["surface3"]))
        p.drawRoundedRect(r, 6, 6)
        import math
        db = 20 * math.log10(max(self.level, 1e-5))
        frac = max(0.0, min(1.0, (db + 60) / 60))
        col = QColor(t["green"]) if db < -6 else QColor(t["amber"]) if db < -1 else QColor(t["rose"])
        p.setBrush(col)
        p.drawRoundedRect(QRectF(r.x(), r.y(), r.width() * frac, r.height()), 6, 6)


class RecordDialog(BaseDialog):
    def __init__(self, parent, scene_text: str, out_path: str, settings, scene_label: str):
        super().__init__(parent, tr("record.title"), 720)
        from ..recorder import NarrationRecorder, input_devices
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        self.settings = settings
        self.out_path = out_path
        self.take = ""
        self.used = False
        self.rec = NarrationRecorder(self)
        self.rec.level.connect(self._level)
        self.rec.elapsed.connect(self._elapsed)
        self.rec.failed.connect(self._failed)
        self.player = QMediaPlayer(self)
        self.audio_out = QAudioOutput(self)
        self.player.setAudioOutput(self.audio_out)
        self.player.playbackStateChanged.connect(self._play_state)
        head = QHBoxLayout()
        head.addWidget(label(tr("record.title"), "H1"))
        head.addStretch(1)
        head.addWidget(label(scene_label, "Badge"))
        self.lay.addLayout(head)
        # teleprompter
        self.prompt = QLabel(scene_text.strip() or tr("record.no_text"))
        self.prompt.setWordWrap(True)
        self.prompt.setAlignment(Qt.AlignmentFlag.AlignCenter)
        f = QFont(self.font())
        f.setPixelSize(22 if scene_text.strip() else 15)
        f.setWeight(QFont.Weight.DemiBold if scene_text.strip() else QFont.Weight.Normal)
        self.prompt.setFont(f)
        self.prompt.setMinimumHeight(150)
        self.prompt.setStyleSheet(f"background: {theme.current()['surface2']}; border: 1px solid {theme.current()['border']}; border-radius: 14px; padding: 18px;"
                                  + ("" if scene_text.strip() else f"color: {theme.current()['text2']};"))
        if any("؀" <= ch <= "ۿ" for ch in scene_text[:100]):
            self.prompt.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.lay.addWidget(self.prompt)
        self.count_lbl = label("", "H1")
        self.count_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.count_lbl.hide()
        self.lay.addWidget(self.count_lbl)
        # device + meter
        row = QHBoxLayout()
        self.device = QComboBox()
        devs = input_devices()
        saved = self.settings.get("mic_device")
        for dev_id, desc, is_default in devs:
            self.device.addItem(desc + (f"  ({tr('record.default')})" if is_default else ""), dev_id)
            if saved and dev_id.hex() == saved:
                self.device.setCurrentIndex(self.device.count() - 1)
        row.addWidget(QLabel(tr("record.microphone")))
        row.addWidget(self.device, 1)
        self.lay.addLayout(row)
        self.countdown = ToggleSwitch(tr("record.countdown"))
        self.countdown.setChecked(bool(self.settings.get("countdown")))
        self.lay.addWidget(self.countdown)
        self.meter = LevelMeter()
        self.lay.addWidget(self.meter)
        st = QHBoxLayout()
        self.time_lbl = label("00:00.0", "Time")
        self.status = label(tr("record.ready") if devs else tr("record.no_mic"), "Muted", wrap=True)
        st.addWidget(self.time_lbl)
        st.addSpacing(12)
        st.addWidget(self.status, 1)
        self.lay.addLayout(st)
        self.privacy_btn = push_button(tr("record.open_privacy"), "lock_closed", "ghost")
        self.privacy_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("ms-settings:privacy-microphone")))
        self.privacy_btn.hide()
        self.lay.addWidget(self.privacy_btn)
        # buttons
        self.rec_btn = push_button(tr("record.start"), "record", "primary")
        self.rec_btn.clicked.connect(self._toggle)
        self.play_btn = push_button(tr("record.play"), "play")
        self.play_btn.clicked.connect(self._play)
        self.play_btn.setEnabled(False)
        self.use_btn = push_button(tr("record.use"), "checkmark", "primary")
        self.use_btn.clicked.connect(self._use)
        self.use_btn.setEnabled(False)
        cancel = push_button(tr("common.cancel"))
        cancel.clicked.connect(self.reject)
        row2 = QHBoxLayout()
        row2.addWidget(self.rec_btn)
        row2.addWidget(self.play_btn)
        row2.addStretch(1)
        row2.addWidget(cancel)
        row2.addWidget(self.use_btn)
        self.lay.addLayout(row2)
        self.rec_btn.setEnabled(bool(devs))
        self._count = 0
        self._ctimer = QTimer(self)
        self._ctimer.setInterval(800)
        self._ctimer.timeout.connect(self._count_tick)

    def _toggle(self):
        if self.rec.recording:
            self._stop()
        elif self._ctimer.isActive():
            self._ctimer.stop()
            self.count_lbl.hide()
            self.rec_btn.setText(tr("record.start"))
        else:
            self.player.stop()
            self.settings.set("countdown", self.countdown.isChecked())
            if self.countdown.isChecked():
                self._count = 3
                self.count_lbl.setText("3")
                self.count_lbl.show()
                self.rec_btn.setText(tr("common.cancel"))
                self._ctimer.start()
            else:
                self._begin()

    def _count_tick(self):
        self._count -= 1
        if self._count <= 0:
            self._ctimer.stop()
            self.count_lbl.hide()
            self._begin()
        else:
            self.count_lbl.setText(str(self._count))

    def _begin(self):
        self._discard_take()
        dev_id = self.device.currentData()
        if dev_id:
            self.settings.set("mic_device", bytes(dev_id).hex())
        path = self.out_path
        base, ext = os.path.splitext(path)
        n = 2
        while os.path.exists(path):
            path = f"{base}-{n}{ext}"
            n += 1
        if self.rec.start(dev_id, path):
            self.rec_btn.setText(tr("record.stop"))
            self.rec_btn.setIcon(icons.icon("record_stop", "accent_text"))
            self.status.setText(tr("record.recording"))
            self.device.setEnabled(False)
            self.play_btn.setEnabled(False)
            self.use_btn.setEnabled(False)
        else:
            self.rec_btn.setText(tr("record.start"))

    def _stop(self):
        path = self.rec.stop(keep=True)
        self.rec_btn.setText(tr("record.again"))
        self.rec_btn.setIcon(icons.icon("record", "accent_text"))
        self.device.setEnabled(True)
        self.meter.set_level(0.0)
        if path:
            self.take = path
            self.play_btn.setEnabled(True)
            self.use_btn.setEnabled(True)
            quiet = self.rec.peak_seen < 0.02
            self.status.setText(tr("record.quiet") if quiet else tr("record.saved"))
        else:
            self.status.setText(tr("record.nothing"))

    def _level(self, v: float):
        self.meter.set_level(v)

    def _elapsed(self, s: float):
        m, sec = divmod(s, 60)
        self.time_lbl.setText(f"{int(m):02d}:{sec:04.1f}")

    def _failed(self, code: str):
        self.rec_btn.setText(tr("record.start"))
        self.device.setEnabled(True)
        self.status.setText(tr(f"record.err.{code}"))
        self.privacy_btn.setVisible(code in ("access", "open_failed"))

    def _play(self):
        from PySide6.QtMultimedia import QMediaPlayer
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.stop()
            return
        if self.take:
            self.player.setSource(QUrl.fromLocalFile(self.take))
            self.player.play()

    def _play_state(self, state):
        from PySide6.QtMultimedia import QMediaPlayer
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.play_btn.setText(tr("record.stop_playing") if playing else tr("record.play"))

    def _use(self):
        self.used = True
        self.player.stop()
        self.accept()

    def _discard_take(self):
        self.player.stop()
        self.player.setSource(QUrl())
        if self.take and not self.used and os.path.isfile(self.take):
            try:
                os.unlink(self.take)
            except OSError:
                pass
        self.take = ""

    def reject(self):
        self._ctimer.stop()
        if self.rec.recording:
            self.rec.stop(keep=False)
        self._discard_take()
        super().reject()

    def keyPressEvent(self, e):  # noqa: N802
        if e.key() == Qt.Key.Key_Space and not isinstance(self.focusWidget(), (QComboBox,)):
            if self.rec_btn.isEnabled():
                self._toggle()
            e.accept()
            return
        super().keyPressEvent(e)


# ======================================================================== relink
class _SearchThread(QThread):
    found = Signal(dict)

    def __init__(self, names, folder):
        super().__init__()
        self.names, self.folder = names, folder

    def run(self):
        from ..project_io import search_folder_for
        self.found.emit(search_folder_for(self.names, self.folder))


class RelinkDialog(BaseDialog):
    def __init__(self, parent, doc):
        super().__init__(parent, tr("relink.title"), 620)
        self.doc = doc
        self.mapping: dict[str, str] = {}
        self.lay.addWidget(label(tr("relink.title"), "H1"))
        self.lay.addWidget(label(tr("relink.intro"), "Muted", wrap=True))
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setMinimumHeight(220)
        self.lay.addWidget(self.list)
        self.info = label("", "Faint", wrap=True)
        self.lay.addWidget(self.info)
        search = push_button(tr("relink.search"), "search")
        search.clicked.connect(self._search)
        locate = push_button(tr("relink.locate"), "folder_open")
        locate.clicked.connect(self._locate)
        cancel = push_button(tr("common.cancel"))
        cancel.clicked.connect(self.reject)
        self.apply_btn = push_button(tr("relink.apply"), "checkmark", "primary")
        self.apply_btn.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addWidget(search)
        row.addWidget(locate)
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(self.apply_btn)
        self.lay.addLayout(row)
        self._thread = None
        self._fill()

    def missing(self):
        seen = {}
        for _, ref in self.doc.project.media_refs():
            if not ref.exists():
                seen.setdefault(ref.path, ref)
        return list(seen.values())

    def _fill(self):
        self.list.clear()
        miss = self.missing()
        for ref in miss:
            new = self.mapping.get(ref.path)
            text = f"{ref.name}\n   {new if new else os.path.dirname(ref.path)}"
            it = QListWidgetItem(icons.icon("checkmark_circle_filled" if new else "warning", "green" if new else "amber"), text)
            it.setData(Qt.ItemDataRole.UserRole, ref.path)
            self.list.addItem(it)
        fixed = sum(1 for r in miss if r.path in self.mapping)
        self.info.setText(tr("relink.status", fixed=fixed, total=len(miss)))
        self.apply_btn.setEnabled(fixed > 0)

    def _search(self):
        folder = QFileDialog.getExistingDirectory(self, tr("relink.search"))
        if not folder:
            return
        names = {r.name for r in self.missing() if r.path not in self.mapping}
        self.info.setText(tr("relink.searching"))
        self._thread = _SearchThread(names, folder)
        self._thread.found.connect(self._found)
        self._thread.start()

    def _found(self, found: dict):
        for ref in self.missing():
            hit = found.get(ref.name.lower())
            if hit and ref.path not in self.mapping:
                self.mapping[ref.path] = hit
        self._fill()

    def _locate(self):
        it = self.list.currentItem()
        if not it:
            if self.list.count():
                self.list.setCurrentRow(0)
                it = self.list.currentItem()
            else:
                return
        old = it.data(Qt.ItemDataRole.UserRole)
        path, _ = QFileDialog.getOpenFileName(self, tr("relink.locate"), os.path.dirname(old), "*" + os.path.splitext(old)[1])
        if path:
            self.mapping[old] = path
            self._fill()

    def apply(self):
        mapping = dict(self.mapping)

        def fn(p):
            for _, ref in p.media_refs():
                if ref.path in mapping:
                    ref.path = os.path.normpath(mapping[ref.path])

        self.doc.edit(tr("undo.relink"), fn, kind="reset")
        return len(mapping)


# ======================================================================== settings
class SettingsDialog(BaseDialog):
    def __init__(self, parent, settings):
        super().__init__(parent, tr("settings.title"), 560)
        self.settings = settings
        self.lay.addWidget(label(tr("settings.title"), "H1"))
        look = Card(tr("settings.appearance"), icon_name="color")
        self.lang = QComboBox()
        for key, text in (("", tr("settings.lang_auto")), ("en", "English"), ("ar", "العربية")):
            self.lang.addItem(text, key)
        self.lang.setCurrentIndex(max(0, self.lang.findData(settings.get("language"))))
        self.theme = Segmented([("system", tr("settings.theme_system")), ("light", tr("settings.theme_light")), ("dark", tr("settings.theme_dark"))])
        self.theme.set_value(settings.get("theme"))
        look.add(QLabel(tr("settings.language")))
        look.add(self.lang)
        look.add(QLabel(tr("settings.theme")))
        look.add(self.theme)
        self.lay.addWidget(look)
        work = Card(tr("settings.work"), icon_name="save")
        self.autosave = QComboBox()
        for v, text in ((0, tr("settings.autosave_off")), (30, tr("settings.autosave_s", n=30)), (60, tr("settings.autosave_m", n=1)),
                        (120, tr("settings.autosave_m", n=2)), (300, tr("settings.autosave_m", n=5))):
            self.autosave.addItem(text, v)
        self.autosave.setCurrentIndex(max(0, self.autosave.findData(settings.get("autosave_seconds"))))
        work.add(QLabel(tr("settings.autosave")))
        work.add(self.autosave)
        work.add(label(tr("settings.autosave_hint"), "Faint", wrap=True))
        self.encoder = QComboBox()
        self.encoder.addItem(tr("settings.encoder_auto"), "auto")
        self.encoder.addItem(tr("settings.encoder_software"), "software")
        self.encoder.setCurrentIndex(max(0, self.encoder.findData(settings.get("encoder"))))
        work.add(QLabel(tr("settings.encoder")))
        work.add(self.encoder)
        work.add(label(tr("settings.encoder_hint"), "Faint", wrap=True))
        self.lay.addWidget(work)
        tools = Card(tr("settings.help"), icon_name="question_circle")
        r = QHBoxLayout()
        logs = push_button(tr("settings.open_logs"), "folder_open")
        logs.clicked.connect(lambda: open_folder(str(logs_dir())))
        reset = push_button(tr("settings.reset"), "arrow_counterclockwise", "ghost")
        reset.clicked.connect(self._reset)
        r.addWidget(logs)
        r.addWidget(reset)
        r.addStretch(1)
        tools.add(r)
        self.lay.addWidget(tools)
        cancel = push_button(tr("common.cancel"))
        cancel.clicked.connect(self.reject)
        ok = push_button(tr("common.save"), None, "primary")
        ok.clicked.connect(self.accept)
        self.buttons(cancel, ok)
        self._reset_done = False

    def _reset(self):
        if QMessageBox.question(self, tr("settings.reset"), tr("settings.reset_confirm")) == QMessageBox.StandardButton.Yes:
            self.settings.reset()
            self._reset_done = True
            self.accept()

    def values(self) -> dict:
        return {"language": self.lang.currentData(), "theme": self.theme.value() or "dark",
                "autosave_seconds": int(self.autosave.currentData()), "encoder": self.encoder.currentData()}


# ======================================================================== about
NOTICES_FILE = "THIRD_PARTY_NOTICES.txt"


def show_privacy(parent):
    dialog = BaseDialog(parent, tr("about.policy"), 680)
    browser = QTextBrowser()
    language = "ar" if tr.current_lang() == "ar" else "en"
    policy = resource_dir() / "privacy" / f"privacy-policy-{language}.md"
    browser.setMarkdown(policy.read_text(encoding="utf-8"))
    browser.setMinimumHeight(280)
    dialog.lay.addWidget(browser)
    close = push_button(tr("common.close"), None, "primary")
    close.clicked.connect(dialog.accept)
    dialog.buttons(close)
    dialog.exec()


class AboutDialog(BaseDialog):
    def __init__(self, parent):
        super().__init__(parent, tr("about.title"), 560)
        head = QHBoxLayout()
        logo = QLabel()
        from PySide6.QtGui import QPixmap
        pm = QPixmap(str(resource_dir() / "brand" / "app-icon-256.png"))
        if not pm.isNull():
            pm.setDevicePixelRatio(2.0)
            logo.setPixmap(pm.scaled(128, 128, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            logo.pixmap().setDevicePixelRatio(2.0)
        head.addWidget(logo)
        col = QVBoxLayout()
        col.addWidget(label(APP_NAME, "H1"))
        col.addWidget(label(tr("about.version", v=__version__), "Muted"))
        col.addWidget(label(tr("about.by"), "Muted"))
        head.addLayout(col, 1)
        self.lay.addLayout(head)
        self.lay.addWidget(label(tr("about.tagline"), None, wrap=True))
        card = Card(tr("about.privacy"), icon_name="shield_checkmark")
        card.add(label(tr("about.privacy_text"), "Muted", wrap=True))
        self.lay.addWidget(card)
        row = QHBoxLayout()
        pol = push_button(tr("about.policy"), "globe", "ghost")
        pol.clicked.connect(lambda: show_privacy(self))
        lic = push_button(tr("about.licences"), "document_text", "ghost")
        lic.clicked.connect(self._licences)
        mail = push_button(tr("about.contact"), "info", "ghost")
        mail.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(f"mailto:{SUPPORT_EMAIL}?subject={APP_NAME}%20{__version__}")))
        row.addWidget(pol)
        row.addWidget(lic)
        row.addWidget(mail)
        row.addStretch(1)
        self.lay.addLayout(row)
        ok = push_button(tr("common.close"), None, "primary")
        ok.clicked.connect(self.accept)
        self.buttons(ok)

    def _licences(self):
        dlg = BaseDialog(self, tr("about.licences"), 720)
        view = QTextBrowser()
        view.setOpenExternalLinks(False)
        path = resource_dir() / NOTICES_FILE
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            text = "THIRD_PARTY_NOTICES.txt is missing."
        view.setPlainText(text)
        view.setMinimumHeight(480)
        view.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        dlg.lay.addWidget(view)
        ok = push_button(tr("common.close"), None, "primary")
        ok.clicked.connect(dlg.accept)
        dlg.buttons(ok)
        dlg.exec()


# ======================================================================== shortcuts
SHORTCUTS = [
    ("Space", "sc.play"), ("Home / End", "sc.start_end"), ("Page Up / Page Down", "sc.prev_next"), ("← / →", "sc.nudge"),
    ("Ctrl+N", "sc.new"), ("Ctrl+O", "sc.open"), ("Ctrl+S", "sc.save"), ("Ctrl+Shift+S", "sc.save_as"),
    ("Ctrl+Z / Ctrl+Y", "sc.undo"), ("Ctrl+I", "sc.add_pictures"), ("Ctrl+T", "sc.add_title"), ("Ctrl+Shift+V", "sc.script"),
    ("Ctrl+D", "sc.duplicate"), ("Delete", "sc.delete"), ("Alt+↑ / Alt+↓", "sc.move"), ("Ctrl+R", "sc.record"),
    ("Ctrl+E", "sc.export"), ("Ctrl+Shift+E", "sc.frame"), ("Ctrl+,", "sc.settings"), ("F1", "sc.help"),
]


class ShortcutsDialog(BaseDialog):
    def __init__(self, parent):
        super().__init__(parent, tr("sc.title"), 520)
        self.lay.addWidget(label(tr("sc.title"), "H1"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(7)
        for i, (keys, key) in enumerate(SHORTCUTS):
            k = label(keys, "Badge")
            k.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            grid.addWidget(k, i, 0, Qt.AlignmentFlag.AlignLeft)
            grid.addWidget(QLabel(tr(key)), i, 1)
        self.lay.addLayout(grid)
        ok = push_button(tr("common.close"), None, "primary")
        ok.clicked.connect(self.accept)
        self.buttons(ok)


# ======================================================================== welcome
class WelcomeDialog(BaseDialog):
    def __init__(self, parent, settings):
        super().__init__(parent, APP_NAME, 600)
        self.settings = settings
        from PySide6.QtGui import QPixmap
        logo = QLabel()
        pm = QPixmap(str(resource_dir() / "brand" / "app-icon-256.png"))
        if not pm.isNull():
            logo.setPixmap(pm.scaled(88, 88, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lay.addWidget(logo)
        h = label(tr("welcome.title"), "H1", wrap=True)
        h.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lay.addWidget(h)
        sub = label(tr("welcome.text"), "Muted", wrap=True)
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lay.addWidget(sub)
        for icon_name, key in (("image_add", "welcome.step1"), ("mic", "welcome.step2"), ("arrow_export_ltr", "welcome.step3")):
            row = QHBoxLayout()
            ic = QLabel()
            ic.setPixmap(icons.pixmap(icon_name, "accent", 22, self.devicePixelRatioF()))
            row.addWidget(ic)
            row.addWidget(label(tr(key), None, wrap=True), 1)
            self.lay.addLayout(row)
        self.lang = Segmented([("en", "English"), ("ar", "العربية")])
        self.lang.set_value(settings.get("language") or ("ar" if tr.current_lang() == "ar" else "en"))
        self.lay.addWidget(label(tr("settings.language"), "Section"))
        self.lay.addWidget(self.lang)
        self.theme = Segmented([("dark", tr("settings.theme_dark")), ("light", tr("settings.theme_light"))])
        self.theme.set_value(settings.get("theme") if settings.get("theme") in ("dark", "light") else "dark")
        self.lay.addWidget(label(tr("settings.theme"), "Section"))
        self.lay.addWidget(self.theme)
        self.lay.addWidget(label(tr("welcome.privacy"), "Faint", wrap=True))
        ok = push_button(tr("welcome.start"), "arrow_export_ltr", "primary")
        ok.clicked.connect(self.accept)
        self.buttons(ok)


# ======================================================================== recovery
class RecoveryDialog(BaseDialog):
    def __init__(self, parent, entries):
        super().__init__(parent, tr("recovery.title"), 560)
        self.entries = entries
        self.lay.addWidget(label(tr("recovery.title"), "H1"))
        self.lay.addWidget(label(tr("recovery.text"), "Muted", wrap=True))
        self.list = QListWidget()
        for e in entries:
            when = datetime.datetime.fromtimestamp(e.time).strftime("%Y-%m-%d %H:%M")
            it = QListWidgetItem(icons.icon("history", "accent"), f"{e.title or tr('project.untitled')}  ·  {tr('recovery.scenes', n=e.scenes)}  ·  {when}")
            self.list.addItem(it)
        self.list.setCurrentRow(0)
        self.lay.addWidget(self.list)
        self.discard_all = False
        discard = push_button(tr("recovery.discard"), "delete", "ghost")
        discard.clicked.connect(self._discard)
        later = push_button(tr("recovery.later"))
        later.clicked.connect(self.reject)
        ok = push_button(tr("recovery.restore"), "history", "primary")
        ok.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addWidget(discard)
        row.addStretch(1)
        row.addWidget(later)
        row.addWidget(ok)
        self.lay.addLayout(row)

    def _discard(self):
        self.discard_all = True
        self.reject()

    def chosen(self):
        i = self.list.currentRow()
        return self.entries[i] if 0 <= i < len(self.entries) else None


# ======================================================================== system check
class _CheckThread(QThread):
    step = Signal(str, bool, str)  # key, ok, detail
    finished_all = Signal(bool)

    def __init__(self, encoder_pref: str):
        super().__init__()
        self.encoder_pref = encoder_pref

    def run(self):
        from ..self_check import run_checks
        ok = run_checks(lambda key, good, detail: self.step.emit(key, good, detail), self.encoder_pref)
        self.finished_all.emit(ok)


class SystemCheckDialog(BaseDialog):
    def __init__(self, parent, encoder_pref: str):
        super().__init__(parent, tr("check.title"), 600)
        self.lay.addWidget(label(tr("check.title"), "H1"))
        self.lay.addWidget(label(tr("check.intro"), "Muted", wrap=True))
        self.list = QListWidget()
        self.list.setMinimumHeight(260)
        self.lay.addWidget(self.list)
        self.result = label("", "H2", wrap=True)
        self.lay.addWidget(self.result)
        self.close_btn = push_button(tr("common.close"), None, "primary")
        self.close_btn.clicked.connect(self.accept)
        self.close_btn.setEnabled(False)
        self.buttons(self.close_btn)
        self.thread = _CheckThread(encoder_pref)
        self.thread.step.connect(self._step)
        self.thread.finished_all.connect(self._done)
        QTimer.singleShot(150, self.thread.start)

    def _step(self, key: str, ok: bool, detail: str):
        text = tr(f"check.{key}") + (f"  ·  {detail}" if detail else "")
        self.list.addItem(QListWidgetItem(icons.icon("checkmark_circle_filled" if ok else "error_circle_filled", "green" if ok else "rose"), text))

    def _done(self, ok: bool):
        self.result.setText(tr("check.all_ok") if ok else tr("check.problems"))
        self.close_btn.setEnabled(True)

    def reject(self):
        if self.thread.isRunning():
            return
        super().reject()
