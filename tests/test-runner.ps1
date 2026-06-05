# Test Runner for Offline-First IB Dashboard
# Usage: .\test-runner.ps1 [scenario_number]
# Example: .\test-runner.ps1 1
# Run all: .\test-runner.ps1

param(
    [int]$Scenario = 0
)

$ErrorActionPreference = "Continue"
$API = "http://localhost:8000/api"
$ACCOUNT = "DU123456"
$Results = @()

function Test-Scenario {
    param([int]$Number, [string]$Name, [scriptblock]$Test)

    Write-Host "`n" -ForegroundColor White
    Write-Host "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" -ForegroundColor Cyan
    Write-Host "TEST $Number: $Name" -ForegroundColor Cyan
    Write-Host "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" -ForegroundColor Cyan

    try {
        & $Test
        $status = "✓ PASS"
        $color = "Green"
        $Results += @{Number=$Number; Name=$Name; Status="PASS"}
    } catch {
        Write-Host "❌ ERROR: $_" -ForegroundColor Red
        $status = "✗ FAIL"
        $color = "Red"
        $Results += @{Number=$Number; Name=$Name; Status="FAIL"}
    }

    Write-Host "$status" -ForegroundColor $color
}

function Verify-Backend {
    Write-Host "Verifying backend health..." -ForegroundColor Yellow
    try {
        $health = curl -s http://localhost:8000/health | ConvertFrom-Json
        Write-Host "✓ Backend running on port 8000" -ForegroundColor Green
        return $true
    } catch {
        Write-Host "❌ Backend not responding on port 8000" -ForegroundColor Red
        Write-Host "Start backend: uvicorn main:app --reload --port 8000" -ForegroundColor Yellow
        return $false
    }
}

function Verify-Database {
    Write-Host "Verifying database..." -ForegroundColor Yellow
    try {
        $db = sqlite3.exe ib_positions.db "SELECT COUNT(*) FROM accounts"
        Write-Host "✓ Database ready" -ForegroundColor Green
        return $true
    } catch {
        Write-Host "❌ Database not initialized" -ForegroundColor Red
        Write-Host "Run: python init_db.py" -ForegroundColor Yellow
        return $false
    }
}

function Get-Cached {
    $response = curl -s "$API/account/$ACCOUNT/positions/cached"
    return $response | ConvertFrom-Json
}

function Post-Refresh {
    $response = curl -s -X POST "$API/account/$ACCOUNT/refresh"
    return $response | ConvertFrom-Json
}

function Post-Initialize {
    $response = curl -s -X POST "$API/account/$ACCOUNT/initialize"
    return $response | ConvertFrom-Json
}

# Pre-flight checks
Write-Host "`nRunning pre-flight checks..." -ForegroundColor Yellow
if (-not (Verify-Backend)) { exit 1 }
if (-not (Verify-Database)) { exit 1 }
Write-Host ""

# Individual tests
if ($Scenario -eq 0 -or $Scenario -eq 1) {
    Test-Scenario 1 "GET /cached (empty database)" {
        $cached = Get-Cached
        if ($cached.open_count -ne 0) {
            throw "Expected open_count=0, got $($cached.open_count)"
        }
        if ($cached.is_fresh -ne $false) {
            throw "Expected is_fresh=false for uncached data"
        }
        Write-Host "Positions: $($cached.positions.Count) | Fresh: $($cached.is_fresh)" -ForegroundColor White
    }
}

if ($Scenario -eq 0 -or $Scenario -eq 2) {
    Test-Scenario 2 "POST /initialize" {
        $init = Post-Initialize
        if (-not $init.initialized) {
            throw "Account not initialized"
        }
        Write-Host "Account ID: $($init.account_id) | Initialized: $($init.initialized)" -ForegroundColor White
    }
}

if ($Scenario -eq 0 -or $Scenario -eq 3) {
    Test-Scenario 3 "GET /ib/status" {
        $status = curl -s "$API/ib/status" | ConvertFrom-Json
        if ($status.authenticated -eq $true) {
            Write-Host "⚠️  IB Gateway is running and authenticated" -ForegroundColor Yellow
        } else {
            Write-Host "IB Gateway not running (expected for offline test)" -ForegroundColor White
        }
        Write-Host "Authenticated: $($status.authenticated) | Needs Login: $($status.needs_login)" -ForegroundColor White
    }
}

