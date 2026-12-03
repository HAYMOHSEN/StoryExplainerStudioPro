"""FFmpeg layer, compositor and full exports, verified on the produced files."""
import array
import os
import shutil
import subprocess
import threading
import time
import wave

import pytest
from conftest import ffmpeg_bin, ffprobe_bin, make_image, make_tone

from storyexplainer import ffmpeg as F
from storyexplainer.compositor import Compositor, ImageStore, decode_image, view_window
from storyexplainer.exporter import ExportError, ExportJob, ExportRequest, preflight
from storyexplainer.model import MediaRef, Project
from storyexplainer.timeline import build_timeline


def _probe(path):
    out = subprocess.run([ffprobe_bin(), "-v", "error", "-show_entries",
                          "format=duration:stream=codec_type,codec_name,width,height,pix_fmt,sample_rate,channels",
                          "-of", "json", path], capture_output=True, text=True, check=True).stdout
    import json
    return json.loads(out)


def _pcm(path, start=None, dur=None):
    args = [ffmpeg_bin(), "-v", "error"] + (["-ss", str(start)] if start is not None else []) + ["-i", path]
    args += (["-t", str(dur)] if dur else []) + ["-ac", "1", "-ar", "8000", "-f", "s16le", "-"]
    a = array.array("h")
    a.frombytes(subprocess.run(args, capture_output=True, check=True).stdout)
    return a


def _rms(a):
    return (sum(x * x for x in a) / max(1, len(a))) ** 0.5 / 32768


def run_job(req, timeout=300):
    """Run an export job synchronously in the test thread's event loop."""
    from PySide6.QtCore import QCoreApplication
    job = ExportJob(req)
    out = {}
    job.succeeded.connect(lambda r: out.setdefault("ok", r))
    job.failed.connect(lambda e: out.setdefault("err", e))
    job.was_cancelled.connect(lambda: out.setdefault("cancelled", True))
    job.start()
    end = time.time() + timeout
    while job.isRunning() and time.time() < end:
        QCoreApplication.processEvents()
        time.sleep(0.02)
    job.wait(5000)
    QCoreApplication.processEvents()
    return job, out


# ----------------------------------------------------------------- probing
def test_probe_duration_and_loudness(tmp_path):
    p = make_tone(str(tmp_path / "a.wav"), 3.25, 440, volume=0.25)
    info = F.probe_audio(p)
    assert info.duration == pytest.approx(3.25, abs=0.02)
    assert -20 < info.loudness < -10
    assert len(info.peaks) == pytest.approx(3.25 * 50, abs=3) and max(info.peaks) > 0.2


@pytest.mark.parametrize("codec,ext", [(["-c:a", "libmp3lame"], "mp3"), (["-c:a", "aac"], "m4a"), (["-c:a", "flac"], "flac"),
                                       (["-c:a", "libopus"], "opus"), (["-c:a", "libvorbis"], "ogg")])
def test_probe_many_formats(tmp_path, codec, ext):
    p = make_tone(str(tmp_path / f"a.{ext}"), 1.5, 300, rate=48000, codec=codec)
    assert F.probe_audio(p, with_peaks=False).duration == pytest.approx(1.5, abs=0.08)


def test_probe_rejects_bad_inputs(tmp_path):
    empty = tmp_path / "e.mp3"
    empty.write_bytes(b"")
    garbage = tmp_path / "g.wav"
    garbage.write_bytes(os.urandom(5000))
    img = make_image(str(tmp_path / "i.png"), 64, 64)
    for path, codes in ((str(empty), {"unreadable"}), (str(garbage), {"unreadable", "no_audio"}), (img, {"no_audio", "unreadable"}),
                        (str(tmp_path / "missing.wav"), {"unreadable"})):
        with pytest.raises(F.FFmpegError) as e:
            F.probe_audio(path)
        assert e.value.code in codes


