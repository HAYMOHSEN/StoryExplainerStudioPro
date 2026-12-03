"""Assembles the Windows x64 app folder and the Store package (.msix), from Linux or Windows.

Inputs (see BUILD_GUIDE.md for how to fetch them):
  --winenv   a conda-forge win-64 environment containing python=3.13 and ffmpeg=9.1.0=lgpl_*
  --wheels   Windows wheels: PySide6_Essentials, PySide6_Addons, shiboken6 (6.12.0, win_amd64)
  --out      output folder (gets  layout/ , portable zip, .msix and reports)

Package identity values come from the command line (defaults: the values in store-identity.json).
"""
from __future__ import annotations

import argparse
import compileall
import hashlib
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "app"))
from storyexplainer import __version__  # noqa: E402

OBJDUMP = shutil.which("x86_64-w64-mingw32-objdump") or "objdump"
SYSTEM_DLLS = re.compile(
    r"^(api-ms-win-|ext-ms-win-|kernel32|kernelbase|user32|gdi32|gdiplus|advapi32|shell32|ole32|oleaut32|comdlg32|comctl32|"
    r"ws2_32|winmm|version|bcrypt|crypt32|secur32|ncrypt|iphlpapi|dnsapi|netapi32|userenv|uxtheme|dwmapi|imm32|setupapi|"
    r"cfgmgr32|shlwapi|shcore|d3d9|d3d11|d3d12|dxgi|dxva2|d2d1|dwrite|opengl32|glu32|mf|mfplat|mfreadwrite|mfuuid|"
    r"evr|strmiids|ksuser|avrt|mmdevapi|propsys|wtsapi32|winhttp|wininet|rpcrt4|msvcrt|ucrtbase|ntdll|psapi|dbghelp|"
    r"authz|wldap32|normaliz|credui|cryptbase|sspicli|powrprof|wevtapi|winspool\.drv|usp10|mpr|msimg32|hid|"
    r"comsupp|d3dcompiler_47|dcomp|windowscodecs|amsi|wintrust|mscms|oleacc|uiautomationcore|dbgeng|bluetoothapis|"
    r"msdmo|mfplay|winusb|vulkan-1|nvcuda|opencl)",
    re.I)

PYSIDE_KEEP_PYD = {"QtCore", "QtGui", "QtWidgets", "QtNetwork", "QtSvg", "QtMultimedia"}
PYSIDE_PLUGINS = {"platforms": {"qwindows.dll", "qoffscreen.dll", "qminimal.dll"},
                  "imageformats": {"qjpeg.dll", "qgif.dll", "qico.dll", "qsvg.dll", "qwebp.dll", "qtiff.dll", "qwbmp.dll", "qtga.dll", "qicns.dll"},
                  "iconengines": {"qsvgicon.dll"},
                  "multimedia": {"ffmpegmediaplugin.dll", "windowsmediaplugin.dll"},
                  "styles": {"qmodernwindowsstyle.dll"}}
DROP_PYDS = {"_tkinter.pyd", "_ssl.pyd", "_hashlib.pyd", "_sqlite3.pyd", "_ctypes_test.pyd", "xxlimited.pyd", "xxlimited_35.pyd",
             "_testbuffer.pyd", "_testcapi.pyd", "_testclinic.pyd", "_testclinic_limited.pyd", "_testconsole.pyd",
             "_testimportmultiple.pyd", "_testinternalcapi.pyd", "_testlimitedcapi.pyd", "_testmultiphase.pyd",
             "_testsinglephase.pyd", "winsound.pyd"}
DROP_LIB = {"test", "idlelib", "tkinter", "turtledemo", "ensurepip", "venv", "lib2to3", "pydoc_data", "site-packages",
            "__phello__", "turtle.py", "sqlite3", "msilib"}

MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
         xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
         xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"
         IgnorableNamespaces="uap rescap">
  <Identity Name="{identity}" Publisher="{publisher}" Version="{version}" ProcessorArchitecture="x64"/>
  <Properties>
    <DisplayName>{display}</DisplayName>
    <PublisherDisplayName>{publisher_display}</PublisherDisplayName>
    <Logo>Assets\\StoreLogo.png</Logo>
  </Properties>
  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.17763.0" MaxVersionTested="10.0.26100.0"/>
  </Dependencies>
  <Resources>
    <Resource Language="en-US"/>
    <Resource Language="ar"/>
  </Resources>
  <Applications>
    <Application Id="StoryExplainerStudioPro" Executable="StoryExplainerStudio.exe" EntryPoint="Windows.FullTrustApplication">
      <uap:VisualElements DisplayName="{display}" Description="Turn pictures, narration and captions into finished story and explainer videos."
                          BackgroundColor="transparent" Square150x150Logo="Assets\\Square150x150Logo.png" Square44x44Logo="Assets\\Square44x44Logo.png">
        <uap:DefaultTile Wide310x150Logo="Assets\\Wide310x150Logo.png" Square71x71Logo="Assets\\SmallTile.png" Square310x310Logo="Assets\\LargeTile.png" ShortName="StoryExplainer">
          <uap:ShowNameOnTiles>
            <uap:ShowOn Tile="square150x150Logo"/>
            <uap:ShowOn Tile="wide310x150Logo"/>
            <uap:ShowOn Tile="square310x310Logo"/>
          </uap:ShowNameOnTiles>
        </uap:DefaultTile>
        <uap:SplashScreen Image="Assets\\SplashScreen.png"/>
      </uap:VisualElements>
      <Extensions>
        <uap:Extension Category="windows.fileTypeAssociation">
          <uap:FileTypeAssociation Name="storyproj">
            <uap:DisplayName>StoryExplainer project</uap:DisplayName>
            <uap:Logo>Assets\\Square44x44Logo.png</uap:Logo>
            <uap:SupportedFileTypes>
              <uap:FileType>.storyproj</uap:FileType>
            </uap:SupportedFileTypes>
          </uap:FileTypeAssociation>
        </uap:Extension>
      </Extensions>
    </Application>
  </Applications>
  <Capabilities>
    <rescap:Capability Name="runFullTrust"/>
    <DeviceCapability Name="microphone"/>
  </Capabilities>
