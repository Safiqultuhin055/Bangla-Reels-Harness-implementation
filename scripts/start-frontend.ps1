<#
.SYNOPSIS
  Installs frontend dependencies (first run) and starts the Vite dev server on http://localhost:5173.
  API calls are proxied to the backend at http://127.0.0.1:8000.
#>
$ErrorActionPreference = "Stop"
$Frontend = Join-Path (Split-Path -Parent $PSScriptRoot) "frontend"
Set-Location $Frontend
if (-not (Test-Path "node_modules")) { npm install }
npm run dev
