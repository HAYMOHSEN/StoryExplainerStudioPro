"""Measure timeline construction and preview rendering against the bundled English sample."""
import argparse
import ctypes
import json
import os
import statistics
import time
from pathlib import Path
from ctypes import wintypes

from PySide6.QtWidgets import QApplication
from storyexplainer.compositor import Compositor
from storyexplainer.fonts import load_fonts
from storyexplainer.project_io import load_project
from storyexplainer.timeline import build_timeline


class MemoryCounters(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
        (name, ctypes.c_size_t) for name in ("peak", "working_set", "peak_paged", "paged",
        "peak_nonpaged", "nonpaged", "pagefile", "peak_pagefile")]


def measure(project, count):
    template = project.scenes
    project.scenes = [template[i % len(template)].clone() for i in range(count)]
    start = time.perf_counter()
    timeline = build_timeline(project)
    elapsed = time.perf_counter() - start
    compositor = Compositor(project, timeline, 960, 540)
    samples = []
    for i in range(48):
        start = time.perf_counter()
        compositor.render_image(timeline.total * i / 48)
        samples.append((time.perf_counter() - start) * 1000)
    memory = MemoryCounters()
    memory.size = ctypes.sizeof(memory)
    handle = wintypes.HANDLE(-1)
    if not ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(memory), memory.size):
        raise ctypes.WinError()
    return dict(scenes=count, timeline_seconds=elapsed, preview_median_ms=statistics.median(samples),
                preview_max_ms=max(samples), working_set_MiB=memory.working_set / 2**20,
                peak_working_set_MiB=memory.peak / 2**20)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("project")
    args = parser.parse_args()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication([])
    load_fonts()
    print(json.dumps([measure(load_project(str(Path(args.project).resolve())), n) for n in (7, 2000)], indent=2))
