@echo off
setlocal
if "%~3"=="" (
  echo Usage: Build-Windows.cmd WINENV WHEELS NEW_OUTPUT_DIRECTORY
  exit /b 2
)
if exist "%~3" (
  echo Choose a new output directory.
  exit /b 2
)
where cl.exe >nul 2>nul || (echo Run from the x64 Native Tools Command Prompt for Visual Studio. & exit /b 2)
"%~1\python.exe" "%~dp0build_windows.py" --winenv "%~1" --wheels "%~2" --out "%~3" --no-msix || exit /b 1
"%~1\python.exe" "%~dp0check_layout.py" "%~3\layout" || exit /b 1
set "SES_BUILD_OUT=%~f3"
powershell -NoProfile -Command "$d=$env:SES_BUILD_OUT; $v=(Get-Content -Raw (Join-Path $d 'build-report.json') | ConvertFrom-Json).package_version; & makeappx pack /d (Join-Path $d 'layout') /p (Join-Path $d ('StoryExplainerStudioPro_'+$v+'_x64.msix')); exit $LASTEXITCODE"
exit /b %errorlevel%
