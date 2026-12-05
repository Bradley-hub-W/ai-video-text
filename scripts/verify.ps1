$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    throw "Virtual environment not found. Create .venv and install dependencies first."
}
$env:PATH = (Join-Path $Root ".venv\Scripts") + ";" + $env:PATH
$env:PYTHONIOENCODING = "utf-8"
$env:QT_QPA_PLATFORM = "offscreen"
$FontDir = Join-Path $env:WINDIR "Fonts"
if (Test-Path $FontDir) { $env:QT_QPA_FONTDIR = $FontDir }

function Invoke-Check {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string[]]$Arguments
    )

    & $Python @Arguments
    $ExitCode = $LASTEXITCODE
    if ($null -eq $ExitCode -or $ExitCode -ne 0) {
        throw "$Name failed with exit code $ExitCode."
    }
}

Write-Host "[1/5] Ruff lint" -ForegroundColor Cyan
Invoke-Check -Name "Ruff lint" -Arguments @("-m", "ruff", "check", "src", "tests", "scripts")
Write-Host "[2/5] Ruff format check" -ForegroundColor Cyan
Invoke-Check -Name "Ruff format check" -Arguments @("-m", "ruff", "format", "--check", "src", "tests", "scripts")
Write-Host "[3/5] mypy" -ForegroundColor Cyan
Invoke-Check -Name "mypy" -Arguments @("-m", "mypy", "src/video_text_app")
Write-Host "[4/5] pytest" -ForegroundColor Cyan
Invoke-Check -Name "pytest" -Arguments @("-m", "pytest", "-q")
Write-Host "[5/5] Deterministic local pipeline smoke" -ForegroundColor Cyan
Invoke-Check -Name "Deterministic local pipeline smoke" -Arguments @("scripts\smoke_core.py")

Write-Host ""
Write-Host "All verification checks passed." -ForegroundColor Green
