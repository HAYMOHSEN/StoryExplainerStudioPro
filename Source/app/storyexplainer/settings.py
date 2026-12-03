"""User preferences, stored as validated JSON in the app's private data folder."""
from __future__ import annotations

import json
import logging
import os
from typing import Any

from .fileutil import atomic_write_json
from .paths import data_dir

log = logging.getLogger(__name__)

DEFAULTS: dict[str, Any] = {
    "language": "",              # "" = follow Windows, "en", "ar"
    "theme": "dark",             # system | light | dark
    "autosave_seconds": 60,      # 0 = off
    "recent": [],
    "last_open_dir": "",
    "last_media_dir": "",
    "export_dir": "",
    "encoder": "auto",           # auto | software
    "first_run_done": False,
    "show_safe_area": False,
    "window_geometry": "",
    "splitter_state": "",
    "mic_device": "",
    "countdown": True,
}

_VALIDATORS = {
    "language": lambda v: v in ("", "en", "ar"),
    "theme": lambda v: v in ("system", "light", "dark"),
    "autosave_seconds": lambda v: isinstance(v, int) and v in (0, 30, 60, 120, 300),
    "recent": lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v),
    "encoder": lambda v: v in ("auto", "software"),
    "first_run_done": lambda v: isinstance(v, bool),
    "show_safe_area": lambda v: isinstance(v, bool),
    "countdown": lambda v: isinstance(v, bool),
}

MAX_RECENT = 10


class Settings:
    def __init__(self, path: str | None = None):
        self.path = path or str(data_dir() / "settings.json")
        self.values: dict[str, Any] = dict(DEFAULTS)
        self.load()

    def load(self) -> None:
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except FileNotFoundError:
            return
        except (OSError, ValueError) as e:
            log.warning("Settings unreadable, using defaults: %s", e)
            return
        if not isinstance(data, dict):
            return
        for key, default in DEFAULTS.items():
            if key not in data:
                continue
            value = data[key]
            check = _VALIDATORS.get(key)
            if check is not None:
                if check(value):
                    self.values[key] = value
            elif isinstance(value, type(default)):
                self.values[key] = value
        self.values["recent"] = self.values["recent"][:MAX_RECENT]

    def save(self) -> None:
        try:
            atomic_write_json(self.path, self.values)
        except OSError as e:
            log.warning("Could not save settings: %s", e)

    def get(self, key: str) -> Any:
        return self.values.get(key, DEFAULTS.get(key))

    def set(self, key: str, value: Any, save: bool = True) -> None:
        self.values[key] = value
        if save:
            self.save()

    def add_recent(self, path: str) -> None:
        path = os.path.normpath(path)
        recent = [p for p in self.values["recent"] if os.path.normcase(p) != os.path.normcase(path)]
        recent.insert(0, path)
        self.set("recent", recent[:MAX_RECENT])

    def remove_recent(self, path: str) -> None:
        self.set("recent", [p for p in self.values["recent"] if os.path.normcase(p) != os.path.normcase(path)])

    def reset(self) -> None:
        keep = {"recent": self.values.get("recent", []), "first_run_done": True}
        self.values = dict(DEFAULTS)
        self.values.update(keep)
        self.save()
