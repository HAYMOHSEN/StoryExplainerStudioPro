"""Drives the real window and dialogs: import, edit, undo, save/open, export, recording, preview, language."""
import os
import shutil
import subprocess
import time
import wave

import pytest
from conftest import make_image, make_tone
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox

from storyexplainer.i18n import set_language, tr
from storyexplainer.main import AppController
from storyexplainer.settings import Settings


def pump(sec=0.2):
    end = time.time() + sec
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(0.01)


def wait_until(cond, timeout=60.0):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def on_modal(fn, delay=300):
    """Run fn(dialog) on the next modal dialog that opens."""
    def tick():
        w = QApplication.activeModalWidget()
        if w is None:
            QTimer.singleShot(100, tick)
            return
        fn(w)
    QTimer.singleShot(delay, tick)


@pytest.fixture
def win(qapp, tmp_path):
    s = Settings(str(tmp_path / "settings.json"))
    s.set("first_run_done", True)
    s.set("language", "en")
    s.set("theme", "dark")
    ctrl = AppController(qapp, s, [])
    w = ctrl.build_window()
    w.resize(1500, 900)
    w.show()
    pump(0.3)
    yield w
    w.doc.undo.setClean()
    w.doc._extra_dirty = False
    ctrl.win.doc.undo.setClean()
    ctrl.win.close()
    pump(0.1)
    set_language("en")


def test_import_pairs_and_selects(win, media):
    win.import_files([media["img1"], media["img2"], media["aud1"], media["aud2"], "/nonexistent/readme.pdf"])
    p = win.doc.project
    assert len(p.scenes) == 2
    assert p.scenes[0].narration.name == "01-intro.wav" and p.scenes[1].narration.name == "02-middle.mp3"
    assert win.doc.current_id == p.scenes[0].id
    assert win.center_stack.currentIndex() == 1
    assert wait_until(lambda: all(s.narration.duration > 0 for s in win.doc.project.scenes), 30)
    assert win.doc.timeline().total > 3.0
    assert "paired" in win.toast_w.text.text()


def test_inspector_edits_and_undo(win, media):
    win.import_files([media["img1"]])
    insp = win.inspector.scene
    insp.caption.setPlainText("Hello world")
    pump(0.1)
    assert win.doc.current_scene().caption == "Hello world"
    insp.motion.setCurrentIndex(insp.motion.findData("pan_up"))
    assert win.doc.current_scene().motion == "pan_up"
    insp.kind.buttons["title"].click()
    assert win.doc.current_scene().kind == "title"
    assert win.doc.dirty
    win.doc.undo.undo()
    assert win.doc.current_scene().kind == "image"
    win.doc.undo.undo()
    assert win.doc.current_scene().motion != "pan_up"
    win.doc.undo.redo()
    assert win.doc.current_scene().motion == "pan_up"
    assert insp.motion.currentData() == "pan_up", "inspector follows undo/redo"


def test_focus_point_click(win, media):
    win.import_files([media["img3"]])
    fr = win.inspector.scene.framing
    assert wait_until(lambda: fr.image is not None, 10)
    fr.resize(300, 120)
    r = fr._img_rect()
    from PySide6.QtTest import QTest
    QTest.mouseClick(fr, Qt.MouseButton.LeftButton, pos=QPoint(int(r.x() + r.width() * 0.9), int(r.y() + r.height() * 0.2)))
    s = win.doc.current_scene()
    assert s.focus_x == pytest.approx(0.9, abs=0.03) and s.focus_y == pytest.approx(0.2, abs=0.05)


def test_structure_commands(win, media):
    win.import_files([media["img1"], media["img2"], media["img3"]])
    ids = [s.id for s in win.doc.project.scenes]
    win.doc.select(ids[0])
    win._move(1)
    assert [s.id for s in win.doc.project.scenes] == [ids[1], ids[0], ids[2]]
    win.duplicate_scene()
    assert len(win.doc.project.scenes) == 4
    win.add_title_card()
    assert win.doc.current_scene().kind == "title"
    win.board.list.clearSelection()
    win.delete_scenes()
    assert len(win.doc.project.scenes) == 4
    win.doc.reorder(list(reversed([s.id for s in win.doc.project.scenes])))
    win.doc.undo.undo()
    win.toast_w.action.click()  # the "Undo" on the delete toast is gone after reorder; still safe
    assert len(win.doc.project.scenes) in (4, 5)


