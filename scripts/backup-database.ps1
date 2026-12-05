<#
.SYNOPSIS
  Backs up the application database (pg_dump custom format) and, optionally, the media folder.
.EXAMPLE
  .\scripts\backup-database.ps1                 # DB only  -> backups\bangla_reels_YYYYMMDD_HHmmss.dump
  .\scripts\backup-database.ps1 -IncludeMedia   # DB + media zip
#>
[CmdletBinding()]
param([string]$PgBin = "", [switch]$IncludeMedia)
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$EnvFile = Join-Path $RepoRoot "backend\.env"
if (-not (Test-Path $EnvFile)) { throw "backend\.env not found" }
$line = Get-Content $EnvFile -Encoding UTF8 | Where-Object { $_ -match '^\s*DATABASE_URL\s*=' } | Select-Object -First 1
if (-not $line) { throw "DATABASE_URL missing in backend\.env" }
$url = ($line -split '=', 2)[1].Trim() -replace '^postgresql\+psycopg://', 'postgresql://'

if (-not $PgBin) {
    $c = Get-ChildItem "C:\Program Files\PostgreSQL" -Directory -ErrorAction SilentlyContinue |
        Sort-Object { [int]($_.Name -replace '\D', '') } -Descending | Select-Object -First 1
    if ($c) { $PgBin = Join-Path $c.FullName "bin" }
}
$PgDump = Join-Path $PgBin "pg_dump.exe"
if (-not (Test-Path $PgDump)) { throw "pg_dump.exe not found; pass -PgBin" }

$BackupDir = Join-Path $RepoRoot "backups"
New-Item -ItemType Directory -Force $BackupDir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$dump = Join-Path $BackupDir "bangla_reels_$stamp.dump"
# Includes the 'langgraph' schema, so pending approvals are preserved too.
& $PgDump --format=custom --no-owner --file "$dump" "$url"
if ($LASTEXITCODE -ne 0) { throw "pg_dump failed" }
Write-Host "Database backup: $dump" -ForegroundColor Green

if ($IncludeMedia) {
    $zip = Join-Path $BackupDir "media_$stamp.zip"
    Compress-Archive -Path (Join-Path $RepoRoot "media\*") -DestinationPath $zip -CompressionLevel Optimal
    Write-Host "Media backup:    $zip" -ForegroundColor Green
}
