"""Shared fixtures. Every test runs with its own data, documents and videos folders."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

_session_tmp = tempfile.mkdtemp(prefix="ses-tests-")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform.startswith("linux"):
    # Linux test rig only: Qt 6.12 picks its PipeWire audio backend whenever libpipewire is installed and crashes
    # enumerating devices when no PipeWire server is running. The rig runs PulseAudio, so ask for it explicitly.
    # (Windows uses WASAPI and is not affected.)
    os.environ.setdefault("QT_AUDIO_BACKEND", "pulseaudio")
os.environ["SES_DATA_DIR"] = os.path.join(_session_tmp, "data")
os.environ["SES_DOCUMENTS_DIR"] = os.path.join(_session_tmp, "docs")
os.environ["SES_VIDEOS_DIR"] = os.path.join(_session_tmp, "videos")
if not os.environ.get("SES_FFMPEG_DIR"):
    cand = Path.home() / "work" / "linenv" / "bin"
    if (cand / "ffmpeg").exists():
        os.environ["SES_FFMPEG_DIR"] = str(cand)


def ffmpeg_bin() -> str:
    from storyexplainer.paths import find_ffmpeg
    ff, _ = find_ffmpeg()
    assert ff, "FFmpeg is required for the tests (set SES_FFMPEG_DIR)"
    return ff


def ffprobe_bin() -> str:
    from storyexplainer.paths import find_ffmpeg
    _, fp = find_ffmpeg()
    return fp


def make_tone(path: str, seconds: float = 2.0, freq: int = 440, rate: int = 44100, channels: int = 1, volume: float = 0.3,
              codec: list[str] | None = None) -> str:
    # exact amplitude (the lavfi "sine" source is fixed at 1/8 of full scale)
    args = [ffmpeg_bin(), "-v", "error", "-y", "-f", "lavfi", "-i",
            f"aevalsrc={volume}*sin(2*PI*{freq}*t):s={rate}:d={seconds}", "-ac", str(channels)] + (codec or []) + [path]
    subprocess.run(args, check=True)
    return path


def make_image(path: str, w: int = 1600, h: int = 900, color=(40, 90, 200), exif_orientation: int | None = None) -> str:
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), color)
    d = ImageDraw.Draw(im)
    for i in range(0, w, max(1, w // 12)):
        d.line([(i, 0), (i, h)], fill=(255, 255, 255), width=max(1, w // 300))
    d.rectangle([w * 0.1, h * 0.1, w * 0.3, h * 0.3], fill=(255, 80, 80))
    kwargs = {}
    if exif_orientation:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation
        kwargs["exif"] = exif.tobytes()
    im.save(path, quality=90, **kwargs)
    return path


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from storyexplainer.fonts import load_fonts
    load_fonts()
    yield app


@pytest.fixture
def tmp(tmp_path):
    return tmp_path


@pytest.fixture
def media(tmp_path):
    """A small set of real media files."""
    d = tmp_path / "media"
    d.mkdir()
    files = {
        "img1": make_image(str(d / "01-intro.jpg"), 1600, 900, (30, 60, 140)),
        "img2": make_image(str(d / "02-middle.jpg"), 900, 1400, (20, 120, 80)),
        "img3": make_image(str(d / "03-end.png"), 2400, 800, (140, 40, 90)),
        "aud1": make_tone(str(d / "01-intro.wav"), 2.0, 440),
        "aud2": make_tone(str(d / "02-middle.mp3"), 1.5, 660, codec=["-c:a", "libmp3lame"] if True else []),
        "music": make_tone(str(d / "music.m4a"), 3.0, 220, rate=48000, channels=2, volume=0.2, codec=["-c:a", "aac"]),
    }
    return {k: v for k, v in files.items()}


@pytest.fixture(autouse=True)
def _clean_settings():
    data = Path(os.environ["SES_DATA_DIR"])
    for name in ("settings.json",):
        try:
            (data / name).unlink()
        except FileNotFoundError:
            pass
    rec = data / "recovery"
    if rec.exists():
        shutil.rmtree(rec, ignore_errors=True)
    yield
