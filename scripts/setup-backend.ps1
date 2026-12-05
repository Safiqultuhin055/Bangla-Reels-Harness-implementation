<#
.SYNOPSIS
  Creates the backend virtual environment, installs dependencies and applies database migrations.
.PARAMETER WithTTS
  Also install the optional local Bangla TTS stack (CPU PyTorch + transformers, ~1 GB download).
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\scripts\setup-backend.ps1 -WithTTS
#>
[CmdletBinding()]
param(
    [switch]$WithTTS,
    [string]$Python = ""
)
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $RepoRoot "backend"
Set-Location $Backend

if (-not $Python) {
    foreach ($v in @("3.13", "3.12", "3.14")) {
        & py "-$v" -c "import sys" 2>$null
        if ($LASTEXITCODE -eq 0) { $Python = "py -$v"; break }
    }
    if (-not $Python) { throw "Python 3.12+ not found. Install it from https://www.python.org/downloads/windows/" }
}
Write-Host "Using $Python"

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Invoke-Expression "$Python -m venv .venv"
}
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
if ($WithTTS) {
    & .\.venv\Scripts\python.exe -m pip install -r requirements-tts.txt
    if ($LASTEXITCODE -ne 0) { throw "TTS dependency install failed" }
}

if (-not (Test-Path ".env")) {
    Write-Warning "backend\.env not found. Run scripts\setup-database.ps1 first (it creates .env), then re-run this script."
    exit 1
}
& .\.venv\Scripts\alembic.exe upgrade head
if ($LASTEXITCODE -ne 0) { throw "Database migration failed - check DATABASE_URL in backend\.env" }
Write-Host ""
Write-Host "Backend ready. Create your admin user:" -ForegroundColor Green
Write-Host "  cd backend; .\.venv\Scripts\python.exe -m app.cli create-user --email you@example.com --role admin" -ForegroundColor Green
