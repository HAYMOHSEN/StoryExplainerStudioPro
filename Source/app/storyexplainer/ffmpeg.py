"""Everything that talks to the bundled FFmpeg (a separate program, LGPL build).

FFmpeg is always started with an argument list (never through a shell), with a
hidden console on Windows, and its stderr goes to a temporary log so a full pipe
can never stall it.
"""
from __future__ import annotations

import array
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .paths import find_ffmpeg, temp_root

log = logging.getLogger(__name__)

SAMPLE_RATE = 48000
IS_WIN = sys.platform == "win32"
CREATE_NO_WINDOW = 0x08000000


class FFmpegError(Exception):
    """code: missing | unreadable | no_audio | failed | cancelled | timeout | disk"""

    def __init__(self, code: str, detail: str = "", path: str = ""):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.path = path


class Cancelled(FFmpegError):
    def __init__(self):
        super().__init__("cancelled")


def popen_kwargs() -> dict:
    kw: dict = {}
    if IS_WIN:
        kw["creationflags"] = CREATE_NO_WINDOW
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        kw["startupinfo"] = si
    return kw


def require_ffmpeg() -> tuple[str, str | None]:
    ff, fp = find_ffmpeg()
    if not ff:
        raise FFmpegError("missing", "FFmpeg was not found")
    return ff, fp


def _tail(path: str, limit: int = 3000) -> str:
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - limit))
            return fh.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _classify(stderr: str) -> str:
    s = stderr.lower()
    if "no space left" in s or "disk full" in s:
        return "disk"
    if ("invalid data found" in s or "does not contain any stream" in s or "matches no streams" in s
            or "could not find codec parameters" in s or "no such file" in s or "error opening input" in s
            or "permission denied" in s or "end of file" in s and "header" in s):
        return "unreadable"
    return "failed"


def run_ffmpeg(args: list[str], cancel: threading.Event | None = None, timeout: float | None = None,
               on_progress: Callable[[float], None] | None = None) -> str:
    """Run ffmpeg with -progress on stdout. Returns stderr text. Raises FFmpegError."""
    ff, _ = require_ffmpeg()
    fd, errlog = tempfile.mkstemp(prefix="ffmpeg-", suffix=".log", dir=str(temp_root()))
    os.close(fd)
    cmd = [ff, "-hide_banner", "-nostdin", "-progress", "pipe:1", "-nostats"] + args
    log.debug("ffmpeg %s", " ".join(cmd[1:]))
    start = time.monotonic()
    try:
        with open(errlog, "wb") as errfh:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errfh, **popen_kwargs())
            try:
                assert proc.stdout is not None
                for raw in proc.stdout:
                    if cancel is not None and cancel.is_set():
                        proc.kill()
                        proc.wait()
                        raise Cancelled()
                    if timeout is not None and time.monotonic() - start > timeout:
                        proc.kill()
                        proc.wait()
                        raise FFmpegError("timeout", "FFmpeg took too long")
                    line = raw.decode("ascii", "replace").strip()
                    if on_progress and line.startswith("out_time_us="):
                        try:
                            on_progress(max(0.0, int(line.split("=", 1)[1]) / 1e6))
                        except ValueError:
                            pass
                rc = proc.wait(timeout=max(1.0, (timeout or 3600) - (time.monotonic() - start)))
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise FFmpegError("timeout", "FFmpeg took too long")
            except BaseException:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                raise
        stderr = _tail(errlog, 6000)
        if rc != 0:
            raise FFmpegError(_classify(stderr), stderr[-1500:])
        return stderr
    finally:
        try:
            os.unlink(errlog)
        except OSError:
            pass


# ----------------------------------------------------------------- probing
_LUFS_RE = re.compile(r"I:\s+(-?inf|-?\d+(?:\.\d+)?)\s+LUFS")
_DUR_RE = re.compile(r"Duration:\s+(\d+):(\d+):(\d+(?:\.\d+)?)")


