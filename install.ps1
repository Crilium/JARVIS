<#
Installs everything JARVIS needs on this PC. Safe to run again: it skips what is
already there and fixes what is missing.

    Double-click install.cmd   (or:  powershell -ExecutionPolicy Bypass -File install.ps1)

    -Yes          answer "yes" to every question (unattended install)
    -NoShortcuts  don't make Desktop/Start menu icons (the Windows installer makes its own)
#>
param([switch]$Yes, [switch]$NoShortcuts)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # makes downloads much faster in Windows PowerShell
$Here = $PSScriptRoot
Set-Location $Here

$KokoroFiles = @{
    "kokoro-v1.0.onnx" = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx"
    "voices-v1.0.bin"  = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin"
}
$SpeakerZip = "https://alphacephei.com/vosk/models/vosk-model-spk-0.4.zip"

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Ok($text) { Write-Host "   $text" -ForegroundColor Green }
function Note($text) { Write-Host "   $text" -ForegroundColor Yellow }

function Confirm-Step($question) {
    if ($Yes) { return $true }
    $answer = Read-Host "   $question [Y/n]"
    return ($answer -eq "" -or $answer -match "^(y|yes)$")
}

function Get-File($url, $target) {
    # Download to a temporary name first, so a cut-off download is never used
    $partial = "$target.part"
    Invoke-WebRequest -Uri $url -OutFile $partial -UseBasicParsing
    Move-Item -Force $partial $target
}

function Test-Python312 {
    try { & py -3.12 --version *> $null; return ($LASTEXITCODE -eq 0) } catch { return $false }
}

# ---------------------------------------------------------------------------
Step "Checking this PC"
if (-not [Environment]::Is64BitOperatingSystem) { throw "JARVIS needs 64-bit Windows 10 or 11." }
Ok "64-bit Windows"

# ---------------------------------------------------------------------------
Step "Python 3.12"
if (-not (Test-Python312)) {
    Note "Python 3.12 isn't installed."
    if ((Get-Command winget -ErrorAction SilentlyContinue) -and (Confirm-Step "Install Python 3.12 now with winget?")) {
        winget install --id Python.Python.3.12 -e --accept-package-agreements --accept-source-agreements
    }
    if (-not (Test-Python312)) {
        throw "Please install Python 3.12 from https://www.python.org/downloads/ (tick 'py launcher'), then run this again."
    }
}
Ok (& py -3.12 --version)

# ---------------------------------------------------------------------------
Step "JARVIS's Python environment (.venv)"
$Python = Join-Path $Here ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    & py -3.12 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Couldn't create .venv" }
}
& $Python -m pip install --upgrade pip --quiet
Write-Host "   Installing packages (a few minutes the first time)..."
& $Python -m pip install -r requirements.txt --disable-pip-version-check
if ($LASTEXITCODE -ne 0) { throw "Installing the Python packages failed (see above)." }
Ok "Packages installed"

# ---------------------------------------------------------------------------
Step "Voice (Kokoro, about 350 MB)"
foreach ($name in $KokoroFiles.Keys) {
    $target = Join-Path $Here "kokoro\$name"
    if (Test-Path $target) { Ok "$name already here"; continue }
    Write-Host "   Downloading $name..."
    Get-File $KokoroFiles[$name] $target
    Ok "$name downloaded"
}

# ---------------------------------------------------------------------------
Step "'Only my voice' speaker model (13 MB)"
$SpeakerDir = Join-Path $Here "speaker\vosk-model-spk-0.4"
if (Test-Path $SpeakerDir) {
    Ok "already here"
} else {
    $zip = Join-Path $env:TEMP "vosk-model-spk-0.4.zip"
    Get-File $SpeakerZip $zip
    Expand-Archive -Force $zip (Join-Path $Here "speaker")
    Remove-Item $zip
    Ok "downloaded"
}
Note "Speech-recognition models (Vosk, Whisper) download by themselves the first time JARVIS starts."

# ---------------------------------------------------------------------------
Step "Claude Code (JARVIS's main brain)"
$Claude = Get-Command claude -ErrorAction SilentlyContinue
if (-not $Claude -and (Test-Path "$HOME\.local\bin\claude.exe")) { $Claude = "$HOME\.local\bin\claude.exe" }
if ($Claude) {
    Ok "installed"
} elseif (Confirm-Step "Claude Code isn't installed. Install it now (official installer from claude.ai)?") {
    Invoke-RestMethod https://claude.ai/install.ps1 | Invoke-Expression
    Ok "installed"
} else {
    Note "Skipped. Without Claude, JARVIS can only think with Gemma (below)."
}

# ---------------------------------------------------------------------------
Step "Ollama (optional: offline brain and private mode)"
if (Get-Command ollama -ErrorAction SilentlyContinue) {
    Ok "installed (JARVIS's setup screen can download the Gemma model)"
} else {
    Note "Not installed. Optional: get it from https://ollama.com if you want JARVIS to work offline."
}

# ---------------------------------------------------------------------------
if ($NoShortcuts) {
    Note "Skipping Desktop and Start menu icons (the installer makes them)."
} else {
    Step "Desktop and Start menu icon"
    & $Python extras\make_shortcuts.py
    Ok "Done"
}

Write-Host "`nJARVIS is installed. Double-click JARVIS on your Desktop to start him." -ForegroundColor Green
Write-Host "The first start asks your name, your microphone and how he should connect to Claude.`n"
