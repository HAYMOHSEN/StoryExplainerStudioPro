"""Captures Store screenshots from the real, running app (offscreen Qt, 1920x1080).

Usage: python scripts/take_screenshots.py <out_dir> <lang en|ar> [narration_dir]
Every picture is the actual app window. Dialogs are real dialogs, drawn over the window where Windows shows them.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
OUT = Path(sys.argv[1])
LANG = sys.argv[2] if len(sys.argv) > 2 else "en"
NARR = Path(sys.argv[3]) if len(sys.argv) > 3 else None
THEME = os.environ.get("SHOT_THEME", "dark")
tmp = Path(tempfile.mkdtemp(prefix=f"shots-{LANG}-"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["SES_DATA_DIR"] = str(tmp / "data")
os.environ["SES_DOCUMENTS_DIR"] = str(tmp / "Documents")
os.environ["SES_VIDEOS_DIR"] = str(tmp / "Videos")

from PySide6.QtCore import QPoint, QRect, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv)
from storyexplainer.fonts import load_fonts  # noqa: E402

load_fonts()
from storyexplainer.main import AppController  # noqa: E402
from storyexplainer.model import MediaRef  # noqa: E402
from storyexplainer.sample import create_sample  # noqa: E402
from storyexplainer.settings import Settings  # noqa: E402

W, H = 1920, 1080


def pump(sec=0.3):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def save(img: QImage, name: str):
    OUT.mkdir(parents=True, exist_ok=True)
    img = img.convertToFormat(QImage.Format.Format_RGB32)
    assert img.width() == W and img.height() == H, (img.width(), img.height())
    img.save(str(OUT / f"{name}.png"))
    print("saved", name)


def shot(win, name: str):
    win.toast_w.hide()
    pump(0.4)
    save(win.grab().toImage(), name)


def shot_dialog(win, dlg, name: str, dim: bool = True):
    win.toast_w.hide()
    pump(0.4)
    base = win.grab().toImage()
    d = dlg.grab().toImage()
    p = QPainter(base)
    if dim:
        p.fillRect(base.rect(), QColor(0, 0, 0, 70))
    x, y = (W - d.width()) // 2, max(40, (H - d.height()) // 2)
    for i, a in enumerate((60, 36, 18, 8)):
        g = 4 + i * 6
        p.fillRect(QRect(x - g // 2, y + g // 2, d.width() + g, d.height() + g), QColor(0, 0, 0, a))
    p.drawImage(QPoint(x, y), d)
    p.end()
    save(base, name)


def main():
    s = Settings()
    s.set("first_run_done", True)
    s.set("language", LANG)
    s.set("theme", THEME)
    ctrl = AppController(app, s, [])
    win = ctrl.build_window()
    win.resize(W, H)
    win.show()
    pump(0.5)
    path = create_sample(os.environ["SES_DOCUMENTS_DIR"] + "/StoryExplainer Studio", LANG)
    win._load(path)
    doc = win.doc
    if NARR:
        media = Path(path).parent / "media"
        for i in range(5):
            src = NARR / f"{LANG}-narration-{i + 1:02d}.m4a"
            dst = media / f"narration-{i + 1:02d}.m4a"
            shutil.copy2(src, dst)
            doc.project.scenes[i + 1].narration = MediaRef(str(dst))
        doc.project.scenes[1].hold = 0.6
        doc._timeline = None
        doc.changed.emit("reset")
        doc._measure_all()
        deadline = time.time() + 60
        while doc.pending_count() and time.time() < deadline:
            pump(0.2)
        win.save()
    pump(1.0)
    tl = doc.timeline()
    scenes = doc.project.scenes

    # 1 main editor, picture scene with narration and caption
    doc.select(scenes[2].id)
    win.inspector.show_page("scene")
    st = tl.scenes[2]
    win.engine.seek((st.narr_start or st.start) + 1.2)
    shot(win, "01-editor")

    # 2 vertical reframing preview
    win.preview_as.setCurrentIndex(win.preview_as.findData("vertical"))
    doc.select(scenes[1].id)
    st = tl.scenes[1]
    win.engine.seek((st.narr_start or st.start) + 2.0)
    shot(win, "02-vertical-preview")
    win.preview_as.setCurrentIndex(0)

    # 3 project: music ducking + caption style
    win.inspector.show_page("project")
    doc.select(scenes[4].id)
    st = tl.scenes[4]
    win.engine.seek((st.narr_start or st.start) + 1.0)
    shot(win, "03-music-captions")
    win.inspector.show_page("scene")

    # 4 export dialog with several formats
    from storyexplainer.ui.dialogs import ExportDialog, RecordDialog, ScriptDialog
    dlg = ExportDialog(win, doc, s, "auto")
    for k, cb in dlg.checks.items():
        cb.setChecked(k in ("landscape_1080", "vertical_1080", "square_1080"))
    dlg.cb_srt.setChecked(True)
    dlg.cb_chapters.setChecked(True)
    dlg.cb_embed.setChecked(True)
    dlg.show()
    dlg.adjustSize()
    shot_dialog(win, dlg, "04-export-formats")
    # real export (all three) so the finished screen is genuine
    dlg.folder.setText(os.environ["SES_VIDEOS_DIR"])
    dlg.quality.set_value("standard")
    dlg._start()
    deadline = time.time() + 900
    while dlg.stack.currentIndex() in (0, 1) and time.time() < deadline:
        pump(0.5)
    if dlg.stack.currentIndex() == 1 or dlg.stack.currentIndex() == 0:
        raise SystemExit("export did not finish")
    shot_dialog(win, dlg, "05-export-done")
    exported = dlg.result.videos if dlg.result else []
    dlg.accept()

    # 6 recording with teleprompter (level meter shows a live signal when a test microphone is fed)
    scene = scenes[3]
    doc.select(scene.id)
    rd = RecordDialog(win, scene.caption, str(tmp / "rec.wav"), s, win.inspector.scene.heading.text())
    rd.countdown.setChecked(False)
    rd.show()
    rd.adjustSize()
    pump(0.3)
    if rd.rec_btn.isEnabled():
        rd._toggle()
        for _ in range(25):
            pump(0.1)
    shot_dialog(win, rd, "06-record-narration")
    rd.reject()

    # 7 script to scenes
    sd = ScriptDialog(win)
    sd.text.setPlainText(SCRIPT[LANG])
    sd.title_first.setChecked(True)
    sd.show()
    sd.resize(720, 680)
    shot_dialog(win, sd, "07-script-to-scenes")
    sd.reject()

    # 8 title card editing
    doc.select(scenes[0].id)
    win.engine.seek(1.6)
    shot(win, "08-title-card")

    # 9 light theme
    s.set("theme", "light")
    ctrl.recreate_window()
    win = ctrl.win
    win.resize(W, H)
    win.show()
    pump(0.8)
    doc.select(scenes[5].id)
    st = doc.timeline().scenes[5]
    win.engine.seek((st.narr_start or st.start) + 1.5)
    shot(win, "09-light-theme")
    s.set("theme", "dark")
    print("exported:", exported)


SCRIPT = {
    "en": "Why do leaves change colour?\n\nIn summer, leaves are green because of chlorophyll, which turns sunlight into food.\n\n"
          "As days get shorter, trees stop making chlorophyll and the green fades.\n\nYellow and orange colours, hidden all summer, finally show.\n\n"
          "Some trees also make red pigments in autumn sunshine.",
    "ar": "لماذا يتغير لون أوراق الشجر؟\n\nفي الصيف تكون الأوراق خضراء بسبب الكلوروفيل الذي يحول ضوء الشمس إلى غذاء.\n\n"
          "حين تقصر الأيام تتوقف الأشجار عن صنع الكلوروفيل فيبهت اللون الأخضر.\n\nفتظهر الألوان الصفراء والبرتقالية التي كانت مختبئة طوال الصيف.\n\n"
          "وتصنع بعض الأشجار أصباغا حمراء تحت شمس الخريف.",
}

if __name__ == "__main__":
    main()
    QTimer.singleShot(0, app.quit)
