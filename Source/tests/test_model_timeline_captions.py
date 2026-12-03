"""Model validation, legacy import, timeline maths and caption logic."""
import json
import math
import os

import pytest

from storyexplainer.captions import (chapter_warnings, chapters_text, ffmetadata, is_rtl, schedule_cues, split_caption,
                                     to_srt, to_vtt, wrap_lines)
from storyexplainer.model import (CANVASES, EXPORT_PRESETS, MediaRef, Project, ProjectFormatError, Scene,
                                  import_legacy_project, is_legacy_project)
from storyexplainer.timeline import (build_timeline, duck_factor, estimate_reading_seconds, master_fade,
                                     merge_intervals, resolved_motion, scene_length)


# ----------------------------------------------------------------- model
def test_roundtrip_preserves_everything(tmp_path):
    p = Project(title="T")
    s = p.new_scene()
    s.image = MediaRef(str(tmp_path / "a.jpg"))
    s.narration = MediaRef(str(tmp_path / "a.wav"), duration=2.5, loudness=-18.2)
    s.caption = "Hello\n\nWorld"
    s.focus_x, s.focus_y = 0.2, 0.8
    s.chapter = "Start"
    p.scenes.append(s)
    p.music.media = MediaRef(str(tmp_path / "m.mp3"))
    d = p.to_dict(str(tmp_path))
    q = Project.from_dict(json.loads(json.dumps(d)), str(tmp_path))
    assert q.to_dict(str(tmp_path)) == d


@pytest.mark.parametrize("bad", [None, 5, "x", [], {"format": "Other"}, {"format": "StoryExplainerProject", "version": "1"}])
def test_rejects_non_projects(bad):
    with pytest.raises(ProjectFormatError):
        Project.from_dict(bad)


def test_rejects_newer_version():
    with pytest.raises(ProjectFormatError) as e:
        Project.from_dict({"format": "StoryExplainerProject", "version": 99})
    assert str(e.value) == "newer_version"


def test_hostile_values_are_clamped():
    d = {"format": "StoryExplainerProject", "version": 1, "title": "x" * 5000, "canvas": "giant", "fps": 1000,
         "scenes": [{"id": "../../evil", "kind": "video", "focus_x": 9, "focus_y": float("nan"), "motion": "spin",
                     "duration": -5, "transition_duration": 99, "caption": "a\x00b\x07c", "narration_gain_db": 1e9,
                     "image": {"path": 12}, "narration": "nope", "title_bg1": "red"}] * 3,
         "music": {"volume_db": "loud", "duck_level": "max"}, "captions": {"size": "huge", "max_chars": 1},
         "target_lufs": -100, "export": {"presets": ["landscape_1080", "bogus", "landscape_1080"]}}
    p = Project.from_dict(d)
    assert len(p.title) <= 300 and p.canvas == "landscape" and p.fps == 30
    s = p.scenes[0]
    assert s.id != "../../evil" and s.kind == "image" and s.focus_x == 1.0 and s.focus_y == 0.5
    assert s.motion == "auto" and s.duration == 0.5 and s.transition_duration == 3.0
    assert s.caption == "abc" and s.narration_gain_db == 24.0 and s.image is None and s.narration is None
    assert s.title_bg1 == "#241A5C"
    assert len({x.id for x in p.scenes}) == 3, "duplicate ids must be replaced"
    assert p.music.volume_db == -9.0 and p.music.duck_level == "medium"
    assert p.captions.size == "m" and p.captions.max_chars == 16
    assert p.target_lufs == -19.0
    assert p.export.presets == ["landscape_1080"]


def test_relative_paths_follow_a_moved_project(tmp_path):
    a = tmp_path / "a"
    (a / "media").mkdir(parents=True)
    img = a / "media" / "pic.jpg"
    img.write_bytes(b"x")
    p = Project()
    s = p.new_scene()
    s.image = MediaRef(str(img))
    p.scenes.append(s)
    d = p.to_dict(str(a))
    b = tmp_path / "moved"
    os.rename(a, b)
    q = Project.from_dict(d, str(b))
    assert q.scenes[0].image.path == str(b / "media" / "pic.jpg")
    assert q.scenes[0].image.exists()