</Package>
"""

PTH = "Lib\nDLLs\nLib\\site-packages\napp\n"


def log(msg: str):
    print(msg, flush=True)


def deps_of(path: Path) -> list[str]:
    if os.name == "nt" and shutil.which("dumpbin"):
        out = subprocess.check_output(["dumpbin", "/nologo", "/dependents", str(path)], text=True, errors="replace")
        return re.findall(r"^\s+([\w.+-]+\.(?:dll|drv))\s*$", out, re.I | re.M)
    out = subprocess.check_output([OBJDUMP, "-p", str(path)], text=True, errors="replace")
    return [line.split("DLL Name:")[1].strip() for line in out.splitlines() if "DLL Name:" in line]


def closure(start: list[Path], search: list[Path], have: dict[str, Path]) -> dict[str, Path]:
    """All non-system DLLs needed by `start`, found in `search` folders (case-insensitive)."""
    index: dict[str, Path] = {}
    for folder in search:
        if folder.is_dir():
            for f in folder.iterdir():
                if f.suffix.lower() == ".dll":
                    index.setdefault(f.name.lower(), f)
    needed: dict[str, Path] = {}
    queue = list(start)
    seen: set[str] = set()
    missing: set[str] = set()
    while queue:
        f = queue.pop()
        for dep in deps_of(f):
            low = dep.lower()
            if low in seen or SYSTEM_DLLS.match(low):
                continue
            seen.add(low)
            if low in have:
                queue.append(have[low])
                continue
            src = index.get(low)
            if src is None:
                missing.add(dep)
                continue
            needed[low] = src
            queue.append(src)
    if missing:
        log(f"   not found here, provided by Windows: {sorted(missing)}")
    return needed


def build_launcher(out: Path, version: str):
    work = out.parent / "_launcher"
    work.mkdir(parents=True, exist_ok=True)
    rc = (HERE / "launcher" / "app.rc").read_text(encoding="utf-8")
    nums = (version.split(".") + ["0", "0", "0", "0"])[:4]
    (work / "app.rc").write_text(rc.replace("@VER_COMMA@", ",".join(nums)).replace("@VER_DOT@", ".".join(nums)), encoding="utf-8")
    shutil.copy(HERE / "launcher" / "app.manifest", work / "app.manifest")
    shutil.copy(HERE / "app.ico", work / "app.ico")
    if os.name == "nt" and shutil.which("cl") and shutil.which("rc"):
        subprocess.run(["rc", "/nologo", "/foapp.res", "app.rc"], cwd=work, check=True)
        subprocess.run(["cl", "/nologo", "/O2", "/MT", str(HERE / "launcher" / "launcher.c"),
                        "app.res", "/link", "/SUBSYSTEM:WINDOWS", "/MANIFEST:NO", "shell32.lib",
                        "user32.lib", "/OUT:" + str(out.resolve())], cwd=work, check=True)
        shutil.rmtree(work)
        return
    gcc = shutil.which("x86_64-w64-mingw32-gcc") or shutil.which("gcc")
    windres = shutil.which("x86_64-w64-mingw32-windres") or shutil.which("windres")
    subprocess.run([windres, "-O", "coff", "-i", "app.rc", "-o", "app.res"], check=True, cwd=work)
    subprocess.run([gcc, "-O2", "-s", "-municode", "-mwindows", "-static", "-o", str(out), str(HERE / "launcher" / "launcher.c"),
                    str(work / "app.res"), "-lshell32"], check=True)
    shutil.rmtree(work)


def copy_tree(src: Path, dst: Path, skip=lambda p: False):
    for root, dirs, files in os.walk(src):
        rel = Path(root).relative_to(src)
        dirs[:] = [d for d in dirs if d != "__pycache__" and not skip(rel / d)]
        (dst / rel).mkdir(parents=True, exist_ok=True)
        for f in files:
            if f.endswith((".pyc", ".pyo")) or skip(rel / f):
                continue
            shutil.copy2(Path(root) / f, dst / rel / f)


def extract_wheel(whl: Path, dest: Path, keep):
    with zipfile.ZipFile(whl) as z:
        for info in z.infolist():
            if info.is_dir() or not keep(info.filename):
                continue
            target = dest / info.filename
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)


def keep_pyside(name: str) -> bool:
    parts = name.split("/")
    if parts[0].endswith(".dist-info"):
        return parts[-1] in ("LICENSE", "LICENSE.txt", "METADATA") or "LICENSES" in parts
    if parts[0] != "PySide6":
        return False
    rest = parts[1:]
    if len(rest) == 1:
        f = rest[0]
        if f.endswith(".pyd"):
            return f.split(".")[0] in PYSIDE_KEEP_PYD
        if f.endswith((".pyi", ".exe")):
            return False
        if f.endswith(".dll"):
            return True  # pruned later by the dependency closure
        return f.endswith((".py", ".conf", ".txt"))
    if rest[0] == "plugins" and len(rest) == 3:
        return rest[2] in PYSIDE_PLUGINS.get(rest[1], set())
    return rest[0] in ("support", "LICENSES")


def keep_shiboken(name: str) -> bool:
    if name.startswith("shiboken6/"):
        return not name.endswith((".pyi", ".exe"))
    return ".dist-info/" in name and name.split("/")[-1] in ("LICENSE", "METADATA")


def main():
    ident = json.loads((HERE / "store-identity.json").read_text(encoding="utf-8"))
    ap = argparse.ArgumentParser()
    ap.add_argument("--winenv", required=True)
    ap.add_argument("--wheels", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--identity", default=ident["identityName"])
    ap.add_argument("--publisher", default=ident["publisher"])
    ap.add_argument("--publisher-display", default=ident["publisherDisplayName"])
    ap.add_argument("--display", default=ident["displayName"])
    ap.add_argument("--version", default=__version__)
    ap.add_argument("--no-msix", action="store_true")
    a = ap.parse_args()

    env = Path(a.winenv)
    out = Path(a.out).resolve()
    layout = out / "layout"
    if layout.exists():
        shutil.rmtree(layout)
    layout.mkdir(parents=True)
    report = {"version": a.version, "identity": a.identity}

    log("1/9 Python runtime")
    for f in ("python313.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll", "LICENSE_PYTHON.txt"):
        if (env / f).exists():
            shutil.copy2(env / f, layout / f)
    copy_tree(env / "Lib", layout / "Lib", skip=lambda p: p.parts[0] in DROP_LIB or "test" in p.parts or "tests" in p.parts)
    (layout / "DLLs").mkdir()
    for f in (env / "DLLs").iterdir():
        if f.suffix.lower() == ".pyd" and f.name not in DROP_PYDS:
            shutil.copy2(f, layout / "DLLs" / f.name)
    (layout / "python313._pth").write_text(PTH, encoding="utf-8")

    log("2/9 Qt for Python (PySide6, LGPL): only the modules the app uses")
    site = layout / "Lib" / "site-packages"
    site.mkdir(parents=True, exist_ok=True)
    wheels = Path(a.wheels)
    for whl in sorted(wheels.glob("*.whl")):
        low = whl.name.lower()
        if low.startswith("shiboken6-"):
            extract_wheel(whl, site, keep_shiboken)
        elif low.startswith(("pyside6_essentials-", "pyside6_addons-")):
            extract_wheel(whl, site, keep_pyside)

    log("3/9 app code and resources")
    copy_tree(ROOT / "app" / "storyexplainer", layout / "app" / "storyexplainer")
    shutil.copy2(ROOT / "app" / "launch.py", layout / "app" / "launch.py")

    log("4/9 DLL closure (Python + Qt)")
    pyside = site / "PySide6"
    have = {f.name.lower(): f for f in list(layout.glob("*.dll")) + list(pyside.glob("*.dll")) + list((site / "shiboken6").glob("*.dll"))}
    for src in closure(list((layout / "DLLs").glob("*.pyd")) + [layout / "python313.dll"], [env / "Library" / "bin", env], have).values():
        shutil.copy2(src, layout / src.name)
    qt_starts = list(pyside.glob("*.pyd")) + list((pyside / "plugins").rglob("*.dll")) + list((site / "shiboken6").glob("*.pyd"))
    qt_have = {f.name.lower(): f for f in list(pyside.glob("*.dll")) + list((site / "shiboken6").glob("*.dll"))}
    used: set[str] = set()
    queue = list(qt_starts)
    while queue:
        f = queue.pop()
        for dep in deps_of(f):
            low = dep.lower()
            if low in qt_have and low not in used:
                used.add(low)
                queue.append(qt_have[low])
    removed = [f.name for f in pyside.glob("*.dll") if f.name.lower() not in used]
    for name in removed:
        (pyside / name).unlink()
    report["qt_dlls_kept"] = sorted(used)
    report["qt_dlls_removed"] = len(removed)

    log("5/9 FFmpeg (LGPL build, separate program)")
    ffd = layout / "ffmpeg"
    ffd.mkdir()
    for exe in ("ffmpeg.exe", "ffprobe.exe"):
        shutil.copy2(env / "Library" / "bin" / exe, ffd / exe)
    for src in closure([ffd / "ffmpeg.exe", ffd / "ffprobe.exe"], [env / "Library" / "bin", env], {}).values():
        shutil.copy2(src, ffd / src.name)
    for f in ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll"):
        if (env / f).exists() and not (ffd / f).exists():
            shutil.copy2(env / f, ffd / f)
    report["ffmpeg_dlls"] = sorted(p.name for p in ffd.glob("*.dll"))

    log("6/9 launcher")
    build_launcher(layout / "StoryExplainerStudio.exe", a.version)

    log("7/9 licences and notices")
    notices = build_notices(layout, env, report)
    (layout / "app" / "storyexplainer" / "resources" / "THIRD_PARTY_NOTICES.txt").write_text(notices, encoding="utf-8")
    (layout / "THIRD_PARTY_NOTICES.txt").write_text(notices, encoding="utf-8")

    log("8/9 precompiled bytecode (the install folder is read-only)")
    mode = py_compile.PycInvalidationMode.UNCHECKED_HASH
    ok = compileall.compile_dir(str(layout / "Lib"), quiet=1, workers=1, invalidation_mode=mode, stripdir=str(layout))
    ok &= compileall.compile_dir(str(layout / "app"), quiet=1, workers=1, invalidation_mode=mode, stripdir=str(layout))
    if not ok:
        raise RuntimeError("Release bytecode compilation failed")
    report["bytecode_ok"] = True

    log("9/9 package manifest and tiles")
    (layout / "Assets").mkdir()
    for f in (HERE / "assets").glob("*.png"):
        shutil.copy2(f, layout / "Assets" / f.name)
    pkg_version = ".".join((a.version.split(".") + ["0", "0", "0"])[:3]) + ".0"
    (layout / "AppxManifest.xml").write_text(MANIFEST.format(identity=a.identity, publisher=a.publisher, version=pkg_version,
                                                            display=a.display, publisher_display=a.publisher_display), encoding="utf-8")
    report["package_version"] = pkg_version
    files = [f for f in layout.rglob("*") if f.is_file()]
    report["layout_files"] = len(files)
    report["layout_bytes"] = sum(f.stat().st_size for f in files)
    log(f"   layout: {len(files)} files, {report['layout_bytes'] / 1e6:.1f} MB")

    portable = out / f"StoryExplainerStudioPro_{a.version}_x64_portable.zip"
    with zipfile.ZipFile(portable, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for f in sorted(files):
            if f.name != "AppxManifest.xml":
                z.write(f, Path("StoryExplainerStudioPro") / f.relative_to(layout))
    report["portable_zip"] = portable.name

    if not a.no_msix:
        sys.path.insert(0, str(HERE))
        import msix
        target = out / f"StoryExplainerStudioPro_{pkg_version}_x64.msix"
        log("   packing MSIX…")
        report["msix"] = msix.pack(layout, target)
        problems = msix.verify(target)
        report["msix_verify"] = problems or "OK"
        report["msix_sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
        log(f"   {target.name}: {report['msix']['package_bytes'] / 1e6:.1f} MB, verify: {'OK' if not problems else problems[:5]}")
    (out / "build-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    log("done")


def build_notices(layout: Path, env: Path, report: dict) -> str:
    """Collect licence texts of everything shipped (each conda package carries its licence files)."""
    lic_dir = layout / "LICENSES"
    lic_dir.mkdir(exist_ok=True)
    shipped = {p.name.lower() for p in layout.rglob("*.dll")} | {"ffmpeg.exe", "ffprobe.exe"}
    pkgs_dir = Path(os.environ.get("MAMBA_ROOT_PREFIX", str(Path.home() / "work" / "mamba"))) / "pkgs"
    used_pkgs = []
    missing_texts: list[str] = []
    for m in sorted((env / "conda-meta").glob("*.json")):
        data = json.loads(m.read_text(encoding="utf-8"))
        names = {Path(f).name.lower() for f in data.get("files", [])}
        if not names & shipped:
            continue
        used_pkgs.append((data.get("name"), data.get("version"), data.get("license", "")))
        candidates = [Path(data["extracted_package_dir"])] if data.get("extracted_package_dir") else []
        candidates.append(pkgs_dir / f"{data.get('name')}-{data.get('version')}-{data.get('build')}")
        for base in candidates:
            src = base / "info" / "licenses"
            if src.is_dir():
                shutil.copytree(src, lic_dir / f"{data.get('name')}-{data.get('version')}", dirs_exist_ok=True)
                break
        else:
            # split runtime packages (e.g. libfreetype6) carry no texts; use the parent project's package
            stem = re.sub(r"^lib|\d+$", "", data.get("name", ""))
            parent = candidates[0].parent if candidates else pkgs_dir
            found = sorted(d for d in parent.glob(f"{stem}-{data.get('version')}-*") if (d / "info" / "licenses").is_dir())
            if found:
                shutil.copytree(found[0] / "info" / "licenses", lic_dir / f"{data.get('name')}-{data.get('version')}", dirs_exist_ok=True)
            else:
                missing_texts.append(data.get("name"))
    # Qt / Qt for Python are LGPL-3.0, which also requires the GPL-3.0 text; FFmpeg's own texts come with its package.
    qt = lic_dir / "Qt-and-Qt-for-Python"
    qt.mkdir(exist_ok=True)
    for name in ("LGPL-3.0.txt", "GPL-3.0.txt"):
        shutil.copy2(HERE / "licenses" / name, qt / name)
    shutil.copy2(HERE / "licenses" / "LGPL-2.1.txt", lic_dir / "LGPL-2.1.txt")
    report["licence_texts_missing"] = missing_texts
    for f in sorted((ROOT / "app" / "storyexplainer" / "resources" / "fonts" / "licenses").glob("*.txt")):
        shutil.copy2(f, lic_dir / f.name)
    (lic_dir / "FluentUI-System-Icons-MIT.txt").write_text(FLUENT_MIT, encoding="utf-8")
    for d in (layout / "Lib" / "site-packages").glob("*.dist-info"):
        for f in d.rglob("*"):
            if f.is_file() and f.name.upper().startswith(("LICENSE", "COPYING")):
                shutil.copy2(f, lic_dir / f"{d.name.split('-')[0]}-{f.name}")
    report["licensed_packages"] = [f"{n} {v} ({lic})" for n, v, lic in used_pkgs]
    lines = [NOTICE_HEADER, "Native libraries (conda-forge builds), by package:"]
    lines += [f"  - {n} {v} — {lic}" for n, v, lic in used_pkgs]
    lines.append("\nFull licence texts are in the LICENSES folder of the installation.")
    return "\n".join(lines) + "\n" + FONT_AND_ICON_NOTICE


NOTICE_HEADER = """StoryExplainer Studio Pro — third-party software notices
==========================================================

