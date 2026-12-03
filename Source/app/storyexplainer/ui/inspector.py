"""Right panel: settings for the selected scene and for the whole project."""
from __future__ import annotations

import math
import os

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QScrollArea, QSlider, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from ..captions import is_rtl, split_caption
from ..compositor import decode_image
from ..i18n import fmt_seconds, ltr, tr
from ..model import (CAPTION_FONTS, CAPTION_POSITIONS, CAPTION_STYLES, FPS_CHOICES, MOTIONS, TRANSITIONS,
                     WATERMARK_POSITIONS)
from . import theme
from .widgets import (Card, ColorButton, FramingWidget, Segmented, ToggleSwitch, Waveform, form_row, label,
                      push_button)


def _combo(items: list[tuple[str, str]]) -> QComboBox:
    c = QComboBox()
    for key, text in items:
        c.addItem(text, key)
    c.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    c.setMinimumContentsLength(8)
    return c


def _set_combo(c: QComboBox, key):
    i = c.findData(key)
    if i >= 0 and c.currentIndex() != i:
        c.setCurrentIndex(i)


def _dspin(lo: float, hi: float, step: float, suffix: str, decimals: int = 1) -> QDoubleSpinBox:
    if suffix.strip() == "s":
        suffix = " " + tr("unit.s")
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setSingleStep(step)
    s.setDecimals(decimals)
    s.setSuffix(suffix)
    s.setKeyboardTracking(False)
    return s


def _slider(lo: int, hi: int) -> QSlider:
    s = QSlider(Qt.Orientation.Horizontal)
    s.setRange(lo, hi)
    return s


def _scroll(content: QWidget) -> QScrollArea:
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    sa.setWidget(content)
    return sa


def motion_items():
    return [(m, tr(f"motion.{m}")) for m in MOTIONS]


def transition_items():
    return [(m, tr(f"transition.{m}")) for m in TRANSITIONS]