def test_script_import(win, monkeypatch):
    def fake_exec(dlg):
        dlg.text.setPlainText("My title\n\nFirst part.\n\nSecond part.")
        dlg.title_first.setChecked(True)
        return QDialog.DialogCode.Accepted

    from storyexplainer.ui import dialogs
    monkeypatch.setattr(dialogs.ScriptDialog, "exec", fake_exec)
    win.import_script()
    p = win.doc.project
    assert [s.kind for s in p.scenes] == ["title", "image", "image"]
    assert p.scenes[0].title_text == "My title" and p.scenes[2].caption == "Second part." and p.title == "My title"


def test_save_open_roundtrip(win, media, tmp_path, monkeypatch):
    win.import_files([media["img1"], media["aud1"]])
    target = str(tmp_path / "saved" / "Story")
    os.makedirs(os.path.dirname(target))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (target, ""))
    assert win.save()
    assert os.path.isfile(target + ".storyproj") and not win.doc.dirty
    assert win.windowTitle().startswith("Story.storyproj")
    win.new_project()
    assert win.doc.project.scenes == []
    win.open_project(target + ".storyproj")
    assert len(win.doc.project.scenes) == 1 and win.doc.path == target + ".storyproj"
    assert win.settings.get("recent")[0] == target + ".storyproj"


def test_unsaved_changes_prompt(win, media):
    win.import_files([media["img1"]])
    seen = {}

    def choose(box):
        seen["text"] = box.text()
        cancel = [b for b in box.buttons() if box.buttonRole(b) == QMessageBox.ButtonRole.RejectRole][0]
        cancel.click()

    on_modal(choose)
    win.new_project()
    assert "Save changes" in seen["text"] and len(win.doc.project.scenes) == 1

    def discard(box):
        [b for b in box.buttons() if box.buttonRole(b) == QMessageBox.ButtonRole.DestructiveRole][0].click()

    on_modal(discard)
    win.new_project()
    assert win.doc.project.scenes == []


def test_open_corrupt_project_shows_message(win, tmp_path, monkeypatch):
    bad = tmp_path / "bad.storyproj"
    bad.write_text("{broken")
    msgs = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: msgs.append(a[2]))
    win.open_project(str(bad))
    assert msgs and "damaged" in msgs[0]


def test_autosave_and_recovery(win, media, qapp, tmp_path):
    win.import_files([media["img1"]])
    win._autosave()
    from storyexplainer.project_io import list_recovery
    entries = list_recovery()
    assert any(win.doc.project.id in e.file for e in entries)

    def restore(dlg):
        dlg.accept()

    win.doc.undo.setClean()
    pid = win.doc.project.id
    win.doc.reset(__import__("storyexplainer.model", fromlist=["Project"]).Project(), None)
    on_modal(restore)
    win.check_recovery()
    assert len(win.doc.project.scenes) == 1 and win.doc.dirty
    assert any(pid in e.file for e in list_recovery())
    assert win._save_to(str(tmp_path / 'Recovered.storyproj'))
    assert not any(pid in e.file for e in list_recovery())


def test_export_dialog_end_to_end(win, media, tmp_path):
    win.import_files([media["img1"], media["aud1"], media["img2"]])
    def write_scene(project):
        project.scenes[0].caption = "Caption text"
        project.scenes[0].chapter = "Start"
    win.doc.edit("Write caption and chapter", write_scene, kind="reset")
    out = tmp_path / "exports"
    state = {}

    def drive(dlg):
        dlg.folder.setText(str(out))
        dlg.name.setText("dialog test")
        for k, cb in dlg.checks.items():
            cb.setChecked(k in ("landscape_720", "square_1080"))
        dlg.quality.set_value("standard")
        dlg.cb_srt.setChecked(True)
        dlg._start()

        def check():
            if dlg.stack.currentIndex() == 2:
                state["files"] = [dlg.d_list.item(i).text() for i in range(dlg.d_list.count())]
                dlg.accept()
            elif dlg.stack.currentIndex() == 3:
                state["error"] = dlg.f_text.text()
                dlg.reject()
            else:
                QTimer.singleShot(200, check)
        QTimer.singleShot(200, check)

    on_modal(drive)
    win.export()
    assert "error" not in state, state.get("error")
    assert sorted(state["files"]) == ["dialog test - 16x9 720p.mp4", "dialog test - 1x1.mp4", "dialog test - chapters.txt", "dialog test.srt"]
    assert sorted(os.listdir(out)) == sorted(state["files"])


