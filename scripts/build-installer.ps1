<#
.SYNOPSIS
  Build the unsigned Fault-Matrix Windows installer.

.DESCRIPTION
  Stages an embedded Python 3.11 runtime with the fault_matrix wheel installed (the
  dashboard is inside the wheel), then compiles installer\fault-matrix.iss with Inno Setup.

  Downloads: exactly two files, each printed with its URL and checked against the SHA-256
  pinned below before use. Nothing else here touches the network; pip then fetches the
  wheel's dependencies from PyPI over TLS (not hash-pinned - see the note in the report).

  Inno Setup is not installed by this script. Without iscc the staged runtime and wheel are
  built and the .iss is checked for structure only.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\build-installer.ps1
#>
[CmdletBinding()]
param(
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$build = Join-Path $root "build\installer"
$downloads = Join-Path $root "build\downloads"
$runtime = Join-Path $build "runtime"
$wheels = Join-Path $build "wheel"

# Pinned downloads: the last Python 3.11 with Windows binaries (3.11.10+ are source-only
# security releases) and get-pip. SHA-256 of the python.org file matches the MD5 published
# on https://www.python.org/downloads/release/python-3119/. Update both values together.
$Pins = @{
    "python-3.11.9-embed-amd64.zip" = @{
        Url    = "https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip"
        Sha256 = "009D6BF7E3B2DDCA3D784FA09F90FE54336D5B60F0E0F305C37F400BF83CFD3B"
    }
    "get-pip.py" = @{
        Url    = "https://bootstrap.pypa.io/get-pip.py"
        Sha256 = "356E0D0DE21CDC348C3394084D90939B85E4246C4D14C76AEE6CA4F46646EA98"
    }
}

function Get-PinnedFile([string]$Name) {
    $pin = $Pins[$Name]
    $path = Join-Path $downloads $Name
    if (Test-Path $path) {
        if ((Get-FileHash $path -Algorithm SHA256).Hash -ne $pin.Sha256) {
            throw "$path does not match its pinned SHA-256; delete it and re-run"
        }
        return $path
    }
    Write-Host "downloading $($pin.Url)"
    Write-Host "  sha256 $($pin.Sha256)"
    Invoke-WebRequest -UseBasicParsing -Uri $pin.Url -OutFile $path
    $actual = (Get-FileHash $path -Algorithm SHA256).Hash
    if ($actual -ne $pin.Sha256) {
        Remove-Item $path
        throw "$($pin.Url): sha256 $actual does not match the pin $($pin.Sha256)"
    }
    return $path
}

$Python = (Get-Command $Python -ErrorAction Stop).Source
New-Item -ItemType Directory -Force $build, $downloads, $wheels | Out-Null

# 1. The wheel, built from this checkout. Its web/dist is already inside.
Get-ChildItem $wheels -Filter "*.whl" | Remove-Item -Force
& $Python -m pip wheel --no-deps --wheel-dir $wheels $root
if ($LASTEXITCODE -ne 0) { throw "pip wheel failed" }
$wheel = @(Get-ChildItem $wheels -Filter "fault_matrix-*.whl")[-1]

# 2. The embedded runtime: extract, allow site-packages, add pip, install the wheel.
if (Test-Path $runtime) { Remove-Item $runtime -Recurse -Force }
$zip = Get-PinnedFile "python-3.11.9-embed-amd64.zip"
Expand-Archive -Path $zip -DestinationPath $runtime

$pth = Join-Path $runtime "python311._pth"
@("python311.zip", ".", "Lib\site-packages", "import site") | Set-Content $pth -Encoding ASCII

& (Join-Path $runtime "python.exe") (Get-PinnedFile "get-pip.py") --no-warn-script-location --no-cache-dir
if ($LASTEXITCODE -ne 0) { throw "get-pip.py failed" }

# Wheel-only: every dependency has a Windows wheel, so no compiler is needed.
& (Join-Path $runtime "python.exe") -m pip install --no-cache-dir --only-binary=:all: --no-warn-script-location $wheel.FullName
if ($LASTEXITCODE -ne 0) { throw "pip install of $($wheel.Name) failed" }

# 3. Prove the staged runtime works before Inno packs it.
$exe = Join-Path $runtime "Scripts\fault-matrix.exe"
& $exe --help | Out-Null
if ($LASTEXITCODE -ne 0) { throw "$exe --help failed" }

# 4. The Start-menu launcher: config if missing, one run if nothing has run, then the dashboard.
#    `serve results.json` is passed explicitly so this works before and after the optional
#    default argument lands. The file lives in build/ on purpose: generated, not source.
$launcher = Join-Path $build "launch-fault-matrix.cmd"
@'
@echo off
rem Fault-Matrix: make a config, run it once, open the dashboard.
cd /d "%USERPROFILE%"
set "PATH=%~dp0runtime\Scripts;%PATH%"
if not exist faultmatrix.yaml fault-matrix init
if not exist .fault-matrix\results.json fault-matrix run --yes
fault-matrix serve .fault-matrix\results.json
if errorlevel 1 pause
'@ | Set-Content $launcher -Encoding ASCII

# 5. Inno Setup: compile when present, otherwise check the script's structure.
$iss = Join-Path $PSScriptRoot "..\installer\fault-matrix.iss"
$iscc = Get-Command "iscc", "ISCC" -ErrorAction SilentlyContinue | Select-Object -First 1
if ($null -eq $iscc) {
    Write-Host "Inno Setup (iscc) not found: not compiling the installer."
    Write-Host "structure check:"
    $text = Get-Content $iss -Raw
    foreach ($section in "[Setup]", "[Files]", "[Icons]", "[Registry]", "[Run]") {
        if ($text -notlike "*$section*") { throw "$iss is missing $section" }
    }
    Select-String -Path $iss -Pattern '^\s*Source:\s*"([^"]+)"' | ForEach-Object {
        $src = $_.Matches[0].Groups[1].Value.Replace("{#Stage}", $build)
        if (-not (Test-Path $src)) { throw "missing installer input: $src" }
        Write-Host "  ok $src"
    }
    Write-Host "staged runtime: $runtime"
    "staged size: {0:N1} MB" -f ((Get-ChildItem $runtime -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)
    exit 0
}

& $iscc.Source (Join-Path $root "installer\fault-matrix.iss")
if ($LASTEXITCODE -ne 0) { throw "iscc failed" }
Write-Host "installer written to $(Join-Path $root 'dist')"