class SceneInspector(QWidget):
    def __init__(self, doc, ctrl, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.ctrl = ctrl
        self._updating = False
        self._framing_path = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack)
        empty = QWidget()
        el = QVBoxLayout(empty)
        el.addStretch(1)
        msg = label(tr("inspector.no_scene"), "Muted", wrap=True)
        msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        el.addWidget(msg)
        el.addStretch(2)
        self.stack.addWidget(empty)

        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(14, 12, 22, 18)
        lay.setSpacing(12)
        self.heading = label("", "H2")
        lay.addWidget(self.heading)
        self.kind = Segmented([("image", tr("scene.kind_image")), ("title", tr("scene.kind_title"))])
        self.kind.changed.connect(lambda k: self._set("kind", k, tr("undo.scene_kind"), merge=False))
        lay.addWidget(self.kind)

        # --- picture
        self.pic_card = Card(tr("scene.picture"), icon_name="image")
        self.framing = FramingWidget()
        self.framing.labels = {"landscape": "16:9", "vertical": "9:16", "square": "1:1", "portrait": "4:5"}
        self.framing.setToolTip(tr("scene.focus_tip"))
        self.framing.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.framing.setAccessibleName(tr("scene.focus_tip"))
        self.framing.focus_changed.connect(self._focus_live)
        self.framing.focus_committed.connect(self._focus_commit)
        self.pic_card.add(self.framing)
        self.focus_hint = label(tr("scene.focus_hint"), "Faint", wrap=True)
        self.pic_card.add(self.focus_hint)
        self.pic_name = label("", "Muted")
        self.pic_name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.pic_card.add(self.pic_name)
        row = QHBoxLayout()
        self.pic_choose = push_button(tr("scene.choose_picture"), "image")
        self.pic_choose.clicked.connect(lambda: ctrl.choose_scene_image(self.doc.current_id))
        self.focus_reset = push_button(tr("scene.center_focus"), "target", "ghost")
        self.focus_reset.clicked.connect(lambda: self._focus_commit(0.5, 0.5))
        row.addWidget(self.pic_choose)
        row.addWidget(self.focus_reset)
        row.addStretch(1)
        self.pic_card.add(row)
        self.fit = Segmented([("fill", tr("scene.fit_fill")), ("fit", tr("scene.fit_fit"))])
        self.fit.changed.connect(lambda k: self._set("fit", k, tr("undo.framing"), merge=False))
        self.pic_card.add(form_row(tr("scene.framing"), self.fit))
        lay.addWidget(self.pic_card)

        # --- title card
        self.title_card = Card(tr("scene.title_card"), icon_name="text_t")
        self.t_text = QLineEdit()
        self.t_text.setPlaceholderText(tr("scene.title_placeholder"))
        self.t_text.textChanged.connect(lambda v: self._set("title_text", v, tr("undo.title_text")))
        self.t_sub = QLineEdit()
        self.t_sub.setPlaceholderText(tr("scene.subtitle_placeholder"))
        self.t_sub.textChanged.connect(lambda v: self._set("title_subtitle", v, tr("undo.title_text")))
        self.title_card.add(form_row(tr("scene.title_text"), self.t_text))
        self.title_card.add(form_row(tr("scene.subtitle"), self.t_sub))
        self.t_style = Segmented([("gradient", tr("title.gradient")), ("solid", tr("title.solid")), ("image", tr("title.picture"))])
        self.t_style.changed.connect(lambda k: self._set("title_style", k, tr("undo.title_style"), merge=False))
        self.title_card.add(form_row(tr("scene.background"), self.t_style))
        crow = QHBoxLayout()
        self.c1 = ColorButton("#241A5C", tr("title.color1"))
        self.c2 = ColorButton("#7C6CFF", tr("title.color2"))
        self.cfg = ColorButton("#FFFFFF", tr("title.text_color"))
        self.c1.color_changed.connect(lambda c: self._set("title_bg1", c, tr("undo.title_style"), merge=False))
        self.c2.color_changed.connect(lambda c: self._set("title_bg2", c, tr("undo.title_style"), merge=False))
        self.cfg.color_changed.connect(lambda c: self._set("title_fg", c, tr("undo.title_style"), merge=False))
        for w, txt in ((self.c1, tr("title.color1")), (self.c2, tr("title.color2")), (self.cfg, tr("title.text_color"))):
            box = QVBoxLayout()
            box.setSpacing(3)
            box.addWidget(label(txt, "Faint"))
            box.addWidget(w)
            crow.addLayout(box)
        crow.addStretch(1)
        self.title_card.add(crow)
        self.t_pic = push_button(tr("scene.choose_picture"), "image")
        self.t_pic.clicked.connect(lambda: ctrl.choose_scene_image(self.doc.current_id))
        self.title_card.add(self.t_pic)
        lay.addWidget(self.title_card)

        # --- narration
        self.narr_card = Card(tr("scene.narration"), icon_name="mic")
        self.narr_status = label("", "Muted", wrap=True)
        self.narr_card.add(self.narr_status)
        self.wave = Waveform()
        self.wave.setFixedHeight(46)
        self.narr_card.add(self.wave)
        nrow = QHBoxLayout()
        self.n_choose = push_button(tr("scene.choose_audio"), "music_note_2")
        self.n_choose.clicked.connect(lambda: ctrl.choose_scene_audio(self.doc.current_id))
        self.n_record = push_button(tr("scene.record"), "mic", "primary")
        self.n_record.clicked.connect(lambda: ctrl.record_narration(self.doc.current_id))
        self.n_remove = push_button("", "delete", "ghost")
        self.n_remove.setToolTip(tr("scene.remove_narration"))
        self.n_remove.setAccessibleName(tr("scene.remove_narration"))
        self.n_remove.clicked.connect(lambda: self.doc.set_scene_media(self.doc.current_id, "narration", None, tr("undo.remove_narration")))
        nrow.addWidget(self.n_record)
        nrow.addWidget(self.n_choose)
        nrow.addStretch(1)
        nrow.addWidget(self.n_remove)
        self.narr_card.add(nrow)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        self.n_gain = _slider(-12, 12)
        self.n_gain.valueChanged.connect(lambda v: (self._set("narration_gain_db", float(v), tr("undo.narr_volume")), self._gain_label()))
        self.n_gain_lbl = label("", "Faint")
        self.n_delay = _dspin(0.0, 10.0, 0.05, " s", 2)
        self.n_delay.valueChanged.connect(lambda v: self._set("narration_delay", float(v), tr("undo.narr_delay")))
        grid.addWidget(label(tr("scene.narr_volume"), "Section"), 0, 0)
        grid.addWidget(self.n_gain_lbl, 0, 1, Qt.AlignmentFlag.AlignRight)
        grid.addWidget(self.n_gain, 1, 0, 1, 2)
        grid.addWidget(label(tr("scene.narr_delay"), "Section"), 2, 0)
        grid.addWidget(self.n_delay, 2, 1)
        self.narr_grid = QWidget()
        self.narr_grid.setLayout(grid)
        self.narr_card.add(self.narr_grid)
        lay.addWidget(self.narr_card)

        # --- caption
        self.cap_card = Card(tr("scene.caption"), icon_name="closed_caption")
        self.caption = QPlainTextEdit()
        self.caption.setPlaceholderText(tr("scene.caption_placeholder"))
        self.caption.setMinimumHeight(96)
        self.caption.setMaximumHeight(170)
        self.caption.setTabChangesFocus(True)
        self.caption.textChanged.connect(self._caption_changed)
        self.cap_card.add(self.caption)
        self.cap_info = label("", "Faint", wrap=True)
        self.cap_card.add(self.cap_info)
        lay.addWidget(self.cap_card)

        # --- timing
        self.time_card = Card(tr("scene.timing"), icon_name="timer")
        self.dmode = Segmented([("auto", tr("scene.timing_auto")), ("fixed", tr("scene.timing_fixed"))])
        self.dmode.changed.connect(lambda k: self._set("duration_mode", k, tr("undo.timing"), merge=False))
        self.time_card.add(self.dmode)
        trow = QHBoxLayout()
        self.dur = _dspin(0.5, 3600, 0.5, " s", 1)
        self.dur.valueChanged.connect(lambda v: self._set("duration", float(v), tr("undo.timing")))
        self.hold = _dspin(0.0, 30.0, 0.1, " s", 1)
        self.hold.valueChanged.connect(lambda v: self._set("hold", float(v), tr("undo.timing")))
        self.dur_box = form_row(tr("scene.length"), self.dur)
        self.hold_box = form_row(tr("scene.hold"), self.hold)
        trow.addWidget(self.dur_box)
        trow.addWidget(self.hold_box)
        self.time_card.add(trow)
        self.time_info = label("", "Faint", wrap=True)
        self.time_card.add(self.time_info)
        lay.addWidget(self.time_card)

        # --- motion & transition
        self.move_card = Card(tr("scene.motion_card"), icon_name="video_clip")
        self.motion = _combo(motion_items())
        self.motion.currentIndexChanged.connect(lambda _i: self._set("motion", self.motion.currentData(), tr("undo.motion"), merge=False))
        self.move_card.add(form_row(tr("scene.motion"), self.motion))
        self.strength = _slider(0, 100)
        self.strength.valueChanged.connect(lambda v: self._set("motion_strength", v / 100.0, tr("undo.motion")))
        srow = QHBoxLayout()
        srow.addWidget(label(tr("scene.gentle"), "Faint"))
        srow.addWidget(self.strength, 1)
        srow.addWidget(label(tr("scene.strong"), "Faint"))
        sw = QWidget()
        sw.setLayout(srow)
        srow.setContentsMargins(0, 0, 0, 0)
        self.move_card.add(form_row(tr("scene.strength"), sw))
        self.trans = _combo(transition_items())
        self.trans.currentIndexChanged.connect(lambda _i: self._set("transition", self.trans.currentData(), tr("undo.transition"), merge=False))
        self.tdur = _dspin(0.1, 3.0, 0.1, " s", 1)
        self.tdur.valueChanged.connect(lambda v: self._set("transition_duration", float(v), tr("undo.transition")))
        trw = QHBoxLayout()
        trw.addWidget(form_row(tr("scene.transition"), self.trans), 2)
        trw.addWidget(form_row(tr("scene.transition_length"), self.tdur), 1)
        self.move_card.add(trw)
        self.trans_note = label(tr("scene.last_no_transition"), "Faint", wrap=True)
        self.move_card.add(self.trans_note)
        self.apply_all = push_button(tr("scene.apply_all"), "arrow_sync", "ghost")
        self.apply_all.clicked.connect(self._apply_all)
        self.move_card.add(self.apply_all)
        lay.addWidget(self.move_card)

        # --- chapter
        self.ch_card = Card(tr("scene.chapter"), icon_name="book_open")
        self.chapter = QLineEdit()
        self.chapter.setPlaceholderText(tr("scene.chapter_placeholder"))
        self.chapter.setMaxLength(120)
        self.chapter.textChanged.connect(lambda v: self._set("chapter", v, tr("undo.chapter")))
        self.ch_card.add(self.chapter)
        self.ch_card.add(label(tr("scene.chapter_hint"), "Faint", wrap=True))
        lay.addWidget(self.ch_card)
        lay.addStretch(1)
        self.stack.addWidget(_scroll(content))

        doc.selection_changed.connect(lambda _s: self.refresh())
        doc.changed.connect(self._on_changed)
        ctrl.thumbs.updated.connect(self._thumb_ready)
        self.refresh()

    # ------------------------------------------------------------- helpers
    def _set(self, field, value, text, merge=True):
        if self._updating or not self.doc.current_id:
            return
        self.doc.set_scene(self.doc.current_id, field, value, text, merge=merge)

    def _focus_live(self, fx, fy):
        pass

    def _focus_commit(self, fx, fy):
        sid = self.doc.current_id
        if not sid:
            return

        def fn(p):
            s = p.scene_by_id(sid)
            if s:
                s.focus_x, s.focus_y = round(fx, 4), round(fy, 4)

        self.doc.edit(tr("undo.focus"), fn, kind="scene")

    def _caption_changed(self):
        if self._updating:
            return
        self._set("caption", self.caption.toPlainText(), tr("undo.caption"))
        self._caption_info()

    def _caption_info(self):
        text = self.caption.toPlainText()
        rtl = is_rtl(text)
        self.caption.setLayoutDirection(Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight)
        n = len(split_caption(text, self.doc.project.captions.max_chars)) if text.strip() else 0
        self.cap_info.setText(tr("scene.caption_info", n=n, chars=len(text.strip())) if n else tr("scene.caption_hint"))

    def _gain_label(self):
        v = self.n_gain.value()
        self.n_gain_lbl.setText(ltr(f"{v:+d} dB" if v else "0 dB"))

    def _apply_all(self):
        s = self.doc.current_scene()
        if not s:
            return
        sid = s.id

        def fn(p):
            src = p.scene_by_id(sid)
            for other in p.scenes:
                other.motion = src.motion
                other.motion_strength = src.motion_strength
                other.transition = src.transition
                other.transition_duration = src.transition_duration

        self.doc.edit(tr("undo.apply_all"), fn, kind="structure")
        self.ctrl.toast(tr("toast.applied_all"), "success")

    def _thumb_ready(self, path: str):
        s = self.doc.current_scene()
        if s and s.image and s.image.path == path:
            self._update_framing(s)

    def _update_framing(self, s):
        if not s.image:
            self.framing.set_image(None)
            return
        img = self.ctrl.thumbs.get(s.image.path, 640, 640)
        self.framing.set_image(img)
        self.framing.main_canvas = self.doc.project.canvas
        self.framing.set_focus(s.focus_x, s.focus_y)
        self.framing.updateGeometry()

    def _on_changed(self, kind):
        self.refresh()

    # ------------------------------------------------------------- refresh
    def refresh(self):
        s = self.doc.current_scene()
        if s is None:
            self.stack.setCurrentIndex(0)
            return
        self.stack.setCurrentIndex(1)
        self._updating = True
        try:
            i = self.doc.current_index()
            n = len(self.doc.project.scenes)
            tl = self.doc.timeline()
            st = tl.scenes[i] if 0 <= i < len(tl.scenes) else None
            self.heading.setText(tr("scene.heading", i=i + 1, n=n))
            self.kind.set_value(s.kind)
            is_title = s.kind == "title"
            self.pic_card.setVisible(not is_title)
            self.title_card.setVisible(is_title)
            # picture
            if s.image:
                exists = s.image.exists()
                self.pic_name.setText(s.image.name if exists else tr("scene.file_missing", name=s.image.name))
                self.pic_name.setObjectName("Muted" if exists else "Warn")
                self.pic_name.style().polish(self.pic_name)
                self.pic_choose.setText(tr("scene.replace_picture"))
            else:
                self.pic_name.setText(tr("scene.no_picture"))
                self.pic_choose.setText(tr("scene.choose_picture"))
            self.framing.setVisible(bool(s.image) and s.fit == "fill")
            self.focus_hint.setVisible(bool(s.image) and s.fit == "fill")
            self.focus_reset.setVisible(bool(s.image) and s.fit == "fill")
            self._update_framing(s)
            self.fit.set_value(s.fit)
            # title
            if self.t_text.text() != s.title_text:
                self.t_text.setText(s.title_text)
                self.t_text.setCursorPosition(0)
            if self.t_sub.text() != s.title_subtitle:
                self.t_sub.setText(s.title_subtitle)
                self.t_sub.setCursorPosition(0)
            self.t_style.set_value(s.title_style)
            self.c1.set_value(s.title_bg1)
            self.c2.set_value(s.title_bg2)
            self.cfg.set_value(s.title_fg)
            self.t_pic.setVisible(s.title_style == "image")
            # narration
            nar = s.narration
            self.n_remove.setVisible(bool(nar))
            self.narr_grid.setVisible(bool(nar))
            self.wave.setVisible(bool(nar))
            if nar:
                self.n_choose.setText(tr("scene.replace_audio"))
                self.n_record.setText(tr("scene.record_again"))
                if not nar.exists():
                    self.narr_status.setText(tr("scene.file_missing", name=nar.name))
                elif nar.path in self.doc.failed_media:
                    self.narr_status.setText(tr("scene.audio_unreadable", name=nar.name))
                elif self.doc.is_measuring(nar.path) or nar.duration <= 0:
                    self.narr_status.setText(tr("scene.measuring", name=nar.name))
                else:
                    loud = "" if nar.loudness is None else "  ·  " + ltr(f"{nar.loudness:.0f} LUFS")
                    self.narr_status.setText(f"{ltr(nar.name)}  ·  {fmt_seconds(nar.duration)}{loud}")
                self.wave.set_peaks(self.doc.peaks.get(nar.path, []))
                self.n_gain.setValue(int(round(s.narration_gain_db)))
                self._gain_label()
                self.n_delay.setValue(s.narration_delay)
            else:
                self.n_choose.setText(tr("scene.choose_audio"))
                self.n_record.setText(tr("scene.record"))
                self.narr_status.setText(tr("scene.no_narration"))
            # caption
            if self.caption.toPlainText() != s.caption:
                self.caption.setPlainText(s.caption)
            self._caption_info()
            # timing
            self.dmode.set_value(s.duration_mode)
            self.dur.setValue(s.duration)
            self.hold.setValue(s.hold)
            self.dur_box.setVisible(s.duration_mode == "fixed")
            self.hold_box.setVisible(s.duration_mode == "auto" and bool(nar))
            if st:
                info = tr("scene.length_info", d=fmt_seconds(st.duration))
                if st.shorter_than_narration:
                    info += "  " + tr("scene.shorter_than_narration")
                elif s.duration_mode == "auto" and not nar:
                    info += "  " + tr("scene.auto_reading")
                self.time_info.setText(info)
            # motion
            _set_combo(self.motion, s.motion)
            self.strength.setValue(int(round(s.motion_strength * 100)))
            self.strength.setEnabled(s.motion != "none")
            _set_combo(self.trans, s.transition)
            self.tdur.setValue(s.transition_duration)
            last = i == n - 1
            self.trans.setEnabled(not last)
            self.tdur.setEnabled(not last and s.transition != "cut")
            self.trans_note.setVisible(last)
            # chapter
            if self.chapter.text() != s.chapter:
                self.chapter.setText(s.chapter)
                self.chapter.setCursorPosition(0)
        finally:
            self._updating = False


