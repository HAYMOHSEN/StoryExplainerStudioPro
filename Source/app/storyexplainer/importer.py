"""Turning dropped files and pasted scripts into scenes."""
from __future__ import annotations

import os
import re

from .model import AUDIO_EXTS, IMAGE_EXTS, LEGACY_EXT, PROJECT_EXT

_DIGITS = re.compile(r"(\d+)")
_SENTENCES = re.compile(r"(?<=[.!?؟…])\s+")


def natural_key(path: str):
    name = os.path.basename(path).lower()
    return [int(p) if p.isdigit() else p for p in _DIGITS.split(name)]


def classify(paths: list[str]) -> tuple[list[str], list[str], list[str], list[str]]:
    images, audios, projects, other = [], [], [], []
    for p in paths:
        low = p.lower()
        if low.endswith(PROJECT_EXT) or low.endswith(LEGACY_EXT):
            projects.append(p)
        elif low.endswith(IMAGE_EXTS):
            images.append(p)
        elif low.endswith(AUDIO_EXTS):
            audios.append(p)
        else:
            other.append(p)
    return sorted(images, key=natural_key), sorted(audios, key=natural_key), projects, other


def _number(path: str) -> int | None:
    m = _DIGITS.findall(os.path.splitext(os.path.basename(path))[0])
    return int(m[-1]) if m else None


def pair_media(images: list[str], audios: list[str]) -> list[tuple[str | None, str | None]]:
    """Pair pictures with narration: same file name first, then same number, then in order."""
    images = sorted(images, key=natural_key)
    audios = sorted(audios, key=natural_key)
    pairs: dict[str, str] = {}
    free_audio = list(audios)
    stems = {}
    for a in audios:
        stems.setdefault(os.path.splitext(os.path.basename(a))[0].lower(), a)
    for img in images:
        stem = os.path.splitext(os.path.basename(img))[0].lower()
        a = stems.get(stem)
        if a and a in free_audio:
            pairs[img] = a
            free_audio.remove(a)
    # by number, only when numbers are unique on both sides
    left_imgs = [i for i in images if i not in pairs]
    img_nums = [_number(i) for i in left_imgs]
    aud_nums = [_number(a) for a in free_audio]
    if None not in img_nums and None not in aud_nums and len(set(img_nums)) == len(img_nums) and len(set(aud_nums)) == len(aud_nums):
        by_num = dict(zip(aud_nums, free_audio))
        for img, n in zip(left_imgs, img_nums):
            if n in by_num:
                pairs[img] = by_num[n]
                free_audio.remove(by_num[n])
    left_imgs = [i for i in images if i not in pairs]
    # same count left over: pair in order
    if left_imgs and len(left_imgs) == len(free_audio):
        for img, a in zip(left_imgs, list(free_audio)):
            pairs[img] = a
        free_audio = []
    out: list[tuple[str | None, str | None]] = [(img, pairs.get(img)) for img in images]
    out += [(None, a) for a in free_audio]
    return out


def split_script(text: str, mode: str = "paragraphs") -> list[str]:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    if mode == "lines":
        parts = [line.strip() for line in text.split("\n")]
    elif mode == "sentences":
        parts = [s.strip() for s in _SENTENCES.split(" ".join(text.split()))]
    else:
        parts = [" ".join(block.split()) for block in re.split(r"\n\s*\n", text)]
    return [p for p in parts if p][:500]
