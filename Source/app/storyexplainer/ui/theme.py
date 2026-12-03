"""Colours, palette and style sheet for the light and dark themes."""
from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QStyleFactory

DARK = dict(
    name="dark",
    bg="#0E1016", surface="#151821", surface2="#1B1F2B", surface3="#252A3A", border="#2A3042", border2="#3A4158",
    text="#ECEEF5", text2="#A9B0C4", text3="#6F7891", accent="#7C6CFF", accent_hover="#8E80FF", accent_press="#6A59EE",
    accent_text="#FFFFFF", accent_soft="rgba(124,108,255,0.16)", accent_soft2="rgba(124,108,255,0.28)",
    teal="#2DD4B4", amber="#FFB547", rose="#FF6B81", green="#3DDC97", stage="#07080C", track="#1A1E2A",
    shadow="rgba(0,0,0,0.45)",
)
LIGHT = dict(
    name="light",
    bg="#F2F3F8", surface="#FFFFFF", surface2="#F6F7FB", surface3="#ECEEF5", border="#E1E4EE", border2="#C9CEDC",
    text="#141722", text2="#4A5167", text3="#868DA3", accent="#5B4AF0", accent_hover="#6B5BF6", accent_press="#4A39DE",
    accent_text="#FFFFFF", accent_soft="rgba(91,74,240,0.10)", accent_soft2="rgba(91,74,240,0.20)",
    teal="#0EA58A", amber="#C98200", rose="#E5485F", green="#1F9D66", stage="#191B23", track="#E9EBF2",
    shadow="rgba(20,23,34,0.16)",
)

_current = DARK


def current() -> dict:
    return _current


def color(key: str) -> QColor:
    value = _current[key]
    if value.startswith("rgba"):
        r, g, b, a = [x.strip() for x in value[5:-1].split(",")]
        return QColor(int(r), int(g), int(b), int(float(a) * 255))
    return QColor(value)


def resolve(theme_setting: str) -> dict:
    if theme_setting == "light":
        return LIGHT
    if theme_setting == "dark":
        return DARK
    try:
        from PySide6.QtCore import Qt
        scheme = QApplication.styleHints().colorScheme()
        return LIGHT if scheme == Qt.ColorScheme.Light else DARK
    except Exception:
        return DARK


def apply(app: QApplication, theme_setting: str) -> dict:
    global _current
    _current = resolve(theme_setting)
    t = _current
    app.setStyle(QStyleFactory.create("Fusion"))
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(t["bg"]))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(t["text"]))
    pal.setColor(QPalette.ColorRole.Base, QColor(t["surface2"]))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(t["surface3"]))
    pal.setColor(QPalette.ColorRole.Text, QColor(t["text"]))
    pal.setColor(QPalette.ColorRole.Button, QColor(t["surface2"]))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(t["text"]))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(t["accent"]))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(t["accent_text"]))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(t["surface3"]))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(t["text"]))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(t["text3"]))
    pal.setColor(QPalette.ColorRole.Link, QColor(t["accent"]))
    pal.setColor(QPalette.ColorRole.Mid, QColor(t["border"]))
    pal.setColor(QPalette.ColorRole.Dark, QColor(t["border2"]))
    pal.setColor(QPalette.ColorRole.Light, QColor(t["surface3"]))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor(t["text3"]))
    app.setPalette(pal)
    app.setStyleSheet(stylesheet(t))
    return t


