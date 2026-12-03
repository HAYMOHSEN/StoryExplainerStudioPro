"""Where things live: app data, logs, recovery, bundled resources and FFmpeg."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_DIR_NAME = "StoryExplainer Studio"


def resource_dir() -> Path:
    return Path(__file__).resolve().parent / "resources"


def install_root() -> Path:
    """Folder that contains the app package (the MSIX root on Windows)."""
    return Path(__file__).resolve().parent.parent.parent


def data_dir() -> Path:
    override = os.environ.get("SES_DATA_DIR")
    if override:
        base = Path(override)
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Jotech" / APP_DIR_NAME
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "jotech-storyexplainer"
    base.mkdir(parents=True, exist_ok=True)
    return base


def sub_dir(name: str) -> Path:
    p = data_dir() / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def logs_dir() -> Path:
    return sub_dir("logs")


def recovery_dir() -> Path:
    return sub_dir("recovery")


def backups_dir() -> Path:
    return sub_dir("backups")


def cache_dir() -> Path:
    return sub_dir("cache")


def temp_root() -> Path:
    return sub_dir("temp")


def _known_folder(kind: str) -> Path:
    """Documents / Videos folder, without depending on Qt (works in tests and threads)."""
    home = Path.home()
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            import uuid as _uuid

            ids = {
                "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
                "videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
            }

            class GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

            u = _uuid.UUID(ids[kind])
            g = GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))
            out = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) == 0:
                path = Path(out.value)
                ctypes.windll.ole32.CoTaskMemFree(out)
                return path
        except Exception:  # pragma: no cover - fall back below
            pass
    name = {"documents": "Documents", "videos": "Videos"}[kind]
    p = home / name
    return p if p.exists() else home


def default_projects_dir() -> Path:
    override = os.environ.get("SES_DOCUMENTS_DIR")
    return Path(override) / APP_DIR_NAME if override else _known_folder("documents") / APP_DIR_NAME


def default_export_dir() -> Path:
    override = os.environ.get("SES_VIDEOS_DIR")
    return Path(override) / APP_DIR_NAME if override else _known_folder("videos") / APP_DIR_NAME


def _exe(name: str) -> str:
    return name + (".exe" if sys.platform == "win32" else "")


def find_ffmpeg() -> tuple[str | None, str | None]:
    """Returns (ffmpeg, ffprobe). The bundled copy wins over anything on PATH."""
    candidates: list[Path] = []
    env = os.environ.get("SES_FFMPEG_DIR")
    if env:
        candidates.append(Path(env))
    candidates.append(install_root() / "ffmpeg")
    candidates.append(install_root().parent / "ffmpeg")
    for folder in candidates:
        ff, fp = folder / _exe("ffmpeg"), folder / _exe("ffprobe")
        if ff.is_file():
            return str(ff), (str(fp) if fp.is_file() else None)
    ff = shutil.which("ffmpeg")
    fp = shutil.which("ffprobe")
    return ff, fp