def test_system_check_dialog(win):
    result = {}

    def drive(dlg):
        def done():
            if dlg.close_btn.isEnabled():
                result["text"] = dlg.result.text()
                result["items"] = dlg.list.count()
                dlg.accept()
            else:
                QTimer.singleShot(200, done)
        QTimer.singleShot(200, done)

    on_modal(drive)
    win.a_check.trigger()
    assert result["items"] == 7 and result["text"] == tr("check.all_ok")


def test_preview_plays_with_audio(win, media):
    win.import_files([media["img1"], media["aud1"]])
    win.doc.set_project_media("music.media", media["music"])
    assert wait_until(lambda: win.doc.project.scenes[0].narration.duration > 0, 30)
    win.engine.seek(0)
    win.engine.play()
    pump(1.2)
    assert win.engine.playing and 0.8 < win.engine.t < 2.5
    win.engine.pause()
    assert not win.engine.playing
    assert win.preview.frame is not None and not win.preview.frame.isNull()
    win.engine.step_scene(1)
    win.engine.seek(999)
    assert win.engine.t < win.doc.timeline().total


def test_record_narration_with_virtual_microphone(win, media, tmp_path):
    fifo = "/tmp/vmic.fifo"  # created by the test rig (scripts/test-rig/start-pulse.sh)
    if not os.path.exists(fifo) or subprocess.run(["pactl", "info"], capture_output=True).returncode != 0:
        pytest.skip("no PulseAudio test rig with a virtual microphone")
    from storyexplainer.recorder import input_devices
    if not input_devices():
        pytest.skip("no microphone device")
    win.import_files([media["img1"]])
    win.doc.current_scene().caption = "Read this aloud"
    from conftest import ffmpeg_bin
    feeder = subprocess.Popen(f'"{ffmpeg_bin()}" -v error -re -f lavfi -i "aevalsrc=0.5*sin(2*PI*500*t):s=48000:d=8" -f s16le -ac 1 -ar 48000 - > {fifo}', shell=True)
    state = {}

    def drive(dlg):
        state["prompt"] = dlg.prompt.text()
        dlg.countdown.setChecked(False)
        dlg._toggle()

        def stop():
            dlg._toggle()
            state["take"] = dlg.take
            state["status"] = dlg.status.text()
            dlg._use()
        QTimer.singleShot(1800, stop)

    on_modal(drive)
    try:
        win.record_narration(win.doc.current_id)
    finally:
        feeder.kill()
    assert state["prompt"] == "Read this aloud"
    take = state["take"]
    assert take and os.path.isfile(take)
    with wave.open(take) as w:
        assert w.getnframes() / w.getframerate() > 1.0
    assert win.doc.current_scene().narration.path == take
    assert wait_until(lambda: win.doc.current_scene().narration.duration > 1.0, 30)
    assert win.doc.current_scene().narration.loudness is not None, "the virtual microphone carried the tone"


def test_switch_to_arabic_mirrors_the_interface(win, media):
    win.import_files([media["img1"]])
    ctrl = win.app_ctrl
    win.settings.set("language", "ar")
    win.settings.set("theme", "light")
    ctrl.recreate_window()
    new = ctrl.win
    pump(0.3)
    assert QApplication.layoutDirection() == Qt.LayoutDirection.RightToLeft
    assert new.export_btn.text() == "تصدير الفيديو"
    assert len(new.doc.project.scenes) == 1, "the open project survives the switch"
    new.settings.set("language", "en")
    new.settings.set("theme", "dark")
    ctrl.recreate_window()
    pump(0.2)
    assert QApplication.layoutDirection() == Qt.LayoutDirection.LeftToRight


