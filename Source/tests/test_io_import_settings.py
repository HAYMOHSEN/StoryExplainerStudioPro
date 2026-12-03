"""Saving, loading, backups, recovery, relink, collect, settings and file import logic."""
import json
import os
import time

import pytest

from storyexplainer.importer import classify, natural_key, pair_media, split_script
from storyexplainer.model import MediaRef, Project
from storyexplainer.paths import backups_dir
from storyexplainer.project_io import (ProjectLoadError, clear_recovery, collect_media, list_recovery, load_project,
                                       load_recovery, relink_missing, save_project, search_folder_for, write_recovery)
from storyexplainer.settings import Settings


def _project(tmp_path, n=2):
    p = Project(title="My story")
    for i in range(n):
        s = p.new_scene()
        img = tmp_path / f"img{i}.jpg"
        img.write_bytes(b"\xff\xd8" + os.urandom(100))
        s.image = MediaRef(str(img))
        s.caption = f"Caption {i} – عربي"
        p.scenes.append(s)
    return p


def test_save_load_roundtrip_and_no_temp_left(tmp_path):
    p = _project(tmp_path)
    path = str(tmp_path / "story.storyproj")
    save_project(p, path)
    q = load_project(path)
    assert q.to_dict(str(tmp_path)) == p.to_dict(str(tmp_path))
    assert [f for f in os.listdir(tmp_path) if f.endswith(".tmp")] == []
    raw = json.loads(open(path, encoding="utf-8").read())
    assert raw["format"] == "StoryExplainerProject" and raw["scenes"][0]["image"]["rel"] == "img0.jpg"


def test_save_adds_extension(tmp_path):
    p = _project(tmp_path, 1)
    save_project(p, str(tmp_path / "noext"))
    assert (tmp_path / "noext.storyproj").exists()


def test_backups_rotate(tmp_path):
    p = _project(tmp_path, 1)
    path = str(tmp_path / "rot.storyproj")
    for i in range(13):
        p.title = f"v{i}"
        save_project(p, path)
        time.sleep(1.01) if i in (0, 1) else None
    files = list((backups_dir() / "rot").glob("*.storyproj"))
    assert 1 <= len(files) <= 10


@pytest.mark.parametrize("content,code", [
    (b"", "empty"), (b"{not json", "corrupt"), (b"\xff\xfe\x00garbage", "corrupt"),
    (json.dumps({"hello": 1}).encode(), "not_a_project"),
    (json.dumps({"format": "StoryExplainerProject", "version": 7}).encode(), "newer_version"),
    (b"[" * 100000 + b"]" * 100000, "corrupt"),
])
def test_bad_files_give_clear_errors(tmp_path, content, code):
    f = tmp_path / "bad.storyproj"
    f.write_bytes(content)
    with pytest.raises(ProjectLoadError) as e:
        load_project(str(f))
    assert e.value.code == code


def test_missing_and_too_large(tmp_path):
    with pytest.raises(ProjectLoadError) as e:
        load_project(str(tmp_path / "nope.storyproj"))
    assert e.value.code == "not_found"
    big = tmp_path / "big.storyproj"
    with open(big, "wb") as fh:
        fh.seek(21 * 1024 * 1024)
        fh.write(b"0")
    with pytest.raises(ProjectLoadError) as e:
        load_project(str(big))
    assert e.value.code == "too_large"


def test_utf8_bom_and_legacy_file(tmp_path):
    legacy = {"resolution": "1920x1080", "scenes": [{"image": "a.jpg", "audio": "", "subtitle": "مرحبا"}]}
    f = tmp_path / "episode.storyproj.json"
    f.write_bytes(b"\xef\xbb\xbf" + json.dumps(legacy, ensure_ascii=False).encode("utf-8"))
    p = load_project(str(f))
    assert p.title == "episode" and p.scenes[0].caption == "مرحبا"


def test_recovery_cycle(tmp_path):
    p = _project(tmp_path)
    write_recovery(p, str(tmp_path / "x.storyproj"))
    entries = [e for e in list_recovery() if p.id in e.file]
    assert entries and entries[0].scenes == 2 and entries[0].title == "My story"
    q = load_recovery(entries[0])
    assert len(q.scenes) == 2
    clear_recovery(p.id)
    assert not [e for e in list_recovery() if p.id in e.file]


def test_corrupt_recovery_file_is_ignored(tmp_path):
    from storyexplainer.paths import recovery_dir
    bad = recovery_dir() / "broken.json"
    bad.write_text("{oops", encoding="utf-8")
    assert all("broken" not in e.file for e in list_recovery())
    assert not bad.exists()


def test_relink_and_search(tmp_path):
    p = _project(tmp_path, 2)
    new_home = tmp_path / "elsewhere" / "deep"
    new_home.mkdir(parents=True)
    for s in p.scenes:
        os.rename(s.image.path, new_home / s.image.name)
    assert len(p.missing_media()) == 2
    found = search_folder_for({"IMG0.JPG"}, str(tmp_path))
    assert found["img0.jpg"].endswith("img0.jpg")
    assert relink_missing(p, str(tmp_path)) == 2
    assert p.missing_media() == []


