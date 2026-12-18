# =============================================================================
#  IB Dashboard - Development Runner
#
#  Starts the full stack: IB Gateway (:5000), FastAPI backend (:8000),
#  Vite frontend (:5173). Each service gets its own window so logs stay readable.
#
#  Usage:
#    .\run.ps1                 # full stack, opens the browser
#    .\run.ps1 -NoGateway      # backend + frontend only (gateway started separately)
#    .\run.ps1 -Prod           # build the frontend, serve everything from :8000
#                              # (from the deploy zip: uses the shipped web/, no Node needed)
#    .\run.ps1 -NoBrowser      # don't open a browser tab
#    .\run.ps1 -SkipInstall    # skip the dependency check
# =============================================================================

[CmdletBinding()]
param(
    [switch]$NoGateway,
    [switch]$NoBrowser,
    [switch]$Prod,
    [switch]$SkipInstall
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
Set-Location $Root

# ── helpers ──────────────────────────────────────────────────────────────────

function Write-Step { param($n, $total, $msg) Write-Host "  [$n/$total] $msg" -ForegroundColor Cyan }
function Write-Ok   { param($msg) Write-Host "        OK  $msg" -ForegroundColor Green }
function Write-Warn { param($msg) Write-Host "      WARN  $msg" -ForegroundColor Yellow }
function Write-Err  { param($msg) Write-Host "     ERROR  $msg" -ForegroundColor Red }

function Test-PortListening {
    param([int]$Port)
    $c = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    return ($null -ne $c)
}

function Stop-Port {
    param([int]$Port, [string]$Label)
    $conns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if (-not $conns) { return $false }
    # NOTE: $pid is a PowerShell automatic variable - never use it as a loop var.
    foreach ($procId in ($conns | Select-Object -ExpandProperty OwningProcess -Unique)) {
        try {
            Stop-Process -Id $procId -Force -ErrorAction Stop
            Write-Ok "stopped $Label (pid $procId) on :$Port"
        } catch {
            Write-Warn "could not stop pid $procId on :$Port - $($_.Exception.Message)"
        }
    }
    Start-Sleep -Milliseconds 700
    return $true
}

function Wait-ForHttp {
    param([string]$Url, [int]$TimeoutSec = 30, [string]$Label = "service")
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        try {
            $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
            if ($r.StatusCode -eq 200) { return $true }
        } catch {
            Start-Sleep -Milliseconds 800
        }
    }
    Write-Warn "$Label did not answer at $Url within ${TimeoutSec}s (check its window)"
    return $false
}

# ── banner ───────────────────────────────────────────────────────────────────

# Packaged mode: running from ib-dashboard-deploy.zip, which ships the pre-built
# web/ but no App.jsx, package.json or node_modules. There is nothing to build,
# so Node is not required.
$Packaged = (-not (Test-Path "App.jsx")) -and (Test-Path "web\index.html")
if ($Packaged) { $Prod = $true }

$mode = "DEV"
if ($Prod)     { $mode = "PROD" }
if ($Packaged) { $mode = "PROD (packaged)" }

Write-Host ""
Write-Host "  =============================================" -ForegroundColor Cyan
Write-Host "   IB Dashboard  -  $mode" -ForegroundColor Cyan
Write-Host "  =============================================" -ForegroundColor Cyan
Write-Host ""

$total = 6

# ── [1/6] preflight ──────────────────────────────────────────────────────────

Write-Step 1 $total "Preflight"

$tools = @("python", "node", "npm")
if ($Packaged) { $tools = @("python") }
foreach ($tool in $tools) {
    $cmd = Get-Command $tool -ErrorAction SilentlyContinue
    if (-not $cmd) { Write-Err "$tool not found on PATH."; exit 1 }
}
if ($Packaged) {
    Write-Ok "python $(python --version 2>&1) (packaged build - node not needed)"
} else {
    Write-Ok "python $(python --version 2>&1) / node $(node --version)"
}

if (-not (Test-Path "main.py"))  { Write-Err "main.py not found - run this from the repo root."; exit 1 }
if (-not $Packaged -and -not (Test-Path "App.jsx")) {
    Write-Err "App.jsx not found - run this from the repo root."; exit 1
}

# ── [2/6] dependencies ───────────────────────────────────────────────────────

Write-Step 2 $total "Dependencies"

