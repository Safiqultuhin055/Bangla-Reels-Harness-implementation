<#
.SYNOPSIS
  Creates the PostgreSQL role and databases for Bangla Reels Harness and writes backend/.env.

.DESCRIPTION
  - Prompts (securely) for the PostgreSQL superuser password. It is never written to disk.
  - Creates/updates a dedicated login role (default: bangla_reels) with a freshly generated password.
  - Creates the application database and the test database (owned by that role) if missing.
  - Writes DATABASE_URL / TEST_DATABASE_URL (and a random JWT_SECRET if still a placeholder)
    into backend/.env, preserving every other key already present.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\scripts\setup-database.ps1
.EXAMPLE
  .\scripts\setup-database.ps1 -PgBin "C:\Program Files\PostgreSQL\18\bin" -Port 5432
#>
[CmdletBinding()]
param(
    [string]$PgBin = "",
    [string]$DbHost = "localhost",
    [int]$Port = 5432,
    [string]$SuperUser = "postgres",
    [string]$AppUser = "bangla_reels",
    [string]$DbName = "bangla_reels",
    [string]$TestDbName = "bangla_reels_test"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$EnvFile = Join-Path $RepoRoot "backend\.env"
$EnvExample = Join-Path $RepoRoot "backend\.env.example"

foreach ($name in @($AppUser, $DbName, $TestDbName)) {
    if ($name -notmatch '^[a-z_][a-z0-9_]{0,62}$') { throw "Invalid PostgreSQL identifier: '$name'" }
}

# ---- locate psql.exe -------------------------------------------------------
if (-not $PgBin) {
    $cmd = Get-Command psql.exe -ErrorAction SilentlyContinue
    if ($cmd) {
        $PgBin = Split-Path $cmd.Source
    } else {
        $candidate = Get-ChildItem "C:\Program Files\PostgreSQL" -Directory -ErrorAction SilentlyContinue |
            Sort-Object { [int]($_.Name -replace '\D', '') } -Descending | Select-Object -First 1
        if ($candidate) { $PgBin = Join-Path $candidate.FullName "bin" }
    }
}
$Psql = Join-Path $PgBin "psql.exe"
if (-not (Test-Path $Psql)) {
    throw "psql.exe not found. Re-run with -PgBin 'C:\Program Files\PostgreSQL\<version>\bin'"
}
Write-Host "Using psql: $Psql"

function New-RandomSecret([int]$Length) {
    $chars = [char[]]'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789'
    $bytes = New-Object byte[] $Length
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($bytes)
    $rng.Dispose()
    return -join ($bytes | ForEach-Object { $chars[$_ % $chars.Length] })
}

function Invoke-Psql([string]$Sql, [string]$Database = "postgres") {
    # stdout captured; stderr goes straight to the console (avoids PS 5.1 NativeCommandError quirks)
    $out = $Sql | & $Psql -h $DbHost -p $Port -U $SuperUser -d $Database -v ON_ERROR_STOP=1 -q -t -A -w
    if ($LASTEXITCODE -ne 0) { throw "psql failed (exit $LASTEXITCODE) while running: $Sql" }
    return ($out | Out-String).Trim()
}

# ---- superuser password (memory only) --------------------------------------
$secure = Read-Host "Password for PostgreSQL superuser '$SuperUser'" -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try { $env:PGPASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }

try {
    $version = Invoke-Psql "SELECT version();"
    Write-Host "Connected: $version"

    $appPassword = New-RandomSecret 32   # alphanumeric only -> safe inside SQL literal and URL

    $roleExists = Invoke-Psql "SELECT 1 FROM pg_roles WHERE rolname = '$AppUser';"
    if ($roleExists -eq "1") {
        Invoke-Psql "ALTER ROLE $AppUser WITH LOGIN PASSWORD '$appPassword';" | Out-Null
        Write-Host "Role '$AppUser' existed - password rotated."
    } else {
        Invoke-Psql "CREATE ROLE $AppUser WITH LOGIN PASSWORD '$appPassword';" | Out-Null
        Write-Host "Role '$AppUser' created."
    }

    foreach ($db in @($DbName, $TestDbName)) {
        $dbExists = Invoke-Psql "SELECT 1 FROM pg_database WHERE datname = '$db';"
        if ($dbExists -eq "1") {
            Write-Host "Database '$db' already exists - left untouched."
        } else {
            Invoke-Psql "CREATE DATABASE $db OWNER $AppUser ENCODING 'UTF8' TEMPLATE template0;" | Out-Null
            Write-Host "Database '$db' created."
        }
        Invoke-Psql "GRANT ALL PRIVILEGES ON DATABASE $db TO $AppUser;" | Out-Null
    }
}
finally {
    Remove-Item Env:\PGPASSWORD -ErrorAction SilentlyContinue
}

# ---- write backend/.env ------------------------------------------------------
$source = if (Test-Path $EnvFile) { $EnvFile } elseif (Test-Path $EnvExample) { $EnvExample } else { $null }
$lines = if ($source) { [System.Collections.ArrayList]@(Get-Content $source -Encoding UTF8) } else { [System.Collections.ArrayList]@() }

function Set-EnvLine([string]$Key, [string]$Value, [switch]$OnlyIfPlaceholder) {
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match "^\s*$Key\s*=") {
            if ($OnlyIfPlaceholder -and ($lines[$i] -notmatch 'CHANGE_ME') -and ($lines[$i] -notmatch "^\s*$Key\s*=\s*$")) { return }
            $lines[$i] = "$Key=$Value"
            return
        }
    }
    [void]$lines.Add("$Key=$Value")
}

Set-EnvLine "DATABASE_URL" "postgresql+psycopg://${AppUser}:${appPassword}@${DbHost}:${Port}/${DbName}"
Set-EnvLine "TEST_DATABASE_URL" "postgresql+psycopg://${AppUser}:${appPassword}@${DbHost}:${Port}/${TestDbName}"
Set-EnvLine "JWT_SECRET" (New-RandomSecret 64) -OnlyIfPlaceholder

[System.IO.File]::WriteAllLines($EnvFile, [string[]]$lines, (New-Object System.Text.UTF8Encoding $false))
Write-Host ""
Write-Host "backend/.env updated (DATABASE_URL, TEST_DATABASE_URL, JWT_SECRET)." -ForegroundColor Green
Write-Host "Next: cd backend; .\.venv\Scripts\alembic.exe upgrade head" -ForegroundColor Green
