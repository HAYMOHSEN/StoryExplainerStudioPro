"""Static checks of the Windows app folder before packaging.

  * every DLL imported by every .exe/.dll/.pyd is either shipped next to it (or in a folder the app adds
    to the DLL search path) or is part of Windows 10 1809+;
  * required files exist (launcher, runtime, Qt platform plugin, FFmpeg, tiles, licences);
  * the package manifest is well-formed and its tile files exist with the right pixel sizes;
  * no tile uses a scale/targetsize qualifier (those need makepri);
  * no file larger than 4 GB, no path longer than 200 characters.

Usage: python check_layout.py <layout dir>   (exit code 0 = PASS)
"""
from __future__ import annotations

import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from build_windows import deps_of, SYSTEM_DLLS

WINDOWS_PROVIDED = {"icuuc.dll", "icuin.dll", "icu.dll", "avicap32.dll", "mscms.dll"}  # in System32 on Windows 10 1809+
REQUIRED = ["StoryExplainerStudio.exe", "python313.dll", "python3.dll", "python313._pth", "vcruntime140.dll",
            "vcruntime140_1.dll", "app/launch.py", "app/storyexplainer/main.py",
            "Lib/site-packages/PySide6/plugins/platforms/qwindows.dll", "Lib/site-packages/PySide6/Qt6Core.dll",
            "Lib/site-packages/PySide6/plugins/multimedia/ffmpegmediaplugin.dll", "ffmpeg/ffmpeg.exe", "ffmpeg/ffprobe.exe",
            "THIRD_PARTY_NOTICES.txt", "LICENSES", "AppxManifest.xml",
            "app/storyexplainer/resources/fonts/Inter_400Regular.ttf", "app/storyexplainer/resources/sample/sun.jpg"]
TILES = {"StoreLogo.png": (50, 50), "Square44x44Logo.png": (44, 44), "Square150x150Logo.png": (150, 150),
         "Wide310x150Logo.png": (310, 150), "SmallTile.png": (71, 71), "LargeTile.png": (310, 310), "SplashScreen.png": (620, 300)}


def png_size(p: Path) -> tuple[int, int]:
    with open(p, "rb") as fh:
        head = fh.read(24)
    return struct.unpack(">II", head[16:24])


def main(layout: Path) -> int:
    problems: list[str] = []
    for r in REQUIRED:
        if not (layout / r).exists():
            problems.append(f"missing {r}")
    root_dlls = {p.name.lower() for p in layout.glob("*.dll")}
    pyside = layout / "Lib" / "site-packages" / "PySide6"
    added_dirs = {p.name.lower() for p in pyside.glob("*.dll")} | {p.name.lower() for p in (layout / "Lib" / "site-packages" / "shiboken6").glob("*.dll")}
    checked = 0
    for f in layout.rglob("*"):
        if f.suffix.lower() not in (".exe", ".dll", ".pyd") or not f.is_file():
            continue
        local = {p.name.lower() for p in f.parent.glob("*.dll")}
        in_ffmpeg = "ffmpeg" in f.relative_to(layout).parts[:1]
        available = local | (set() if in_ffmpeg else root_dlls | added_dirs)
        for dep in deps_of(f):
            low = dep.lower()
            if SYSTEM_DLLS.match(low) or low in WINDOWS_PROVIDED or low in available:
                continue
            problems.append(f"{f.relative_to(layout)} needs {dep}, which is not shipped")
        checked += 1
    manifest = ET.parse(layout / "AppxManifest.xml").getroot()
    ns = {"m": "http://schemas.microsoft.com/appx/manifest/foundation/windows10"}
    ident = manifest.find("m:Identity", ns)
    version = ident.get("Version", "")
    if len(version.split(".")) != 4 or not version.endswith(".0"):
        problems.append(f"package version {version} must be x.y.z.0")
    exe = manifest.find("m:Applications/m:Application", ns).get("Executable")
    if not (layout / exe).is_file():
        problems.append(f"manifest executable {exe} missing")
    for name, size in TILES.items():
        p = layout / "Assets" / name
        if not p.is_file():
            problems.append(f"tile {name} missing")
        elif png_size(p) != size:
            problems.append(f"tile {name} is {png_size(p)}, expected {size}")
    for p in (layout / "Assets").iterdir():
        if ".scale-" in p.name or ".targetsize-" in p.name:
            problems.append(f"qualified asset {p.name} would need makepri")
    for f in layout.rglob("*"):
        rel = str(f.relative_to(layout))
        if len(rel) > 200:
            problems.append(f"path too long: {rel}")
        if f.is_file() and f.stat().st_size >= 4 * 1024**3:
            problems.append(f"file over 4 GB: {rel}")
    print(f"checked {checked} binaries")
    for p in problems:
        print("PROBLEM:", p)
    print("RESULT:", "PASS" if not problems else "FAIL")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
