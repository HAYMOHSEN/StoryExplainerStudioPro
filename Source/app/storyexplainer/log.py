"""Diagnostic logging to a small rotating file on this computer only."""
from __future__ import annotations

import faulthandler
import logging
import logging.handlers
import platform
import sys
import threading

from . import APP_NAME, __version__
from .paths import logs_dir

_fault_file = None
log = logging.getLogger("storyexplainer")


def setup_logging(level: int = logging.INFO) -> str:
    global _fault_file
    path = logs_dir() / "storyexplainer.log"
    handler = logging.handlers.RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    if sys.stderr is not None and getattr(sys.stderr, "isatty", lambda: False)():
        root.addHandler(logging.StreamHandler(sys.stderr))
    root.setLevel(level)
    try:
        _fault_file = open(logs_dir() / "crash-native.log", "a", encoding="utf-8")
        faulthandler.enable(_fault_file)
    except OSError:
        pass
    log.info("%s %s starting on %s, Python %s", APP_NAME, __version__, platform.platform(), platform.python_version())
    return str(path)


def install_exception_hooks(on_error) -> None:
    """Route uncaught exceptions to the log and to a UI callback (never crash silently)."""

    def hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        log.critical("Uncaught exception", exc_info=(exc_type, exc, tb))
        try:
            on_error(exc_type, exc, tb)
        except Exception:  # pragma: no cover
            log.exception("Error while reporting an error")

    def thread_hook(args):
        hook(args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = hook
    threading.excepthook = thread_hook
