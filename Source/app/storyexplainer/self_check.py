"""Built-in check: confirms every part of the app works on this computer, end to end."""
from __future__ import annotations

import logging
import os
import shutil
import tempfile
import time

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFontDatabase, QImage, QLinearGradient, QPainter

from .fileutil import is_writable_dir
from .paths import default_export_dir, default_projects_dir, temp_root

log = logging.getLogger(__name__)


def _make_test_image(path: str):
    img = QImage(1280, 720, QImage.Format.Format_RGB32)
    p = QPainter(img)
    g = QLinearGradient(0, 0, 1280, 720)
    g.setColorAt(0, QColor("#241A5C"))
    g.setColorAt(1, QColor("#2DD4B4"))
    p.fillRect(QRectF(0, 0, 1280, 720), g)
    p.setPen(QColor("#FFFFFF"))
    for i in range(12):
        p.drawEllipse(QRectF(80 + i * 90, 300 - (i % 3) * 60, 120, 120))
    p.end()
    if not img.save(path, "PNG"):
        raise OSError("could not write test image")


def run_checks(report, encoder_pref: str = "auto", keep_output: str | None = None) -> bool:
    """report(key, ok, detail). Returns True when everything passed."""
    from . import ffmpeg as F
    all_ok = True

    def step(key, fn):
        nonlocal all_ok
        try:
            ok, detail = fn()
        except Exception as e:  # each step is independent
            log.exception("Check %s failed", key)
            ok, detail = False, f"{type(e).__name__}: {e}"[:200]
        all_ok = all_ok and ok
        report(key, ok, detail)
        return ok

    def ffmpeg_present():
        ff, fp = F.find_ffmpeg()
        if not ff:
            return False, ""
        ver = F.ffmpeg_version()
        return bool(ver), ver.replace("ffmpeg version", "").strip()[:40]

    have_ff = step("ffmpeg", ffmpeg_present)

    def encoder():
        name = F.pick_encoder(encoder_pref)
        return bool(name), {"h264_mf": "Windows", "libopenh264": "OpenH264", "libx264": "x264"}.get(name or "", "")

    if have_ff:
        step("encoder", encoder)

    step("temp", lambda: (is_writable_dir(temp_root()), ""))
    step("folders", lambda: (is_writable_dir(default_projects_dir()) and is_writable_dir(default_export_dir()), ""))

    def fonts():
        fams = set(QFontDatabase.families())
        need = {"Inter", "Noto Sans Arabic"}
        return need <= fams, ", ".join(sorted(need & fams))

    step("fonts", fonts)

    def audio_devices():
        try:
            from PySide6.QtMultimedia import QMediaDevices
            outs = len(QMediaDevices.audioOutputs())
            ins = len(QMediaDevices.audioInputs())
        except Exception:
            return True, "-"
        return True, f"{outs} / {ins}"

    step("audio", audio_devices)

    def export():
        from .exporter import ExportJob, ExportRequest
        from .model import MediaRef, Project
        work = tempfile.mkdtemp(prefix="selfcheck-", dir=str(temp_root()))
        try:
            img = os.path.join(work, "picture.png")
            _make_test_image(img)
            tone = os.path.join(work, "tone.wav")
            F.run_ffmpeg(["-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5", "-ac", "1", tone], timeout=60)
            p = Project(title="Check")
            t = p.new_scene()
            t.kind = "title"
            t.title_text = "Check ✓ فحص"
            t.duration_mode = "fixed"
            t.duration = 1.0
            s = p.new_scene()
            s.image = MediaRef(img)
            s.narration = MediaRef(tone)
            s.caption = "Captions work. الترجمة تعمل."
            p.scenes = [t, s]
            out = os.path.join(keep_output or work, "check.mp4")
            job = ExportJob(ExportRequest(project=p, outputs=[("landscape_720", out)], quality="standard",
                                          srt_path=os.path.join(keep_output or work, "check.srt"), encoder_preference=encoder_pref))
            start = time.monotonic()
            result = job._run(work_dir := tempfile.mkdtemp(dir=work), [])
            shutil.rmtree(work_dir, ignore_errors=True)
            info = F.probe_video_file(out)
            ok = info["video"] and info["audio"] and abs(info["duration"] - result.duration) < 0.5
            return ok, f"{result.duration:.1f}s → {time.monotonic() - start:.1f}s"
        finally:
            if not keep_output:
                shutil.rmtree(work, ignore_errors=True)

    if have_ff:
        step("export", export)
    return all_ok