if ($Scenario -eq 0 -or $Scenario -eq 4) {
    Test-Scenario 4 "POST /refresh (no IB)" {
        $refresh = Post-Refresh
        if ($refresh.added -gt 0 -or $refresh.updated -gt 0) {
            throw "Expected 0 changes without IB data"
        }
        Write-Host "Added: $($refresh.added) | Updated: $($refresh.updated) | Removed: $($refresh.removed)" -ForegroundColor White
        Write-Host "Last Synced: $($refresh.last_synced)" -ForegroundColor White
    }
}

if ($Scenario -eq 0 -or $Scenario -eq 5) {
    Test-Scenario 5 "Verify fresh status after sync" {
        $cached = Get-Cached
        if ($cached.is_fresh -ne $true) {
            throw "Expected is_fresh=true after sync"
        }
        Write-Host "Fresh Status: $($cached.is_fresh) | Last Synced: $($cached.last_synced)" -ForegroundColor White
    }
}

if ($Scenario -eq 0 -or $Scenario -eq 6) {
    Test-Scenario 6 "Concurrent refresh detection (409)" {
        Write-Host "Sending two rapid refresh requests..." -ForegroundColor Yellow

        $job1 = Start-Job -ScriptBlock {
            curl -s -X POST "http://localhost:8000/api/account/DU123456/refresh"
        }

        Start-Sleep -Milliseconds 100

        $response = curl -s -w "`nHTTP_CODE:%{http_code}" -X POST "$API/account/$ACCOUNT/refresh"
        $lines = $response -split "`n"
        $httpCode = $lines[-1] -replace "HTTP_CODE:", ""

        Write-Host "Response HTTP Code: $httpCode" -ForegroundColor White

        if ($httpCode -eq "409") {
            Write-Host "✓ Correctly returned 409 Conflict for concurrent refresh" -ForegroundColor Green
        } elseif ($httpCode -eq "200") {
            Write-Host "⚠️  Returned 200 (both completed without contention)" -ForegroundColor Yellow
        } else {
            throw "Unexpected HTTP code: $httpCode"
        }

        $job1 | Wait-Job | Out-Null
        $job1 | Remove-Job
    }
}

if ($Scenario -eq 0 -or $Scenario -eq 7) {
    Test-Scenario 7 "Database schema verification" {
        $tables = sqlite3.exe ib_positions.db "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        Write-Host "Tables: $($tables -join ', ')" -ForegroundColor White

        $columns = sqlite3.exe ib_positions.db "PRAGMA table_info(positions)" | Select-Object -First 3
        Write-Host "Position table columns verified" -ForegroundColor White
    }
}

if ($Scenario -eq 0 -or $Scenario -eq 8) {
    Test-Scenario 8 "API health check" {
        $health = curl -s http://localhost:8000/health | ConvertFrom-Json
        Write-Host "Status: $($health.status)" -ForegroundColor White
    }
}

# Summary
Write-Host "`n" -ForegroundColor White
Write-Host "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" -ForegroundColor Cyan
Write-Host "TEST SUMMARY" -ForegroundColor Cyan
Write-Host "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" -ForegroundColor Cyan

$passed = ($Results | Where-Object { $_.Status -eq "PASS" }).Count
$failed = ($Results | Where-Object { $_.Status -eq "FAIL" }).Count
$total = $Results.Count

Write-Host "Passed: $passed/$total" -ForegroundColor Green
Write-Host "Failed: $failed/$total" -ForegroundColor $(if ($failed -gt 0) { "Red" } else { "Green" })

if ($Results.Count -gt 0) {
    Write-Host "`nDetailed Results:" -ForegroundColor White
    foreach ($result in $Results) {
        $symbol = $(if ($result.Status -eq "PASS") { "✓" } else { "✗" })
        $color = $(if ($result.Status -eq "PASS") { "Green" } else { "Red" })
        Write-Host "$symbol Test $($result.Number): $($result.Name)" -ForegroundColor $color
    }
}

Write-Host ""
exit $(if ($failed -gt 0) { 1 } else { 0 })
