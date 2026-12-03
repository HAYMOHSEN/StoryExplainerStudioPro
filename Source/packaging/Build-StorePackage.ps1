<#
.SYNOPSIS
  Checks the StoryExplainer Studio Pro package with Microsoft's MakeAppx, sets the Partner Center
  identity, and writes a Store-ready .msix. No administrator rights needed.

.EXAMPLE
  .\Build-StorePackage.ps1 -Package ..\Package\StoryExplainerStudioPro_1.0.0.0_x64.msix `
      -IdentityName "12345Jotech.StoryExplainerStudioPro"

.PARAMETER Package       The .msix built by build_windows.py.
.PARAMETER IdentityName  Package/Identity/Name from Partner Center > Product identity (optional).
.PARAMETER Publisher     Package/Identity/Publisher (optional; the default in the package is your account's).
.PARAMETER Version       New version x.y.z.0 for an update (optional).
.PARAMETER Register      Also register the unpacked app for a local test run (needs Windows Developer Mode).
#>
param(
  [Parameter(Mandatory = $true)][string]$Package,
  [string]$IdentityName,
  [string]$Publisher,
  [string]$Version,
  [switch]$Register
)
$ErrorActionPreference = "Stop"

function Find-MakeAppx {
  $candidates = @()
  $kits = Join-Path ${env:ProgramFiles(x86)} "Windows Kits\10\bin"
  if (Test-Path $kits) { $candidates += Get-ChildItem $kits -Recurse -Filter makeappx.exe -ErrorAction SilentlyContinue | Where-Object { $_.FullName -match "\\x64\\" } }
  $eb = Join-Path $env:LOCALAPPDATA "electron-builder\Cache\winCodeSign"
  if (Test-Path $eb) { $candidates += Get-ChildItem $eb -Recurse -Filter makeappx.exe -ErrorAction SilentlyContinue | Where-Object { $_.FullName -match "\\x64\\" } }
  $found = $candidates | Sort-Object FullName -Descending | Select-Object -First 1
  if (-not $found) {
    throw "makeappx.exe not found. Install the Windows SDK (only 'Windows SDK Signing Tools for Desktop Apps' and 'Windows SDK for UWP Managed Apps' are needed) from https://developer.microsoft.com/windows/downloads/windows-sdk/"
  }
  return $found.FullName
}

$Package = (Resolve-Path $Package).Path
$makeappx = Find-MakeAppx
Write-Host "Using $makeappx"
$work = Join-Path $env:TEMP ("ses-pkg-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
$layout = Join-Path $work "layout"
New-Item -ItemType Directory -Path $layout | Out-Null

Write-Host "1/3 Unpacking and validating with MakeAppx (checks the block map and every file hash)..."
& $makeappx unpack /p $Package /d $layout /o /l | Out-Host
if ($LASTEXITCODE -ne 0) { throw "MakeAppx could not unpack the package (exit $LASTEXITCODE)." }
Write-Host "   OK: the package is valid for MakeAppx." -ForegroundColor Green

$manifestPath = Join-Path $layout "AppxManifest.xml"
[xml]$m = Get-Content -LiteralPath $manifestPath -Encoding UTF8
$identity = $m.Package.Identity
if ($IdentityName) { $identity.Name = $IdentityName }
if ($Publisher) { $identity.Publisher = $Publisher }
if ($Version) {
  if ($Version -notmatch '^\d+\.\d+\.\d+\.0$') { throw "Version must look like 1.0.1.0 (last number 0)." }
  $identity.Version = $Version
}
$m.Save($manifestPath)
Write-Host ("2/3 Identity: Name={0}  Publisher={1}  Version={2}" -f $identity.Name, $identity.Publisher, $identity.Version)

$out = Join-Path (Split-Path $Package) ("StoryExplainerStudioPro_{0}_x64.msix" -f $identity.Version)
if ($out -eq $Package) { $out = $out -replace '\.msix$', '_store.msix' }
Write-Host "3/3 Packing with MakeAppx..."
& $makeappx pack /d $layout /p $out /o | Out-Host
if ($LASTEXITCODE -ne 0) { throw "MakeAppx pack failed (exit $LASTEXITCODE)." }
Write-Host "   Store package: $out" -ForegroundColor Green

if ($Register) {
  Write-Host "Registering the unpacked app for a local test (Developer Mode must be on)..."
  $keep = Join-Path $env:LOCALAPPDATA "StoryExplainerStudioPro-test-layout"
  if (Test-Path $keep) { Get-AppxPackage -Name $identity.Name | Remove-AppxPackage -ErrorAction SilentlyContinue; Remove-Item $keep -Recurse -Force }
  Copy-Item $layout $keep -Recurse
  Add-AppxPackage -Register (Join-Path $keep "AppxManifest.xml")
  Write-Host "   Registered. Start it from the Start menu: StoryExplainer Studio Pro" -ForegroundColor Green
} else {
  Remove-Item $work -Recurse -Force
}
