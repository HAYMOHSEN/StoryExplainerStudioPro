"""The open project: edits with undo/redo, selection, file state and background media measuring."""
from __future__ import annotations

import json
import logging
import os
import threading
import time

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal
from PySide6.QtGui import QUndoCommand, QUndoStack

from .ffmpeg import FFmpegError, probe_audio
from .model import MediaRef, Project, Scene
from .timeline import Timeline, build_timeline

log = logging.getLogger(__name__)


class _Snapshot(QUndoCommand):
    def __init__(self, doc: "Document", before: str, after: str, text: str, merge_key: str | None, select: str | None):
        super().__init__(text)
        self.doc = doc
        self.before = before
        self.after = after
        self.merge_key = merge_key
        self.select = select
        self._first = True
        self.stamp = time.monotonic()

    def id(self) -> int:  # noqa: A003
        return 1 if self.merge_key else -1

    def mergeWith(self, other) -> bool:  # noqa: N802
        if not isinstance(other, _Snapshot) or other.merge_key != self.merge_key or not self.merge_key:
            return False
        if other.stamp - self.stamp > 1.5:  # a pause in typing starts a new undo step
            return False
        self.after = other.after
        self.stamp = other.stamp
        return True

    def redo(self):
        if self._first:
            self._first = False
            return
        self.doc._restore(self.after, self.select)

    def undo(self):
        self.doc._restore(self.before, self.select)


class _Relay(QObject):
    done = Signal(str, object, object)  # path, AudioInfo | None, error code


class _MeasureTask(QRunnable):
    def __init__(self, path: str, relay: _Relay, cancel: threading.Event):
        super().__init__()
        self.path = path
        self.relay = relay
        self.cancel = cancel

    def run(self):
        try:
            info = probe_audio(self.path, cancel=self.cancel)
            self.relay.done.emit(self.path, info, None)
        except FFmpegError as e:
            self.relay.done.emit(self.path, None, e.code)
        except Exception as e:  # pragma: no cover - defensive
            log.exception("Measuring %s failed", self.path)
            self.relay.done.emit(self.path, None, f"failed:{e}")


