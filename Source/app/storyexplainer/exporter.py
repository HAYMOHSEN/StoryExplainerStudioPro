"""Video export: preflight, audio mix, frame rendering piped into FFmpeg, verification.

Runs in its own thread. Output is written to a hidden temporary file in the target
folder and only renamed to the final name after FFmpeg finished and the file was
checked, so a cancelled or failed export never leaves a broken video behind.
"""
from __future__ import annotations

import logging
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImageReader

from . import APP_NAME
from .captions import chapters_text, ffmetadata, is_rtl, to_srt, to_vtt
from .compositor import Compositor, ImageStore
from .ffmpeg import (Cancelled, FFmpegError, MusicPlan, NarrationClip, SAMPLE_RATE, bitrate_kbps, mix_final_audio,
                     pick_encoder, popen_kwargs, probe_audio, probe_video_file, render_narration_bus, require_ffmpeg,
                     video_encoder_args, _tail)
from .fileutil import atomic_write_text
from .model import DUCK_LEVELS, EXPORT_PRESETS, MediaRef, Project
from .paths import temp_root
from .timeline import Timeline, build_timeline

log = logging.getLogger(__name__)

MAX_TOTAL_SECONDS = 6 * 3600


class ExportError(Exception):
    """code: preflight | no_encoder | disk | locked | verify | encode | folder"""

    def __init__(self, code: str, detail: str = "", issues: list | None = None, path: str = ""):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.issues = issues or []
        self.path = path


@dataclass
class Issue:
    code: str            # no_scenes | scene_no_image | missing_file | unreadable_image | too_long | unreadable_audio
    scene: int = -1      # 0-based scene index, -1 for project level
    path: str = ""
    role: str = ""       # image | narration | music | watermark


@dataclass
class ExportRequest:
    project: Project
    outputs: list[tuple[str, str]]          # (preset id, final mp4 path)
    quality: str = "high"
    srt_path: str = ""
    vtt_path: str = ""
    chapters_path: str = ""
    embed_subtitles: bool = False
    encoder_preference: str = "auto"
    intro_label: str = "Intro"


@dataclass
class ExportResult:
    videos: list[str] = field(default_factory=list)
    sidecars: list[str] = field(default_factory=list)
    encoder: str = ""
    seconds: float = 0.0
    duration: float = 0.0


# ----------------------------------------------------------------- checks
def image_readable(path: str) -> bool:
    reader = QImageReader(path)
    if reader.canRead() and reader.size().isValid():
        return True
    from .compositor import decode_image
    return decode_image(path, 64, 64) is not None


def preflight(project: Project, check_images: bool = True) -> list[Issue]:
    issues: list[Issue] = []
    if not project.scenes:
        return [Issue("no_scenes")]
    for i, s in enumerate(project.scenes):
        if s.kind == "image" and not s.image:
            issues.append(Issue("scene_no_image", i, role="image"))
        imgs = [s.image] if s.image and (s.kind == "image" or s.title_style == "image") else []
        for ref in imgs:
            if not ref.exists():
                issues.append(Issue("missing_file", i, ref.path, "image"))
            elif check_images and not image_readable(ref.path):
                issues.append(Issue("unreadable_image", i, ref.path, "image"))
        if s.narration and not s.narration.exists():
            issues.append(Issue("missing_file", i, s.narration.path, "narration"))
    if project.music.media and not project.music.media.exists():
        issues.append(Issue("missing_file", -1, project.music.media.path, "music"))
    if project.watermark.media:
        if not project.watermark.media.exists():
            issues.append(Issue("missing_file", -1, project.watermark.media.path, "watermark"))
        elif check_images and not image_readable(project.watermark.media.path):
            issues.append(Issue("unreadable_image", -1, project.watermark.media.path, "watermark"))
    return issues


def needs_measure(ref: MediaRef | None) -> bool:
    return bool(ref) and ref.exists() and (ref.duration <= 0 or ref.changed_on_disk())


def apply_measurement(ref: MediaRef, duration: float, loudness: float | None) -> None:
    ref.duration = duration
    ref.loudness = loudness
    try:
        st = os.stat(ref.path)
        ref.size, ref.mtime = st.st_size, st.st_mtime
    except OSError:
        pass


def narration_gain(project: Project, ref: MediaRef, user_db: float) -> float:
    g = user_db
    if project.normalize and ref.loudness is not None:
        g += max(-12.0, min(15.0, project.target_lufs - ref.loudness))
    return g