if ($SkipInstall) {
    Write-Host "        skipped (-SkipInstall)" -ForegroundColor Gray
} else {
    python -c "import fastapi, uvicorn, httpx" 2>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "        installing Python packages..." -ForegroundColor Gray
        python -m pip install -q -r requirements.txt
        if ($LASTEXITCODE -ne 0) { Write-Err "pip install failed."; exit 1 }
    }
    Write-Ok "python packages"

    if ($Packaged) {
        Write-Host "        npm packages not needed (packaged build)" -ForegroundColor Gray
    } elseif (-not (Test-Path "node_modules")) {
        Write-Host "        installing npm packages (first run, this takes a minute)..." -ForegroundColor Gray
        npm install --silent
        if ($LASTEXITCODE -ne 0) { Write-Err "npm install failed."; exit 1 }
        Write-Ok "npm packages"
    } else {
        Write-Ok "npm packages"
    }
}

# ── [3/6] database ───────────────────────────────────────────────────────────

Write-Step 3 $total "Database"

python init_db.py | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Err "init_db.py failed."; exit 1 }
Write-Ok "ib_positions.db schema ready (idempotent)"

# ── [4/6] stop previous instances ────────────────────────────────────────────

Write-Step 4 $total "Stopping previous instances"

$stopped = $false
if (Stop-Port 8000 "backend")  { $stopped = $true }
if (Stop-Port 5173 "frontend") { $stopped = $true }
if (-not $stopped) { Write-Host "        nothing was running" -ForegroundColor Gray }

# The gateway is deliberately NOT killed: it holds a live IB session that costs
# a manual browser login to re-establish. Use .\restart-gateway.bat to cycle it.

# ── [5/6] start services ─────────────────────────────────────────────────────

Write-Step 5 $total "Starting services"

# IB Gateway (optional here - the backend starts without it; Refresh needs it)
if ($NoGateway) {
    Write-Host "        gateway skipped (-NoGateway)" -ForegroundColor Gray
} elseif (Test-PortListening 5000) {
    Write-Ok "gateway already listening on :5000 - reusing the live session"
} else {
    if (-not (Test-Path "_launch_gateway.bat")) {
        Write-Warn "_launch_gateway.bat missing - skipping gateway"
    } else {
        Start-Process cmd -ArgumentList '/k', "cd /d `"$Root`" && _launch_gateway.bat"
        Write-Ok "gateway starting on https://localhost:5000"
        Start-Sleep -Seconds 3
    }
}

if ($Prod) {
    # Production: build the bundle into web/, then FastAPI serves it on :8000.
    if ($Packaged) {
        Write-Ok "using pre-built frontend in web/"
    } else {
        Write-Host "        building frontend (vite)..." -ForegroundColor Gray
        npm run build
        if ($LASTEXITCODE -ne 0) { Write-Err "vite build failed."; exit 1 }
        Write-Ok "frontend built to web/"
    }

    Start-Process cmd -ArgumentList '/k', "cd /d `"$Root`" && python -m uvicorn main:app --port 8000"
    Write-Ok "backend + UI starting on http://localhost:8000"
    $appUrl = "http://localhost:8000"
} else {
    Start-Process cmd -ArgumentList '/k', "cd /d `"$Root`" && python -m uvicorn main:app --reload --port 8000"
    Write-Ok "backend starting on http://localhost:8000"
    Start-Sleep -Seconds 2

    Start-Process cmd -ArgumentList '/k', "cd /d `"$Root`" && npm run dev"
    Write-Ok "frontend starting on http://localhost:5173"
    $appUrl = "http://localhost:5173"
}

# ── [6/6] health check ───────────────────────────────────────────────────────

Write-Step 6 $total "Health check"

if (Wait-ForHttp -Url "http://localhost:8000/health" -TimeoutSec 40 -Label "backend") {
    Write-Ok "backend healthy"
}

if (-not $Prod) {
    Wait-ForHttp -Url $appUrl -TimeoutSec 40 -Label "frontend" | Out-Null
}

if (Test-PortListening 5000) {
    Write-Ok "gateway up - log in at https://localhost:5000 if the dashboard shows 'not authenticated'"
} else {
    Write-Warn "gateway is not up - the dashboard shows cached data from SQLite; Refresh needs it"
}

if (-not $NoBrowser) { Start-Process $appUrl }

Write-Host ""
Write-Host "  =============================================" -ForegroundColor Cyan
Write-Host "   Running" -ForegroundColor Green
Write-Host "    Gateway:  https://localhost:5000   (IB login)" -ForegroundColor Gray
if ($Prod) {
    Write-Host "    App:      http://localhost:8000    (API + UI)" -ForegroundColor Gray
} else {
    Write-Host "    Backend:  http://localhost:8000" -ForegroundColor Gray
    Write-Host "    Frontend: $appUrl" -ForegroundColor Gray
}
Write-Host "  =============================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "   Close the three service windows to stop, or re-run this script." -ForegroundColor Gray
Write-Host ""