def test_legacy_prototype_project_is_imported(tmp_path):
    legacy = {"resolution": "1080x1920", "zoom_speed": 0.0008, "pause_after": 0.35, "bg_music": "music.mp3", "bgm_volume": 0.12,
              "scenes": [{"image": "a.png", "audio": "a.wav", "subtitle": "Hi"}, {"image": "", "audio": "", "subtitle": ""}]}
    assert is_legacy_project(legacy)
    p = Project.from_dict(legacy, str(tmp_path))
    assert p.canvas == "vertical" and p.export.presets == ["vertical_1080"]
    assert len(p.scenes) == 1, "empty legacy scenes are dropped"
    assert p.scenes[0].caption == "Hi" and p.scenes[0].hold == pytest.approx(0.35)
    assert p.scenes[0].image.path == os.path.join(str(tmp_path), "a.png")
    assert p.music.media.name == "music.mp3" and p.music.volume_db == pytest.approx(20 * math.log10(0.12), abs=0.01)


def test_presets_match_canvases():
    for key, (canvas, w, h) in EXPORT_PRESETS.items():
        cw, ch = CANVASES[canvas]
        assert abs(w / h - cw / ch) < 0.01 and w % 2 == 0 and h % 2 == 0


# ----------------------------------------------------------------- captions
def test_blank_line_starts_new_cue():
    assert split_caption("One.\n\nTwo.", 42) == ["One.", "Two."]


def test_long_text_split_within_limit():
    text = " ".join(["word"] * 80) + ". Another sentence follows here, with a clause, and more words to read."
    cues = split_caption(text, 30)
    assert len(cues) > 3
    assert all(len(c) <= 60 for c in cues)
    assert " ".join(cues).split() == text.split()


def test_arabic_split_and_direction():
    text = "تتكون الخلية الشمسية من طبقتين من السيليكون، وعندما يسقط الضوء عليها تتحرر الإلكترونات وتتدفق في الدائرة الكهربائية. هذا هو التيار المستمر."
    cues = split_caption(text, 30)
    assert len(cues) >= 2 and all(is_rtl(c) for c in cues)
    assert " ".join(cues).split() == text.split()
    assert not is_rtl("123 hello") and is_rtl("123 مرحبا")


def test_single_long_word_is_kept():
    assert split_caption("x" * 200, 20) == ["x" * 200]


def test_wrap_balances_two_lines():
    out = wrap_lines("This caption is a little too long for one line", 30)
    a, b = out.split("\n")
    assert abs(len(a) - len(b)) < 12


def test_schedule_is_contiguous_and_bounded():
    cues = schedule_cues(["short", "a much longer piece of text here", "end"], 2.0, 8.0, 0)
    assert cues[0].start == 2.0 and cues[-1].end == 8.0
    for a, b in zip(cues, cues[1:]):
        assert a.end == b.start
    assert cues[1].end - cues[1].start > cues[0].end - cues[0].start


def test_srt_and_vtt_format():
    cues = schedule_cues(["Hello there", "General"], 0.0, 3723.5, 0)
    srt = to_srt(cues)
    assert srt.startswith("1\n00:00:00,000 --> ") and "01:02:03,500" in srt
    vtt = to_vtt(cues)
    assert vtt.startswith("WEBVTT\n\n00:00:00.000 --> ")


def test_chapters_text_and_warnings():
    ch = [(0.0, "Intro"), (12.4, "Middle"), (65.0, "End")]
    assert chapters_text(ch, 80) == "0:00 Intro\n0:12 Middle\n1:05 End\n"
    assert chapters_text([(0, "A"), (3700, "B")], 4000).splitlines()[1] == "1:01:40 B"
    assert chapter_warnings(ch, 80) == []
    assert set(chapter_warnings([(5.0, "a"), (8.0, "b")], 30)) == {"first_not_zero", "fewer_than_three", "shorter_than_ten"}


