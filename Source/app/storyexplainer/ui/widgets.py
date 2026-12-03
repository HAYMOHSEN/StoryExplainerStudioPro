"""Reusable controls with the app's look."""
from __future__ import annotations

from PySide6.QtCore import (Property, QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt, QTimer,
                            Signal)
from PySide6.QtGui import QColor, QFontMetrics, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QColorDialog, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from . import icons, theme


def tool_button(icon_name: str, tooltip: str, parent=None, checkable: bool = False, size: int = 18) -> QToolButton:
    b = QToolButton(parent)
    b.setIcon(icons.icon(icon_name))
    b.setIconSize(QSize(size, size))
    b.setToolTip(tooltip)
    b.setAccessibleName(tooltip.split("(")[0].strip())
    b.setCheckable(checkable)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setAutoRaise(True)
    b.setProperty("icon_name", icon_name)
    return b


def push_button(text: str, icon_name: str | None = None, variant: str | None = None, parent=None) -> QPushButton:
    b = QPushButton(text, parent)
    if icon_name:
        b.setIcon(icons.icon(icon_name, "accent_text" if variant == "primary" else "text"))
        b.setIconSize(QSize(16, 16))
        b.setProperty("icon_name", icon_name)
    if variant:
        b.setProperty("variant", variant)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def label(text: str = "", obj: str | None = None, wrap: bool = False, parent=None) -> QLabel:
    lb = QLabel(text, parent)
    if obj:
        lb.setObjectName(obj)
    lb.setWordWrap(wrap)
    return lb


def divider() -> QFrame:
    f = QFrame()
    f.setObjectName("Divider")
    f.setFrameShape(QFrame.Shape.NoFrame)
    return f


