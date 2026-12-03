"""Opening, saving, backups, crash recovery, relinking and collecting media."""
from __future__ import annotations

import json
import logging
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from .fileutil import atomic_write_json, atomic_write_text, safe_filename
from .model import LEGACY_EXT, PROJECT_EXT, MediaRef, Project, ProjectFormatError
from .paths import backups_dir, recovery_dir

log = logging.getLogger(__name__)

MAX_PROJECT_BYTES = 20 * 1024 * 1024
BACKUPS_PER_PROJECT = 10


class ProjectLoadError(Exception):
    """code: not_found | too_large | corrupt | not_a_project | newer_version | permission | empty"""

    def __init__(self, code: str, path: str = "", detail: str = ""):
        super().__init__(f"{code}: {path} {detail}")
        self.code = code
        self.path = path
        self.detail = detail


def is_project_path(path: str) -> bool:
    low = path.lower()
    return low.endswith(PROJECT_EXT) or low.endswith(LEGACY_EXT)


def load_project(path: str) -> Project:
    try:
        size = os.path.getsize(path)
    except FileNotFoundError:
        raise ProjectLoadError("not_found", path)
    except OSError as e:
        raise ProjectLoadError("permission", path, str(e))
    if size == 0:
        raise ProjectLoadError("empty", path)
    if size > MAX_PROJECT_BYTES:
        raise ProjectLoadError("too_large", path)
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_PROJECT_BYTES + 1)
            if len(raw) > MAX_PROJECT_BYTES:
                raise ProjectLoadError("too_large", path)
    except PermissionError as e:
        raise ProjectLoadError("permission", path, str(e))
    except OSError as e:
        raise ProjectLoadError("permission", path, str(e))
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as e:
        raise ProjectLoadError("corrupt", path, str(e))
    try:
        project = Project.from_dict(data, base_dir=os.path.dirname(os.path.abspath(path)))
    except ProjectFormatError as e:
        raise ProjectLoadError(str(e) if str(e) in ("newer_version", "not_a_project") else "not_a_project", path)
    except (TypeError, ValueError, AttributeError, RecursionError) as e:
        raise ProjectLoadError("corrupt", path, str(e))
    if not project.title:
        name = os.path.basename(path)
        for ext in (LEGACY_EXT, PROJECT_EXT):
            if name.lower().endswith(ext):
                name = name[: -len(ext)]
                break
        project.title = name
    return project


def project_json(project: Project, path: str | None) -> str:
    base = os.path.dirname(os.path.abspath(path)) if path else None
    return json.dumps(project.to_dict(base), ensure_ascii=False, indent=1)


def backup_existing(path: str) -> str | None:
    """Copy the file that is about to be overwritten into the backups folder."""
    if not os.path.isfile(path):
        return None
    stem = safe_filename(Path(path).stem, "project")
    folder = backups_dir() / stem
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{stem}-{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns()}{PROJECT_EXT}"
    try:
        shutil.copyfile(path, target)
    except OSError as e:
        log.warning("Backup failed for %s: %s", path, e)
        return None
    old = sorted(folder.glob(f"*{PROJECT_EXT}"), key=lambda p: p.stat().st_mtime, reverse=True)
    for extra in old[BACKUPS_PER_PROJECT:]:
        try:
            extra.unlink()
        except OSError:
            pass
    return str(target)


def save_project(project: Project, path: str, make_backup: bool = True) -> None:
    if not path.lower().endswith(PROJECT_EXT):
        path += PROJECT_EXT
    text = project_json(project, path)
    if len(text.encode("utf-8")) > MAX_PROJECT_BYTES:
        raise OSError("Project exceeds the 20 MiB file limit.")
    if make_backup:
        backup_existing(path)
    atomic_write_text(path, text)
    log.info("Saved project (%d scenes)", len(project.scenes))


# ----------------------------------------------------------------- recovery
@dataclass
class RecoveryEntry:
    file: str
    saved_path: str
    time: float
    title: str
    scenes: int


