"""MSIX packer/verifier, translation completeness and small UI helpers."""
import os
import re
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "packaging"))
import msix  # noqa: E402


def _layout(tmp_path):
    d = tmp_path / "layout"
    (d / "Assets").mkdir(parents=True)
    (d / "app" / "deep" / "dir").mkdir(parents=True)
    (d / "AppxManifest.xml").write_text("<Package/>", encoding="utf-8")
    (d / "big.bin").write_bytes(os.urandom(300_000) + b"z" * 400_000)
    (d / "exact.bin").write_bytes(b"q" * msix.BLOCK * 2)
    (d / "empty.txt").write_bytes(b"")
    (d / "Assets" / "logo with space.png").write_bytes(b"\x89PNG" + os.urandom(100))
    (d / "app" / "deep" / "dir" / "مرحبا.txt").write_text("arabic name", encoding="utf-8")
    (d / "LICENSE").write_text("text " * 3000)
    return d


def test_msix_roundtrip_is_valid(tmp_path):
    d = _layout(tmp_path)
    out = tmp_path / "x.msix"
    info = msix.pack(d, out)
    assert info["files"] == 7
    assert msix.verify(out) == []
    with zipfile.ZipFile(out) as z:
        assert z.testzip() is None
        names = z.namelist()
        assert names[-2:] == ["AppxBlockMap.xml", "[Content_Types].xml"]
        assert "Assets/logo%20with%20space.png" in names
        bm = z.read("AppxBlockMap.xml").decode()
        assert 'Name="Assets\\logo with space.png"' in bm and "LfhSize=" in bm
        assert z.read("exact.bin") == b"q" * msix.BLOCK * 2
        ct = z.read("[Content_Types].xml").decode()
        assert 'PartName="/LICENSE"' in ct and 'Extension="png"' in ct


def test_msix_verify_detects_tampering(tmp_path):
    d = _layout(tmp_path)
    out = tmp_path / "x.msix"
    msix.pack(d, out)
    data = bytearray(out.read_bytes())
    target = data.find(b"\x89PNG")
    data[target + 10] ^= 0xFF
    bad = tmp_path / "bad.msix"
    bad.write_bytes(bytes(data))
    problems = msix.verify(bad)
    assert any("hash mismatch" in p or "CRC" in p for p in problems)


def test_msix_requires_manifest(tmp_path):
    d = tmp_path / "nomanifest"
    d.mkdir()
    (d / "a.txt").write_text("x")
    with pytest.raises(FileNotFoundError):
        msix.pack(d, tmp_path / "n.msix")


def test_every_ui_string_exists_in_both_languages():
    from storyexplainer.i18n import S
    used = set()
    for f in (ROOT / "app" / "storyexplainer").rglob("*.py"):
        used |= set(re.findall(r'tr\("([a-z_.0-9]+)"', f.read_text(encoding="utf-8")))
    missing = sorted(k for k in used if k not in S)
    assert not missing, missing
    for k, (en, ar) in S.items():
        assert set(re.findall(r"\{(\w+)\}", en)) == set(re.findall(r"\{(\w+)\}", ar)), k
        assert (en == "") == (ar == ""), k


def test_arabic_strings_are_arabic():
    from storyexplainer.i18n import S
    latin_only = [k for k, (en, ar) in S.items() if ar and not re.search(r"[؀-ۿ]", ar)
                  and not re.fullmatch(r"[\w\s.:/×\-]*", ar)]
    assert latin_only == [], latin_only


def test_tr_formatting_and_fallback():
    from storyexplainer.i18n import fmt_bytes, fmt_seconds, ltr, set_language, tr
    set_language("en")
    assert tr("scene.heading", i=2, n=5) == "Scene 2 of 5"
    assert tr("no.such.key") == "no.such.key"
    assert fmt_seconds(65.4, long=True) == "1:05" and fmt_seconds(3725, long=True) == "1:02:05" and fmt_seconds(2.25) == "2.2 s"
    assert fmt_bytes(1536) == "2 KB" and fmt_bytes(5 * 1024**3).startswith("5.0 GB")
    set_language("ar")
    assert tr("scene.heading", i=2, n=5) == "المشهد 2 من 5"
    assert fmt_seconds(2.0).endswith("ث")
    assert ltr("-6 dB").startswith("⁦") and ltr("-6 dB").endswith("⁩")
    set_language("en")


def test_two_line_elision(qapp):
    from PySide6.QtGui import QFont
    from storyexplainer.ui.storyboard import two_lines
    f = QFont("Inter")
    f.setPixelSize(13)
    a, b = two_lines("Short", f, 200)
    assert (a, b) == ("Short", "")
    a, b = two_lines("A rather long scene title that certainly does not fit on one line of the card at all", f, 150)
    assert a and b and not a.endswith(" ") and len(a) < 40
    a, b = two_lines("داخل كل خلية يحرر الضوء الإلكترونات في السيليكون فتتدفق منها تيارا مستمرا", f, 150)
    assert a and b
