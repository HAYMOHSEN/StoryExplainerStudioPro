"""Recoloured line icons (Fluent UI System Icons, MIT licence)."""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ..paths import resource_dir
from . import theme


@lru_cache(maxsize=None)
def _svg(name: str) -> str:
    path = resource_dir() / "icons" / f"{name}.svg"
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 20 20"></svg>'


@lru_cache(maxsize=512)
def _pixmap(name: str, hex_color: str, px: int) -> QPixmap:
    svg = _svg(name).replace("<svg ", f'<svg fill="{hex_color}" ', 1)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    img = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(p, QRectF(0, 0, px, px))
    p.end()
    return QPixmap.fromImage(img)


def icon(name: str, color_key: str = "text", size: int = 20) -> QIcon:
    col = theme.current().get(color_key, color_key)
    if col.startswith("rgba"):
        col = theme.color(color_key).name()
    ic = QIcon()
    for scale in (1, 2):
        pm = _pixmap(name, col, size * scale)
        pm.setDevicePixelRatio(scale)
        ic.addPixmap(pm, QIcon.Mode.Normal)
    disabled = theme.current()["text3"]
    for scale in (1, 2):
        pm = _pixmap(name, disabled, size * scale)
        pm.setDevicePixelRatio(scale)
        ic.addPixmap(pm, QIcon.Mode.Disabled)
    return ic


def pixmap(name: str, color_key: str = "text", size: int = 20, dpr: float = 1.0) -> QPixmap:
    col = theme.current().get(color_key, color_key)
    pm = _pixmap(name, col if not col.startswith("rgba") else theme.color(color_key).name(), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    return pm


ICON_SIZE = QSize(18, 18)


def clear_cache():
    _pixmap.cache_clear()
