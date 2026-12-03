"""Background thumbnail loading so big photos never freeze the interface."""
from __future__ import annotations

import os
from collections import OrderedDict

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal
from PySide6.QtGui import QImage

from ..compositor import decode_image


class _Relay(QObject):
    loaded = Signal(object, object)  # key, QImage | None


class _Task(QRunnable):
    def __init__(self, key, path: str, w: int, h: int, relay: _Relay):
        super().__init__()
        self.key, self.path, self.w, self.h, self.relay = key, path, w, h, relay

    def run(self):
        img = decode_image(self.path, self.w, self.h)
        if img is not None:
            img = img.scaled(self.w, self.h, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation) \
                if (img.width() > self.w * 1.5 or img.height() > self.h * 1.5) else img
        self.relay.loaded.emit(self.key, img)


class ThumbCache(QObject):
    updated = Signal(str)  # path

    def __init__(self, parent=None, max_items: int = 400):
        super().__init__(parent)
        self._items: OrderedDict = OrderedDict()
        self._pending: set = set()
        self._max = max_items
        self._relay = _Relay()
        self._relay.loaded.connect(self._done)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)

    def get(self, path: str | None, w: int, h: int) -> QImage | None:
        """Returns the image if ready; otherwise starts loading it and returns None."""
        if not path:
            return None
        try:
            st = os.stat(path)
        except (OSError, ValueError):
            return None
        key = (path, st.st_mtime, st.st_size, w, h)
        if key in self._items:
            self._items.move_to_end(key)
            return self._items[key]
        if key not in self._pending:
            self._pending.add(key)
            self._pool.start(_Task(key, path, w, h, self._relay))
        return None

    def failed(self, path: str | None, w: int, h: int) -> bool:
        if not path:
            return False
        try:
            st = os.stat(path)
        except (OSError, ValueError):
            return True
        key = (path, st.st_mtime, st.st_size, w, h)
        return key in self._items and self._items[key] is None

    def _done(self, key, img):
        self._pending.discard(key)
        self._items[key] = img
        while len(self._items) > self._max:
            self._items.popitem(last=False)
        self.updated.emit(key[0])

    def clear(self):
        self._items.clear()

    def shutdown(self):
        self._pool.clear()
        self._pool.waitForDone(2000)