def test_ffmetadata_escapes():
    meta = ffmetadata("A=B;C", [(0, "x#y"), (5, "new\nline")], 10)
    assert "title=A\\=B\\;C" in meta and "title=x\\#y" in meta and "new\\\nline" in meta
    assert "START=5000" in meta and "END=10000" in meta


# ----------------------------------------------------------------- timeline
def _scene(**kw):
    s = Scene()
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def test_scene_lengths():
    narr = MediaRef("/x.wav", duration=3.0)
    assert scene_length(_scene(narration=narr, narration_delay=0.2, hold=0.5))[0] == pytest.approx(3.7)
    d, off, clipped = scene_length(_scene(narration=narr, duration_mode="fixed", duration=2.0, narration_delay=0.2))
    assert clipped and d > 3.2 and off == 0.2
    assert scene_length(_scene(duration_mode="fixed", duration=7.0))[0] == 7.0
    assert scene_length(_scene(caption=" ".join(["w"] * 24)))[0] == pytest.approx(estimate_reading_seconds(" ".join(["w"] * 24)))
    assert scene_length(_scene())[0] == 4.0


def test_timeline_transitions_and_visibility():
    p = Project()
    for i in range(3):
        p.scenes.append(_scene(duration_mode="fixed", duration=4.0, transition="crossfade", transition_duration=2.5))
    p.scenes[1].transition = "cut"
    tl = build_timeline(p)
    assert tl.total == 12.0
    a, b, c = tl.scenes
    assert a.trans_out_dur == pytest.approx(1.8) and b.trans_in_dur == pytest.approx(1.8)
    assert b.trans_out == "cut" and c.trans_in_dur == 0
    vis = tl.visible_at(3.5)
    assert [v.index for v in vis] == [0, 1]
    assert [v.index for v in tl.visible_at(6.0)] == [1]
    assert [v.index for v in tl.visible_at(8.0)] == [2]
    assert [v.index for v in tl.visible_at(11.999)] == [2]


def test_cues_follow_narration_and_chapters():
    p = Project()
    p.scenes.append(_scene(duration_mode="fixed", duration=3.0, chapter="Intro"))
    p.scenes.append(_scene(narration=MediaRef("/n.wav", duration=2.0), narration_delay=0.3, caption="Hello\n\nworld", chapter="  Part   two "))
    tl = build_timeline(p)
    assert [c.text for c in tl.cues] == ["Hello", "world"]
    assert tl.cues[0].start == pytest.approx(3.3) and tl.cues[-1].end == pytest.approx(5.3)
    assert tl.cue_at(4.0).text == "Hello" and tl.cue_at(2.0) is None
    assert tl.chapters == [(0.0, "Intro"), (3.0, "Part two")]
    assert tl.narration_intervals == [(pytest.approx(3.3), pytest.approx(5.3))]


def test_motion_auto_cycles_and_title_zooms():
    s = _scene(motion="auto")
    assert {resolved_motion(s, i) for i in range(8)} >= {"zoom_in", "zoom_out", "pan_left", "pan_right"}
    assert resolved_motion(_scene(kind="title"), 3) == "zoom_in"
    assert resolved_motion(_scene(motion="none"), 0) == "none"


def test_ducking_ramps_and_merge():
    iv = merge_intervals([(1, 2), (2.5, 3), (10, 12)], gap=1.2)
    assert iv == [(1, 3), (10, 12)]
    assert duck_factor(iv, 0.0) == 0.0
    assert duck_factor(iv, 2.0) == 1.0
    assert 0 < duck_factor(iv, 0.85) < 1
    assert 0 < duck_factor(iv, 3.3) < 1
    assert duck_factor(iv, 5.0) == 0.0


def test_master_fade():
    p = Project()
    p.scenes.append(_scene(duration_mode="fixed", duration=10.0))
    tl = build_timeline(p)
    assert master_fade(p, tl, 0.0) == 0.0 and master_fade(p, tl, 5.0) == 1.0 and master_fade(p, tl, 10.0) == 0.0
    p.fade_in_start = p.fade_out_end = False
    assert master_fade(p, tl, 0.0) == 1.0