class Card(QFrame):
    """Rounded section with an optional heading."""

    def __init__(self, title: str = "", parent=None, icon_name: str | None = None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(14, 12, 14, 14)
        self.lay.setSpacing(10)
        self.title_label = None
        if title:
            row = QHBoxLayout()
            row.setSpacing(8)
            if icon_name:
                ic = QLabel()
                ic.setPixmap(icons.pixmap(icon_name, "accent", 16, self.devicePixelRatioF()))
                row.addWidget(ic)
            self.title_label = label(title, "H2")
            self.title_label.setStyleSheet("font-size: 14px;")
            row.addWidget(self.title_label)
            row.addStretch(1)
            self.header = row
            self.lay.addLayout(row)

    def add(self, w):
        if isinstance(w, QWidget):
            self.lay.addWidget(w)
        else:
            self.lay.addLayout(w)
        return w


def form_row(text: str, widget: QWidget, hint: str = "") -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(5)
    lb = label(text, "Section")
    lb.setBuddy(widget)
    lay.addWidget(lb)
    lay.addWidget(widget)
    if hint:
        lay.addWidget(label(hint, "Faint", wrap=True))
    return w


class ToggleSwitch(QAbstractButton):
    """A modern on/off switch with label text."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setText(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pos = 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._start)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def _start(self, on: bool):
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def setChecked(self, on: bool):  # noqa: N802 (Qt naming)
        super().setChecked(on)
        self._pos = 1.0 if on else 0.0
        self.update()

    def get_knob(self) -> float:
        return self._pos

    def set_knob(self, v: float):
        self._pos = v
        self.update()

    knob = Property(float, get_knob, set_knob)

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = QFontMetrics(self.font())
        return QSize(44 + (fm.horizontalAdvance(self.text()) + 12 if self.text() else 0), 26)

    def paintEvent(self, _):  # noqa: N802
        t = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        track = QRectF(0 if not rtl else self.width() - 40, (self.height() - 20) / 2, 40, 20)
        on_col = QColor(t["accent"])
        off_col = QColor(t["border2"])
        col = QColor(
            int(off_col.red() + (on_col.red() - off_col.red()) * self._pos),
            int(off_col.green() + (on_col.green() - off_col.green()) * self._pos),
            int(off_col.blue() + (on_col.blue() - off_col.blue()) * self._pos),
        )
        if not self.isEnabled():
            col.setAlpha(110)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(track, 10, 10)
        x = track.x() + 3 + (track.width() - 20) * (self._pos if not rtl else 1.0 - self._pos)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(x, track.y() + 3, 14, 14))
        if self.hasFocus():
            pen = QPen(QColor(t["accent"]))
            pen.setWidthF(1.5)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(track.adjusted(-2, -2, 2, 2), 12, 12)
        if self.text():
            p.setPen(QColor(t["text"] if self.isEnabled() else t["text3"]))
            r = QRectF(48, 0, self.width() - 48, self.height()) if not rtl else QRectF(0, 0, self.width() - 48, self.height())
            p.drawText(r, Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignLeft if not rtl else Qt.AlignmentFlag.AlignRight), self.text())

    def hitButton(self, pos) -> bool:  # noqa: N802
        return self.rect().contains(pos)


class Segmented(QWidget):
    """Row of mutually exclusive buttons (like a Fluent segmented control)."""

    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], parent=None, icons_map: dict | None = None):
        super().__init__(parent)
        self.setObjectName("Segmented")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QToolButton] = {}
        for key, text in options:
            b = QToolButton()
            b.setText(text)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            if icons_map and key in icons_map:
                b.setIcon(icons.icon(icons_map[key]))
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.setAccessibleName(text)
            self.group.addButton(b)
            self.buttons[key] = b
            lay.addWidget(b)
            b.clicked.connect(lambda _=False, k=key: self.changed.emit(k))
        t = theme.current()
        self.setStyleSheet(
            f"QWidget#Segmented {{ background: {t['surface3']}; border-radius: 9px; }}"
            f"QWidget#Segmented QToolButton {{ border-radius: 7px; padding: 5px 6px; color: {t['text2']}; font-weight: 600; }}"
            f"QWidget#Segmented QToolButton:checked {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']}; }}"
        )

    def value(self) -> str:
        for k, b in self.buttons.items():
            if b.isChecked():
                return k
        return ""

    def set_value(self, key: str):
        b = self.buttons.get(key)
        if b and not b.isChecked():
            b.setChecked(True)


class ColorButton(QPushButton):
    color_changed = Signal(str)

    def __init__(self, color: str = "#FFFFFF", title: str = "", parent=None):
        super().__init__(parent)
        self._color = color
        self._title = title
        self.setFixedSize(44, 30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self._pick)
        self.setAccessibleName(title)
        self.setToolTip(title)

    def value(self) -> str:
        return self._color

    def set_value(self, c: str):
        self._color = c
        self.update()

    def _pick(self):
        c = QColorDialog.getColor(QColor(self._color), self.window(), self._title)
        if c.isValid():
            self._color = c.name().upper()
            self.update()
            self.color_changed.emit(self._color)

    def paintEvent(self, e):  # noqa: N802
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(theme.current()["border2"]), 1))
        p.setBrush(QColor(self._color))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(7, 7, -7, -7), 4, 4)


class Toast(QFrame):
    """Short notification that slides in at the top of the window."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("Toast")
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(14, 10, 10, 10)
        self.lay.setSpacing(10)
        self.icon = QLabel()
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setMaximumWidth(520)
        self.action = QPushButton()
        self.action.setProperty("variant", "ghost")
        self.action.hide()
        self.close_btn = tool_button("dismiss", "Close", size=14)
        self.close_btn.clicked.connect(self.hide)
        self.lay.addWidget(self.icon)
        self.lay.addWidget(self.text, 1)
        self.lay.addWidget(self.action)
        self.lay.addWidget(self.close_btn)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)
        self._callback = None
        self.action.clicked.connect(self._act)
        self.hide()

    def _act(self):
        cb = self._callback
        self.hide()
        if cb:
            cb()

    def show_message(self, text: str, kind: str = "info", action_text: str = "", callback=None, msec: int = 4500):
        t = theme.current()
        col = {"success": t["green"], "warning": t["amber"], "error": t["rose"]}.get(kind, t["accent"])
        name = {"success": "checkmark_circle_filled", "warning": "warning_filled", "error": "error_circle_filled"}.get(kind, "info_filled")
        self.icon.setPixmap(self._colored(name, col))
        self.setStyleSheet(f"QFrame#Toast {{ background: {t['surface']}; border: 1px solid {t['border2']}; border-left: 3px solid {col}; border-radius: 10px; }}")
        self.text.setText(text)
        self._callback = callback
        self.action.setVisible(bool(action_text))
        self.action.setText(action_text)
        self.adjustSize()
        self.reposition()
        self.show()
        self.raise_()
        self.timer.start(msec if not action_text else max(msec, 8000))

    def _colored(self, name: str, col: str):
        from .icons import _pixmap
        pm = _pixmap(name, col, int(20 * self.devicePixelRatioF()))
        pm.setDevicePixelRatio(self.devicePixelRatioF())
        return pm

    def reposition(self):
        par = self.parentWidget()
        if not par:
            return
        self.adjustSize()
        w = min(max(self.sizeHint().width(), 320), par.width() - 40)
        self.resize(w, self.sizeHint().height())
        self.move((par.width() - w) // 2, 64)


class Waveform(QWidget):
    """Draws audio peaks (0..1 at 50 per second)."""

    def __init__(self, parent=None, color_key: str = "teal"):
        super().__init__(parent)
        self.peaks: list[float] = []
        self.color_key = color_key
        self.setMinimumHeight(36)
        self.progress = -1.0

    def set_peaks(self, peaks: list[float]):
        self.peaks = peaks or []
        self.update()

    def paintEvent(self, _):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = theme.current()
        r = QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t["surface3"]))
        p.drawRoundedRect(r, 8, 8)
        if not self.peaks:
            return
        col = theme.color(self.color_key)
        n = len(self.peaks)
        bars = max(1, int(r.width() / 3))
        mid = r.height() / 2
        p.setBrush(col)
        for i in range(bars):
            a = int(i * n / bars)
            b = max(a + 1, int((i + 1) * n / bars))
            v = max(self.peaks[a:b])
            h = max(1.5, v * (r.height() - 8))
            p.drawRoundedRect(QRectF(r.x() + i * 3 + 1, mid - h / 2, 2, h), 1, 1)
        if self.progress >= 0:
            x = r.x() + r.width() * self.progress
            p.setBrush(QColor(t["text"]))
            p.drawRect(QRectF(x, 2, 1.5, r.height() - 4))


