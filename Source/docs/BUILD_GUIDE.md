# Build and test on Windows x64

Install the Visual Studio x64 Desktop C++ tools and Windows SDK with MakeAppx. Use micromamba for Windows x64. The runtime lock records the exact conda-forge downloads used. The wheel lock pins the three Windows Qt wheels by SHA-256. A clean output directory protects existing builds.

From the project root in PowerShell, prepare the build environment.

```powershell
.\Source\packaging\Prepare-Windows.ps1 -Micromamba C:\Tools\micromamba.exe -WorkDirectory C:\StoryBuild\inputs
```

In the x64 Native Tools Command Prompt, run the local build. The conda package cache is used to collect license texts.

```bat
set MAMBA_ROOT_PREFIX=C:\StoryBuild\inputs\cache
set PYTHONUTF8=1
Source\packaging\Build-Windows.cmd C:\StoryBuild\inputs\runtime C:\StoryBuild\inputs\wheels C:\StoryBuild\output
```

The output contains the portable ZIP, unsigned MSIX, build report and unpacked layout. Check that bytecode_ok is true and licence_texts_missing is empty. The layout check inspects each compiled binary and the MSIX is created with the Microsoft SDK. Store signing occurs through Microsoft. The portable ZIP runs directly after extraction.

For source tests use a separate Python 3.12 or 3.13 x64 virtual environment. The shipped application includes its own runtime.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python -m pip install -r Source/requirements-dev.txt
$env:SES_FFMPEG_DIR = 'C:\StoryBuild\inputs\runtime\Library\bin'
.\.venv\Scripts\python -m pytest -q Source/tests --junitxml=windows-results.xml
.\.venv\Scripts\python Source/app/launch.py
```

To recreate editor captures, set PYTHONPATH to the absolute Source/app directory and run python Source/scripts/capture_editor.py OUTPUT en (or ar). Set QT_SCALE_FACTOR to 1, 1.25, 1.5 or 2 to repeat the scaling checks. Source/scripts/solar-roof.svg is the editable original of the new illustration.

The Qt platform baseline is Windows 10 version 1809 on x64. Release verification used Windows 11 build 26200. [Qt supported Windows configurations](https://doc.qt.io/qt-6.12/windows.html)
