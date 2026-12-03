# Windows release validation, 3 December 2026

**PREPARATION COMPLETE — SUBMISSION BLOCKED**

## Product and changes

StoryExplainer Studio Pro is a local English/Arabic video editor. It turns pictures, title cards, captions, recorded or imported narration and music into a sequence of scenes. It stores project metadata in JSON (.storyproj), keeps media as file references and can collect media beside a saved project. The application uses PySide6 for editing and frame composition, and a bundled LGPL FFmpeg executable for media processing. The source entry point is Source/app/launch.py. The Windows launcher loads embedded Python 3.13.18. The supplied project had no Git metadata or runnable release archive. The original downloaded distribution is the recoverable baseline.

The original sample creation reused a fixed destination. Opening it twice could replace the author's edits. New samples reserve separate folders. Rapid saves now create distinct backups, oversized saves fail before replacement, and restoring a draft keeps its recovery file until the next save or deliberate discard. Temporary files use short names for Windows path compatibility. Failure to allocate export workspace now reaches the export error handler.

The main workspace keeps the existing dark and light palettes, Inter typography, Arabic fallback fonts and Fluent icons. At widths below 1120 logical pixels, Storyboard, Preview and Edit become tabs. The selected scene has a leading accent and the number badge follows Arabic reading direction. Title cards gained subtle orbital contours and support deliberate line breaks and long words. Preflight names the scene if a title cannot fit at a readable size. Watermarks preserve proportions and stay inside the frame. The solar-roof illustration has an editable SVG original and a 1920 × 1080 raster used by the sample. Help now opens local policies in English and Arabic.

## Windows results

| Check | Result |
| --- | --- |
| Host and build | Windows 11 x64 build 26200, Intel Core i7-11370H. Visual Studio C++ x64 launcher, Qt 6.12.0, Python 3.13.18, FFmpeg 9.1.0 LGPL. Windows.Desktop minimum 10.0.17763.0, x64. |
| Source test suite | 113 passed and one skipped in 167.86 s. The skipped microphone test depends on a PulseAudio FIFO. See Tests/distribution.xml. |
| Save and authoring | Tests exercised import/pairing, script splitting, title and caption edits, scene order, undo, save/reopen, missing media, collection, recovery, oversized saves, protection of edited samples, malformed inputs and Arabic/English switching. |
| Packaging | 143 native binaries checked. MakeAppx packed and unpacked the final MSIX. The build report lists the collected licenses and reports no missing texts. |
| Windows registration | Registered the unpacked final payload in Developer Mode. Windows reported the expected package identity and healthy status. The registered app passed its encoder, fonts, storage, device-enumeration and video-export checks, then its test registration was removed. See Tests/registered-package.json, Tests/registered-selftest.txt and Tests/package-uninstall.txt. |
| Windows App Certification Kit | The earlier 1.0.1 candidate passed the entire Centennial kit, version 10.0.28000.2957. The final package adds offline policy resources and UI. The administrator prompt for its final rerun was canceled. The earlier XML applies only to the earlier package. |
| UI and scaling | Captured real Qt editor windows in English and Arabic. Inspected simulated 100%, 125%, 150% and 200% scale on a 1920-pixel-wide canvas, including the compact workspace. These captures use Qt offscreen rendering. Physical mixed-DPI monitor movement and screen-reader narration need a device check. |
| MP4 | Encoded all six presets, including 3840 × 2160, 1920 × 1080, 1280 × 720, 1080 × 1920, 1080 × 1080 and 1080 × 1350. Independently checked dimensions, H.264/AAC streams, duration and one decoded frame per preset. The RGB mean absolute difference against the compositor was 5.28–5.59 on a 0–255 scale. Compression and YUV conversion change colors slightly. See Tests/output-formats.json. |
| Sample output | Exported the seven-scene lesson with music, embedded mov_text captions, SRT, WebVTT and chapters. A separate FFmpeg installation decoded the complete audio/video streams. FFprobe reported 44.667 s video and 44.650 s audio. Frames from the actual file are in Tests/Visual/export-review.jpg. |
| Audio and failure handling | Automated tests covered synthetic narration timing, loudness, music ducking, export cancellation, missing media, unreadable audio and unwritable destinations. Physical microphone capture, privacy denial and playback by ear remain unverified. |
| Performance | The final 44.65 s 720p sample exported with Media Foundation in 7.98 s. At 960 × 540, the seven-scene timeline built in 0.16 ms. The 2,000-scene repeated-asset timeline took 13 ms. Median render times were 1.17 and 1.06 ms, with peak process working sets of 78 and 80 MiB. This benchmark used five unique pictures and 48 sampled frames per workload. See Tests/windows-performance.json. |

## Release gates and limits

- The supplied public privacy and support links returned HTTP 404. The owner reports no replacements. Provide the public privacy policy and verify support details before entering them in Partner Center. The local bilingual policy and help drafts are in Submission.
- Repeat WACK on the exact final MSIX in an interactive administrator session. MakeAppx validation and local registration succeeded. Microsoft certification is separate.
- Test on an ordinary user account on a second clean machine, including microphone permission grant/denial, and check upgrade retention against a previous installed release if available. The local test used developer registration. A Store-signed install, an in-place upgrade and Windows 10 execution remain unverified.
- The authenticated GitHub repository lookup for HAYMOHSEN/StoryExplainerStudioPro returned 404. The remote branch, commits and draft pull request are pending repository access. The source archive is available locally.

## Repeat WACK locally

Use a clean test machine with the Windows SDK and Developer Mode. In a PowerShell session, unpack the package into a new folder with MakeAppx, then register the manifest using Add-AppxPackage -Register. Verify the installed package identity before testing. From an elevated prompt in the App Certification Kit directory run the commands below. Use a new report filename on every attempt.

```bat
appcert.exe reset
appcert.exe test -packagefullname Jotech.StoryExplainerStudioPro_1.0.1.0_x64__7ftfft0yzbp2p -reportoutputpath C:\StoryBuild\wack-final.xml
```

Inspect OVERALL_RESULT and PARTIAL_RUN in the XML. Review every failing item, rebuild if necessary and repeat against the new artifact. [Microsoft WACK instructions](https://learn.microsoft.com/en-us/windows/uwp/debug-test-perf/windows-app-certification-kit)
