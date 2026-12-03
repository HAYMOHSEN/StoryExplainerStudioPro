# 1.0.1 · 3 December 2026

- Preserve edited samples, restored drafts and earlier saves.
- Add compact authoring tabs, RTL selection details and offline privacy help.
- Redraw the sample solar roof, improve title wrapping and report overflowing cards before export.
- Build and validate the x64 package natively on Windows.

# Changelog

## 1.0.0 — 29 November 2026 (first Microsoft Store release)

A rebuild of the single-file prototype (`src/main.py`, 461 lines) into a complete Windows app.
The prototype's idea — scenes of picture + narration + caption exported to MP4 with music and SRT —
is kept; almost everything around it is new.

### New

- **Interface:** start screen, storyboard with thumbnails and drag-and-drop reordering, live
  preview with transport controls, timeline with waveforms and transitions, inspector for scene
  and project settings, toast notifications, first-run welcome, English and Arabic with full
  right-to-left mirroring, light and dark themes, Fluent icons, keyboard shortcuts (F1).
- **Start from anything:** add pictures with automatic pairing of narration files by name, number
  or order; create scenes from a pasted script (by paragraph, by line or by sentence); open the
  built-in sample story; drop files anywhere in the window.
- **Record narration** per scene with teleprompter, level meter, countdown and playback; WAV files
  saved beside the project; clear guidance when Windows blocks the microphone.
- **Audio:** every narration measured (duration, EBU R128 loudness, waveform); narration levelled
  to −16, −14 or −19 LUFS; music looped, normalised, ducked under speech (light/medium/strong) and
  faded; final limiter.
- **Picture:** smooth sub-pixel zoom and pan (auto, zoom in/out, pan in four directions, still),
  focus point per picture, fill or fit-with-blurred-background framing, EXIF rotation, very large
  photos decoded downscaled, AVIF and other formats converted through FFmpeg.
- **Title cards** (gradient, solid, soft picture backgrounds), **transitions** (crossfade, fade
  through black, slide, wipe, cut), **logo/watermark**, master fade in/out.
- **Captions** burned in with correct Arabic shaping and bidirectional order (3 typefaces,
  3 styles, 4 sizes, 3 positions), automatic splitting of long text into timed cues; SRT and
  WebVTT files; optional soft subtitle track (`mov_text`) inside the MP4.
- **Chapters** in the MP4 plus a timestamp list for video descriptions (an "Introduction" chapter
  is added automatically when the first chapter does not start at 0:00).
- **Multi-format export in one pass:** landscape 1080p, 720p and 4K, vertical 9:16, square 1:1,
  portrait 4:5; quality levels; Windows Media Foundation H.264 encoder with OpenH264 fallback;
  AAC audio; BT.709 colour; fast-start MP4s; progress with time remaining; cancel at any time.
- **Save frame** as PNG/JPEG, **copy all media into the project folder**, **find missing files**.
- **Safety:** undo/redo for every change, autosave (every minute by default, adjustable) with recovery after a crash,
  10 rotating backups per project, atomic saves, crash handler that keeps the recovery copy,
  single running instance (opening a project file in Explorer goes to the open window).
- **Check this computer:** self-test of FFmpeg, encoder, folders, fonts, audio devices and a real
  short export.
- **Store packaging:** MSIX with `.storyproj` file association, microphone capability, English and
  Arabic resources, Windows 10 1809+; portable zip for testing.
- Older `.storyproj.json` prototype projects open and convert automatically.

### Fixed (problems found in the prototype)

1. Typed image/audio paths were never stored in the scene (only the file pickers and the caption
   box updated it), so typed paths were silently lost.
2. Captions were never drawn into the video — only a separate SRT was written.
3. Background music was mixed with `amix` defaults, which halves the narration level (−6 dB);
   no ducking and no fade-out at the end.
4. Zoom used FFmpeg `zoompan` with integer positions, which makes the picture shake; zoom speed
   was a per-frame number with no meaning to users and was capped at 1.15 regardless of length.
5. Vertical export cropped landscape pictures in the centre only; subjects at the side were lost.
6. Scenes were encoded separately and joined with stream copy, which leaves small audio gaps and
   clicks at scene boundaries; every scene faded to black (flicker instead of transitions).
7. The concat list broke on file names containing an apostrophe.
8. A temporary folder `_story_render_temp` was created inside the user's output folder and an
   existing folder with that name was deleted without asking; it was left behind on failure.
9. A failed export left a half-written MP4 and an SRT for a video that did not exist; there was no
   cancel; closing the window during export killed the worker thread.
10. FFmpeg failures showed only "returned non-zero exit status 1"; a non-audio file crashed with
    a float conversion error; corrupt project files crashed the app.
11. Every scene had to have narration; silent scenes or fixed durations were impossible.
12. Projects stored absolute paths only, so moving a project folder broke it.
13. No unsaved-changes prompt: closing the window lost work.
14. Required Python and a user-installed FFmpeg on `PATH`, installed packages at first launch
    (`run.bat`) and used the GPL x264 encoder — none of which is possible for a Store app.
15. Console windows flashed for every FFmpeg call on Windows.
16. Arabic-only interface with emoji as icons, fixed-width panels and a fixed-size preview.
