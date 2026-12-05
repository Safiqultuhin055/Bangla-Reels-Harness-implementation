<#
.SYNOPSIS
  Starts the FastAPI backend (http://127.0.0.1:8000, API docs at /docs).
.PARAMETER Reload
  Auto-reload on code changes (development).
#>
[CmdletBinding()]
param([switch]$Reload, [int]$Port = 8000, [string]$BindHost = "127.0.0.1")
$ErrorActionPreference = "Stop"
$Backend = Join-Path (Split-Path -Parent $PSScriptRoot) "backend"
Set-Location $Backend
if (-not (Test-Path ".venv\Scripts\uvicorn.exe")) { throw "Run scripts\setup-backend.ps1 first" }
$uvArgs = @("app.main:app", "--host", $BindHost, "--port", "$Port")
if ($Reload) { $uvArgs += "--reload" }
& .\.venv\Scripts\uvicorn.exe @uvArgs
