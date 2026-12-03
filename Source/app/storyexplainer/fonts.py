"""Bundled fonts (SIL Open Font Licence): Inter, Noto Sans Arabic, Cairo, Amiri."""
from __future__ import annotations

import logging

from PySide6.QtGui import QFont, QFontDatabase

from .paths import resource_dir

log = logging.getLogger(__name__)

UI_FAMILIES_LTR = ["Inter", "Noto Sans Arabic"]
UI_FAMILIES_RTL = ["Noto Sans Arabic", "Inter"]

CAPTION_FAMILIES = {
    "sans": ["Inter", "Noto Sans Arabic"],
    "rounded": ["Cairo", "Noto Sans Arabic"],
    "classic": ["Amiri", "Noto Sans Arabic"],
}

_loaded = False


def load_fonts() -> list[str]:
    global _loaded
    families: list[str] = []
    if _loaded:
        return families
    folder = resource_dir() / "fonts"
    for f in sorted(folder.glob("*.ttf")):
        fid = QFontDatabase.addApplicationFont(str(f))
        if fid < 0:
            log.warning("Could not load font %s", f.name)
            continue
        families.extend(QFontDatabase.applicationFontFamilies(fid))
    _loaded = True
    log.info("Loaded fonts: %s", sorted(set(families)))
    return families


def make_font(families: list[str], pixel_size: int, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    f = QFont()
    f.setFamilies(families)
    f.setPixelSize(max(1, int(pixel_size)))
    f.setWeight(weight)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return f
