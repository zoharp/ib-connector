# Test runner - runs the Python suites from the repo root.
#
#   .\tests\test-runner.ps1          # integration tests, then API tests if a backend is on :8000
#   .\tests\test-runner.ps1 4        # API test #4 only
#
# The integration suite needs no server and no IB Gateway. The API suite needs a
# backend on :8000 and writes a throwaway DU123456 account into the
# ib_positions.db that backend uses - deploy.ps1 backs the DB up around it.

param(
    [int]$Scenario = 0
)

$Root = Split-Path $PSScriptRoot -Parent
Set-Location $Root
$failed = $false

if ($Scenario -eq 0) {
    Write-Host "== Integration tests (no server needed) ==" -ForegroundColor Cyan
    python tests\test_integration.py
    if ($LASTEXITCODE -ne 0) { $failed = $true }
}

$backendUp = $null -ne (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue)
if ($backendUp) {
    Write-Host "== API tests (backend on :8000) ==" -ForegroundColor Cyan
    if ($Scenario -gt 0) { python tests\test_api.py $Scenario } else { python tests\test_api.py }
    if ($LASTEXITCODE -ne 0) { $failed = $true }
} else {
    Write-Host "Skipping API tests - nothing listening on :8000 (start it with .\run.bat)." -ForegroundColor Yellow
    if ($Scenario -gt 0) { $failed = $true }
}

if ($failed) { exit 1 } else { exit 0 }
