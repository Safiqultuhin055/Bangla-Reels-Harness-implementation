<#
.SYNOPSIS
  Restores a pg_dump backup into the application database. DESTRUCTIVE: existing objects are replaced.
.EXAMPLE
  .\scripts\restore-database.ps1 -DumpFile .\backups\bangla_reels_20261205_120000.dump
#>
[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = "High")]
param([Parameter(Mandatory = $true)][string]$DumpFile, [string]$PgBin = "")
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path $DumpFile)) { throw "Dump file not found: $DumpFile" }
$line = Get-Content (Join-Path $RepoRoot "backend\.env") -Encoding UTF8 | Where-Object { $_ -match '^\s*DATABASE_URL\s*=' } | Select-Object -First 1
$url = ($line -split '=', 2)[1].Trim() -replace '^postgresql\+psycopg://', 'postgresql://'
if (-not $PgBin) {
    $c = Get-ChildItem "C:\Program Files\PostgreSQL" -Directory -ErrorAction SilentlyContinue |
        Sort-Object { [int]($_.Name -replace '\D', '') } -Descending | Select-Object -First 1
    if ($c) { $PgBin = Join-Path $c.FullName "bin" }
}
$PgRestore = Join-Path $PgBin "pg_restore.exe"
if (-not (Test-Path $PgRestore)) { throw "pg_restore.exe not found; pass -PgBin" }
if ($PSCmdlet.ShouldProcess($url -replace '://[^@]+@', '://***@', "Replace database contents with $DumpFile")) {
    Write-Host "Stop the backend before restoring." -ForegroundColor Yellow
    & $PgRestore --clean --if-exists --no-owner --dbname "$url" "$DumpFile"
    if ($LASTEXITCODE -ne 0) { throw "pg_restore reported errors" }
    Write-Host "Restore complete. Restore media\ separately if you backed it up." -ForegroundColor Green
}