StoryExplainer Studio Pro (c) 2026 Jotech includes the following open-source software,
unmodified. Each component keeps its own licence; the full texts are included.

Python 3.13 — Python Software Foundation License (PSF-2.0). Copyright (c) 2001 Python Software Foundation.

Qt 6 and Qt for Python (PySide6 6.12, Shiboken6) — GNU Lesser General Public License v3 (LGPL-3.0).
  The Qt libraries are separate, unmodified dynamic libraries (DLL files in Lib\\site-packages\\PySide6)
  that can be replaced with a compatible build. Source: https://download.qt.io/official_releases/
  and https://code.qt.io/cgit/pyside/pyside-setup.git/ . Qt Multimedia uses FFmpeg libraries (LGPL-2.1+).
  Licence texts: LICENSES\\Qt-and-Qt-for-Python\\LGPL-3.0.txt and GPL-3.0.txt.

FFmpeg 9.1 (LGPL build without GPL components) — GNU Lesser General Public License v2.1 or later.
  Shipped unmodified as separate programs (ffmpeg\\ffmpeg.exe, ffmpeg\\ffprobe.exe) with their libraries;
  the app only starts them as separate processes. Built by conda-forge
  (https://github.com/conda-forge/ffmpeg-feedstock); source: https://ffmpeg.org/download.html .
  On request, Jotech provides the corresponding source of the shipped FFmpeg version for three years;
  use the support contact shown on the app's Store page.
  H.264 video is encoded with the Windows system encoder (Media Foundation) or OpenH264 (BSD-2-Clause, Cisco).
"""

FONT_AND_ICON_NOTICE = """
Fonts — SIL Open Font License 1.1: Inter (The Inter Project Authors), Noto Sans Arabic (The Noto Project Authors),
Cairo (The Cairo Project Authors), Amiri (The Amiri Project Authors). Licence texts: LICENSES\\*-OFL.txt.

Icons — Fluent UI System Icons, MIT License, Copyright (c) 2020 Microsoft Corporation.
Licence text: LICENSES\\FluentUI-System-Icons-MIT.txt.

The app icon, the sample-story illustrations and the sample music are original works made for this app.
"""

FLUENT_MIT = """MIT License

Copyright (c) 2020 Microsoft Corporation

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

if __name__ == "__main__":
    main()
