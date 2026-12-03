# StoryExplainer Studio Pro

**استوديو القصص والشروحات** — a Windows desktop app by Jotech that turns pictures, narration and
captions into finished story and explainer videos, in English and Arabic.

Version 1.0.1 · Windows 10 1809+ / Windows 11, x64 · Works offline, no account

---

## What it does

You build a video scene by scene. Each scene has a picture (or a title card), a narration and a
caption; the app handles timing, camera movement, transitions, music, loudness and subtitles.

- **Storyboard + timeline + live preview.** The preview and the export use the same drawing code
  (`compositor.py`), so what you see is what you get, frame for frame.
- **Three ways to start:** add pictures (one scene each, narration files paired automatically by
  name, number or order), paste a script (one scene per paragraph), or open the built-in sample.
- **Record narration in the app** with the scene's text as a teleprompter, a level meter, an
  optional countdown and instant playback. Recordings are WAV files beside the project.
- **Sound that is consistent:** every narration is measured (EBU R128) and brought to the same
  loudness; music loops, is normalised, lowers itself under speech (ducking) and fades out.
- **Every screen in one pass:** landscape 1080p/720p/4K, vertical 9:16, square 1:1 and 4:5. A
  focus point per picture keeps the subject in frame for every shape.
- **Captions** drawn into the video with correct Arabic shaping and right-to-left order (5 fonts,
  4 styles), plus SRT/WebVTT files and an optional on/off subtitle track inside the MP4.
- **Chapters** written into the MP4 and a timestamp list for video descriptions.
- **Title cards, transitions** (crossfade, fade through black, slide, wipe, cut), **logo/watermark**,
  **save frame** as a picture.
- **Safety:** undo/redo for everything, autosave and crash recovery, 10 backups per project,
  find moved files, copy all media into the project folder, exports written to a temporary file
  and only renamed into place after they are checked.
- **English and Arabic interface** (full right-to-left layout), light and dark themes, keyboard
  shortcuts for every main command (F1), built-in **Check this computer** self-test.

Pictures: PNG, JPEG (EXIF rotation honoured), WebP, BMP, GIF and AVIF are tested; TIFF, HEIC/HEIF
and JPEG XL are accepted when the bundled decoder supports the file.
Audio: WAV, MP3, M4A/AAC, OGG/Opus, FLAC, WMA and the audio track of common video files.
Older `.storyproj.json` projects from the first prototype open and convert automatically.

## Running the Windows build

**Portable test (no installation):**
1. Unzip `StoryExplainerStudioPro_1.0.1_x64_portable.zip`, for example to `C:\Apps` (it contains one folder,
   `StoryExplainerStudioPro`).
2. Open that folder and double-click `StoryExplainerStudio.exe`.
3. If Windows SmartScreen warns about an unrecognised app (the portable build is not signed), choose
   *More info › Run anyway*.
4. On the start screen choose **Open the sample story**, press **Space** to preview, then
   **Export video**.
5. Help (?) › **Check this computer** runs every part of the app on your PC in a few seconds.

**Store package:** see `Documentation/STORE_SUBMISSION_GUIDE.md` (the `.msix` is unsigned until
Partner Center signs it, so it cannot be double-click installed; the guide shows how to test the
packaged app locally with Developer Mode).

## Running from source

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt        (Linux/macOS: .venv/bin/pip)
set SES_FFMPEG_DIR=C:\path\to\folder\with\ffmpeg.exe  (an LGPL FFmpeg 7 or newer)
.venv\Scripts\python app\launch.py
```

`SES_FFMPEG_DIR` is optional if `ffmpeg` and `ffprobe` are on `PATH`. In the packaged app FFmpeg
ships in the `ffmpeg\` folder next to the executable.

## Tests

```
pip install -r requirements-dev.txt
python -m pytest -q tests
```

108 automated tests (model, timeline, captions, project files, import, settings, media measuring,
end-to-end exports checked with ffprobe and audio analysis, recording through a virtual microphone,
UI flows, MSIX packer, translations). See `Documentation/QA_REPORT.md`.

## Project layout

```
app/launch.py                 entry point (also used by the Windows launcher)
app/storyexplainer/           the application
  model.py timeline.py captions.py          data model, timing, caption layout
  compositor.py                              shared preview/export renderer
  exporter.py ffmpeg.py                      export pipeline, FFmpeg wrapper
  document.py project_io.py importer.py      undo, load/save/backup/recovery, import
  recorder.py sample.py self_check.py        recording, sample story, self-test
  i18n.py settings.py paths.py log.py        texts (EN/AR), preferences, folders, logging
  ui/                                        windows, panels, dialogs, theme, icons
  resources/                                 fonts (OFL), icons, brand, sample story
packaging/                    Windows build: launcher, manifest, MSIX packer, checks, PowerShell
scripts/                      brand art, screenshots, Store art, listing, web pages, inventory
tests/                        pytest suite
```

## Privacy

No network connections, no account, no analytics. The microphone is used only while recording.
Full policy: `StoreListing/privacy-policy-en.md` / `privacy-policy-ar.md`.

## Licences

App code © 2026 Jotech. Bundled components: Python (PSF), Qt and Qt for Python (LGPL-3.0),
FFmpeg (LGPL-2.1 build, run as a separate program), OpenH264 (BSD), fonts Inter, Noto Sans
Arabic, Cairo and Amiri (SIL OFL 1.1), Fluent UI System Icons (MIT). Full texts are in
`THIRD_PARTY_NOTICES.txt` and `LICENSES\` inside the build.