def stylesheet(t: dict) -> str:
    return f"""

QWidget {{ color: {t['text']}; font-size: 13px; }}
QMainWindow, QDialog {{ background: {t['bg']}; }}
QWidget#CommandBar {{ background: {t['surface']}; border-bottom: 1px solid {t['border']}; }}
QWidget#Panel {{ background: {t['surface']}; }}
QWidget#PanelLeft {{ background: {t['surface']}; border-right: 1px solid {t['border']}; }}
QWidget#PanelRight {{ background: {t['surface']}; border-left: 1px solid {t['border']}; }}
QWidget#Stage {{ background: {t['bg']}; }}
QWidget#Transport {{ background: {t['bg']}; }}
QFrame#Card {{ background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 12px; }}
QFrame#EmptyCard {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 18px; }}
QFrame#Divider {{ background: {t['border']}; max-height: 1px; min-height: 1px; border: none; }}
QLabel#H1 {{ font-size: 22px; font-weight: 700; }}
QLabel#H2 {{ font-size: 16px; font-weight: 650; }}
QLabel#Section {{ font-size: 12px; font-weight: 650; color: {t['text2']}; letter-spacing: 0.4px; }}
QLabel#Muted {{ color: {t['text2']}; }}
QLabel#Faint {{ color: {t['text3']}; font-size: 12px; }}
QLabel#Badge {{ background: {t['accent_soft']}; color: {t['accent']}; border-radius: 9px; padding: 1px 8px; font-size: 11px; font-weight: 650; }}
QLabel#Warn {{ color: {t['amber']}; }}
QLabel#ProjectTitle {{ font-size: 14px; font-weight: 650; }}
QLabel#Time {{ font-family: "Inter"; font-size: 13px; color: {t['text2']}; }}

QPushButton {{ background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 8px; padding: 6px 14px; min-height: 20px; }}
QPushButton:hover {{ background: {t['surface3']}; border-color: {t['border2']}; }}
QPushButton:pressed {{ background: {t['border']}; }}
QPushButton:disabled {{ color: {t['text3']}; background: {t['surface']}; }}
QPushButton:focus {{ border-color: {t['accent']}; }}
QPushButton[variant="primary"] {{ background: {t['accent']}; border: 1px solid {t['accent']}; color: {t['accent_text']}; font-weight: 650; }}
QPushButton[variant="primary"]:hover {{ background: {t['accent_hover']}; border-color: {t['accent_hover']}; }}
QPushButton[variant="primary"]:pressed {{ background: {t['accent_press']}; }}
QPushButton[variant="primary"]:disabled {{ background: {t['surface3']}; border-color: {t['border']}; color: {t['text3']}; }}
QPushButton[variant="danger"] {{ color: {t['rose']}; }}
QPushButton[variant="ghost"] {{ background: transparent; border: 1px solid transparent; }}
QPushButton[variant="ghost"]:hover {{ background: {t['surface3']}; }}
QPushButton[variant="big"] {{ padding: 14px 18px; border-radius: 12px; text-align: left; font-size: 14px; font-weight: 600; }}
QPushButton::menu-indicator {{ image: none; width: 0; }}

QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 5px; }}
QToolButton:hover {{ background: {t['surface3']}; }}
QToolButton:pressed {{ background: {t['border']}; }}
QToolButton:checked {{ background: {t['accent_soft2']}; border-color: transparent; }}
QToolButton:disabled {{ background: transparent; }}
QToolButton:focus {{ border-color: {t['accent']}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
QToolButton[variant="play"] {{ background: {t['accent']}; border-radius: 20px; }}
QToolButton[variant="play"]:hover {{ background: {t['accent_hover']}; }}
QToolButton[variant="play"]:disabled {{ background: {t['surface3']}; }}

QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 8px; padding: 5px 8px;
    selection-background-color: {t['accent']}; selection-color: {t['accent_text']}; }}
QLineEdit:hover, QPlainTextEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {{ border-color: {t['border2']}; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {t['accent']}; }}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{ color: {t['text3']}; }}
QLineEdit#TitleEdit {{ background: transparent; border: 1px solid transparent; font-size: 14px; font-weight: 650; padding: 4px 6px; }}
QLineEdit#TitleEdit:hover {{ border-color: {t['border']}; }}
QLineEdit#TitleEdit:focus {{ border-color: {t['accent']}; background: {t['surface2']}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {t['surface']}; border: 1px solid {t['border2']}; border-radius: 8px; padding: 4px;
    selection-background-color: {t['accent_soft2']}; selection-color: {t['text']}; outline: none; }}

QSlider::groove:horizontal {{ height: 4px; background: {t['border']}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {t['accent']}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {t['surface']}; border: 2px solid {t['accent']}; width: 12px; height: 12px; margin: -6px 0; border-radius: 8px; }}
QSlider::handle:horizontal:hover {{ background: {t['accent']}; }}

QCheckBox {{ spacing: 8px; }}
QRadioButton {{ spacing: 8px; }}

QProgressBar {{ background: {t['surface3']}; border: none; border-radius: 4px; height: 8px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {t['accent']}; border-radius: 4px; }}

QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t['border2']}; border-radius: 3px; min-height: 30px; margin: 0 2px; }}
QScrollBar::handle:vertical:hover {{ background: {t['text3']}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t['border2']}; border-radius: 3px; min-width: 30px; margin: 2px 0; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QListWidget#Storyboard {{ background: transparent; border: none; }}
QListWidget#Storyboard::item {{ border: none; }}
QListWidget {{ background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 8px; padding: 4px; }}
QListWidget::item {{ padding: 6px; border-radius: 6px; }}
QListWidget::item:selected {{ background: {t['accent_soft2']}; color: {t['text']}; }}

QMenu {{ background: {t['surface']}; border: 1px solid {t['border2']}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 7px 26px 7px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {t['accent_soft2']}; }}
QMenu::item:disabled {{ color: {t['text3']}; }}
QMenu::separator {{ height: 1px; background: {t['border']}; margin: 5px 8px; }}
QMenu::icon {{ padding-left: 8px; }}
QToolTip {{ background: {t['surface3']}; color: {t['text']}; border: 1px solid {t['border2']}; border-radius: 6px; padding: 5px 8px; }}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QTabBar::tab {{ background: {t['surface']}; color: {t['text2']}; padding: 7px 16px; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {t['text']}; border-bottom-color: {t['accent']}; }}
QTabWidget::pane {{ border: none; }}
QDialogButtonBox QPushButton {{ min-width: 84px; }}
"""
