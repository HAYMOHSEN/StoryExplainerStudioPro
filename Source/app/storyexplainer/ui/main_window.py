"""Main window: command bar, storyboard, preview + timeline, inspector, and every command."""
from __future__ import annotations

import logging
import os
import time
import traceback

from PySide6.QtCore import QByteArray, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication, QImage, QKeySequence, QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QMainWindow, QMenu, QMessageBox, QPushButton, QSplitter, QStackedWidget,
                               QTabWidget, QToolButton, QVBoxLayout, QWidget)

from .. import APP_NAME, APP_SHORT
from ..fileutil import safe_filename
from ..i18n import fmt_seconds, tr
from ..importer import classify, pair_media
from ..model import AUDIO_EXTS, CANVASES, IMAGE_EXTS, LEGACY_EXT, PROJECT_EXT, Project
from ..paths import default_export_dir, default_projects_dir, resource_dir
from ..project_io import (ProjectLoadError, clear_recovery, collect_media, list_recovery, load_project,
                          load_recovery, discard_recovery, save_project, write_recovery)
from . import icons, theme
from .dialogs import (AboutDialog, ExportDialog, RecordDialog, RecoveryDialog, RelinkDialog, ScriptDialog,
                      SettingsDialog, ShortcutsDialog, SystemCheckDialog, show_privacy)
from .inspector import InspectorPanel
from .preview import PreviewEngine, PreviewWidget
from .storyboard import StoryboardPanel
from .thumbs import ThumbCache
from .timeline_view import TimelineView, fmt_time
from .widgets import Toast, label, push_button, tool_button

log = logging.getLogger(__name__)

IMAGE_FILTER_EXTS = " ".join("*" + e for e in IMAGE_EXTS)
AUDIO_FILTER_EXTS = " ".join("*" + e for e in AUDIO_EXTS)