def test_relink_collect_and_sidecar_exports(win, media, tmp_path, monkeypatch):
    work = tmp_path / "w"
    work.mkdir()
    img = shutil.copy(media["img1"], work / "pic.jpg")
    win.import_files([str(img)])
    win.doc.current_scene().caption = "Line one\n\nLine two"
    win.doc.current_scene().chapter = "Only chapter"
    moved = tmp_path / "moved"
    moved.mkdir()
    # Windows holds the input file while the thumbnail decoder is reading it.
    assert wait_until(lambda: not win.thumbs._pending)
    shutil.move(str(img), moved / "pic.jpg")
    win.doc.changed.emit("reset")
    assert win.a_relink.isEnabled()

    def drive(dlg):
        dlg.mapping[dlg.missing()[0].path] = str(moved / "pic.jpg")
        dlg._fill()
        dlg.accept()

    on_modal(drive)
    win.relink()
    assert win.doc.current_scene().image.exists()
    proj = tmp_path / "proj" / "P.storyproj"
    proj.parent.mkdir()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(proj), ""))
    win.save_as()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    win.collect()
    assert os.path.isfile(proj.parent / "P media" / "pic.jpg")
    assert win.doc.current_scene().image.path == str(proj.parent / "P media" / "pic.jpg")
    srt = tmp_path / "caps.srt"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(srt), "SubRip (*.srt)"))
    win.export_captions()
    assert srt.read_text(encoding="utf-8").count("-->") == 2
    png = tmp_path / "frame.png"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(png), ""))
    win.save_frame()
    from PySide6.QtGui import QImage
    assert QImage(str(png)).width() == 1920
    chap = tmp_path / "ch.txt"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(chap), ""))
    win.export_chapters()
    assert chap.read_text(encoding="utf-8") == "0:00 Only chapter\n"
    assert QApplication.clipboard().text() == "0:00 Only chapter\n"


def test_sample_story_opens(win, monkeypatch):
    win.open_sample()
    p = win.doc.project
    assert len(p.scenes) == 7 and p.music.media and all(s.image.exists() for s in p.scenes if s.kind == "image")
    assert win.doc.path and win.doc.path.endswith(".storyproj")


def test_crash_handler_keeps_recovery_copy(win, media, monkeypatch):
    win.import_files([media["img1"]])
    shown = []
    monkeypatch.setattr(QMessageBox, "exec", lambda self: shown.append(self.text()))
    try:
        raise RuntimeError("boom")
    except RuntimeError as e:
        win.app_ctrl.on_error(type(e), e, e.__traceback__)
    pump(0.2)
    from storyexplainer.project_io import list_recovery
    assert shown and "your work is safe" in shown[0]
    assert any(win.doc.project.id in e.file for e in list_recovery())


def test_every_dialog_opens_in_both_languages(qapp, win):
    from storyexplainer.ui import dialogs
    for lang in ("en", "ar"):
        set_language(lang)
        for make in (lambda: dialogs.AboutDialog(win), lambda: dialogs.ShortcutsDialog(win), lambda: dialogs.ScriptDialog(win),
                     lambda: dialogs.SettingsDialog(win, win.settings), lambda: dialogs.WelcomeDialog(win, win.settings),
                     lambda: dialogs.RelinkDialog(win, win.doc), lambda: dialogs.ExportDialog(win, win.doc, win.settings, "auto")):
            d = make()
            d.show()
            pump(0.05)
            d.close()
    set_language("en")

def test_compact_workspace_preserves_selection(win):
    win.resize(860, 600)
    pump()
    assert win.workspace_tabs.count() == 3
    for index, page in enumerate(win.workspace_pages):
        win.workspace_tabs.setCurrentIndex(index)
        assert page.isVisible()
    project_id = win.doc.project.id
    win.resize(1400, 850)
    pump()
    assert win.workspace_tabs.count() == 0
    assert win.split.count() == 3
    assert win.doc.project.id == project_id

@pytest.mark.parametrize("language,expected", [("en", "Microphone"), ("ar", "الميكروفون")])
def test_privacy_opens_offline(win, language, expected):
    from PySide6.QtWidgets import QTextBrowser
    from storyexplainer.ui.dialogs import show_privacy
    set_language(language)
    observed = []
    def read_policy(dialog):
        observed.append(dialog.findChild(QTextBrowser).toPlainText())
        dialog.accept()
    on_modal(read_policy)
    show_privacy(win)
    assert expected in observed[0]