def write_recovery(project: Project, saved_path: str | None) -> str:
    target = recovery_dir() / f"{project.id}.json"
    atomic_write_json(target, {"saved_path": saved_path or "", "time": time.time(), "project": project.to_dict(None)})
    return str(target)


def clear_recovery(project_id: str) -> None:
    try:
        (recovery_dir() / f"{project_id}.json").unlink()
    except FileNotFoundError:
        pass
    except OSError as e:
        log.warning("Could not clear recovery file: %s", e)


def list_recovery() -> list[RecoveryEntry]:
    out = []
    for f in sorted(recovery_dir().glob("*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            proj = data.get("project") or {}
            out.append(RecoveryEntry(str(f), str(data.get("saved_path") or ""), float(data.get("time") or 0),
                                     str(proj.get("title") or ""), len(proj.get("scenes") or [])))
        except (OSError, ValueError, TypeError, AttributeError):
            log.warning("Ignoring unreadable recovery file %s", f)
            try:
                f.unlink()
            except OSError:
                pass
    return sorted(out, key=lambda e: e.time, reverse=True)


def load_recovery(entry: RecoveryEntry) -> Project:
    data = json.loads(Path(entry.file).read_text(encoding="utf-8"))
    return Project.from_dict(data.get("project"), None)


def discard_recovery(entry: RecoveryEntry) -> None:
    try:
        os.unlink(entry.file)
    except OSError:
        pass


# ----------------------------------------------------------------- relink / collect
def search_folder_for(names: set[str], folder: str, max_files: int = 50000, max_depth: int = 8) -> dict[str, str]:
    """Find files by name (case-insensitive) under folder. Returns lowercase name -> path."""
    wanted = {n.lower() for n in names}
    found: dict[str, str] = {}
    seen = 0
    root_depth = folder.rstrip(os.sep).count(os.sep)
    for dirpath, dirnames, filenames in os.walk(folder):
        if dirpath.count(os.sep) - root_depth >= max_depth:
            dirnames[:] = []
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d.lower() not in ("$recycle.bin", "node_modules")]
        for fn in filenames:
            seen += 1
            low = fn.lower()
            if low in wanted and low not in found:
                found[low] = os.path.join(dirpath, fn)
            if seen >= max_files or len(found) == len(wanted):
                return found
    return found


def relink_missing(project: Project, folder: str) -> int:
    missing = project.missing_media()
    if not missing:
        return 0
    found = search_folder_for({m.name for m in missing}, folder)
    count = 0
    for ref in missing:
        new = found.get(ref.name.lower())
        if new:
            ref.path = os.path.normpath(new)
            count += 1
    return count


def collect_media(project: Project, project_path: str) -> tuple[int, list[str]]:
    """Copy every media file next to the project so the folder can be moved or shared."""
    base = os.path.dirname(os.path.abspath(project_path))
    folder = os.path.join(base, safe_filename(Path(project_path).stem, "project") + " media")
    os.makedirs(folder, exist_ok=True)
    copied = 0
    errors: list[str] = []
    mapping: dict[str, str] = {}
    used = {n.lower() for n in os.listdir(folder)}
    for _, ref in project.media_refs():
        src = os.path.normpath(ref.path)
        if src in mapping:
            ref.path = mapping[src]
            continue
        if os.path.dirname(src) == os.path.normpath(folder):
            mapping[src] = src
            continue
        if not os.path.isfile(src):
            errors.append(src)
            continue
        name = os.path.basename(src)
        stem, ext = os.path.splitext(name)
        candidate = name
        n = 2
        while candidate.lower() in used:
            candidate = f"{stem} ({n}){ext}"
            n += 1
        dst = os.path.join(folder, candidate)
        try:
            shutil.copy2(src, dst)
        except OSError as e:
            log.warning("Collect failed for %s: %s", src, e)
            errors.append(src)
            continue
        used.add(candidate.lower())
        mapping[src] = dst
        ref.path = dst
        try:
            st = os.stat(dst)
            ref.size, ref.mtime = st.st_size, st.st_mtime
        except OSError:
            pass
        copied += 1
    return copied, errors
