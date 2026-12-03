"""Renders the app icon (original artwork) to every size the app, the launcher and the Store package need.

Usage: python scripts/make_brand.py <output-root>
Writes:
  app/storyexplainer/resources/brand/app-icon-256.png (+ 64, 1024)
  packaging/assets/*.png   (package tiles, unscaled names only — no makepri needed)
  packaging/app.ico        (launcher icon)
  <output-root>/StoreAssets/{Logos,Icons,ManifestAssets}
"""
from __future__ import annotations

import os
import subprocess
import shutil
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent

ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024">
<defs>
  <linearGradient id="bg" x1="0.1" y1="0" x2="0.9" y2="1">
    <stop offset="0" stop-color="#9483FF"/><stop offset="0.55" stop-color="#6A55F2"/><stop offset="1" stop-color="#3F25C9"/>
  </linearGradient>
  <linearGradient id="hl" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#FFFFFF" stop-opacity="0.26"/><stop offset="0.45" stop-color="#FFFFFF" stop-opacity="0"/>
  </linearGradient>
  <linearGradient id="play" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="#7C6CFF"/><stop offset="1" stop-color="#4B2FD6"/>
  </linearGradient>
  <filter id="sh" x="-20%" y="-20%" width="140%" height="150%">
    <feDropShadow dx="0" dy="18" stdDeviation="22" flood-color="#160A5C" flood-opacity="0.35"/>
  </filter>
</defs>
<rect x="56" y="56" width="912" height="912" rx="212" fill="url(#bg)"/>
<rect x="56" y="56" width="912" height="912" rx="212" fill="url(#hl)"/>
<g filter="url(#sh)">
  <path d="M 292 214 H 732 A 104 104 0 0 1 836 318 V 548 A 104 104 0 0 1 732 652 H 452 L 316 760 V 652 H 292 A 104 104 0 0 1 188 548 V 318 A 104 104 0 0 1 292 214 Z" fill="#FFFFFF"/>
</g>
<path d="M 452 330 Q 452 300 478 315 L 628 404 Q 652 418 628 432 L 478 521 Q 452 536 452 506 Z" fill="url(#play)"/>
<rect x="404" y="742" width="432" height="52" rx="26" fill="#2DD4B4"/>
<rect x="520" y="822" width="316" height="52" rx="26" fill="#FFB547"/>
</svg>"""


def render(svg: str, size: int, out: Path, width: int | None = None, height: int | None = None):
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".svg.tmp")
    tmp.write_text(svg, encoding="utf-8")
    subprocess.run(["rsvg-convert", "-w", str(width or size), "-h", str(height or size), "-o", str(out), str(tmp)], check=True)
    tmp.unlink()


def padded(icon: Path, w: int, h: int, icon_px: int, out: Path):
    """Icon centred on a transparent canvas (wide tile, splash screen)."""
    base = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ic = Image.open(icon).convert("RGBA").resize((icon_px, icon_px), Image.LANCZOS)
    base.paste(ic, ((w - icon_px) // 2, (h - icon_px) // 2), ic)
    out.parent.mkdir(parents=True, exist_ok=True)
    base.save(out)


def main():
    out_root = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build"
    brand = ROOT / "app" / "storyexplainer" / "resources" / "brand"
    master = brand / "app-icon-1024.png"
    render(ICON_SVG, 1024, master)
    (brand / "app-icon.svg").write_text(ICON_SVG, encoding="utf-8")
    for s in (64, 256):
        render(ICON_SVG, s, brand / f"app-icon-{s}.png")

    # package tiles (unscaled names; transparent where the tile is not square)
    assets = ROOT / "packaging" / "assets"
    tiles = {"StoreLogo.png": 50, "Square44x44Logo.png": 44, "Square150x150Logo.png": 150,
             "SmallTile.png": 71, "LargeTile.png": 310}
    for name, s in tiles.items():
        render(ICON_SVG, s, assets / name)
    big = assets / "_icon_600.png"
    render(ICON_SVG, 600, big)
    padded(big, 310, 150, 132, assets / "Wide310x150Logo.png")
    padded(big, 620, 300, 260, assets / "SplashScreen.png")
    big.unlink()

    # launcher .ico
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    imgs = []
    for s in sizes:
        p = assets / f"_ico_{s}.png"
        render(ICON_SVG, s, p)
        imgs.append(Image.open(p).convert("RGBA"))
    imgs[-1].save(ROOT / "packaging" / "app.ico", sizes=[(s, s) for s in sizes], append_images=imgs[:-1])
    for s in sizes:
        (assets / f"_ico_{s}.png").unlink()

    # Store folders
    sa = out_root / "StoreAssets"
    for s in (1024, 512, 300, 256, 150, 64, 44):
        render(ICON_SVG, s, sa / "Icons" / f"app-icon-{s}x{s}.png")
    (sa / "Icons").mkdir(parents=True, exist_ok=True)
    (sa / "Icons" / "app-icon.svg").write_text(ICON_SVG, encoding="utf-8")
    for name in list(tiles) + ["Wide310x150Logo.png", "SplashScreen.png"]:
        (sa / "ManifestAssets").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(assets / name, sa / "ManifestAssets" / name)  # byte-identical to the package
    print("brand assets written")


if __name__ == "__main__":
    main()