def test_silent_file_has_no_loudness(tmp_path):
    p = str(tmp_path / "silence.wav")
    subprocess.run([ffmpeg_bin(), "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "1", p], check=True)
    info = F.probe_audio(p)
    assert info.loudness is None and info.duration == pytest.approx(1.0, abs=0.03)


def test_encoder_detection():
    enc = F.pick_encoder("auto")
    assert enc in F.ENCODER_ORDER
    assert F.pick_encoder("software") in ("libopenh264", "libx264")


def test_cancel_stops_ffmpeg_quickly(tmp_path):
    ev = threading.Event()
    threading.Timer(0.3, ev.set).start()
    t = time.time()
    with pytest.raises(F.Cancelled):
        F.run_ffmpeg(["-re", "-f", "lavfi", "-i", "sine=d=600", "-f", "null", "-"], cancel=ev)
    assert time.time() - t < 5


def test_narration_bus_places_clips_exactly(tmp_path):
    a = make_tone(str(tmp_path / "a.wav"), 0.5, 1000, volume=0.5)
    b = make_tone(str(tmp_path / "b.wav"), 0.5, 1000, volume=0.5)
    out = str(tmp_path / "bus.wav")
    F.render_narration_bus([F.NarrationClip(a, 1.0, 0.0), F.NarrationClip(b, 2.5, -6.0)], 4.0, out)
    with wave.open(out) as w:
        assert w.getnframes() == 4 * 48000 and w.getnchannels() == 2 and w.getframerate() == 48000
    pcm = _pcm(out)
    sr = 8000
    assert _rms(pcm[: int(0.95 * sr)]) < 0.001
    assert _rms(pcm[int(1.05 * sr): int(1.45 * sr)]) > 0.2
    assert _rms(pcm[int(1.55 * sr): int(2.45 * sr)]) < 0.001
    louder, quieter = _rms(pcm[int(1.1 * sr): int(1.4 * sr)]), _rms(pcm[int(2.6 * sr): int(2.9 * sr)])
    assert 0.4 < quieter / louder < 0.6, "the -6 dB gain must be applied"


def test_final_mix_ducks_music(tmp_path):
    bus = str(tmp_path / "bus.wav")
    nar = make_tone(str(tmp_path / "n.wav"), 2.0, 1000, volume=0.3)
    F.render_narration_bus([F.NarrationClip(nar, 3.0, 0.0)], 8.0, bus)
    music = make_tone(str(tmp_path / "m.m4a"), 1.0, 200, rate=48000, channels=2, volume=0.3, codec=["-c:a", "aac"])
    out = str(tmp_path / "mix.wav")
    plan = F.MusicPlan(music, 0.0, 0.5, 0.5, 14.0, [(3.0, 5.0)])
    F.mix_final_audio(bus, 8.0, plan, 0.0, 0.0, out)
    with wave.open(out) as w:
        assert abs(w.getnframes() - 8 * 48000) < 48
    # music alone around 1.5 s (looped short file) vs. music under narration: filter out 1 kHz by measuring 200 Hz band roughly
    lo = subprocess.run([ffmpeg_bin(), "-v", "error", "-i", out, "-af", "lowpass=f=400,lowpass=f=400", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                        capture_output=True, check=True).stdout
    a = array.array("h")
    a.frombytes(lo)
    alone = _rms(a[int(1.5 * 8000): int(2.2 * 8000)])
    ducked = _rms(a[int(3.8 * 8000): int(4.5 * 8000)])
    assert alone > 0.02 and ducked / alone < 0.35


def test_duck_expression_is_valid_for_ffmpeg(tmp_path):
    expr = F.duck_expression([(1.0, 2.0), (4.0, 5.5)], 9.0)
    subprocess.run([ffmpeg_bin(), "-v", "error", "-f", "lavfi", "-i", "sine=d=6", "-af", expr, "-f", "null", "-"], check=True)
    assert F.duck_expression([], 9.0) == "" and F.duck_expression([(1, 2)], 0) == ""


# ----------------------------------------------------------------- images & compositor
def test_decode_respects_exif_rotation(qapp, tmp_path):
    p = make_image(str(tmp_path / "rot.jpg"), 400, 200, exif_orientation=6)
    img = decode_image(p)
    assert (img.width(), img.height()) == (200, 400)


def test_decode_downscales_big_photos(qapp, tmp_path):
    p = make_image(str(tmp_path / "big.jpg"), 6000, 4000)
    img = decode_image(p, 960, 540)
    assert img.width() < 2000 and img.width() >= 810 and img.height() >= 540


def test_decode_unsupported_by_qt_via_ffmpeg(qapp, tmp_path):
    src = make_image(str(tmp_path / "x.png"), 320, 200)
    avif = str(tmp_path / "x.avif")
    r = subprocess.run([ffmpeg_bin(), "-v", "error", "-y", "-i", src, "-frames:v", "1", "-c:v", "libaom-av1", "-still-picture", "1", avif])
    if r.returncode != 0:
        pytest.skip("no AV1 encoder in this FFmpeg build")
    img = decode_image(avif)
    assert img is not None and img.width() == 320


def test_decode_garbage_returns_none(qapp, tmp_path):
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(os.urandom(2000))
    assert decode_image(str(bad)) is None


@pytest.mark.parametrize("motion", ["zoom_in", "zoom_out", "pan_left", "pan_right", "pan_up", "pan_down", "none"])
def test_view_window_stays_inside_image(motion):
    for iw, ih in ((4000, 3000), (1080, 1920), (3000, 1000)):
        for (W, H) in ((1920, 1080), (1080, 1920)):
            for p in (0, 0.25, 0.5, 1.0):
                for fx, fy in ((0, 0), (0.5, 0.5), (1, 1)):
                    cx, cy, vw, vh = view_window(iw, ih, W, H, fx, fy, motion, 1.0, p)
                    assert cx - vw / 2 >= -1e-6 and cx + vw / 2 <= iw + 1e-6
                    assert cy - vh / 2 >= -1e-6 and cy + vh / 2 <= ih + 1e-6
                    assert abs(vw / vh - W / H) < 1e-6


def test_zoom_is_smooth_and_monotonic():
    widths = [view_window(4000, 3000, 1920, 1080, 0.3, 0.4, "zoom_in", 0.5, i / 300)[2] for i in range(301)]
    steps = [a - b for a, b in zip(widths, widths[1:])]
    assert all(s > 0 for s in steps)
    assert max(steps) / min(steps) < 1.2, "constant perceived speed, no jumps"


def test_compositor_renders_every_kind(qapp, tmp_path):
    imgs = [make_image(str(tmp_path / f"{i}.jpg"), *wh) for i, wh in enumerate(((1600, 900), (800, 1400), (3000, 900)))]
    p = Project()
    t = p.new_scene()
    t.kind, t.title_text, t.title_subtitle = "title", "عنوان طويل جدا للاختبار Title", "Sub"
    p.scenes.append(t)
    for i, img in enumerate(imgs):
        s = p.new_scene()
        s.image = MediaRef(img)
        s.caption = "Caption " + str(i) + "\n\nمرحبا بالعالم"
        s.fit = "fit" if i == 1 else "fill"
        s.transition = ["crossfade", "fade_black", "slide", "wipe"][i]
        p.scenes.append(s)
    for style in ("box", "outline", "shadow"):
        p.captions.style = style
        tl = build_timeline(p)
        for W, H in ((640, 360), (360, 640)):
            comp = Compositor(p, tl, W, H, ImageStore())
            prev = None
            for k in range(0, int(tl.total * 4)):
                img = comp.render_image(k / 4, reuse=False)
                assert img.width() == W and not img.isNull()
                prev = img
    # deterministic
    comp = Compositor(p, tl, 320, 180, ImageStore())
    a = comp.render_image(5.0, reuse=False)
    b = Compositor(p, tl, 320, 180, ImageStore()).render_image(5.0, reuse=False)
    assert a == b


def test_missing_image_draws_placeholder(qapp, tmp_path):
    p = Project()
    s = p.new_scene()
    s.image = MediaRef(str(tmp_path / "gone.jpg"))
    p.scenes.append(s)
    img = Compositor(p, build_timeline(p), 320, 180, ImageStore(), missing_label="missing").render_image(1.0)
    assert not img.isNull()


# ----------------------------------------------------------------- exports
def _project(media, burn=True):
    p = Project(title="Export test")
    t = p.new_scene()
    t.kind, t.title_text, t.duration_mode, t.duration = "title", "Hello", "fixed", 1.5
    p.scenes.append(t)
    s1 = p.new_scene()
    s1.image, s1.narration = MediaRef(media["img1"]), MediaRef(media["aud1"])
    s1.caption, s1.chapter = "First caption\n\nSecond caption", "Part one"
    s2 = p.new_scene()
    s2.image, s2.narration, s2.fit = MediaRef(media["img2"]), MediaRef(media["aud2"]), "fit"
    s2.caption, s2.chapter = "نص عربي للترجمة", "الجزء الثاني"
    s3 = p.new_scene()
    s3.image, s3.duration_mode, s3.duration = MediaRef(media["img3"]), "fixed", 2.0
    p.scenes += [s1, s2, s3]
    p.music.media = MediaRef(media["music"])
    p.captions.burn = burn
    return p


def test_full_export_two_formats(qapp, media, tmp_path):
    p = _project(media)
    out = tmp_path / "out"
    req = ExportRequest(project=p, outputs=[("landscape_720", str(out / "v-16x9.mp4")), ("vertical_1080", str(out / "v-9x16.mp4"))],
                        quality="standard", srt_path=str(out / "v.srt"), vtt_path=str(out / "v.vtt"),
                        chapters_path=str(out / "v-ch.txt"), embed_subtitles=True)
    job, res = run_job(req)
    assert "ok" in res, res.get("err")
    r = res["ok"]
    tl = build_timeline(p)
    for path, (w, h) in ((out / "v-16x9.mp4", (1280, 720)), (out / "v-9x16.mp4", (1080, 1920))):
        info = _probe(str(path))
        kinds = {s["codec_type"]: s for s in info["streams"]}
        assert kinds["video"]["codec_name"] == "h264" and (kinds["video"]["width"], kinds["video"]["height"]) == (w, h)
        assert kinds["video"]["pix_fmt"] in ("yuv420p", "nv12")
        assert kinds["audio"]["codec_name"] == "aac" and kinds["audio"]["sample_rate"] == "48000" and kinds["audio"]["channels"] == 2
        assert kinds["subtitle"]["codec_name"] == "mov_text"
        assert float(info["format"]["duration"]) == pytest.approx(tl.total, abs=0.1)
    assert sorted(os.listdir(out)) == ["v-16x9.mp4", "v-9x16.mp4", "v-ch.txt", "v.srt", "v.vtt"], "no temporary files left"
    srt = (out / "v.srt").read_text(encoding="utf-8")
    assert "First caption" in srt and "نص عربي للترجمة" in srt and srt.count("-->") == 3
    assert (out / "v-ch.txt").read_text(encoding="utf-8").splitlines()[0].startswith("0:00 ")
    chapters = subprocess.run([ffprobe_bin(), "-v", "error", "-show_chapters", "-of", "csv=p=0", str(out / "v-16x9.mp4")],
                              capture_output=True, text=True).stdout
    assert "Part one" in chapters and "الجزء الثاني" in chapters
    # narration lands where the timeline says (1 kHz tone of scene 2 begins at narr_start)
    st = tl.scenes[1]
    before = _rms(_pcm(str(out / "v-16x9.mp4"), st.narr_start - 0.6, 0.4))
    during = _rms(_pcm(str(out / "v-16x9.mp4"), st.narr_start + 0.2, 0.5))
    assert during > before * 2
    assert r.encoder in F.ENCODER_ORDER


def test_loudness_target_is_met(qapp, media, tmp_path):
    p = _project(media)
    p.music.media = None
    p.target_lufs = -16.0
    out = str(tmp_path / "loud.mp4")
    job, res = run_job(ExportRequest(project=p, outputs=[("landscape_720", out)], quality="standard"))
    assert "ok" in res, res.get("err")
    st = build_timeline(p).scenes[1]
    seg = subprocess.run([ffmpeg_bin(), "-hide_banner", "-ss", str(st.narr_start + 0.1), "-t", "1.6", "-i", out, "-af", "ebur128=framelog=quiet", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    import re
    lufs = float(re.findall(r"I:\s+(-?\d+\.\d) LUFS", seg)[-1])
    assert -19.0 < lufs < -13.0


def test_export_without_any_audio_still_has_audio_track(qapp, media, tmp_path):
    p = Project()
    s = p.new_scene()
    s.image, s.duration_mode, s.duration = MediaRef(media["img1"]), "fixed", 1.0
    p.scenes.append(s)
    out = str(tmp_path / "silent.mp4")
    job, res = run_job(ExportRequest(project=p, outputs=[("square_1080", out)], quality="standard"))
    assert "ok" in res, res.get("err")
    info = _probe(out)
    assert {s["codec_type"] for s in info["streams"]} >= {"video", "audio"}


def test_cancel_removes_partial_files(qapp, media, tmp_path):
    p = _project(media)
    for s in p.scenes:
        s.duration_mode, s.duration = "fixed", 20.0
    out = tmp_path / "cancel"
    out.mkdir()
    from PySide6.QtCore import QCoreApplication
    job = ExportJob(ExportRequest(project=p, outputs=[("landscape_1080", str(out / "c.mp4"))]))
    seen = {}
    job.progress.connect(lambda d: seen.setdefault(d.get("phase"), d))
    job.start()
    end = time.time() + 120
    while "video" not in seen and time.time() < end:
        QCoreApplication.processEvents()
        time.sleep(0.02)
    job.cancel()
    while job.isRunning():
        QCoreApplication.processEvents()
        time.sleep(0.02)
    assert job.cancelled_flag
    assert os.listdir(out) == []


def test_preflight_reports_problems(qapp, media, tmp_path):
    p = _project(media)
    p.scenes[1].image = MediaRef(str(tmp_path / "missing.jpg"))
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    p.scenes[2].image = MediaRef(str(bad))
    extra = p.new_scene()
    p.scenes.append(extra)
    codes = sorted((i.code, i.scene) for i in preflight(p))
    assert ("missing_file", 1) in codes and ("unreadable_image", 2) in codes and ("scene_no_image", 4) in codes
    job, res = run_job(ExportRequest(project=p, outputs=[("landscape_720", str(tmp_path / "x.mp4"))]))
    assert isinstance(res.get("err"), ExportError) and res["err"].code == "preflight"
    assert not os.path.exists(tmp_path / "x.mp4")
    assert preflight(Project())[0].code == "no_scenes"


def test_unreadable_narration_fails_cleanly(qapp, media, tmp_path):
    p = _project(media)
    junk = tmp_path / "junk.mp3"
    junk.write_bytes(os.urandom(4000))
    p.scenes[1].narration = MediaRef(str(junk))
    job, res = run_job(ExportRequest(project=p, outputs=[("landscape_720", str(tmp_path / "y.mp4"))]))
    err = res.get("err")
    assert err is not None and getattr(err, "code", "") == "preflight" and err.issues[0].code == "unreadable_audio"


def test_disk_full_is_detected_before_rendering(qapp, media, tmp_path, monkeypatch):
    p = _project(media)
    real = shutil.disk_usage

    def tiny(path):
        u = real(path)
        return type(u)(u.total, u.total - 1000, 1000)

    monkeypatch.setattr(shutil, "disk_usage", tiny)
    job, res = run_job(ExportRequest(project=p, outputs=[("landscape_720", str(tmp_path / "z.mp4"))]))
    assert res.get("err") is not None and res["err"].code == "disk"


def test_unwritable_folder(qapp, media, tmp_path):
    p = _project(media)
    blocker = tmp_path / "file"
    blocker.write_text("x")
    job, res = run_job(ExportRequest(project=p, outputs=[("landscape_720", str(blocker / "sub" / "z.mp4"))]))
    assert res.get("err") is not None and res["err"].code == "folder"


def test_huge_photo_and_odd_formats_export(qapp, tmp_path):
    big = make_image(str(tmp_path / "huge.jpg"), 8000, 6000)
    gif = str(tmp_path / "x.gif")
    from PIL import Image
    Image.new("P", (300, 200), 3).save(gif)
    bmp = str(tmp_path / "x.bmp")
    Image.new("RGB", (333, 211), (10, 200, 30)).save(bmp)
    webp = str(tmp_path / "x.webp")
    Image.new("RGB", (640, 480), (200, 20, 30)).save(webp)
    p = Project()
    for path in (big, gif, bmp, webp):
        s = p.new_scene()
        s.image, s.duration_mode, s.duration = MediaRef(path), "fixed", 0.6
        p.scenes.append(s)
    job, res = run_job(ExportRequest(project=p, outputs=[("landscape_720", str(tmp_path / "odd.mp4"))], quality="standard"))
    assert "ok" in res, res.get("err")


def test_self_check_passes(qapp, tmp_path):
    from storyexplainer.self_check import run_checks
    results = []
    ok = run_checks(lambda k, good, d: results.append((k, good, d)))
    assert ok, results
    assert {k for k, _, _ in results} == {"ffmpeg", "encoder", "temp", "folders", "fonts", "audio", "export"}

def test_title_fit_preserves_lines_and_flags_overflow(qapp):
    p = Project()
    scene = p.new_scene()
    scene.kind = "title"
    scene.title_text = "مرحبا\nHello"
    p.scenes.append(scene)
    comp = Compositor(p, build_timeline(p), 1280, 720)
    assert len(comp.title_blocks(scene)[0][0].lines) == 2
    assert comp.title_fits(scene)
    scene.title_subtitle = "A full paragraph about this scene. " * 200
    assert not comp.title_fits(scene)
