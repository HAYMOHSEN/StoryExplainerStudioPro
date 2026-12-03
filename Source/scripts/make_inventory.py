"""Writes StoreAssets/ASSET_INVENTORY.md and .csv from the files actually present (measured, not typed).

Usage: python scripts/make_inventory.py <StoreAssets dir>
"""
from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

from PIL import Image

SA = Path(sys.argv[1])

RULES = [
    (r"Screenshots/en/", "Store screenshot, English listing (upload in number order)", "Required: at least 1 per listing; 9 provided", "Ready"),
    (r"Screenshots/ar/", "Store screenshot, Arabic listing (Arabic interface)", "Required: at least 1 per listing; 9 provided", "Ready"),
    (r"store-app-tile-icon-300x300", "Partner Center › Store logos › 1:1 App tile icon", "Recommended (the Store prefers it over the package icon)", "Ready — upload"),
    (r"super-hero-art-1920x1080\.png", "Partner Center › 16:9 Super hero art (English listing); contains no text", "Recommended", "Ready — upload"),
    (r"super-hero-art-1920x1080-ar", "Partner Center › 16:9 Super hero art (Arabic listing, mirrored layout); no text", "Recommended", "Ready — upload"),
    (r"super-hero-art-3840x2160", "Higher-resolution alternative to the 1920×1080 hero", "Optional", "Ready"),
    (r"box-art", "1:1 box art — used by the Store for games only; for website/social", "Not needed for apps", "Ready (optional use)"),
    (r"poster-art", "2:3 poster art — used by the Store for games only; for website/social", "Not needed for apps", "Ready (optional use)"),
    (r"feature-graphic", "Link preview / social post image (with title text)", "Not a Partner Center slot", "Ready (optional use)"),
    (r"ManifestAssets/Square44x44Logo", "Inside the package: taskbar, Start list, title bar", "Required in package", "In the .msix"),
    (r"ManifestAssets/Square150x150Logo", "Inside the package: medium Start tile", "Required in package", "In the .msix"),
    (r"ManifestAssets/Wide310x150Logo", "Inside the package: wide tile", "Optional in package", "In the .msix"),
    (r"ManifestAssets/LargeTile", "Inside the package: large tile 310×310", "Optional in package", "In the .msix"),
    (r"ManifestAssets/SmallTile", "Inside the package: small tile 71×71", "Optional in package", "In the .msix"),
    (r"ManifestAssets/StoreLogo", "Inside the package: package logo (Settings › Apps, installer)", "Required in package", "In the .msix"),
    (r"ManifestAssets/SplashScreen", "Inside the package: splash screen 620×300", "Optional in package", "In the .msix"),
    (r"Icons/app-icon\.svg", "Master vector of the app icon", "Source file", "Ready"),
    (r"Icons/", "App icon at a fixed size (website, documents, social profile)", "Optional", "Ready"),
    (r"Logos/.*\.svg", "Logo vector (website, print)", "Optional", "Ready"),
    (r"Logos/", "Logo (website, documents, social)", "Optional", "Ready"),
]


def describe(rel: str):
    for pat, purpose, req, ready in RULES:
        if re.search(pat, rel):
            return purpose, req, ready
    return "Other", "", ""


def main():
    rows = []
    for f in sorted(SA.rglob("*")):
        if not f.is_file() or f.name.startswith("ASSET_INVENTORY"):
            continue
        rel = f.relative_to(SA).as_posix()
        if f.suffix.lower() == ".png":
            with Image.open(f) as im:
                dims = f"{im.width}×{im.height}"
                fmt = f"PNG ({im.mode})"
        elif f.suffix.lower() == ".svg":
            dims, fmt = "vector", "SVG"
        else:
            dims, fmt = "", f.suffix[1:].upper()
        purpose, req, ready = describe(rel)
        rows.append([rel, dims, fmt, f"{f.stat().st_size / 1024:.0f} KB", purpose, req, ready])
    head = ["File", "Dimensions", "Format", "Size", "Purpose", "Requirement", "Status"]
    with open(SA / "ASSET_INVENTORY.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(head)
        w.writerows(rows)
    md = ["# Store asset inventory — StoryExplainer Studio Pro 1.0.0", "",
          "Measured from the files in this folder. Screenshots are captures of the real app running the "
          "built-in sample story (English and Arabic interfaces); promotional art is composed from those "
          "captures and from the sample story's own pictures.", "",
          "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    md += ["| " + " | ".join(r) + " |" for r in rows]
    md += ["", f"{len(rows)} files."]
    (SA / "ASSET_INVENTORY.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"inventory: {len(rows)} files")


if __name__ == "__main__":
    main()