def test_collect_media_copies_and_dedupes(tmp_path):
    p = _project(tmp_path, 2)
    other = tmp_path / "other"
    other.mkdir()
    dup = other / "img0.jpg"
    dup.write_bytes(b"different")
    p.scenes[1].image = MediaRef(str(dup))
    p.scenes[0].narration = MediaRef(str(tmp_path / "gone.wav"))
    proj = tmp_path / "proj" / "Story.storyproj"
    proj.parent.mkdir()
    copied, errors = collect_media(p, str(proj))
    assert copied == 2 and errors == [str(tmp_path / "gone.wav")]
    names = sorted(os.listdir(proj.parent / "Story media"))
    assert names == ["img0 (2).jpg", "img0.jpg"]
    assert open(p.scenes[1].image.path, "rb").read() == b"different"


def test_settings_validation(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"language": "fr", "theme": "light", "autosave_seconds": 7, "recent": ["a", 3], "encoder": "software"}))
    s = Settings(str(path))
    assert s.get("language") == "" and s.get("theme") == "light" and s.get("autosave_seconds") == 60
    assert s.get("recent") == [] and s.get("encoder") == "software"
    for i in range(15):
        s.add_recent(f"/p/{i}.storyproj")
    s.add_recent("/p/3.storyproj")
    assert len(s.get("recent")) == 10 and s.get("recent")[0].endswith("3.storyproj")
    s2 = Settings(str(path))
    assert s2.get("recent") == s.get("recent")
    path.write_text("garbage{")
    assert Settings(str(path)).get("theme") == "dark"


def test_natural_sort_and_classify():
    files = ["s10.jpg", "s2.jpg", "s1.jpg", "n2.mp3", "n10.mp3", "doc.pdf", "old.storyproj.json", "x.storyproj"]
    imgs, auds, projs, other = classify(files)
    assert imgs == ["s1.jpg", "s2.jpg", "s10.jpg"] and auds == ["n2.mp3", "n10.mp3"]
    assert sorted(projs) == ["old.storyproj.json", "x.storyproj"] and other == ["doc.pdf"]
    assert sorted(["a10", "a9", "a1"], key=natural_key) == ["a1", "a9", "a10"]


def test_pairing_by_name_number_and_order():
    pairs = pair_media(["intro.png", "end.png"], ["end.mp3", "intro.wav"])
    assert dict(pairs) == {"intro.png": "intro.wav", "end.png": "end.mp3"}
    pairs = pair_media(["scene-1.jpg", "scene-2.jpg", "scene-10.jpg"], ["narration 10.wav", "narration 2.wav", "narration 1.wav"])
    assert dict(pairs) == {"scene-1.jpg": "narration 1.wav", "scene-2.jpg": "narration 2.wav", "scene-10.jpg": "narration 10.wav"}
    pairs = pair_media(["a.jpg", "b.jpg"], ["x.wav", "y.wav"])
    assert dict(pairs) == {"a.jpg": "x.wav", "b.jpg": "y.wav"}
    pairs = pair_media(["a.jpg"], ["x.wav", "y.wav"])
    assert pairs == [("a.jpg", None), (None, "x.wav"), (None, "y.wav")]
    assert pair_media([], ["n1.wav"]) == [(None, "n1.wav")]


def test_split_script_modes():
    text = "Title line\n\nFirst paragraph. Two sentences!\nStill first.\n\n\n  Third  "
    assert split_script(text, "paragraphs") == ["Title line", "First paragraph. Two sentences! Still first.", "Third"]
    assert split_script(text, "lines") == ["Title line", "First paragraph. Two sentences!", "Still first.", "Third"]
    assert split_script("A. B? C! د؟ هـ", "sentences") == ["A.", "B?", "C!", "د؟", "هـ"]
    assert split_script("", "paragraphs") == []


def test_sample_preserves_edited_project_and_assets(tmp_path):
    from storyexplainer.sample import create_sample
    from pathlib import Path
    first = Path(create_sample(str(tmp_path)))
    project = load_project(str(first))
    project.title = "My revised lesson"
    save_project(project, str(first))
    asset = first.parent / "media" / "cell.jpg"
    asset.write_bytes(b"personal replacement")
    second = Path(create_sample(str(tmp_path)))
    assert second.parent != first.parent
    assert load_project(str(first)).title == project.title
    assert asset.read_bytes() == b"personal replacement"
    assert not load_project(str(second)).missing_media()


def test_oversize_save_preserves_existing_file(tmp_path, monkeypatch):
    from storyexplainer import project_io
    path = tmp_path / "draft.storyproj"
    p = Project(title="Original")
    save_project(p, str(path))
    before = path.read_bytes()
    monkeypatch.setattr(project_io, "MAX_PROJECT_BYTES", len(before))
    p.title = "Extended title" * 20
    with pytest.raises(OSError):
        save_project(p, str(path))
    assert path.read_bytes() == before
