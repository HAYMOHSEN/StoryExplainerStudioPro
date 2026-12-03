"""Caption cue splitting, line balancing and subtitle/chapter file writers."""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?؟…。])\s+")
_CLAUSE_CHARS = ",،;؛:—–"
_BLOCK_SPLIT = re.compile(r"\n\s*\n")


@dataclass
class Cue:
    start: float
    end: float
    text: str
    scene_index: int


def is_rtl(text: str) -> bool:
    """Direction of the first strong character (Unicode bidi rule P2)."""
    for ch in text:
        bidi = unicodedata.bidirectional(ch)
        if bidi in ("R", "AL"):
            return True
        if bidi == "L":
            return False
    return False


def _collapse(text: str) -> str:
    return " ".join(text.split())


def _split_words_balanced(text: str, limit: int) -> list[str]:
    words = text.split(" ")
    n = max(1, math.ceil(len(text) / limit))
    target = len(text) / n
    out: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for w in words:
        add = len(w) + (1 if cur else 0)
        if cur and (cur_len + add > limit or (cur_len >= target and len(out) < n - 1)):
            out.append(" ".join(cur))
            cur, cur_len = [w], len(w)
        else:
            cur.append(w)
            cur_len += add
    if cur:
        out.append(" ".join(cur))
    # a single word longer than the limit stays whole; it will wrap when drawn
    return out


def _split_long(sentence: str, limit: int) -> list[str]:
    sentence = sentence.strip()
    if len(sentence) <= limit:
        return [sentence] if sentence else []
    # try a clause boundary near the middle
    mid = len(sentence) / 2
    best = None
    for i, ch in enumerate(sentence):
        if ch in _CLAUSE_CHARS and i + 1 < len(sentence) and sentence[i + 1] == " ":
            left, right = sentence[: i + 1].strip(), sentence[i + 1:].strip()
            if left and right:
                score = abs(i - mid)
                if best is None or score < best[0]:
                    best = (score, left, right)
    if best and len(best[1]) >= limit * 0.25 and len(best[2]) >= limit * 0.25:
        return _split_long(best[1], limit) + _split_long(best[2], limit)
    return _split_words_balanced(sentence, limit)


def split_caption(text: str, max_chars: int = 42) -> list[str]:
    """Split scene caption text into readable cues of at most two lines.

    A blank line in the text always starts a new cue. Long blocks are split at
    sentence ends, then at clause punctuation, then between words.
    """
    max_cue = max(16, int(max_chars)) * 2
    cues: list[str] = []
    for block in _BLOCK_SPLIT.split(text or ""):
        block = _collapse(block)
        if not block:
            continue
        if len(block) <= max_cue:
            cues.append(block)
            continue
        pieces: list[str] = []
        for sent in _SENTENCE_SPLIT.split(block):
            pieces.extend(_split_long(sent, max_cue))
        # merge neighbours that fit together, so short sentences are not flashed alone
        merged: list[str] = []
        for piece in pieces:
            if merged and len(merged[-1]) + 1 + len(piece) <= max_cue and len(piece) < max_cue * 0.45:
                merged[-1] = merged[-1] + " " + piece
            else:
                merged.append(piece)
        cues.extend(merged)
    return cues


def wrap_lines(text: str, max_chars: int = 42) -> str:
    """Balance a cue on one or two lines for subtitle files."""
    text = _collapse(text)
    if len(text) <= max_chars or " " not in text:
        return text
    mid = len(text) / 2
    spaces = [i for i, ch in enumerate(text) if ch == " "]
    i = min(spaces, key=lambda s: abs(s - mid))
    return text[:i] + "\n" + text[i + 1:]


def schedule_cues(pieces: list[str], start: float, end: float, scene_index: int) -> list[Cue]:
    """Spread cue pieces over [start, end] in proportion to their length."""
    if not pieces or end <= start:
        return []
    weights = [len(p) + 8 for p in pieces]
    total_w = sum(weights)
    span = end - start
    cues: list[Cue] = []
    t = start
    for i, (piece, w) in enumerate(zip(pieces, weights)):
        d = span * w / total_w
        e = end if i == len(pieces) - 1 else t + d
        cues.append(Cue(round(t, 3), round(e, 3), piece, scene_index))
        t = e
    return cues


# ----------------------------------------------------------------- writers
def _ts(seconds: float, sep: str) -> str:
    ms = max(0, int(round(seconds * 1000)))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def to_srt(cues: list[Cue], max_chars: int = 42) -> str:
    blocks = []
    for n, c in enumerate(cues, 1):
        blocks.append(f"{n}\n{_ts(c.start, ',')} --> {_ts(c.end, ',')}\n{wrap_lines(c.text, max_chars)}\n")
    return "\n".join(blocks)


def to_vtt(cues: list[Cue], max_chars: int = 42) -> str:
    out = ["WEBVTT", ""]
    for c in cues:
        out.append(f"{_ts(c.start, '.')} --> {_ts(c.end, '.')}")
        out.append(wrap_lines(c.text, max_chars))
        out.append("")
    return "\n".join(out)


def format_chapter_time(seconds: float, long_format: bool) -> str:
    s = int(math.floor(seconds + 1e-6))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    if long_format:
        return f"{h}:{m:02d}:{sec:02d}"
    return f"{m}:{sec:02d}"


def chapters_text(chapters: list[tuple[float, str]], total: float) -> str:
    long_format = total >= 3600
    return "\n".join(f"{format_chapter_time(t, long_format)} {title}" for t, title in chapters) + ("\n" if chapters else "")


def chapter_warnings(chapters: list[tuple[float, str]], total: float) -> list[str]:
    """Checks commonly required by video platforms for clickable chapters."""
    warnings = []
    if not chapters:
        return warnings
    if chapters[0][0] > 0.001:
        warnings.append("first_not_zero")
    if len(chapters) < 3:
        warnings.append("fewer_than_three")
    ends = [c[0] for c in chapters[1:]] + [total]
    if any(e - c[0] < 10.0 for c, e in zip(chapters, ends)):
        warnings.append("shorter_than_ten")
    return warnings


def _ffmeta_escape(text: str) -> str:
    out = []
    for ch in text:
        if ch in "=;#\\\n":
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def ffmetadata(title: str, chapters: list[tuple[float, str]], total: float) -> str:
    lines = [";FFMETADATA1"]
    if title:
        lines.append(f"title={_ffmeta_escape(title)}")
    ends = [c[0] for c in chapters[1:]] + [total]
    for (start, name), end in zip(chapters, ends):
        lines += [
            "[CHAPTER]",
            "TIMEBASE=1/1000",
            f"START={int(round(start * 1000))}",
            f"END={int(round(max(end, start + 0.001) * 1000))}",
            f"title={_ffmeta_escape(name)}",
        ]
    return "\n".join(lines) + "\n"
