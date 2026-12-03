param(
    [Parameter(Mandatory)][string]$Micromamba,
    [Parameter(Mandatory)][string]$WorkDirectory
)
$ErrorActionPreference = 'Stop'
$work = [IO.Path]::GetFullPath($WorkDirectory)
if (Test-Path -LiteralPath $work) { throw 'Choose a new build-input directory.' }
New-Item -ItemType Directory -Path $work | Out-Null
$env:MAMBA_ROOT_PREFIX = Join-Path $work 'cache'
$runtime = Join-Path $work 'runtime'
$wheels = Join-Path $work 'wheels'
& $Micromamba create --no-rc --yes --prefix $runtime --file (Join-Path $PSScriptRoot 'windows-runtime.lock')
if ($LASTEXITCODE) { throw 'Runtime setup failed.' }
& (Join-Path $runtime 'python.exe') -m pip download --no-deps --only-binary=:all: --require-hashes --dest $wheels -r (Join-Path $PSScriptRoot 'windows-wheels.lock')
if ($LASTEXITCODE) { throw 'Wheel verification failed.' }
Write-Output "Runtime: $runtime"
Write-Output "Wheels: $wheels"