def music_plan(project: Project, tl: Timeline) -> MusicPlan | None:
    m = project.music
    if not m.media:
        return None
    gain = m.volume_db
    if project.normalize and m.media.loudness is not None:
        gain += max(-20.0, min(20.0, project.target_lufs - m.media.loudness))
    return MusicPlan(
        path=m.media.path,
        gain_db=gain,
        fade_in=m.fade_in,
        fade_out=m.fade_out,
        duck_db=DUCK_LEVELS[m.duck_level] if m.duck else 0.0,
        intervals=tl.narration_intervals,
    )


def master_audio_fades(project: Project, tl: Timeline) -> tuple[float, float]:
    fi = min(0.6, tl.total / 4) if project.fade_in_start else 0.0
    fo = min(0.8, tl.total / 4) if project.fade_out_end else 0.0
    return fi, fo


def estimate_bytes(request: ExportRequest, total: float) -> int:
    fps = request.project.fps
    est = 0
    for preset, _ in request.outputs:
        _, w, h = EXPORT_PRESETS[preset]
        est += int((bitrate_kbps(w, h, fps, request.quality) * 1.3 + 200) * 1000 / 8 * total)
    return est


def caption_language(project: Project) -> str:
    texts = [s.caption for s in project.scenes if s.caption.strip()]
    if not texts:
        return "und"
    rtl = sum(1 for t in texts if is_rtl(t))
    return "ara" if rtl * 2 >= len(texts) else "eng"


def with_intro(chapters: list[tuple[float, str]], intro_label: str) -> list[tuple[float, str]]:
    """Chapter lists must start at 0:00; add an intro chapter when the first one starts later."""
    if chapters and chapters[0][0] > 0.01:
        return [(0.0, intro_label or "Intro")] + list(chapters)
    return list(chapters)