class Document(QObject):
    changed = Signal(str)                 # structure | scene | project | reset | media
    selection_changed = Signal(str)
    dirty_changed = Signal(bool)
    path_changed = Signal(str)
    measure_failed = Signal(str, str)     # path, code
    measuring_changed = Signal(int)       # number of files being measured

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project = Project()
        self.path: str | None = None
        self.current_id: str | None = None
        self.undo = QUndoStack(self)
        self.undo.setUndoLimit(300)
        self.undo.cleanChanged.connect(self._clean_changed)
        self._timeline: Timeline | None = None
        self.media_cache: dict[str, tuple[int, float, float, float | None]] = {}
        self.peaks: dict[str, list[float]] = {}
        self.failed_media: dict[str, str] = {}
        self._pending: set[str] = set()
        self._relay = _Relay()
        self._relay.done.connect(self._on_measured)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)
        self._cancel = threading.Event()
        self._extra_dirty = False

    def _clean_changed(self, clean: bool):
        self.dirty_changed.emit(not clean)

    # ------------------------------------------------------------- state
    @property
    def dirty(self) -> bool:
        return not self.undo.isClean() or self._extra_dirty

    def timeline(self) -> Timeline:
        if self._timeline is None:
            self._timeline = build_timeline(self.project)
        return self._timeline

    def _snapshot(self) -> str:
        return json.dumps(self.project.to_dict(None), sort_keys=True, ensure_ascii=False)

    def _restore(self, snap: str, select: str | None):
        self.project = Project.from_dict(json.loads(snap), None)
        self._apply_cache(self.project)
        self._timeline = None
        if self.project.scene_by_id(self.current_id or "") is None:
            self.current_id = select if select and self.project.scene_by_id(select) else (self.project.scenes[0].id if self.project.scenes else None)
        self.changed.emit("reset")
        self.selection_changed.emit(self.current_id or "")

    def edit(self, text: str, fn, merge_key: str | None = None, kind: str = "project", select: str | None = None):
        before = self._snapshot()
        result = fn(self.project)
        after = self._snapshot()
        if before == after:
            return result
        self._timeline = None
        self.undo.push(_Snapshot(self, before, after, text, merge_key, select or self.current_id))
        self.changed.emit(kind)
        self._measure_all()
        return result

    def reset(self, project: Project, path: str | None):
        self._cancel.set()
        self._cancel = threading.Event()
        self.project = project
        self.path = path
        self._apply_cache(project)
        self._seed_cache(project)
        self.undo.clear()
        self._extra_dirty = False
        self._timeline = None
        self.current_id = project.scenes[0].id if project.scenes else None
        self.changed.emit("reset")
        self.selection_changed.emit(self.current_id or "")
        self.path_changed.emit(path or "")
        self.dirty_changed.emit(False)
        self._measure_all()

    def disconnect_views(self):
        """Drop every connection made by a window, before that window is rebuilt (language/theme change)."""
        for sig in (self.changed, self.selection_changed, self.dirty_changed, self.path_changed, self.measure_failed,
                    self.measuring_changed, self.undo.canUndoChanged, self.undo.canRedoChanged,
                    self.undo.undoTextChanged, self.undo.redoTextChanged):
            try:
                sig.disconnect()
            except (RuntimeError, TypeError):
                pass

    def mark_saved(self, path: str):
        self.path = path
        self.undo.setClean()
        self._extra_dirty = False
        self.path_changed.emit(path)
        self.dirty_changed.emit(False)

    def mark_dirty(self):
        self._extra_dirty = True
        self.dirty_changed.emit(True)

    # ------------------------------------------------------------- selection
    def select(self, scene_id: str | None):
        if scene_id == self.current_id:
            return
        self.current_id = scene_id
        self.selection_changed.emit(scene_id or "")

    def current_scene(self) -> Scene | None:
        return self.project.scene_by_id(self.current_id or "")

    def current_index(self) -> int:
        return self.project.scene_index(self.current_id or "")

    # ------------------------------------------------------------- media measuring
    def _seed_cache(self, project: Project):
        for _, ref in project.media_refs():
            if ref.duration > 0 and ref.exists() and not ref.changed_on_disk():
                self.media_cache[ref.path] = (ref.size, ref.mtime, ref.duration, ref.loudness)

    def _apply_cache(self, project: Project):
        for _, ref in project.media_refs():
            hit = self.media_cache.get(ref.path)
            if hit:
                ref.size, ref.mtime, ref.duration, ref.loudness = hit

    def audio_refs(self) -> list[MediaRef]:
        refs = [s.narration for s in self.project.scenes if s.narration]
        if self.project.music.media:
            refs.append(self.project.music.media)
        return refs

    def _measure_all(self):
        for ref in self.audio_refs():
            self.request_measure(ref.path)

    def request_measure(self, path: str, force: bool = False):
        if not path or path in self._pending:
            return
        if not os.path.isfile(path):
            return
        try:
            st = os.stat(path)
        except OSError:
            return
        hit = self.media_cache.get(path)
        if hit and not force and hit[0] == st.st_size and abs(hit[1] - st.st_mtime) <= 1.0 and path in self.peaks:
            return
        if path in self.failed_media and not force:
            return
        self._pending.add(path)
        self.measuring_changed.emit(len(self._pending))
        self._pool.start(_MeasureTask(path, self._relay, self._cancel))

    def is_measuring(self, path: str) -> bool:
        return path in self._pending

    def _on_measured(self, path: str, info, error):
        self._pending.discard(path)
        self.measuring_changed.emit(len(self._pending))
        if info is None:
            if error != "cancelled":
                self.failed_media[path] = str(error)
                self.measure_failed.emit(path, str(error))
            return
        self.failed_media.pop(path, None)
        try:
            st = os.stat(path)
            size, mtime = st.st_size, st.st_mtime
        except OSError:
            size, mtime = 0, 0.0
        self.media_cache[path] = (size, mtime, info.duration, info.loudness)
        self.peaks[path] = info.peaks
        self._apply_cache(self.project)
        self._timeline = None
        self.changed.emit("media")

    def pending_count(self) -> int:
        return len(self._pending)

    def shutdown(self):
        self._cancel.set()
        self._pool.clear()
        self._pool.waitForDone(3000)

    # ------------------------------------------------------------- edits
    def add_scenes(self, items: list[dict], at: int | None = None, text: str = "Add scenes") -> list[str]:
        """items: dicts with optional image, narration, caption, kind, title_text."""
        new_ids: list[str] = []

        def fn(p: Project):
            pos = len(p.scenes) if at is None else max(0, min(at, len(p.scenes)))
            for it in items:
                s = p.new_scene()
                s.kind = it.get("kind", "image")
                if it.get("image"):
                    s.image = MediaRef(os.path.normpath(it["image"]))
                if it.get("narration"):
                    s.narration = MediaRef(os.path.normpath(it["narration"]))
                s.caption = it.get("caption", "")
                s.title_text = it.get("title_text", "")
                s.title_subtitle = it.get("title_subtitle", "")
                if it.get("duration"):
                    s.duration_mode = "fixed"
                    s.duration = float(it["duration"])
                p.scenes.insert(pos, s)
                pos += 1
                new_ids.append(s.id)

        self.edit(text, fn, kind="structure")
        if new_ids:
            self.select(new_ids[0])
        return new_ids

    def delete_scenes(self, ids: list[str], text: str = "Delete scenes"):
        idx = self.current_index()

        def fn(p: Project):
            p.scenes = [s for s in p.scenes if s.id not in ids]

        self.edit(text, fn, kind="structure")
        if self.project.scenes:
            self.current_id = None
            self.select(self.project.scenes[min(max(0, idx), len(self.project.scenes) - 1)].id)
        else:
            self.select(None)

    def duplicate_scene(self, scene_id: str, text: str = "Duplicate scene") -> str | None:
        new_id: list[str] = []

        def fn(p: Project):
            i = p.scene_index(scene_id)
            if i >= 0:
                c = p.scenes[i].clone()
                c.chapter = ""
                p.scenes.insert(i + 1, c)
                new_id.append(c.id)

        self.edit(text, fn, kind="structure")
        if new_id:
            self.select(new_id[0])
            return new_id[0]
        return None

    def move_scene(self, scene_id: str, delta: int, text: str = "Move scene"):
        def fn(p: Project):
            i = p.scene_index(scene_id)
            j = i + delta
            if i >= 0 and 0 <= j < len(p.scenes):
                p.scenes.insert(j, p.scenes.pop(i))

        self.edit(text, fn, kind="structure")

    def reorder(self, ids: list[str], text: str = "Reorder scenes"):
        def fn(p: Project):
            by_id = {s.id: s for s in p.scenes}
            ordered = [by_id[i] for i in ids if i in by_id]
            rest = [s for s in p.scenes if s.id not in ids]
            p.scenes = ordered + rest

        self.edit(text, fn, kind="structure")

    def set_scene(self, scene_id: str, field: str, value, text: str = "Edit scene", merge: bool = True):
        def fn(p: Project):
            s = p.scene_by_id(scene_id)
            if s is not None:
                setattr(s, field, value)

        self.edit(text, fn, merge_key=f"{scene_id}.{field}" if merge else None, kind="scene")

    def set_scene_media(self, scene_id: str, role: str, path: str | None, text: str = "Change media"):
        def fn(p: Project):
            s = p.scene_by_id(scene_id)
            if s is not None:
                setattr(s, role, MediaRef(os.path.normpath(path)) if path else None)

        self.edit(text, fn, kind="scene")

    def set_project(self, dotted: str, value, text: str = "Edit project", merge: bool = True):
        def fn(p: Project):
            obj = p
            parts = dotted.split(".")
            for part in parts[:-1]:
                obj = getattr(obj, part)
            setattr(obj, parts[-1], value)

        self.edit(text, fn, merge_key=("project." + dotted) if merge else None, kind="project")

    def set_project_media(self, dotted: str, path: str | None, text: str = "Change media"):
        self.set_project(dotted, MediaRef(os.path.normpath(path)) if path else None, text, merge=False)

    def apply_to_all(self, field: str, value, text: str = "Apply to all scenes"):
        def fn(p: Project):
            for s in p.scenes:
                setattr(s, field, value)

        self.edit(text, fn, kind="structure")


def debounce(parent: QObject, msec: int, fn) -> QTimer:
    t = QTimer(parent)
    t.setSingleShot(True)
    t.setInterval(msec)
    t.timeout.connect(fn)
    return t