@dataclass
class AudioInfo:
    duration: float
    loudness: float | None
    peaks: list[float] = field(default_factory=list)   # 50 per second, 0..1


def probe_audio(path: str, cancel: threading.Event | None = None, with_peaks: bool = True) -> AudioInfo:
    """Decode the whole file once: exact duration, integrated loudness and a waveform."""
    if not os.path.isfile(path):
        raise FFmpegError("unreadable", "file not found", path)
    if os.path.getsize(path) == 0:
        raise FFmpegError("unreadable", "empty file", path)
    last = [0.0]

    def prog(t: float):
        last[0] = t

    try:
        stderr = run_ffmpeg(
            ["-i", path, "-vn", "-sn", "-dn", "-map", "0:a:0",
             "-af", f"aresample={SAMPLE_RATE},aformat=channel_layouts=stereo,ebur128=framelog=quiet",
             "-f", "null", "-"],
            cancel=cancel, timeout=900, on_progress=prog)
    except FFmpegError as e:
        if "matches no streams" in e.detail.lower() or "does not contain any stream" in e.detail.lower():
            raise FFmpegError("no_audio", e.detail, path)
        e.path = path
        raise
    duration = last[0]
    if duration <= 0:
        m = _DUR_RE.search(stderr)
        if m:
            duration = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    if duration <= 0.05:
        raise FFmpegError("no_audio", "no audible length", path)
    loudness = None
    matches = _LUFS_RE.findall(stderr)
    if matches and "inf" not in matches[-1]:
        val = float(matches[-1])
        if val > -69.5:
            loudness = val
    peaks = waveform_peaks(path, cancel) if with_peaks else []
    return AudioInfo(duration=duration, loudness=loudness, peaks=peaks)


def waveform_peaks(path: str, cancel: threading.Event | None = None, per_second: int = 50) -> list[float]:
    ff, _ = require_ffmpeg()
    rate = per_second * 40
    cmd = [ff, "-hide_banner", "-nostdin", "-v", "error", "-i", path, "-vn", "-map", "0:a:0",
           "-ac", "1", "-ar", str(rate), "-f", "s16le", "-acodec", "pcm_s16le", "pipe:1"]
    peaks: list[float] = []
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **popen_kwargs())
    except OSError:
        return peaks
    assert proc.stdout is not None
    leftover = b""
    bucket = 40 * 2
    try:
        while True:
            if cancel is not None and cancel.is_set():
                proc.kill()
                break
            chunk = proc.stdout.read(65536)
            if not chunk:
                break
            data = leftover + chunk
            usable = len(data) - (len(data) % bucket)
            leftover = data[usable:]
            samples = array.array("h")
            samples.frombytes(data[:usable])
            if sys.byteorder == "big":  # pragma: no cover
                samples.byteswap()
            for i in range(0, len(samples), 40):
                seg = samples[i:i + 40]
                peaks.append(min(1.0, max(max(seg), -min(seg)) / 32768.0))
            if len(peaks) > per_second * 4 * 3600:
                proc.kill()
                break
    finally:
        proc.wait()
    return peaks


def convert_image_to_png(src: str, dst: str, cancel: threading.Event | None = None) -> None:
    """For formats Qt cannot read (HEIC, AVIF, JPEG XL...)."""
    run_ffmpeg(["-y", "-i", src, "-frames:v", "1", "-update", "1", dst], cancel=cancel, timeout=120)
    if not os.path.isfile(dst) or os.path.getsize(dst) == 0:
        raise FFmpegError("unreadable", "conversion produced no image", src)


