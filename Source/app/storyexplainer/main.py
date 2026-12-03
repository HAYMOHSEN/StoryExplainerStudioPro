"""Application start-up: logging, single instance, fonts, theme, window, crash reporting."""
from __future__ import annotations

import logging
import os
import sys
import traceback

from PySide6.QtCore import QLocale, QTimer, Qt
from PySide6.QtGui import QFont, QGuiApplication, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox

from . import APP_ID, APP_NAME, APP_SHORT, ORG_NAME, __version__
from .document import Document
from .fonts import UI_FAMILIES_LTR, UI_FAMILIES_RTL, load_fonts
from .i18n import set_language, system_language, tr
from .log import install_exception_hooks, setup_logging
from .paths import logs_dir, resource_dir
from .project_io import is_project_path
from .settings import Settings

log = logging.getLogger("storyexplainer")


def _server_name() -> str:
    user = os.environ.get("USERNAME") or os.environ.get("USER") or "user"
    return f"{APP_ID}-{''.join(c for c in user if c.isalnum())}"


class AppController:
    def __init__(self, app: QApplication, settings: Settings, files: list[str]):
        self.app = app
        self.settings = settings
        self.doc = Document()
        self.win = None
        self.server: QLocalServer | None = None
        self.initial_files = files
        self._error_shown = False

    # ------------------------------------------------------------- window
    def apply_look(self):
        from .ui import icons, theme
        lang = self.settings.get("language") or system_language()
        set_language(lang)
        self.app.setLayoutDirection(Qt.LayoutDirection.RightToLeft if lang == "ar" else Qt.LayoutDirection.LeftToRight)
        f = QFont()
        f.setFamilies(UI_FAMILIES_RTL if lang == "ar" else UI_FAMILIES_LTR)
        f.setPixelSize(13)
        f.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting)
        self.app.setFont(f)
        icons.clear_cache()
        theme.apply(self.app, self.settings.get("theme"))

    def build_window(self):
        from .ui.main_window import MainWindow
        self.apply_look()
        self.win = MainWindow(self, self.doc, self.settings)
        return self.win

    def recreate_window(self):
        old = self.win
        if old is not None:
            self.doc.disconnect_views()
            old._recreating = True
            old.close()
            old.deleteLater()
        self.build_window()
        self.win.show()
        self.win.toast(tr("toast.settings_applied"), "success")

    # ------------------------------------------------------------- single instance
    def claim_instance(self) -> bool:
        """True if this is the first instance; otherwise the files are handed over and False is returned."""
        name = _server_name()
        sock = QLocalSocket()
        sock.connectToServer(name)
        if sock.waitForConnected(300):
            payload = "\n".join(os.path.abspath(f) for f in self.initial_files) or "::activate"
            sock.write(payload.encode("utf-8"))
            sock.flush()
            sock.waitForBytesWritten(1000)
            sock.disconnectFromServer()
            return False
        QLocalServer.removeServer(name)
        self.server = QLocalServer()
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._incoming)
        self.server.listen(name)
        return True

    def _incoming(self):
        conn = self.server.nextPendingConnection()
        if conn is None:
            return

        def read():
            data = bytes(conn.readAll()).decode("utf-8", "replace")
            conn.disconnectFromServer()
            self.activate([p for p in data.split("\n") if p and p != "::activate"])

        conn.readyRead.connect(read)

    def activate(self, files: list[str]):
        if self.win is None:
            return
        self.win.setWindowState(self.win.windowState() & ~Qt.WindowState.WindowMinimized)
        self.win.show()
        self.win.raise_()
        self.win.activateWindow()
        if files:
            self.open_files(files)

    def open_files(self, files: list[str]):
        projects = [f for f in files if is_project_path(f)]
        if projects:
            self.win.open_project(projects[0])
        others = [f for f in files if not is_project_path(f)]
        if others:
            self.win.import_files(others)

    # ------------------------------------------------------------- errors
    def on_error(self, exc_type, exc, tb):
        if self._error_shown:
            return
        self._error_shown = True
        try:
            from .project_io import write_recovery
            if self.doc.dirty and self.doc.project.scenes:
                write_recovery(self.doc.project, self.doc.path)
        except Exception:
            pass
        details = "".join(traceback.format_exception(exc_type, exc, tb))[-4000:]

        def show():
            box = QMessageBox(self.win)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle(APP_SHORT)
            box.setText(tr("crash.text"))
            box.setDetailedText(details)
            box.addButton(QMessageBox.StandardButton.Ok)
            box.exec()
            self._error_shown = False

        QTimer.singleShot(0, show)


def run_self_test(app) -> int:
    """Headless end-to-end check used for automated tests of the Windows build."""
    from .self_check import run_checks
    out_dir = os.environ.get("SES_SELFTEST_OUT") or None
    lines = []

    def report(key, ok, detail):
        line = f"{'PASS' if ok else 'FAIL'} {key} {detail}"
        lines.append(line)
        print(line, flush=True)

    ok = run_checks(report, os.environ.get("SES_ENCODER", "auto"), keep_output=out_dir)
    try:
        with open(os.path.join(str(logs_dir()), "self-test.txt"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + f"\nRESULT: {'PASS' if ok else 'FAIL'}\n")
    except OSError:
        pass
    print("RESULT:", "PASS" if ok else "FAIL", flush=True)
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    setup_logging()
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    QApplication.setApplicationName(APP_NAME)
    QApplication.setApplicationDisplayName(APP_SHORT)
    QApplication.setOrganizationName(ORG_NAME)
    QApplication.setApplicationVersion(__version__)
    QGuiApplication.setDesktopFileName(APP_ID)
    if "--self-test" in argv:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication(argv)
    icon_path = resource_dir() / "brand" / "app-icon-256.png"
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))
    load_fonts()
    if "--self-test" in argv:
        return run_self_test(app)
    settings = Settings()
    files = [a for a in argv[1:] if not a.startswith("-") and os.path.exists(a)]
    ctrl = AppController(app, settings, files)
    if "--new-instance" not in argv and not ctrl.claim_instance():
        log.info("Handed over to the running instance")
        return 0
    install_exception_hooks(ctrl.on_error)
    first_run = not settings.get("first_run_done")
    if first_run:
        ctrl.apply_look()
        from .ui.dialogs import WelcomeDialog
        dlg = WelcomeDialog(None, settings)
        if dlg.exec():
            settings.set("language", dlg.lang.value() or "en", save=False)
            settings.set("theme", dlg.theme.value() or "dark", save=False)
        settings.set("first_run_done", True)
    win = ctrl.build_window()
    win.show()
    QTimer.singleShot(200, win.check_recovery)
    if files:
        QTimer.singleShot(300, lambda: ctrl.open_files(files))
    code = app.exec()
    ctrl.doc.shutdown()
    log.info("Exit with code %s", code)
    return code


if __name__ == "__main__":
    sys.exit(main())
