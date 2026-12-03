"""Capture the running editor and its rendered title at the same playhead position."""
import argparse
import os
import tempfile
import time
from pathlib import Path

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("language", choices=["en", "ar"])
    parser.add_argument("--width", type=int, default=1600)
    parser.add_argument("--height", type=int, default=900)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        os.environ["SES_DATA_DIR"] = folder
        from PySide6.QtWidgets import QApplication
        from storyexplainer.fonts import load_fonts
        from storyexplainer.main import AppController
        from storyexplainer.sample import create_sample
        from storyexplainer.settings import Settings
        from storyexplainer.compositor import Compositor
        app = QApplication([])
        load_fonts()
        settings = Settings()
        settings.set("first_run_done", True)
        settings.set("language", args.language)
        settings.set("theme", "dark")
        ctrl = AppController(app, settings, [])
        win = ctrl.build_window()
        win.resize(args.width, args.height)
        win.show()
        win._load(create_sample(folder, args.language))
        doc = win.doc
        if win.workspace_tabs.count():
            win.workspace_tabs.setCurrentIndex(0)
            app.processEvents()
            assert win.grab().save(str(args.out / "compact-storyboard.png"))
            win.workspace_tabs.setCurrentIndex(1)
        for index, name in [(2, "storyboard"), (0, "title")]:
            doc.select(doc.project.scenes[index].id)
            second = doc.timeline().scenes[index].start + 1.5
            win.engine.seek(second)
            for _ in range(60):
                app.processEvents()
                time.sleep(0.02)
            win.toast_w.hide()
            assert win.grab().save(str(args.out / (name + ".png")))
        image = Compositor(doc.project, doc.timeline(), 1280, 720).render_image(1.5)
        assert image.save(str(args.out / "title-frame.png"))
        doc.mark_saved(doc.path)
        win.close()
        app.processEvents()

if __name__ == "__main__":
    main()