# ----------------------------------------------------------------- job
class ExportJob(QThread):
    progress = Signal(dict)
    media_measured = Signal(str, float, object)     # path, duration, loudness
    succeeded = Signal(object)                        # ExportResult
    failed = Signal(object)                           # ExportError | FFmpegError
    was_cancelled = Signal()

    def __init__(self, request: ExportRequest, parent=None):
        super().__init__(parent)
        self.req = request
        self._cancel = threading.Event()
        self._last_emit = 0.0
        self.result: ExportResult | None = None
        self.error: Exception | None = None
        self.cancelled_flag = False

    def cancel(self):
        self._cancel.set()

    def is_cancelling(self) -> bool:
        return self._cancel.is_set()

    # ------------------------------------------------------------- thread
    def run(self):
        work = None
        temps: list[str] = []
        try:
            work = tempfile.mkdtemp(prefix="export-", dir=str(temp_root()))
            self.result = self._run(work, temps)
            self.succeeded.emit(self.result)
        except Cancelled:
            self.cancelled_flag = True
            self.was_cancelled.emit()
        except (ExportError, FFmpegError) as e:
            log.warning("Export failed: %s", e)
            self.error = e
            self.failed.emit(e)
        except Exception as e:  # never crash the app from the export thread
            log.exception("Unexpected export error")
            err = ExportError("internal", f"{type(e).__name__}: {e}")
            self.error = err
            self.failed.emit(err)
        finally:
            for t in temps:
                try:
                    if os.path.exists(t):
                        os.unlink(t)
                except OSError:
                    log.warning("Could not remove temporary file %s", t)
            if work is not None:
                shutil.rmtree(work, ignore_errors=True)

    def _emit(self, force: bool = False, **info):
        now = time.monotonic()
        if force or now - self._last_emit > 0.2:
            self._last_emit = now
            self.progress.emit(info)

    def _check(self):
        if self._cancel.is_set():
            raise Cancelled()

    def _run(self, work: str, temps: list[str]) -> ExportResult:
        t0 = time.monotonic()
        req = self.req
        project = req.project
        require_ffmpeg()

        # 1. measure narration / music that has not been measured yet (or changed on disk)
        to_measure = [s.narration for s in project.scenes if needs_measure(s.narration)]
        if needs_measure(project.music.media):
            to_measure.append(project.music.media)
        for i, ref in enumerate(to_measure):
            self._check()
            self._emit(True, phase="measure", overall=0.02 * i / max(1, len(to_measure)), detail=ref.name)
            try:
                info = probe_audio(ref.path, cancel=self._cancel, with_peaks=False)
            except FFmpegError as e:
                if e.code == "cancelled":
                    raise
                idx = next((k for k, s in enumerate(project.scenes) if s.narration is ref), -1)
                raise ExportError("preflight", e.detail, [Issue("unreadable_audio", idx, ref.path,
                                                                "music" if idx < 0 else "narration")])
            apply_measurement(ref, info.duration, info.loudness)
            self.media_measured.emit(ref.path, info.duration, info.loudness)

        # 2. checks
        self._emit(True, phase="check", overall=0.02)
        issues = preflight(project)
        if issues:
            raise ExportError("preflight", "", issues)
        tl = build_timeline(project)
        for preset, _ in req.outputs:
            _, width, height = EXPORT_PRESETS[preset]
            compositor = Compositor(project, tl, width, height)
            for index, scene in enumerate(project.scenes):
                self._check()
                if scene.kind == "title" and not compositor.title_fits(scene):
                    raise ExportError("preflight", "", [Issue("title_overflow", index)])
        if tl.total > MAX_TOTAL_SECONDS:
            raise ExportError("preflight", "", [Issue("too_long")])
        encoder = pick_encoder(req.encoder_preference)
        if not encoder:
            raise ExportError("no_encoder")
        folders = {os.path.dirname(p) for _, p in req.outputs}
        for folder in folders:
            try:
                os.makedirs(folder, exist_ok=True)
            except OSError as e:
                raise ExportError("folder", str(e), path=folder)
            if not os.access(folder, os.W_OK):
                raise ExportError("folder", "not writable", path=folder)
        need = estimate_bytes(req, tl.total)
        for folder in folders:
            free = shutil.disk_usage(folder).free
            if free < need * 1.2 + 50_000_000:
                raise ExportError("disk", f"{need}|{free}", path=folder)
        wav_need = int(tl.total * SAMPLE_RATE * 4 * 2.2) + 20_000_000
        if shutil.disk_usage(work).free < wav_need:
            raise ExportError("disk", f"{wav_need}|{shutil.disk_usage(work).free}", path=work)

        # 3. audio
        clips = [NarrationClip(s.narration.path, st.narr_start, narration_gain(project, s.narration, s.narration_gain_db))
                 for st in tl.scenes for s in [st.scene] if s.narration and st.narr_start is not None]
        bus = os.path.join(work, "narration.wav")
        mix = os.path.join(work, "mix.wav")
        self._emit(True, phase="audio", overall=0.03)
        render_narration_bus(clips, tl.total, bus, cancel=self._cancel,
                             on_progress=lambda f: self._emit(phase="audio", overall=0.03 + 0.03 * f))
        fi, fo = master_audio_fades(project, tl)
        mix_final_audio(bus, tl.total, music_plan(project, tl), fi, fo, mix, cancel=self._cancel,
                        on_progress=lambda f: self._emit(phase="audio", overall=0.06 + 0.02 * f))
        try:
            os.unlink(bus)
        except OSError:
            pass

        # 4. side files written once
        chapters = with_intro(tl.chapters, req.intro_label)
        meta_path = os.path.join(work, "chapters.ffmeta")
        atomic_write_text(meta_path, ffmetadata(project.title, chapters, tl.total))
        srt_text = to_srt(tl.cues, project.captions.max_chars)
        embed_srt = ""
        if req.embed_subtitles and tl.cues:
            embed_srt = os.path.join(work, "captions.srt")
            atomic_write_text(embed_srt, srt_text)

        # 5. video per preset
        result = ExportResult(encoder=encoder, duration=tl.total)
        weights = []
        for preset, _ in req.outputs:
            _, w, h = EXPORT_PRESETS[preset]
            weights.append(w * h)
        wsum = float(sum(weights)) or 1.0
        done = 0.08
        store = ImageStore(max_items=24)
        for j, (preset, out_path) in enumerate(req.outputs):
            share = 0.92 * weights[j] / wsum
            self._encode(project, tl, preset, out_path, mix, meta_path if tl.chapters or project.title else "",
                         embed_srt, encoder, store, temps, done, share, j, len(req.outputs))
            result.videos.append(out_path)
            done += share

        # 6. subtitle and chapter files
        if req.srt_path and tl.cues:
            atomic_write_text(req.srt_path, srt_text)
            result.sidecars.append(req.srt_path)
        if req.vtt_path and tl.cues:
            atomic_write_text(req.vtt_path, to_vtt(tl.cues, project.captions.max_chars))
            result.sidecars.append(req.vtt_path)
        if req.chapters_path and tl.chapters:
            atomic_write_text(req.chapters_path, chapters_text(chapters, tl.total))
            result.sidecars.append(req.chapters_path)
        result.seconds = time.monotonic() - t0
        self._emit(True, phase="done", overall=1.0)
        return result

    def _encode(self, project: Project, tl: Timeline, preset: str, out_path: str, mix_wav: str, meta_path: str,
                srt_path: str, encoder: str, store: ImageStore, temps: list[str], base: float, share: float,
                job_index: int, job_count: int):
        ff, _ = require_ffmpeg()
        _, W, H = EXPORT_PRESETS[preset]
        fps = project.fps
        frames = max(1, int(round(tl.total * fps)))
        comp = Compositor(project, tl, W, H, store=store)
        folder = os.path.dirname(out_path)
        tmp_out = os.path.join(folder, f".{os.path.basename(out_path)}.{uuid.uuid4().hex[:8]}.partial")
        temps.append(tmp_out)
        enc_args, pix = video_encoder_args(encoder, W, H, fps, self.req.quality)
        args = [ff, "-hide_banner", "-y",
                "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}", "-framerate", str(fps), "-i", "pipe:0",
                "-i", mix_wav]
        maps = ["-map", "0:v:0", "-map", "1:a:0"]
        n_in = 2
        if meta_path:
            args += ["-f", "ffmetadata", "-i", meta_path]
            maps += ["-map_metadata", str(n_in), "-map_chapters", str(n_in)]
            n_in += 1
        if srt_path:
            args += ["-i", srt_path]
            maps += ["-map", f"{n_in}:s:0", "-c:s", "mov_text", "-metadata:s:s:0", f"language={caption_language(project)}"]
            n_in += 1
        args += maps + enc_args + [
            "-vf", f"scale=out_color_matrix=bt709:out_range=tv,format={pix}",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
            "-c:a", "aac", "-b:a", "192k", "-ar", str(SAMPLE_RATE), "-ac", "2",
            "-metadata", f"encoder_app={APP_NAME}",
            "-movflags", "+faststart", "-f", "mp4", tmp_out]
        fd, errlog = tempfile.mkstemp(prefix="ffmpeg-enc-", suffix=".log", dir=str(temp_root()))
        os.close(fd)
        temps.append(errlog)
        errfh = open(errlog, "wb")
        proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errfh, **popen_kwargs())
        q: queue.Queue = queue.Queue(maxsize=3)
        write_error: list[BaseException] = []

        def writer():
            broken = False
            while True:
                item = q.get()
                if item is None:
                    return
                if broken:
                    continue
                try:
                    proc.stdin.write(item.constBits())
                except BaseException as e:  # broken pipe when FFmpeg stops early
                    write_error.append(e)
                    broken = True

        wt = threading.Thread(target=writer, name="ffmpeg-writer", daemon=True)
        wt.start()
        start = time.monotonic()
        label = preset
        try:
            for n in range(frames):
                if self._cancel.is_set():
                    raise Cancelled()
                if write_error or proc.poll() is not None:
                    break
                img = comp.render_image(n / fps, reuse=False)
                q.put(img)
                if n % 4 == 0:
                    elapsed = time.monotonic() - start
                    frac = (n + 1) / frames
                    eta = elapsed / frac * (1 - frac) if frac > 0.02 else None
                    self._emit(phase="video", overall=base + share * frac * 0.97, job_index=job_index,
                               job_count=job_count, preset=label, frame=n + 1, frames=frames, eta=eta)
            q.put(None)
            wt.join(timeout=300)
            try:
                proc.stdin.close()
            except OSError:
                pass
            self._emit(True, phase="finalize", overall=base + share * 0.98, job_index=job_index,
                       job_count=job_count, preset=label)
            deadline = time.monotonic() + max(120.0, tl.total * 2)
            while proc.poll() is None:
                if self._cancel.is_set():
                    raise Cancelled()
                if time.monotonic() > deadline:
                    proc.kill()
                    raise ExportError("encode", "FFmpeg did not finish")
                time.sleep(0.05)
        except BaseException:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            if wt.is_alive():
                q.put(None)
                wt.join(timeout=30)
            raise
        finally:
            errfh.close()
        rc = proc.returncode
        if rc != 0 or write_error:
            detail = _tail(errlog)
            code = "disk" if "no space left" in detail.lower() else "encode"
            raise ExportError(code, detail[-1500:], path=out_path)
        info = probe_video_file(tmp_out)
        if not info["video"] or not info["audio"] or abs(info["duration"] - tl.total) > max(0.5, 2.0 / fps):
            raise ExportError("verify", f"{info}", path=out_path)
        try:
            os.replace(tmp_out, out_path)
        except PermissionError as e:
            raise ExportError("locked", str(e), path=out_path)
        except OSError as e:
            raise ExportError("folder", str(e), path=out_path)
        temps.remove(tmp_out)
        log.info("Exported %s (%s, %.1fs video in %.1fs)", out_path, encoder, tl.total, time.monotonic() - start)