def probe_video_file(path: str) -> dict:
    """Used to verify finished exports: duration and stream kinds."""
    _, fp = find_ffmpeg()
    info = {"duration": 0.0, "video": False, "audio": False, "subtitle": False, "width": 0, "height": 0}
    if fp:
        out = subprocess.run([fp, "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
                              "-of", "default=noprint_wrappers=1", path],
                             capture_output=True, timeout=60, **popen_kwargs())
        text = out.stdout.decode("utf-8", "replace")
        for line in text.splitlines():
            k, _, v = line.partition("=")
            if k == "duration":
                try:
                    info["duration"] = float(v)
                except ValueError:
                    pass
            elif k == "codec_type" and v in ("video", "audio", "subtitle"):
                info[v] = True
            elif k == "width" and v.isdigit():
                info["width"] = int(v)
            elif k == "height" and v.isdigit():
                info["height"] = int(v)
        return info
    # no ffprobe: parse ffmpeg's banner
    ff, _ = require_ffmpeg()
    out = subprocess.run([ff, "-hide_banner", "-nostdin", "-i", path], capture_output=True, timeout=60, **popen_kwargs())
    text = out.stderr.decode("utf-8", "replace")
    m = _DUR_RE.search(text)
    if m:
        info["duration"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    info["video"] = "Video:" in text
    info["audio"] = "Audio:" in text
    info["subtitle"] = "Subtitle:" in text
    m = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", text)
    if m:
        info["width"], info["height"] = int(m.group(1)), int(m.group(2))
    return info


# ----------------------------------------------------------------- encoders
ENCODER_ORDER = ("h264_mf", "libopenh264", "libx264")
_encoder_cache: dict[tuple[str, str], str | None] = {}
_encoder_lock = threading.Lock()


def available_encoders() -> set[str]:
    ff, _ = require_ffmpeg()
    out = subprocess.run([ff, "-hide_banner", "-nostdin", "-encoders"], capture_output=True, timeout=30, **popen_kwargs())
    names = set()
    for line in out.stdout.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].startswith("V"):
            names.add(parts[1])
    return names


def bitrate_kbps(w: int, h: int, fps: int, quality: str) -> int:
    base = {"standard": 6000, "high": 10000, "maximum": 16000}.get(quality, 10000)
    scale = ((w * h) / (1920 * 1080)) ** 0.85
    fps_scale = (fps / 30) ** 0.6
    return max(1500, int(base * scale * fps_scale))


def video_encoder_args(name: str, w: int, h: int, fps: int, quality: str) -> tuple[list[str], str]:
    """Returns (codec arguments, pixel format)."""
    br = bitrate_kbps(w, h, fps, quality)
    gop = str(max(1, fps * 2))
    if name == "h264_mf":
        return (["-c:v", "h264_mf", "-rate_control", "u_vbr", "-b:v", f"{br}k", "-g", gop], "nv12")
    if name == "libopenh264":
        return (["-c:v", "libopenh264", "-profile:v", "high", "-rc_mode", "bitrate", "-b:v", f"{br}k",
                 "-maxrate", f"{int(br * 1.6)}k", "-allow_skip_frames", "0", "-g", gop], "yuv420p")
    if name == "libx264":
        crf = {"standard": "21", "high": "19", "maximum": "17"}.get(quality, "19")
        return (["-c:v", "libx264", "-preset", "medium", "-crf", crf, "-g", gop], "yuv420p")
    return (["-c:v", name, "-b:v", f"{br}k", "-g", gop], "yuv420p")


def test_encoder(name: str) -> bool:
    args, pix = video_encoder_args(name, 320, 240, 30, "standard")
    try:
        run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=320x240:r=30:d=0.5", "-vf", f"format={pix}"] + args + ["-f", "null", "-"],
                   timeout=40)
        return True
    except FFmpegError as e:
        log.info("Encoder %s unavailable: %s", name, e.detail[-300:])
        return False