class FramingWidget(QWidget):
    """Shows the whole picture with the crop of every format; click or drag to set the focus point."""

    focus_changed = Signal(float, float)
    focus_committed = Signal(float, float)

    FORMAT_RATIOS = [("landscape", 16 / 9), ("vertical", 9 / 16), ("square", 1.0), ("portrait", 4 / 5)]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.image: QImage | None = None
        self.fx = 0.5
        self.fy = 0.5
        self.main_canvas = "landscape"
        self.labels = {"landscape": "16:9", "vertical": "9:16", "square": "1:1", "portrait": "4:5"}
        self.setMinimumHeight(150)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setToolTip("")
        self._drag = False

    def set_image(self, img: QImage | None):
        self.image = img
        self.update()

    def set_focus(self, fx: float, fy: float):
        self.fx, self.fy = fx, fy
        self.update()

    def heightForWidth(self, w: int) -> int:  # noqa: N802
        if self.image and not self.image.isNull():
            return max(120, min(320, int(w * self.image.height() / self.image.width())))
        return 150

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def _img_rect(self) -> QRectF:
        if not self.image or self.image.isNull():
            return QRectF(self.rect())
        iw, ih = self.image.width(), self.image.height()
        s = min(self.width() / iw, self.height() / ih)
        w, h = iw * s, ih * s
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def crop_rect(self, ratio: float) -> QRectF:
        r = self._img_rect()
        if r.width() / r.height() > ratio:
            h = r.height()
            w = h * ratio
        else:
            w = r.width()
            h = w / ratio
        cx = min(max(r.x() + self.fx * r.width(), r.x() + w / 2), r.right() - w / 2)
        cy = min(max(r.y() + self.fy * r.height(), r.y() + h / 2), r.bottom() - h / 2)
        return QRectF(cx - w / 2, cy - h / 2, w, h)

    def paintEvent(self, _):  # noqa: N802
        t = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor(t["stage"]))
        if not self.image or self.image.isNull():
            return
        r = self._img_rect()
        p.drawImage(r, self.image)
        # dim outside the main crop
        main_ratio = dict(self.FORMAT_RATIOS)[self.main_canvas]
        main = self.crop_rect(main_ratio)
        path = QPainterPath()
        path.addRect(r)
        hole = QPainterPath()
        hole.addRect(main)
        p.fillPath(path.subtracted(hole), QColor(0, 0, 0, 120))
        for key, ratio in self.FORMAT_RATIOS:
            c = self.crop_rect(ratio)
            is_main = key == self.main_canvas
            pen = QPen(QColor(t["accent"]) if is_main else QColor(255, 255, 255, 150))
            pen.setWidthF(2.0 if is_main else 1.0)
            if not is_main:
                pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(c)
            if is_main or key == "vertical":
                p.setPen(QColor(255, 255, 255, 220))
                f = p.font()
                f.setPixelSize(10)
                f.setBold(True)
                p.setFont(f)
                p.drawText(c.adjusted(4, 2, -4, -2), Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft, self.labels.get(key, key))
        # focus point
        fx, fy = r.x() + self.fx * r.width(), r.y() + self.fy * r.height()
        p.setPen(QPen(QColor(0, 0, 0, 140), 3))
        p.drawEllipse(QPointF(fx, fy), 8, 8)
        p.setPen(QPen(QColor("#FFFFFF"), 2))
        p.drawEllipse(QPointF(fx, fy), 8, 8)
        p.setBrush(QColor(t["accent"]))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(fx, fy), 3, 3)

    def _set_from(self, pos):
        r = self._img_rect()
        if r.width() <= 0:
            return
        self.fx = min(1.0, max(0.0, (pos.x() - r.x()) / r.width()))
        self.fy = min(1.0, max(0.0, (pos.y() - r.y()) / r.height()))
        self.update()
        self.focus_changed.emit(self.fx, self.fy)

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton and self.image:
            self._drag = True
            self._set_from(e.position())

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._drag:
            self._set_from(e.position())

    def mouseReleaseEvent(self, e):  # noqa: N802
        if self._drag:
            self._drag = False
            self.focus_committed.emit(self.fx, self.fy)

    def keyPressEvent(self, e):  # noqa: N802
        step = 0.02
        moves = {Qt.Key.Key_Left: (-step, 0), Qt.Key.Key_Right: (step, 0), Qt.Key.Key_Up: (0, -step), Qt.Key.Key_Down: (0, step)}
        if e.key() in moves and self.image:
            dx, dy = moves[e.key()]
            self.fx = min(1.0, max(0.0, self.fx + dx))
            self.fy = min(1.0, max(0.0, self.fy + dy))
            self.update()
            self.focus_committed.emit(self.fx, self.fy)
        else:
            super().keyPressEvent(e)
