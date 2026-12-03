"""Turns a project into absolute timings: scenes, narration, transitions, captions, chapters.

The same Timeline drives the live preview, the exported video, the audio mix and
the subtitle files, so all of them agree to the millisecond.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass, field

from .captions import Cue, schedule_cues, split_caption
from .model import AUTO_MOTION_CYCLE, Project, Scene

MIN_SCENE = 0.5
DEFAULT_SILENT = 4.0
TITLE_SILENT = 3.5


@dataclass
class SceneTiming:
    index: int
    scene: Scene
    start: float
    duration: float
    motion: str
    narr_start: float | None = None
    narr_end: float | None = None
    trans_in: str = "cut"
    trans_in_dur: float = 0.0
    trans_out: str = "cut"
    trans_out_dur: float = 0.0
    shorter_than_narration: bool = False

    @property
    def end(self) -> float:
        return self.start + self.duration

    @property
    def visible_start(self) -> float:
        return self.start - self.trans_in_dur / 2

    @property
    def visible_end(self) -> float:
        return self.end + self.trans_out_dur / 2


@dataclass
class Timeline:
    scenes: list[SceneTiming] = field(default_factory=list)
    total: float = 0.0
    cues: list[Cue] = field(default_factory=list)
    chapters: list[tuple[float, str]] = field(default_factory=list)
    narration_intervals: list[tuple[float, float]] = field(default_factory=list)
    _starts: list[float] = field(default_factory=list, repr=False)
    _cue_starts: list[float] = field(default_factory=list, repr=False)

    def scene_at(self, t: float) -> int:
        """Index of the scene whose [start, end) contains t (clamped)."""
        if not self.scenes:
            return -1
        i = bisect.bisect_right(self._starts, t) - 1
        return max(0, min(i, len(self.scenes) - 1))

    def visible_at(self, t: float) -> list[SceneTiming]:
        """Scenes on screen at t: one, or two during a transition (outgoing first)."""
        i = self.scene_at(t)
        if i < 0:
            return []
        out = []
        for j in (i - 1, i, i + 1):
            if 0 <= j < len(self.scenes):
                st = self.scenes[j]
                if st.visible_start <= t < st.visible_end or (j == len(self.scenes) - 1 and t >= st.visible_start and t <= st.visible_end + 1e-6):
                    out.append(st)
        if not out:
            out.append(self.scenes[i])
        return out[:2]

    def cue_at(self, t: float) -> Cue | None:
        i = bisect.bisect_right(self._cue_starts, t) - 1
        if 0 <= i < len(self.cues) and self.cues[i].start <= t < self.cues[i].end:
            return self.cues[i]
        return None


def estimate_reading_seconds(text: str) -> float:
    words = len(text.split())
    if words == 0:
        return DEFAULT_SILENT
    return max(2.5, min(30.0, words / 2.4 + 1.2))


def resolved_motion(scene: Scene, index: int) -> str:
    if scene.motion != "auto":
        return scene.motion
    if scene.kind == "title":
        return "zoom_in"
    return AUTO_MOTION_CYCLE[index % len(AUTO_MOTION_CYCLE)]


def scene_length(scene: Scene) -> tuple[float, float | None, bool]:
    """Returns (duration, narration offset within the scene or None, clipped_flag)."""
    narr = scene.narration
    if narr and narr.duration > 0:
        needed = scene.narration_delay + narr.duration
        if scene.duration_mode == "fixed":
            if scene.duration < needed:
                return max(MIN_SCENE, needed + 0.05), scene.narration_delay, True
            return scene.duration, scene.narration_delay, False
        return max(MIN_SCENE, needed + scene.hold), scene.narration_delay, False
    if scene.duration_mode == "fixed":
        return max(MIN_SCENE, scene.duration), None, False
    if scene.kind == "title":
        words = (scene.title_text + " " + scene.title_subtitle).strip()
        base = estimate_reading_seconds(words) if words else TITLE_SILENT
        return max(TITLE_SILENT, base), None, False
    if scene.caption.strip():
        return estimate_reading_seconds(scene.caption), None, False
    return DEFAULT_SILENT, None, False


def merge_intervals(intervals: list[tuple[float, float]], gap: float) -> list[tuple[float, float]]:
    merged: list[tuple[float, float]] = []
    for a, b in sorted(intervals):
        if merged and a - merged[-1][1] <= gap:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def build_timeline(project: Project) -> Timeline:
    tl = Timeline()
    t = 0.0
    lengths = [scene_length(s) for s in project.scenes]
    for i, s in enumerate(project.scenes):
        dur, narr_off, clipped = lengths[i]
        st = SceneTiming(index=i, scene=s, start=round(t, 6), duration=dur, motion=resolved_motion(s, i))
        st.shorter_than_narration = clipped
        if narr_off is not None and s.narration:
            st.narr_start = st.start + narr_off
            st.narr_end = st.narr_start + s.narration.duration
        tl.scenes.append(st)
        t += dur
    tl.total = round(t, 6)

    # transitions (centred on the boundary, never longer than 45% of either neighbour)
    for i in range(len(tl.scenes) - 1):
        a, b = tl.scenes[i], tl.scenes[i + 1]
        kind = a.scene.transition
        if kind == "cut":
            continue
        d = min(a.scene.transition_duration, 0.45 * a.duration, 0.45 * b.duration)
        if d < 0.05:
            continue
        a.trans_out, a.trans_out_dur = kind, d
        b.trans_in, b.trans_in_dur = kind, d

    # captions
    max_chars = project.captions.max_chars
    for st in tl.scenes:
        text = st.scene.caption
        if not text.strip():
            continue
        if st.narr_start is not None and st.narr_end is not None:
            a, b = st.narr_start, min(st.narr_end, st.end)
        else:
            pad = min(0.2, st.duration * 0.1)
            a, b = st.start + pad, st.end - pad
        tl.cues.extend(schedule_cues(split_caption(text, max_chars), a, b, st.index))

    # chapters
    for st in tl.scenes:
        name = " ".join(st.scene.chapter.split())
        if name:
            tl.chapters.append((st.start, name))

    tl.narration_intervals = merge_intervals(
        [(st.narr_start, st.narr_end) for st in tl.scenes if st.narr_start is not None and st.narr_end is not None],
        gap=1.2,
    )
    tl._starts = [st.start for st in tl.scenes]
    tl._cue_starts = [c.start for c in tl.cues]
    return tl


def duck_factor(intervals: list[tuple[float, float]], t: float, attack: float = 0.3, release: float = 0.6) -> float:
    """0 = music at full level, 1 = fully lowered. Smooth ramps around narration."""
    f = 0.0
    for a, b in intervals:
        if t < a - attack or t > b + release:
            continue
        rise = min(1.0, max(0.0, (t - (a - attack)) / attack)) if attack > 0 else 1.0
        fall = min(1.0, max(0.0, ((b + release) - t) / release)) if release > 0 else 1.0
        f = max(f, min(rise, fall))
    return f


def master_fade(project: Project, tl: Timeline, t: float) -> float:
    """Brightness multiplier for the start/end fades (1 = no fade)."""
    k = 1.0
    if tl.total <= 0:
        return k
    if project.fade_in_start:
        d = min(0.6, tl.total / 4)
        if t < d:
            k = min(k, max(0.0, t / d))
    if project.fade_out_end:
        d = min(0.8, tl.total / 4)
        if t > tl.total - d:
            k = min(k, max(0.0, (tl.total - t) / d))
    return k