def pick_encoder(preference: str = "auto") -> str | None:
    """Best working H.264 encoder. 'software' skips the Windows system encoder."""
    ff, _ = require_ffmpeg()
    key = (ff, preference)
    with _encoder_lock:
        if key in _encoder_cache:
            return _encoder_cache[key]
        have = available_encoders()
        chosen = None
        for name in ENCODER_ORDER:
            if preference == "software" and name == "h264_mf":
                continue
            if name in have and test_encoder(name):
                chosen = name
                break
        _encoder_cache[key] = chosen
        log.info("Video encoder: %s", chosen)
        return chosen


# ----------------------------------------------------------------- audio mix
@dataclass
class NarrationClip:
    path: str
    start: float
    gain_db: float


@dataclass
class MusicPlan:
    path: str
    gain_db: float
    fade_in: float
    fade_out: float
    duck_db: float
    intervals: list[tuple[float, float]]


def render_narration_bus(clips: list[NarrationClip], total: float, out_wav: str,
                         cancel: threading.Event | None = None,
                         on_progress: Callable[[float], None] | None = None) -> None:
    """Place every narration clip at its exact sample position in one stereo WAV."""
    ff, _ = require_ffmpeg()
    total_frames = int(round(total * SAMPLE_RATE))
    frame_bytes = 4
    written = 0
    zero_block = bytes(frame_bytes * 4800)

    def write_silence(wav: wave.Wave_write, frames: int):
        nonlocal written
        while frames > 0:
            n = min(frames, 4800)
            wav.writeframesraw(zero_block[: n * frame_bytes])
            frames -= n
            written += n

    with wave.open(out_wav, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        ordered = sorted(clips, key=lambda c: c.start)
        for idx, clip in enumerate(ordered):
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            pos = int(round(clip.start * SAMPLE_RATE))
            if pos >= total_frames:
                break
            if pos > written:
                write_silence(wav, pos - written)
            skip_bytes = max(0, written - pos) * frame_bytes
            g = max(-30.0, min(30.0, clip.gain_db))
            cmd = [ff, "-hide_banner", "-nostdin", "-v", "error", "-i", clip.path, "-vn", "-map", "0:a:0",
                   "-af", f"aresample={SAMPLE_RATE},aformat=sample_fmts=flt:channel_layouts=stereo,"
                          f"volume={g:.2f}dB,alimiter=limit=0.944:level=disabled",
                   "-f", "s16le", "-acodec", "pcm_s16le", "-ar", str(SAMPLE_RATE), "-ac", "2", "pipe:1"]
            fd, errlog = tempfile.mkstemp(prefix="ffmpeg-bus-", suffix=".log", dir=str(temp_root()))
            os.close(fd)
            try:
                with open(errlog, "wb") as errfh:
                    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errfh, **popen_kwargs())
                    assert proc.stdout is not None
                    leftover = b""
                    try:
                        while True:
                            if cancel is not None and cancel.is_set():
                                proc.kill()
                                proc.wait()
                                raise Cancelled()
                            chunk = proc.stdout.read(192000)
                            if not chunk:
                                break
                            if skip_bytes:
                                cut = min(skip_bytes, len(chunk))
                                chunk = chunk[cut:]
                                skip_bytes -= cut
                            data = leftover + chunk
                            usable = len(data) - (len(data) % frame_bytes)
                            leftover = data[usable:]
                            room = (total_frames - written) * frame_bytes
                            if room <= 0:
                                continue
                            piece = data[: min(usable, room)]
                            wav.writeframesraw(piece)
                            written += len(piece) // frame_bytes
                        rc = proc.wait()
                    except BaseException:
                        if proc.poll() is None:
                            proc.kill()
                            proc.wait()
                        raise
                if rc != 0:
                    detail = _tail(errlog)
                    raise FFmpegError("unreadable", detail, clip.path)
            finally:
                try:
                    os.unlink(errlog)
                except OSError:
                    pass
            if on_progress:
                on_progress((idx + 1) / max(1, len(ordered)))
        if written < total_frames:
            write_silence(wav, total_frames - written)


