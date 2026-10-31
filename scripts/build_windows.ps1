param(
    [string]$FfmpegDir = "",
    [string]$ModelDir = "",
    [switch]$SkipInstall
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    throw "Virtual environment not found. Run: py -3.12 -m venv .venv; .\.venv\Scripts\python -m pip install -e '.[dev]'"
}
if (-not $SkipInstall) {
    & $Python -m pip install -e ".[dev]"
}
& $Python -m PyInstaller packaging\video_text_app.spec --noconfirm --clean
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
}

$Dist = Join-Path $Root "dist\ai-video-text"
Copy-Item -LiteralPath (Join-Path $Root "LICENSE") -Destination (Join-Path $Dist "LICENSE") -Force
Copy-Item -LiteralPath (Join-Path $Root "THIRD_PARTY_NOTICES.md") -Destination (Join-Path $Dist "THIRD_PARTY_NOTICES.md") -Force
if ($FfmpegDir) {
    $Bin = Join-Path $Dist "vendor\ffmpeg\bin"
    New-Item -ItemType Directory -Force -Path $Bin | Out-Null
    foreach ($Tool in @("ffmpeg.exe", "ffprobe.exe")) {
        $Source = Join-Path $FfmpegDir $Tool
        if (-not (Test-Path $Source)) {
            throw "Missing $Tool in FfmpegDir: $FfmpegDir"
        }
        Copy-Item -LiteralPath $Source -Destination (Join-Path $Bin $Tool) -Force
    }
    Get-ChildItem -Path $FfmpegDir -Filter "LICENSE*" -File -ErrorAction SilentlyContinue |
        ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $Dist "vendor\ffmpeg") -Force }
    Get-ChildItem -Path $FfmpegDir -Filter "COPYING*" -File -ErrorAction SilentlyContinue |
        ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $Dist "vendor\ffmpeg") -Force }
    Write-Host "Bundled FFmpeg from $FfmpegDir. Review the FFmpeg license before distribution."
}

if ($ModelDir) {
    $Target = Join-Path $Dist "models"
    New-Item -ItemType Directory -Force -Path $Target | Out-Null
    Copy-Item -LiteralPath (Join-Path $ModelDir "*") -Destination $Target -Recurse -Force
    Write-Host "Copied a local model into dist\models. The app still uses the configured data model directory; see docs/packaging.md."
}

Write-Host ""
Write-Host "Build complete: $Dist"
Write-Host "Run: $Dist\ai-video-text.exe"
Write-Host "Set VIDEO_TEXT_DATA_DIR for a portable data directory if desired."