class EmptyState(QWidget):
    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        outer = QVBoxLayout(self)
        outer.addStretch(1)
        card = QFrame()
        card.setObjectName("EmptyCard")
        card.setMaximumWidth(640)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(36, 32, 36, 30)
        lay.setSpacing(14)
        logo = QLabel()
        pm = QPixmap(str(resource_dir() / "brand" / "app-icon-256.png"))
        if not pm.isNull():
            logo.setPixmap(pm.scaled(72, 72, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        lay.addWidget(logo, 0, Qt.AlignmentFlag.AlignHCenter)
        h = label(tr("empty.title"), "H1", wrap=True)
        h.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(h)
        s = label(tr("empty.text"), "Muted", wrap=True)
        s.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(s)
        for icon_name, title_key, sub_key, fn in (
            ("image_add", "empty.add_pictures", "empty.add_pictures_sub", win.add_pictures),
            ("document_text", "empty.script", "empty.script_sub", win.import_script),
            ("sparkle", "empty.sample", "empty.sample_sub", win.open_sample),
        ):
            b = QPushButton()
            b.setProperty("variant", "big")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            bl = QHBoxLayout(b)
            bl.setContentsMargins(14, 10, 14, 10)
            ic = QLabel()
            ic.setPixmap(icons.pixmap(icon_name, "accent", 22, self.devicePixelRatioF()))
            ic.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            col = QVBoxLayout()
            col.setSpacing(1)
            t1 = label(tr(title_key))
            t1.setStyleSheet("font-weight: 650; font-size: 14px;")
            t2 = label(tr(sub_key), "Faint")
            for w in (t1, t2):
                w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                col.addWidget(w)
            bl.addWidget(ic)
            bl.addSpacing(8)
            bl.addLayout(col, 1)
            b.setMinimumHeight(62)
            b.setAccessibleName(tr(title_key))
            b.clicked.connect(fn)
            lay.addWidget(b)
        hint = label(tr("empty.drop_hint"), "Faint", wrap=True)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(hint)
        self.recent_box = QVBoxLayout()
        self.recent_box.setSpacing(2)
        lay.addLayout(self.recent_box)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(card, 10)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(2)
        self.refresh_recent()

    def refresh_recent(self):
        while self.recent_box.count():
            it = self.recent_box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        recent = [p for p in self.win.settings.get("recent") if os.path.isfile(p)][:4]
        if not recent:
            return
        self.recent_box.addWidget(label(tr("empty.recent"), "Section"))
        for path in recent:
            b = push_button(os.path.basename(path), "history", "ghost")
            b.setToolTip(path)
            b.setStyleSheet("text-align: left;")
            b.clicked.connect(lambda _=False, p=path: self.win.open_project(p))
            self.recent_box.addWidget(b)


class MainWindow(QMainWindow):
    def __init__(self, app_ctrl, doc, settings):
        super().__init__()
        self.app_ctrl = app_ctrl
        self.doc = doc
        self.settings = settings
        self.thumbs = ThumbCache(self)
        self.engine = PreviewEngine(doc, self)
        self.export_dialog = None
        self.setWindowTitle(APP_NAME)
        self.setAcceptDrops(True)
        self.setMinimumSize(680, 480)
        self._build()
        self._actions()
        self.toast_w = Toast(self)
        doc.changed.connect(self._on_doc_changed)
        doc.dirty_changed.connect(lambda _d: self._update_title())
        doc.path_changed.connect(lambda _p: self._update_title())
        doc.selection_changed.connect(self._on_selection)
        doc.measure_failed.connect(self._measure_failed)
        doc.measuring_changed.connect(self._measuring)
        self.engine.position_changed.connect(self._on_position)
        self.engine.playing_changed.connect(self._on_playing)
        self.autosave = QTimer(self)
        self.autosave.timeout.connect(self._autosave)
        self._apply_autosave()
        self._restore_geometry()
        self._on_doc_changed("reset")
        self._update_title()

    # ================================================================ layout
    def _build(self):
        root = QWidget()
        rl = QVBoxLayout(root)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rl.addWidget(self._command_bar())
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.board = StoryboardPanel(self.doc, self.thumbs)
        self.board.setMinimumWidth(250)
        self.board.list.files_dropped.connect(self.import_files)
        self.board.list.order_changed.connect(lambda ids: self.doc.reorder(ids, tr("undo.reorder")))
        self.board.list.context_requested.connect(self._scene_menu)
        self.board.up_btn.clicked.connect(lambda: self._move(-1))
        self.board.down_btn.clicked.connect(lambda: self._move(1))
        self.board.dup_btn.clicked.connect(self.duplicate_scene)
        self.board.del_btn.clicked.connect(self.delete_scenes)
        self.split.addWidget(self.board)

        center = QWidget()
        center.setObjectName("Stage")
        cl = QVBoxLayout(center)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        self.center_stack = QStackedWidget()
        self.empty = EmptyState(self)
        self.preview = PreviewWidget(self.engine)
        self.preview.files_dropped.connect(self._preview_drop)
        self.preview.clicked.connect(self.engine.toggle)
        self.center_stack.addWidget(self.empty)
        self.center_stack.addWidget(self.preview)
        cl.addWidget(self.center_stack, 1)
        cl.addWidget(self._transport())
        self.timeline = TimelineView(self.doc, self.engine, self.thumbs)
        self.timeline.canvas.seek_requested.connect(self.engine.seek)
        self.timeline.canvas.scene_clicked.connect(self.doc.select)
        tlw = QWidget()
        tlw.setObjectName("Panel")
        tll = QVBoxLayout(tlw)
        tll.setContentsMargins(0, 0, 0, 0)
        tll.addWidget(self.timeline)
        top_border = QFrame()
        top_border.setObjectName("Divider")
        cl.addWidget(top_border)
        cl.addWidget(tlw)
        self.split.addWidget(center)

        self.inspector = InspectorPanel(self.doc, self)
        self.inspector.setMinimumWidth(380)
        self.split.addWidget(self.inspector)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setStretchFactor(2, 0)
        self.split.setSizes([300, 880, 400])
        self.workspace_tabs = QTabWidget()
        self.workspace_tabs.hide()
        self.workspace_pages = (self.board, center, self.inspector)
        self.wide_sizes = [300, 880, 400]
        rl.addWidget(self.workspace_tabs, 1)
        rl.addWidget(self.split, 1)
        self.setCentralWidget(root)

    def _command_bar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("CommandBar")
        bar.setFixedHeight(54)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(12, 6, 12, 6)
        lay.setSpacing(4)
        logo = QLabel()
        pm = QPixmap(str(resource_dir() / "brand" / "app-icon-256.png"))
        if not pm.isNull():
            logo.setPixmap(pm.scaled(28, 28, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        lay.addWidget(logo)
        lay.addSpacing(4)
        self.file_btn = QToolButton()
        self.file_btn.setText(tr("menu.file"))
        self.file_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.file_btn.setStyleSheet("padding: 6px 10px; font-weight: 600;")
        self.file_btn.setAccessibleName(tr("menu.file"))
        lay.addWidget(self.file_btn)
        self.new_btn = tool_button("document_add", tr("act.new") + "  (Ctrl+N)")
        self.open_btn = tool_button("folder_open", tr("act.open") + "  (Ctrl+O)")
        self.save_btn = tool_button("save", tr("act.save") + "  (Ctrl+S)")
        self.undo_btn = tool_button("arrow_undo", tr("act.undo") + "  (Ctrl+Z)")
        self.redo_btn = tool_button("arrow_redo", tr("act.redo") + "  (Ctrl+Y)")
        for b in (self.new_btn, self.open_btn, self.save_btn):
            lay.addWidget(b)
        sep = QFrame()
        sep.setFixedSize(1, 22)
        sep.setStyleSheet(f"background: {theme.current()['border']};")
        lay.addSpacing(4)
        lay.addWidget(sep)
        lay.addSpacing(4)
        lay.addWidget(self.undo_btn)
        lay.addWidget(self.redo_btn)
        lay.addSpacing(10)
        self.title_edit = QLineEdit()
        self.title_edit.setObjectName("TitleEdit")
        self.title_edit.setPlaceholderText(tr("project.untitled"))
        self.title_edit.setMaximumWidth(360)
        self.title_edit.setAccessibleName(tr("project.title"))
        self.title_edit.editingFinished.connect(self._title_edited)
        lay.addWidget(self.title_edit, 1)
        self.dirty_dot = QLabel("●")
        self.dirty_dot.setStyleSheet(f"color: {theme.current()['amber']}; font-size: 10px;")
        self.dirty_dot.setToolTip(tr("title.unsaved"))
        lay.addWidget(self.dirty_dot)
        self.measure_lbl = label("", "Faint")
        lay.addWidget(self.measure_lbl)
        lay.addStretch(1)
        lay.addWidget(label(tr("preview.as"), "Faint"))
        self.preview_as = QComboBox()
        self.preview_as.addItem(tr("preview.project_format"), "")
        for key in CANVASES:
            self.preview_as.addItem(tr(f"canvas.{key}"), key)
        self.preview_as.setToolTip(tr("preview.as_tip"))
        self.preview_as.currentIndexChanged.connect(self._preview_as)
        lay.addWidget(self.preview_as)
        self.settings_btn = tool_button("settings", tr("act.settings") + "  (Ctrl+,)")
        self.help_btn = tool_button("question_circle", tr("menu.help"))
        self.help_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        lay.addWidget(self.settings_btn)
        lay.addWidget(self.help_btn)
        lay.addSpacing(6)
        self.export_btn = push_button(tr("act.export"), "arrow_export_ltr", "primary")
        self.export_btn.setToolTip(tr("act.export") + "  (Ctrl+E)")
        self.export_btn.setMinimumHeight(34)
        lay.addWidget(self.export_btn)
        return bar

    def _transport(self) -> QWidget:
        w = QWidget()
        w.setObjectName("Transport")
        lay = QHBoxLayout(w)
        lay.setContentsMargins(16, 6, 16, 8)
        lay.setSpacing(6)
        self.time_lbl = label("00:00.0 / 00:00.0", "Time")
        self.time_lbl.setMinimumWidth(150)
        self.time_lbl.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        lay.addWidget(self.time_lbl)
        lay.addStretch(1)
        self.prev_btn = tool_button("previous", tr("act.prev_scene") + "  (PgUp)")
        self.play_btn = tool_button("play_filled", tr("act.play") + "  (Space)", size=20)
        self.play_btn.setProperty("variant", "play")
        self.play_btn.setIcon(icons.icon("play_filled", "accent_text", 20))
        self.play_btn.setFixedSize(40, 40)
        self.next_btn = tool_button("next", tr("act.next_scene") + "  (PgDn)")
        self.prev_btn.clicked.connect(lambda: self.engine.step_scene(-1))
        self.next_btn.clicked.connect(lambda: self.engine.step_scene(1))
        self.play_btn.clicked.connect(self.engine.toggle)
        lay.addWidget(self.prev_btn)
        lay.addWidget(self.play_btn)
        lay.addWidget(self.next_btn)
        lay.addStretch(1)
        self.loop_btn = tool_button("arrow_sync", tr("act.loop_scene"), checkable=True)
        self.loop_btn.toggled.connect(lambda on: setattr(self.engine, "loop_scene", on))
        self.safe_btn = tool_button("crop", tr("act.safe_area"), checkable=True)
        self.safe_btn.setChecked(bool(self.settings.get("show_safe_area")))
        self.preview.show_safe = self.safe_btn.isChecked()
        self.safe_btn.toggled.connect(self._safe_toggled)
        self.mute_btn = tool_button("speaker_2", tr("act.mute"), checkable=True)
        self.mute_btn.toggled.connect(lambda on: self.engine.audio.set_muted(on))
        self.mute_btn.setEnabled(self.engine.audio.enabled)
        if not self.engine.audio.enabled:
            self.mute_btn.setToolTip(tr("preview.no_audio_device"))
        self.frame_btn = tool_button("image", tr("act.save_frame") + "  (Ctrl+Shift+E)")
        self.frame_btn.clicked.connect(self.save_frame)
        for b in (self.loop_btn, self.safe_btn, self.mute_btn, self.frame_btn):
            lay.addWidget(b)
        return w

    # ================================================================ actions
    def _act(self, text, slot, shortcut=None, icon_name=None, ctx=Qt.ShortcutContext.WindowShortcut) -> QAction:
        a = QAction(text, self)
        if icon_name:
            a.setIcon(icons.icon(icon_name))
        if shortcut:
            a.setShortcut(QKeySequence(shortcut) if isinstance(shortcut, str) else shortcut)
            a.setShortcutContext(ctx)
        a.triggered.connect(slot)
        self.addAction(a)
        return a

    def _actions(self):
        A = self._act
        self.a_new = A(tr("act.new"), self.new_project, QKeySequence.StandardKey.New, "document_add")
        self.a_open = A(tr("act.open") + "…", lambda: self.open_project(), QKeySequence.StandardKey.Open, "folder_open")
        self.a_save = A(tr("act.save"), self.save, QKeySequence.StandardKey.Save, "save")
        self.a_save_as = A(tr("act.save_as") + "…", self.save_as, "Ctrl+Shift+S")
        self.a_undo = self.doc.undo.createUndoAction(self, tr("act.undo"))
        self.a_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.a_undo.setIcon(icons.icon("arrow_undo"))
        self.addAction(self.a_undo)
        self.a_redo = self.doc.undo.createRedoAction(self, tr("act.redo"))
        self.a_redo.setShortcuts([QKeySequence.StandardKey.Redo, QKeySequence("Ctrl+Shift+Z")])
        self.a_redo.setIcon(icons.icon("arrow_redo"))
        self.addAction(self.a_redo)
        self.a_add_pics = A(tr("act.add_pictures") + "…", self.add_pictures, "Ctrl+I", "image_add")
        self.a_add_audio = A(tr("act.add_audio") + "…", self.add_audio_files, None, "music_note_2")
        self.a_add_title = A(tr("act.add_title"), self.add_title_card, "Ctrl+T", "text_add")
        self.a_add_empty = A(tr("act.add_empty"), self.add_empty_scene, None, "slide_add")
        self.a_script = A(tr("act.script") + "…", self.import_script, "Ctrl+Shift+V", "document_text")
        self.a_dup = A(tr("storyboard.duplicate"), self.duplicate_scene, "Ctrl+D", "copy")
        self.a_del = A(tr("storyboard.delete"), self.delete_scenes, QKeySequence.StandardKey.Delete, "delete", Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.board.list.addAction(self.a_del)
        self.removeAction(self.a_del)
        self.a_up = A(tr("storyboard.move_up"), lambda: self._move(-1), "Alt+Up", "arrow_up")
        self.a_down = A(tr("storyboard.move_down"), lambda: self._move(1), "Alt+Down", "arrow_down")
        self.a_record = A(tr("scene.record") + "…", lambda: self.record_narration(self.doc.current_id), "Ctrl+R", "mic")
        self.a_export = A(tr("act.export") + "…", self.export, "Ctrl+E", "arrow_export_ltr")
        self.a_export_caps = A(tr("act.export_captions") + "…", self.export_captions, None, "closed_caption")
        self.a_export_chapters = A(tr("act.export_chapters") + "…", self.export_chapters, None, "book_open")
        self.a_frame = A(tr("act.save_frame") + "…", self.save_frame, "Ctrl+Shift+E", "image")
        self.a_collect = A(tr("act.collect") + "…", self.collect, None, "folder")
        self.a_relink = A(tr("act.relink") + "…", self.relink, None, "link")
        self.a_sample = A(tr("act.sample"), self.open_sample, None, "sparkle")
        self.a_settings = A(tr("act.settings") + "…", self.open_settings, "Ctrl+,", "settings")
        self.a_quit = A(tr("act.quit"), self.close, QKeySequence.StandardKey.Quit)
        self.a_shortcuts = A(tr("act.shortcuts"), lambda: ShortcutsDialog(self).exec(), "F1", "keyboard")
        self.a_check = A(tr("act.check") + "…", lambda: SystemCheckDialog(self, self.settings.get("encoder")).exec(), None, "shield_checkmark")
        self.a_logs = A(tr("settings.open_logs"), self._open_logs, None, "folder_open")
        self.a_privacy = A(tr("about.policy"), lambda: show_privacy(self), None, "globe")
        self.a_about = A(tr("act.about"), lambda: AboutDialog(self).exec(), None, "info")
        # transport shortcuts (ignored while typing in a text field)
        self.a_play = A(tr("act.play"), self._space, "Space", None, Qt.ShortcutContext.WindowShortcut)
        A("home", lambda: self.engine.seek(0.0), "Home")
        A("end", lambda: self.engine.seek(self.doc.timeline().total), "End")
        A("prev", lambda: self.engine.step_scene(-1), "PgUp")
        A("next", lambda: self.engine.step_scene(1), "PgDown")
        self.a_left = A("left", lambda: self._nudge(-1 / max(1, self.doc.project.fps)), "Left", None, Qt.ShortcutContext.WidgetShortcut)
        self.a_right = A("right", lambda: self._nudge(1 / max(1, self.doc.project.fps)), "Right", None, Qt.ShortcutContext.WidgetShortcut)
        self.preview.addAction(self.a_left)
        self.preview.addAction(self.a_right)
        self.timeline.canvas.addAction(self.a_left)
        self.timeline.canvas.addAction(self.a_right)

        fm = QMenu(self)
        fm.addAction(self.a_new)
        fm.addAction(self.a_open)
        self.recent_menu = fm.addMenu(icons.icon("history"), tr("act.recent"))
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        fm.addAction(self.a_save)
        fm.addAction(self.a_save_as)
        fm.addSeparator()
        fm.addAction(self.a_add_pics)
        fm.addAction(self.a_add_audio)
        fm.addAction(self.a_add_title)
        fm.addAction(self.a_script)
        fm.addSeparator()
        fm.addAction(self.a_export)
        fm.addAction(self.a_export_caps)
        fm.addAction(self.a_export_chapters)
        fm.addAction(self.a_frame)
        fm.addSeparator()
        fm.addAction(self.a_collect)
        fm.addAction(self.a_relink)
        fm.addAction(self.a_sample)
        fm.addSeparator()
        fm.addAction(self.a_settings)
        fm.addAction(self.a_quit)
        self.file_btn.setMenu(fm)
        hm = QMenu(self)
        for a in (self.a_shortcuts, self.a_check, self.a_logs, self.a_privacy, self.a_about):
            hm.addAction(a)
        self.help_btn.setMenu(hm)
        add = QMenu(self)
        for a in (self.a_add_pics, self.a_add_audio, self.a_add_title, self.a_add_empty, self.a_script):
            add.addAction(a)
        self.board.add_btn.setMenu(add)
        self.new_btn.clicked.connect(self.new_project)
        self.open_btn.clicked.connect(lambda: self.open_project())
        self.save_btn.clicked.connect(self.save)
        self.undo_btn.clicked.connect(self.doc.undo.undo)
        self.redo_btn.clicked.connect(self.doc.undo.redo)
        self.doc.undo.canUndoChanged.connect(self.undo_btn.setEnabled)
        self.doc.undo.canRedoChanged.connect(self.redo_btn.setEnabled)
        self.doc.undo.undoTextChanged.connect(self._undo_text)
        self.doc.undo.redoTextChanged.connect(self._redo_text)
        self.undo_btn.setEnabled(self.doc.undo.canUndo())
        self.redo_btn.setEnabled(self.doc.undo.canRedo())
        self.settings_btn.clicked.connect(self.open_settings)
        self.export_btn.clicked.connect(self.export)

    def _undo_text(self, t: str):
        self.undo_btn.setToolTip(tr("act.undo") + (f": {t}" if t else "") + "  (Ctrl+Z)")

    def _redo_text(self, t: str):
        self.redo_btn.setToolTip(tr("act.redo") + (f": {t}" if t else "") + "  (Ctrl+Y)")

    def _space(self):
        fw = QApplication.focusWidget()
        if isinstance(fw, (QLineEdit,)) or fw.__class__.__name__ in ("QPlainTextEdit", "QTextEdit", "QSpinBox", "QDoubleSpinBox", "QComboBox"):
            if hasattr(fw, "insert"):
                fw.insert(" ")
            elif hasattr(fw, "insertPlainText"):
                fw.insertPlainText(" ")
            return
        self.engine.toggle()

    def _nudge(self, dt: float):
        self.engine.pause()
        self.engine.seek(self.engine.t + dt)

    def _fill_recent(self):
        self.recent_menu.clear()
        recent = self.settings.get("recent")
        if not recent:
            a = self.recent_menu.addAction(tr("act.recent_none"))
            a.setEnabled(False)
            return
        for path in recent:
            a = self.recent_menu.addAction(os.path.basename(path))
            a.setToolTip(path)
            a.triggered.connect(lambda _=False, p=path: self.open_project(p))
        self.recent_menu.addSeparator()
        self.recent_menu.addAction(tr("act.recent_clear"), lambda: self.settings.set("recent", []))

    # ================================================================ doc events
    def _on_doc_changed(self, kind: str):
        has = bool(self.doc.project.scenes)
        self.center_stack.setCurrentIndex(1 if has else 0)
        if not has:
            self.empty.refresh_recent()
        if self.title_edit.text() != self.doc.project.title and not self.title_edit.hasFocus():
            self.title_edit.setText(self.doc.project.title)
        for w in (self.export_btn, self.a_export, self.a_export_caps, self.a_frame, self.play_btn, self.prev_btn, self.next_btn):
            w.setEnabled(has)
        self.a_export_chapters.setEnabled(bool(self.doc.timeline().chapters))
        self.a_collect.setEnabled(has and bool(self.doc.path))
        self.a_relink.setEnabled(bool(self.doc.project.missing_media()))
        self._on_position(self.engine.t)

    def _on_selection(self, sid: str):
        if sid and not self.engine.playing:
            i = self.doc.project.scene_index(sid)
            tl = self.doc.timeline()
            if 0 <= i < len(tl.scenes):
                st = tl.scenes[i]
                if not (st.start <= self.engine.t < st.end):
                    self.engine.seek(st.start + min(0.6, st.duration * 0.25) if i else min(0.6, st.duration * 0.25))
        self.a_record.setEnabled(bool(sid))

    def _on_position(self, t: float):
        tl = self.doc.timeline()
        self.time_lbl.setText(f"{fmt_time(t)}  /  {fmt_time(tl.total)}")
        if self.engine.playing and tl.scenes:
            sid = tl.scenes[tl.scene_at(t)].scene.id
            if sid != self.doc.current_id:
                self.doc.current_id = sid
                self.doc.selection_changed.emit(sid)

    def _on_playing(self, playing: bool):
        self.play_btn.setIcon(icons.icon("pause_filled" if playing else "play_filled", "accent_text", 20))
        self.play_btn.setToolTip((tr("act.pause") if playing else tr("act.play")) + "  (Space)")

    def _measuring(self, n: int):
        self.measure_lbl.setText(tr("status.measuring", n=n) if n else "")

    def _measure_failed(self, path: str, code: str):
        name = os.path.basename(path)
        self.toast(tr("toast.audio_failed_no_audio" if code == "no_audio" else "toast.audio_failed", name=name), "error")

    def _update_title(self):
        name = os.path.basename(self.doc.path) if self.doc.path else (self.doc.project.title or tr("project.untitled"))
        self.setWindowTitle(f"{'• ' if self.doc.dirty else ''}{name} — {APP_SHORT}")
        self.dirty_dot.setVisible(self.doc.dirty)
        self.a_collect.setEnabled(bool(self.doc.project.scenes) and bool(self.doc.path))

    def _title_edited(self):
        text = self.title_edit.text().strip()
        if text != self.doc.project.title:
            self.doc.set_project("title", text, tr("undo.project_title"), merge=False)

    def _preview_as(self, _i):
        self.engine.canvas_override = self.preview_as.currentData() or None
        self.engine._comp_key = None
        self.engine.set_area(self.preview.width() - 32, self.preview.height() - 32, self.preview.devicePixelRatioF())
        self.preview.update()

    def _safe_toggled(self, on: bool):
        self.preview.show_safe = on
        self.preview.update()
        self.settings.set("show_safe_area", on)

    # ================================================================ helpers
    def toast(self, text: str, kind: str = "info", action_text: str = "", callback=None):
        self.toast_w.show_message(text, kind, action_text, callback)

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        compact = e.size().width() < 1120
        if compact and not self.workspace_tabs.count():
            self.wide_sizes = self.split.sizes()
            self.split.hide()
            for page, key in zip(self.workspace_pages, ("storyboard.title", "workspace.preview", "workspace.edit")):
                self.workspace_tabs.addTab(page, tr(key))
            self.workspace_tabs.setCurrentIndex(1)
            self.workspace_tabs.show()
        elif not compact and self.workspace_tabs.count():
            self.workspace_tabs.hide()
            for page in self.workspace_pages:
                self.split.addWidget(page)
                page.show()
            self.split.show()
            self.split.setSizes(self.wide_sizes)
        for button in (self.new_btn, self.open_btn, self.save_btn, self.undo_btn, self.redo_btn):
            button.setVisible(not compact)
        if self.toast_w.isVisible():
            self.toast_w.reposition()

    def _media_dir(self) -> str:
        d = self.settings.get("last_media_dir")
        if d and os.path.isdir(d):
            return d
        if self.doc.path:
            return os.path.dirname(self.doc.path)
        return str(default_projects_dir().parent)

    def _remember_media_dir(self, path: str):
        self.settings.set("last_media_dir", os.path.dirname(path))

    def _pick_files(self, title: str, exts_filter: str, kind_label: str, multi: bool = False) -> list[str]:
        filt = f"{kind_label} ({exts_filter});;{tr('filter.all')} (*)"
        if multi:
            paths, _ = QFileDialog.getOpenFileNames(self, title, self._media_dir(), filt)
        else:
            p, _ = QFileDialog.getOpenFileName(self, title, self._media_dir(), filt)
            paths = [p] if p else []
        if paths:
            self._remember_media_dir(paths[0])
        return paths

    def _validate_image(self, path: str) -> bool:
        from ..exporter import image_readable
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            self.toast(tr("toast.image_unreadable", name=os.path.basename(path)), "error")
            return False
        if not image_readable(path):
            self.toast(tr("toast.image_unreadable", name=os.path.basename(path)), "error")
            return False
        return True

    def _validate_audio_quick(self, path: str) -> bool:
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            self.toast(tr("toast.audio_failed", name=os.path.basename(path)), "error")
            return False
        return True

    # ================================================================ ctrl API for panels
    def choose_scene_image(self, sid: str | None):
        if not sid:
            return
        paths = self._pick_files(tr("dlg.choose_picture"), IMAGE_FILTER_EXTS, tr("filter.images"))
        if paths and self._validate_image(paths[0]):
            self.doc.set_scene_media(sid, "image", paths[0], tr("undo.picture"))

    def choose_scene_audio(self, sid: str | None):
        if not sid:
            return
        paths = self._pick_files(tr("dlg.choose_audio"), AUDIO_FILTER_EXTS, tr("filter.audio"))
        if paths and self._validate_audio_quick(paths[0]):
            self.doc.set_scene_media(sid, "narration", paths[0], tr("undo.narration"))

    def recordings_dir(self) -> str:
        if self.doc.path:
            stem = safe_filename(os.path.splitext(os.path.basename(self.doc.path))[0], "project")
            return os.path.join(os.path.dirname(self.doc.path), f"{stem} {tr('folder.recordings')}")
        return os.path.join(str(default_projects_dir()), tr("folder.recordings"))

    def record_narration(self, sid: str | None):
        if not sid:
            return
        s = self.doc.project.scene_by_id(sid)
        if not s:
            return
        self.engine.pause()
        i = self.doc.project.scene_index(sid)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        out = os.path.join(self.recordings_dir(), f"{tr('folder.scene_file')}-{i + 1:02d}-{stamp}.wav")
        text = s.caption if s.kind == "image" else (s.title_text + "\n" + s.title_subtitle).strip()
        dlg = RecordDialog(self, text, out, self.settings, tr("scene.heading", i=i + 1, n=len(self.doc.project.scenes)))
        if dlg.exec() and dlg.take:
            self.doc.set_scene_media(sid, "narration", dlg.take, tr("undo.record"))
            self.toast(tr("toast.recorded"), "success")

    def choose_music(self):
        paths = self._pick_files(tr("dlg.choose_music"), AUDIO_FILTER_EXTS, tr("filter.audio"))
        if paths and self._validate_audio_quick(paths[0]):
            self.doc.set_project_media("music.media", paths[0], tr("undo.music"))

    def choose_watermark(self):
        paths = self._pick_files(tr("dlg.choose_logo"), "*.png *.webp *.jpg *.jpeg", tr("filter.images"))
        if paths and self._validate_image(paths[0]):
            self.doc.set_project_media("watermark.media", paths[0], tr("undo.logo"))

    # ================================================================ scene commands
    def add_pictures(self):
        paths = self._pick_files(tr("dlg.add_pictures"), IMAGE_FILTER_EXTS + " " + AUDIO_FILTER_EXTS, tr("filter.media"), multi=True)
        if paths:
            self.import_files(paths, self._insert_at())

    def add_audio_files(self):
        paths = self._pick_files(tr("dlg.add_audio"), AUDIO_FILTER_EXTS, tr("filter.audio"), multi=True)
        if paths:
            self.import_files(paths, self._insert_at())

    def _insert_at(self) -> int:
        i = self.doc.current_index()
        return i + 1 if i >= 0 else len(self.doc.project.scenes)

    def add_title_card(self):
        self.doc.add_scenes([{"kind": "title", "title_text": self.doc.project.title or tr("scene.title_placeholder")}],
                            self._insert_at(), tr("undo.add_title"))
        self.inspector.show_page("scene")

    def add_empty_scene(self):
        self.doc.add_scenes([{}], self._insert_at(), tr("undo.add_scene"))
        self.inspector.show_page("scene")

    def duplicate_scene(self):
        if self.doc.current_id:
            self.doc.duplicate_scene(self.doc.current_id, tr("undo.duplicate"))

    def delete_scenes(self):
        ids = self.board.list.selected_ids()
        if not ids:
            return
        self.engine.pause()
        self.doc.delete_scenes(ids, tr("undo.delete", n=len(ids)))
        self.toast(tr("toast.deleted", n=len(ids)), "info", tr("act.undo"), self.doc.undo.undo)

    def _move(self, delta: int):
        if self.doc.current_id:
            self.doc.move_scene(self.doc.current_id, delta, tr("undo.move"))

    def _scene_menu(self, sid: str, pos):
        m = QMenu(self)
        if sid:
            m.addAction(icons.icon("image"), tr("scene.choose_picture") + "…", lambda: self.choose_scene_image(sid))
            m.addAction(icons.icon("music_note_2"), tr("scene.choose_audio") + "…", lambda: self.choose_scene_audio(sid))
            m.addAction(icons.icon("mic"), tr("scene.record") + "…", lambda: self.record_narration(sid))
            m.addSeparator()
            m.addAction(self.a_dup)
            m.addAction(self.a_up)
            m.addAction(self.a_down)
            m.addSeparator()
        for a in (self.a_add_pics, self.a_add_title, self.a_add_empty, self.a_script):
            m.addAction(a)
        if sid:
            m.addSeparator()
            m.addAction(icons.icon("delete", "rose"), tr("storyboard.delete"), self.delete_scenes)
        m.exec(pos)

    def _preview_drop(self, paths: list[str]):
        images, audios, projects, _ = classify(paths)
        sid = self.doc.current_id
        if projects:
            self.open_project(projects[0])
        elif sid and len(images) == 1 and not audios:
            if self._validate_image(images[0]):
                self.doc.set_scene_media(sid, "image", images[0], tr("undo.picture"))
                self.toast(tr("toast.picture_replaced"), "success")
        elif sid and len(audios) == 1 and not images:
            self.doc.set_scene_media(sid, "narration", audios[0], tr("undo.narration"))
            self.toast(tr("toast.narration_set"), "success")
        else:
            self.import_files(paths, self._insert_at())

    def import_files(self, paths: list[str], at: int | None = None):
        images, audios, projects, other = classify(paths)
        if projects and not images and not audios:
            self.open_project(projects[0])
            return
        bad_images = [p for p in images if not os.path.isfile(p) or os.path.getsize(p) == 0]
        images = [p for p in images if p not in bad_images]
        audios = [p for p in audios if os.path.isfile(p) and os.path.getsize(p) > 0]
        if not images and not audios:
            if other or bad_images:
                self.toast(tr("toast.unsupported", n=len(other) + len(bad_images)), "warning")
            return
        if len(images) + len(audios) > 300:
            ans = QMessageBox.question(self, APP_SHORT, tr("dlg.many_files", n=len(images) + len(audios)))
            if ans != QMessageBox.StandardButton.Yes:
                return
        pairs = pair_media(images, audios)
        items = [{"image": img, "narration": aud} for img, aud in pairs]
        self.doc.add_scenes(items, at, tr("undo.add_scenes", n=len(items)))
        paired = sum(1 for img, aud in pairs if img and aud)
        msg = tr("toast.added", n=len(items))
        if paired:
            msg += " " + tr("toast.paired", n=paired)
        skipped = len(other) + len(bad_images)
        if skipped:
            msg += " " + tr("toast.skipped", n=skipped)
        self.toast(msg, "success")
        self.inspector.show_page("scene")

    def import_script(self):
        dlg = ScriptDialog(self)
        if not dlg.exec():
            return
        parts = dlg.parts()
        if not parts:
            return
        items = []
        if dlg.title_first.isChecked():
            first = parts.pop(0)
            items.append({"kind": "title", "title_text": first})
            if not self.doc.project.title:
                self.doc.set_project("title", first[:120], tr("undo.project_title"), merge=False)
        items += [{"caption": p} for p in parts]
        self.doc.add_scenes(items, self._insert_at(), tr("undo.script", n=len(items)))
        self.toast(tr("toast.script", n=len(items)), "success")

    # ================================================================ files
    def maybe_save(self) -> bool:
        if not self.doc.dirty:
            return True
        box = QMessageBox(self)
        box.setWindowTitle(APP_SHORT)
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(tr("dlg.save_changes", name=self.doc.project.title or tr("project.untitled")))
        save = box.addButton(tr("common.save"), QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton(tr("dlg.dont_save"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(tr("common.cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save)
        box.exec()
        clicked = box.clickedButton()
        if clicked is save:
            return self.save()
        if clicked is discard:
            clear_recovery(self.doc.project.id)
            return True
        return False

    def new_project(self):
        if not self.maybe_save():
            return
        self.engine.pause()
        clear_recovery(self.doc.project.id)
        self.doc.reset(Project(), None)
        self.engine.seek(0)

    def open_project(self, path: str | None = None):
        if path is None:
            start = self.settings.get("last_open_dir") or str(default_projects_dir())
            path, _ = QFileDialog.getOpenFileName(self, tr("act.open"), start,
                                                  f"{tr('filter.projects')} (*{PROJECT_EXT} *{LEGACY_EXT} *.json);;{tr('filter.all')} (*)")
            if not path:
                return
        if self.doc.path and os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(self.doc.path)) and not self.doc.dirty:
            return
        if not self.maybe_save():
            return
        self._load(path)

    def _load(self, path: str):
        try:
            project = load_project(path)
        except ProjectLoadError as e:
            QMessageBox.warning(self, tr("act.open"), tr(f"load.{e.code}", name=os.path.basename(path)))
            if e.code == "not_found":
                self.settings.remove_recent(path)
            return
        self.engine.pause()
        clear_recovery(self.doc.project.id)
        legacy = path.lower().endswith(LEGACY_EXT) or not path.lower().endswith(PROJECT_EXT)
        self.doc.reset(project, None if legacy else path)
        if legacy:
            self.doc.mark_dirty()
            self.toast(tr("toast.legacy_import"), "info")
        else:
            self.settings.add_recent(path)
        self.settings.set("last_open_dir", os.path.dirname(path))
        self.engine.seek(0)
        missing = project.missing_media()
        if missing:
            self.toast(tr("toast.missing", n=len(missing)), "warning", tr("act.relink"), self.relink)

    def save(self) -> bool:
        if not self.doc.path:
            return self.save_as()
        return self._save_to(self.doc.path)

    def save_as(self) -> bool:
        base = self.doc.path or os.path.join(str(default_projects_dir()), safe_filename(self.doc.project.title or tr("project.untitled"), "project") + PROJECT_EXT)
        os.makedirs(os.path.dirname(base), exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(self, tr("act.save_as"), base, f"{tr('filter.projects')} (*{PROJECT_EXT})")
        if not path:
            return False
        if not path.lower().endswith(PROJECT_EXT):
            path += PROJECT_EXT
        return self._save_to(path)

    def _save_to(self, path: str) -> bool:
        if not self.doc.project.title:
            self.doc.project.title = os.path.splitext(os.path.basename(path))[0]
        try:
            save_project(self.doc.project, path)
        except OSError as e:
            log.warning("Save failed: %s", e)
            QMessageBox.critical(self, tr("act.save"), tr("save.failed", path=path, err=e.strerror or str(e)))
            return False
        self.doc.mark_saved(path)
        clear_recovery(self.doc.project.id)
        self.settings.add_recent(path)
        self.toast(tr("toast.saved", name=os.path.basename(path)), "success")
        self._update_title()
        return True

    def _apply_autosave(self):
        secs = int(self.settings.get("autosave_seconds") or 0)
        if secs > 0:
            self.autosave.start(secs * 1000)
        else:
            self.autosave.stop()

    def _autosave(self):
        if self.doc.dirty:
            try:
                write_recovery(self.doc.project, self.doc.path)
            except OSError as e:
                log.warning("Autosave failed: %s", e)

    def check_recovery(self):
        entries = list_recovery()
        if not entries:
            return
        dlg = RecoveryDialog(self, entries)
        if dlg.exec():
            entry = dlg.chosen()
            if entry:
                try:
                    project = load_recovery(entry)
                except Exception:
                    log.exception("Recovery failed")
                    self.toast(tr("toast.recovery_failed"), "error")
                    return
                saved = entry.saved_path if entry.saved_path and os.path.isfile(entry.saved_path) else None
                self.doc.reset(project, saved)
                self.doc.mark_dirty()
                self.toast(tr("toast.recovered"), "success")
        elif dlg.discard_all:
            for e in entries:
                discard_recovery(e)

    def open_sample(self):
        from ..sample import create_sample
        if not self.maybe_save():
            return
        try:
            path = create_sample(str(default_projects_dir()), tr.current_lang())
        except Exception as e:
            log.exception("Sample creation failed")
            QMessageBox.warning(self, APP_SHORT, tr("toast.sample_failed", err=str(e)))
            return
        self._load(path)

    def collect(self):
        if not self.doc.path:
            return
        if QMessageBox.question(self, tr("act.collect"), tr("collect.confirm")) != QMessageBox.StandardButton.Yes:
            return
        result = {}

        def fn(p):
            result["r"] = collect_media(p, self.doc.path)

        self.doc.edit(tr("act.collect"), fn, kind="reset")
        copied, errors = result.get("r", (0, []))
        self.save()
        self.toast(tr("collect.done", n=copied) + (" " + tr("collect.errors", n=len(errors)) if errors else ""), "success" if not errors else "warning")

    def relink(self):
        dlg = RelinkDialog(self, self.doc)
        if dlg.exec():
            n = dlg.apply()
            self.thumbs.clear()
            self.engine.store.clear()
            self.toast(tr("toast.relinked", n=n), "success")

    # ================================================================ export
    def export(self):
        if not self.doc.project.scenes:
            return
        self.engine.pause()
        self.export_dialog = ExportDialog(self, self.doc, self.settings, self.settings.get("encoder"))
        self.export_dialog.exec()
        self.export_dialog = None

    def export_captions(self):
        from ..captions import to_srt, to_vtt
        from ..fileutil import atomic_write_text
        tl = self.doc.timeline()
        if not tl.cues:
            self.toast(tr("toast.no_captions"), "warning")
            return
        base = os.path.join(self.settings.get("export_dir") or str(default_export_dir()), safe_filename(self.doc.project.title or tr("export.default_name"), "video"))
        os.makedirs(os.path.dirname(base), exist_ok=True)
        path, flt = QFileDialog.getSaveFileName(self, tr("act.export_captions"), base + ".srt", "SubRip (*.srt);;WebVTT (*.vtt)")
        if not path:
            return
        vtt = path.lower().endswith(".vtt") or "vtt" in flt.lower()
        if vtt and not path.lower().endswith(".vtt"):
            path += ".vtt"
        elif not vtt and not path.lower().endswith(".srt"):
            path += ".srt"
        text = to_vtt(tl.cues, self.doc.project.captions.max_chars) if vtt else to_srt(tl.cues, self.doc.project.captions.max_chars)
        try:
            atomic_write_text(path, text)
        except OSError as e:
            QMessageBox.critical(self, APP_SHORT, tr("save.failed", path=path, err=e.strerror or str(e)))
            return
        self.toast(tr("toast.file_saved", name=os.path.basename(path)), "success", tr("export.show_folder"), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path))))

    def export_chapters(self):
        from ..captions import chapters_text
        from ..exporter import with_intro
        from ..fileutil import atomic_write_text
        tl = self.doc.timeline()
        chapters = with_intro(tl.chapters, tr("export.intro_chapter"))
        if not chapters:
            self.toast(tr("toast.no_chapters"), "warning")
            return
        text = chapters_text(chapters, tl.total)
        QGuiApplication.clipboard().setText(text)
        base = os.path.join(self.settings.get("export_dir") or str(default_export_dir()),
                            safe_filename(self.doc.project.title or tr("export.default_name"), "video") + " - " + tr("export.chapters_suffix") + ".txt")
        os.makedirs(os.path.dirname(base), exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(self, tr("act.export_chapters"), base, "Text (*.txt)")
        if path:
            try:
                atomic_write_text(path, text)
            except OSError as e:
                QMessageBox.critical(self, APP_SHORT, tr("save.failed", path=path, err=e.strerror or str(e)))
                return
        self.toast(tr("toast.chapters_copied"), "success")

    def save_frame(self):
        if not self.doc.project.scenes:
            return
        self.engine.pause()
        canvas = self.engine.canvas()
        base = os.path.join(self.settings.get("export_dir") or str(default_export_dir()),
                            safe_filename(self.doc.project.title or tr("export.default_name"), "video") + f" - {fmt_time(self.engine.t, False).replace(':', '-')}.png")
        os.makedirs(os.path.dirname(base), exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(self, tr("act.save_frame"), base, "PNG (*.png);;JPEG (*.jpg)")
        if not path:
            return
        if not path.lower().endswith((".png", ".jpg", ".jpeg")):
            path += ".png"
        img = self.engine.frame_at(self.engine.t, canvas, full_size=True)
        if img.save(path, quality=92):
            self.toast(tr("toast.file_saved", name=os.path.basename(path)), "success", tr("export.show_folder"), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path))))
        else:
            QMessageBox.critical(self, APP_SHORT, tr("save.failed", path=path, err=""))

    # ================================================================ app
    def open_settings(self):
        dlg = SettingsDialog(self, self.settings)
        if not dlg.exec():
            return
        if dlg._reset_done:
            self.app_ctrl.recreate_window()
            return
        vals = dlg.values()
        old_lang, old_theme = self.settings.get("language"), self.settings.get("theme")
        for k, v in vals.items():
            self.settings.set(k, v, save=False)
        self.settings.save()
        self._apply_autosave()
        if vals["language"] != old_lang or vals["theme"] != old_theme:
            self.app_ctrl.recreate_window()

    def _open_logs(self):
        from ..paths import logs_dir
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(logs_dir())))

    def _restore_geometry(self):
        geo = self.settings.get("window_geometry")
        if geo:
            try:
                self.restoreGeometry(QByteArray.fromHex(geo.encode()))
            except Exception:
                pass
        else:
            screen = QGuiApplication.primaryScreen()
            if screen:
                g = screen.availableGeometry()
                self.resize(min(1600, int(g.width() * 0.92)), min(980, int(g.height() * 0.9)))
        st = self.settings.get("splitter_state")
        if st:
            try:
                self.split.restoreState(QByteArray.fromHex(st.encode()))
            except Exception:
                pass

    def save_geometry(self):
        self.settings.set("window_geometry", bytes(self.saveGeometry().toHex()).decode(), save=False)
        if self.workspace_tabs.count():
            self.settings.save()
        else:
            self.settings.set("splitter_state", bytes(self.split.saveState().toHex()).decode(), save=True)

    def dragEnterEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):  # noqa: N802
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            e.acceptProposedAction()
            self.import_files(paths, self._insert_at())

    def closeEvent(self, e):  # noqa: N802
        if getattr(self, "_recreating", False):
            self.save_geometry()
            self.engine.pause()
            self.thumbs.shutdown()
            e.accept()
            return
        self.engine.pause()
        if not self.maybe_save():
            e.ignore()
            return
        self.save_geometry()
        clear_recovery(self.doc.project.id)
        self.thumbs.shutdown()
        self.doc.shutdown()
        e.accept()