def duck_expression(intervals: list[tuple[float, float]], duck_db: float, attack: float = 0.3, release: float = 0.6) -> str:
    if not intervals or duck_db <= 0:
        return ""
    terms = [f"clip((t-{a - attack:.3f})/{attack},0,1)*clip(({b + release:.3f}-t)/{release},0,1)" for a, b in intervals]
    # terms never overlap (intervals are merged with a gap larger than attack+release); min() guards anyway
    total = "+".join(terms)
    return f"volume='pow(10,-{duck_db:.2f}*min(1,{total})/20)':eval=frame"


def build_final_mix_graph(total: float, music: MusicPlan | None, fade_in: float, fade_out: float) -> str:
    parts = []
    if music:
        chain = [f"aresample={SAMPLE_RATE}", "aformat=sample_fmts=fltp:channel_layouts=stereo",
                 f"atrim=0:{total:.3f}", "asetpts=PTS-STARTPTS", f"volume={music.gain_db:.2f}dB"]
        if music.fade_in > 0:
            chain.append(f"afade=t=in:st=0:d={min(music.fade_in, total / 2):.3f}")
        if music.fade_out > 0:
            d = min(music.fade_out, total / 2)
            chain.append(f"afade=t=out:st={max(0.0, total - d):.3f}:d={d:.3f}")
        duck = duck_expression(music.intervals, music.duck_db)
        if duck:
            chain.append(duck)
        parts.append("[1:a]" + ",".join(chain) + "[m]")
        parts.append("[0:a]aformat=sample_fmts=fltp:channel_layouts=stereo[n]")
        parts.append("[n][m]amix=inputs=2:normalize=0:duration=first:dropout_transition=0[mx]")
    else:
        parts.append("[0:a]aformat=sample_fmts=fltp:channel_layouts=stereo[mx]")
    tail = []
    if fade_in > 0:
        tail.append(f"afade=t=in:st=0:d={fade_in:.3f}")
    if fade_out > 0:
        tail.append(f"afade=t=out:st={max(0.0, total - fade_out):.3f}:d={fade_out:.3f}")
    tail += ["alimiter=limit=0.944:level=disabled", "aformat=sample_fmts=s16:channel_layouts=stereo"]
    parts.append("[mx]" + ",".join(tail) + "[out]")
    return ";\n".join(parts)


def mix_final_audio(bus_wav: str, total: float, music: MusicPlan | None, fade_in: float, fade_out: float,
                    out_wav: str, cancel: threading.Event | None = None,
                    on_progress: Callable[[float], None] | None = None) -> None:
    graph = build_final_mix_graph(total, music, fade_in, fade_out)
    fd, graph_path = tempfile.mkstemp(prefix="mix-", suffix=".txt", dir=str(Path(out_wav).parent))
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(graph)
    args = ["-y", "-i", bus_wav]
    if music:
        args += ["-stream_loop", "-1", "-i", music.path]
    args += ["-/filter_complex", graph_path, "-map", "[out]", "-c:a", "pcm_s16le", "-ar", str(SAMPLE_RATE),
             "-t", f"{total:.3f}", out_wav]
    try:
        run_ffmpeg(args, cancel=cancel, timeout=max(600, total * 4),
                   on_progress=(lambda t: on_progress(min(1.0, t / max(total, 0.001)))) if on_progress else None)
    except FFmpegError as e:
        if music and e.code == "unreadable":
            e.path = music.path
        raise
    finally:
        try:
            os.unlink(graph_path)
        except OSError:
            pass


def ffmpeg_version() -> str:
    try:
        ff, _ = require_ffmpeg()
        out = subprocess.run([ff, "-hide_banner", "-version"], stdin=subprocess.DEVNULL, capture_output=True, timeout=20, **popen_kwargs())
        first = out.stdout.decode("utf-8", "replace").splitlines()[0]
        return first
    except Exception:
        return ""