class ProjectInspector(QWidget):
    def __init__(self, doc, ctrl, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.ctrl = ctrl
        self._updating = False
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(14, 12, 22, 18)
        lay.setSpacing(12)

        # --- video
        vid = Card(tr("project.video"), icon_name="video")
        self.title = QLineEdit()
        self.title.setPlaceholderText(tr("project.title_placeholder"))
        self.title.setMaxLength(200)
        self.title.textChanged.connect(lambda v: self._set("title", v, tr("undo.project_title")))
        vid.add(form_row(tr("project.title"), self.title))
        self.canvas = Segmented([("landscape", "16:9"), ("vertical", "9:16"), ("square", "1:1"), ("portrait", "4:5")])
        self.canvas.changed.connect(self._canvas_changed)
        vid.add(form_row(tr("project.canvas"), self.canvas, tr("project.canvas_hint")))
        self.fps = _combo([(f, f"{f} fps") for f in FPS_CHOICES])
        self.fps.currentIndexChanged.connect(lambda _i: self._set("fps", int(self.fps.currentData()), tr("undo.fps"), merge=False))
        vid.add(form_row(tr("project.fps"), self.fps))
        lay.addWidget(vid)

        # --- music
        mus = Card(tr("project.music"), icon_name="music_note_2")
        self.m_name = label("", "Muted", wrap=True)
        mus.add(self.m_name)
        mrow = QHBoxLayout()
        self.m_choose = push_button(tr("project.choose_music"), "music_note_2")
        self.m_choose.clicked.connect(ctrl.choose_music)
        self.m_remove = push_button("", "delete", "ghost")
        self.m_remove.setToolTip(tr("project.remove_music"))
        self.m_remove.setAccessibleName(tr("project.remove_music"))
        self.m_remove.clicked.connect(lambda: self.doc.set_project_media("music.media", None, tr("undo.music")))
        mrow.addWidget(self.m_choose)
        mrow.addStretch(1)
        mrow.addWidget(self.m_remove)
        mus.add(mrow)
        self.m_settings = QWidget()
        ml = QVBoxLayout(self.m_settings)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(10)
        self.m_vol = _slider(-30, 0)
        self.m_vol_lbl = label("", "Faint")
        self.m_vol.valueChanged.connect(lambda v: (self._set("music.volume_db", float(v), tr("undo.music_volume")), self.m_vol_lbl.setText(ltr(f"{v} dB"))))
        vr = QHBoxLayout()
        vr.addWidget(label(tr("project.music_volume"), "Section"))
        vr.addStretch(1)
        vr.addWidget(self.m_vol_lbl)
        ml.addLayout(vr)
        ml.addWidget(self.m_vol)
        self.m_duck = ToggleSwitch(tr("project.duck"))
        self.m_duck.toggled.connect(lambda on: self._set("music.duck", on, tr("undo.music"), merge=False))
        ml.addWidget(self.m_duck)
        self.m_duck_lvl = Segmented([("light", tr("duck.light")), ("medium", tr("duck.medium")), ("strong", tr("duck.strong"))])
        self.m_duck_lvl.changed.connect(lambda k: self._set("music.duck_level", k, tr("undo.music"), merge=False))
        ml.addWidget(self.m_duck_lvl)
        fr = QHBoxLayout()
        self.m_fi = _dspin(0, 15, 0.5, " s", 1)
        self.m_fo = _dspin(0, 15, 0.5, " s", 1)
        self.m_fi.valueChanged.connect(lambda v: self._set("music.fade_in", float(v), tr("undo.music")))
        self.m_fo.valueChanged.connect(lambda v: self._set("music.fade_out", float(v), tr("undo.music")))
        fr.addWidget(form_row(tr("project.fade_in"), self.m_fi))
        fr.addWidget(form_row(tr("project.fade_out"), self.m_fo))
        ml.addLayout(fr)
        mus.add(self.m_settings)
        lay.addWidget(mus)

        # --- captions
        cap = Card(tr("project.captions"), icon_name="closed_caption")
        self.c_burn = ToggleSwitch(tr("project.burn"))
        self.c_burn.toggled.connect(lambda on: self._set("captions.burn", on, tr("undo.captions"), merge=False))
        cap.add(self.c_burn)
        cap.add(label(tr("project.burn_hint"), "Faint", wrap=True))
        self.c_font = Segmented([(k, tr(f"font.{k}")) for k in CAPTION_FONTS])
        self.c_font.changed.connect(lambda k: self._set("captions.font", k, tr("undo.captions"), merge=False))
        cap.add(form_row(tr("project.font"), self.c_font))
        self.c_size = Segmented([("s", "S"), ("m", "M"), ("l", "L"), ("xl", "XL")])
        self.c_size.changed.connect(lambda k: self._set("captions.size", k, tr("undo.captions"), merge=False))
        cap.add(form_row(tr("project.size"), self.c_size))
        self.c_pos = Segmented([(k, tr(f"pos.{k}")) for k in CAPTION_POSITIONS])
        self.c_pos.changed.connect(lambda k: self._set("captions.position", k, tr("undo.captions"), merge=False))
        cap.add(form_row(tr("project.position"), self.c_pos))
        self.c_style = Segmented([(k, tr(f"capstyle.{k}")) for k in CAPTION_STYLES])
        self.c_style.changed.connect(lambda k: self._set("captions.style", k, tr("undo.captions"), merge=False))
        cap.add(form_row(tr("project.style"), self.c_style))
        crow = QHBoxLayout()
        self.c_color = ColorButton("#FFFFFF", tr("project.text_color"))
        self.c_box = ColorButton("#0B0D14", tr("project.box_color"))
        self.c_color.color_changed.connect(lambda c: self._set("captions.color", c, tr("undo.captions"), merge=False))
        self.c_box.color_changed.connect(lambda c: self._set("captions.box_color", c, tr("undo.captions"), merge=False))
        for w, txt in ((self.c_color, tr("project.text_color")), (self.c_box, tr("project.box_color"))):
            b = QVBoxLayout()
            b.setSpacing(3)
            b.addWidget(label(txt, "Faint"))
            b.addWidget(w)
            crow.addLayout(b)
        self.c_chars = QSpinBox()
        self.c_chars.setRange(16, 80)
        self.c_chars.setKeyboardTracking(False)
        self.c_chars.valueChanged.connect(lambda v: self._set("captions.max_chars", int(v), tr("undo.captions")))
        b = QVBoxLayout()
        b.setSpacing(3)
        b.addWidget(label(tr("project.max_chars"), "Faint"))
        b.addWidget(self.c_chars)
        crow.addLayout(b)
        crow.addStretch(1)
        cap.add(crow)
        lay.addWidget(cap)

        # --- sound
        snd = Card(tr("project.sound"), icon_name="speaker_2")
        self.s_norm = ToggleSwitch(tr("project.normalize"))
        self.s_norm.toggled.connect(lambda on: self._set("normalize", on, tr("undo.sound"), merge=False))
        snd.add(self.s_norm)
        snd.add(label(tr("project.normalize_hint"), "Faint", wrap=True))
        self.s_target = _combo([(-16.0, tr("loud.standard")), (-14.0, tr("loud.louder")), (-19.0, tr("loud.quieter"))])
        self.s_target.currentIndexChanged.connect(lambda _i: self._set("target_lufs", float(self.s_target.currentData()), tr("undo.sound"), merge=False))
        snd.add(form_row(tr("project.loudness"), self.s_target))
        self.s_fin = ToggleSwitch(tr("project.fade_in_start"))
        self.s_fout = ToggleSwitch(tr("project.fade_out_end"))
        self.s_fin.toggled.connect(lambda on: self._set("fade_in_start", on, tr("undo.sound"), merge=False))
        self.s_fout.toggled.connect(lambda on: self._set("fade_out_end", on, tr("undo.sound"), merge=False))
        snd.add(self.s_fin)
        snd.add(self.s_fout)
        lay.addWidget(snd)

        # --- watermark
        wm = Card(tr("project.logo"), icon_name="layer")
        self.w_name = label("", "Muted", wrap=True)
        wm.add(self.w_name)
        wr = QHBoxLayout()
        self.w_choose = push_button(tr("project.choose_logo"), "image")
        self.w_choose.clicked.connect(ctrl.choose_watermark)
        self.w_remove = push_button("", "delete", "ghost")
        self.w_remove.setToolTip(tr("project.remove_logo"))
        self.w_remove.setAccessibleName(tr("project.remove_logo"))
        self.w_remove.clicked.connect(lambda: self.doc.set_project_media("watermark.media", None, tr("undo.logo")))
        wr.addWidget(self.w_choose)
        wr.addStretch(1)
        wr.addWidget(self.w_remove)
        wm.add(wr)
        self.w_settings = QWidget()
        wl = QVBoxLayout(self.w_settings)
        wl.setContentsMargins(0, 0, 0, 0)
        self.w_pos = _combo([(k, tr(f"corner.{k}")) for k in WATERMARK_POSITIONS])
        self.w_pos.currentIndexChanged.connect(lambda _i: self._set("watermark.position", self.w_pos.currentData(), tr("undo.logo"), merge=False))
        wl.addWidget(form_row(tr("project.logo_position"), self.w_pos))
        self.w_size = _slider(3, 40)
        self.w_size.valueChanged.connect(lambda v: self._set("watermark.size", v / 100.0, tr("undo.logo")))
        wl.addWidget(form_row(tr("project.logo_size"), self.w_size))
        self.w_op = _slider(5, 100)
        self.w_op.valueChanged.connect(lambda v: self._set("watermark.opacity", v / 100.0, tr("undo.logo")))
        wl.addWidget(form_row(tr("project.logo_opacity"), self.w_op))
        wm.add(self.w_settings)
        lay.addWidget(wm)

        # --- defaults
        dfl = Card(tr("project.defaults"), icon_name="sparkle")
        self.d_motion = _combo(motion_items())
        self.d_motion.currentIndexChanged.connect(lambda _i: self._set("default_motion", self.d_motion.currentData(), tr("undo.defaults"), merge=False))
        self.d_trans = _combo(transition_items())
        self.d_trans.currentIndexChanged.connect(lambda _i: self._set("default_transition", self.d_trans.currentData(), tr("undo.defaults"), merge=False))
        self.d_hold = _dspin(0, 10, 0.1, " s", 1)
        self.d_hold.valueChanged.connect(lambda v: self._set("default_hold", float(v), tr("undo.defaults")))
        dfl.add(form_row(tr("scene.motion"), self.d_motion))
        dfl.add(form_row(tr("scene.transition"), self.d_trans))
        dfl.add(form_row(tr("scene.hold"), self.d_hold))
        dfl.add(label(tr("project.defaults_hint"), "Faint", wrap=True))
        lay.addWidget(dfl)
        lay.addStretch(1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(_scroll(content))
        doc.changed.connect(lambda _k: self.refresh())
        self.refresh()

    def _set(self, dotted, value, text, merge=True):
        if self._updating:
            return
        self.doc.set_project(dotted, value, text, merge=merge)

    def _canvas_changed(self, key):
        if self._updating:
            return
        self.doc.set_project("canvas", key, tr("undo.canvas"), merge=False)
        from ..model import DEFAULT_PRESET_FOR_CANVAS
        preset = DEFAULT_PRESET_FOR_CANVAS[key]
        presets = list(self.doc.project.export.presets)
        if preset not in presets:
            def fn(p):
                p.export.presets = [preset] + [x for x in p.export.presets if x != preset][:5]
            self.doc.edit(tr("undo.canvas"), fn)

    def refresh(self):
        self._updating = True
        try:
            p = self.doc.project
            if self.title.text() != p.title:
                self.title.setText(p.title)
                self.title.setCursorPosition(0)
            self.canvas.set_value(p.canvas)
            _set_combo(self.fps, p.fps)
            m = p.music
            has_m = bool(m.media)
            self.m_settings.setVisible(has_m)
            self.m_remove.setVisible(has_m)
            if has_m:
                if not m.media.exists():
                    self.m_name.setText(tr("scene.file_missing", name=m.media.name))
                elif m.media.path in self.doc.failed_media:
                    self.m_name.setText(tr("scene.audio_unreadable", name=m.media.name))
                else:
                    d = f"  ·  {fmt_seconds(m.media.duration, long=True)}" if m.media.duration > 0 else ""
                    self.m_name.setText(ltr(m.media.name) + d)
                self.m_choose.setText(tr("project.replace_music"))
            else:
                self.m_name.setText(tr("project.no_music"))
                self.m_choose.setText(tr("project.choose_music"))
            self.m_vol.setValue(int(round(m.volume_db)))
            self.m_vol_lbl.setText(ltr(f"{int(round(m.volume_db))} dB"))
            self.m_duck.setChecked(m.duck)
            self.m_duck_lvl.set_value(m.duck_level)
            self.m_duck_lvl.setEnabled(m.duck)
            self.m_fi.setValue(m.fade_in)
            self.m_fo.setValue(m.fade_out)
            c = p.captions
            self.c_burn.setChecked(c.burn)
            self.c_font.set_value(c.font)
            self.c_size.set_value(c.size)
            self.c_pos.set_value(c.position)
            self.c_style.set_value(c.style)
            self.c_color.set_value(c.color)
            self.c_box.set_value(c.box_color)
            self.c_box.setEnabled(c.style == "box")
            self.c_chars.setValue(c.max_chars)
            self.s_norm.setChecked(p.normalize)
            _set_combo(self.s_target, p.target_lufs)
            self.s_target.setEnabled(p.normalize)
            self.s_fin.setChecked(p.fade_in_start)
            self.s_fout.setChecked(p.fade_out_end)
            w = p.watermark
            has_w = bool(w.media)
            self.w_settings.setVisible(has_w)
            self.w_remove.setVisible(has_w)
            self.w_name.setText(w.media.name if has_w else tr("project.no_logo"))
            self.w_choose.setText(tr("project.replace_logo") if has_w else tr("project.choose_logo"))
            _set_combo(self.w_pos, w.position)
            self.w_size.setValue(int(round(w.size * 100)))
            self.w_op.setValue(int(round(w.opacity * 100)))
            _set_combo(self.d_motion, p.default_motion)
            _set_combo(self.d_trans, p.default_transition)
            self.d_hold.setValue(p.default_hold)
        finally:
            self._updating = False


class InspectorPanel(QWidget):
    def __init__(self, doc, ctrl, parent=None):
        super().__init__(parent)
        self.setObjectName("PanelRight")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 12, 0, 0)
        lay.setSpacing(6)
        top = QHBoxLayout()
        top.setContentsMargins(14, 0, 14, 0)
        self.switch = Segmented([("scene", tr("inspector.scene")), ("project", tr("inspector.project"))])
        top.addWidget(self.switch)
        lay.addLayout(top)
        self.stack = QStackedWidget()
        self.scene = SceneInspector(doc, ctrl)
        self.project = ProjectInspector(doc, ctrl)
        self.stack.addWidget(self.scene)
        self.stack.addWidget(self.project)
        lay.addWidget(self.stack, 1)
        self.switch.changed.connect(self.show_page)
        self.switch.set_value("scene")

    def show_page(self, key: str):
        self.switch.set_value(key)
        self.stack.setCurrentIndex(0 if key == "scene" else 1)
