# =============================================================================
#  IB Dashboard - Deployment Builder
#
#  Produces a verified production build and ships it:
#    preflight -> tests -> vite build -> smoke test -> zip -> commit -> push
#
#  There is no cloud target: the IB Client Portal Gateway must run on the same
#  machine as the user's browser session, so "deploy" means a self-contained
#  package plus a pushed commit.
#
#  Usage:
#    .\deploy.ps1                      # full pipeline, prompts before pushing
#    .\deploy.ps1 -m "Fix delta calc"  # supply the commit message up front
#    .\deploy.ps1 -SkipTests           # build + package only, no tests
#    .\deploy.ps1 -NoPush              # build, test, package; never touch git remote
#    .\deploy.ps1 -NoZip               # skip packaging
#    .\deploy.ps1 -Force               # don't prompt before pushing (CI / unattended)
# =============================================================================

[CmdletBinding()]
param(
    [Alias("m")][string]$Message = "",
    [switch]$SkipTests,
    [switch]$NoPush,
    [switch]$NoZip,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
Set-Location $Root

$ZipName  = "ib-dashboard-deploy.zip"
$DbFile   = Join-Path $Root "ib_positions.db"
$DbBackup = Join-Path $env:TEMP "ib_positions.predeploy.db"

# ── helpers ──────────────────────────────────────────────────────────────────

function Write-Phase { param($n, $total, $msg)
    Write-Host ""
    Write-Host "=== [$n/$total] $msg ===" -ForegroundColor Cyan
}
function Write-Ok   { param($msg) Write-Host "    OK    $msg" -ForegroundColor Green }
function Write-Warn { param($msg) Write-Host "    WARN  $msg" -ForegroundColor Yellow }
function Fail       { param($msg) Write-Host "    FAIL  $msg" -ForegroundColor Red; Write-Host ""; exit 1 }

function Test-PortListening {
    param([int]$Port)
    return ($null -ne (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue))
}

function Wait-ForHttp {
    param([string]$Url, [int]$TimeoutSec = 30)
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        try {
            $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
            if ($r.StatusCode -eq 200) { return $r }
        } catch { Start-Sleep -Milliseconds 700 }
    }
    return $null
}

# Starts uvicorn on $Port and returns the Process, or $null on timeout.
function Start-TempBackend {
    param([int]$Port)
    $p = Start-Process python `
        -ArgumentList "-m", "uvicorn", "main:app", "--port", "$Port" `
        -WorkingDirectory $Root -PassThru -WindowStyle Hidden
    if (Wait-ForHttp -Url "http://localhost:$Port/health" -TimeoutSec 45) { return $p }
    if ($p -and -not $p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
    return $null
}

function Stop-TempBackend {
    param($Proc)
    if ($Proc -and -not $Proc.HasExited) {
        Stop-Process -Id $Proc.Id -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 500
    }
}

Write-Host ""
Write-Host "========================================" -ForegroundColor Cyan
Write-Host " IB DASHBOARD  -  BUILD AND DEPLOY" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

$total = 7

# ── [1/7] preflight ──────────────────────────────────────────────────────────

Write-Phase 1 $total "Preflight"

foreach ($tool in @("python", "node", "npm", "git")) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { Fail "$tool not found on PATH." }
}
foreach ($f in @("main.py", "App.jsx", "package.json", "requirements.txt", "init_db.py")) {
    if (-not (Test-Path $f)) { Fail "$f missing - run this from the repo root." }
}
Write-Ok "toolchain and repo layout"

if (-not (Test-Path ".gitignore")) { Fail ".gitignore missing - refusing to package (would ship node_modules and account data)." }
Write-Ok ".gitignore present"

# Hard stop: account data must never reach the remote.
$trackedDbs = @(git ls-files "*.db" "*.db.*" "*.bak")
if ($trackedDbs.Count -gt 0) {
    Write-Warn "these database files are tracked by git:"
    $trackedDbs | ForEach-Object { Write-Host "          $_" -ForegroundColor Yellow }
    Fail "SQLite files hold live position data. Run: git rm --cached <file>"
}
Write-Ok "no database files tracked"

python -c "import fastapi, uvicorn, httpx" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "    installing Python packages..." -ForegroundColor Gray
    python -m pip install -q -r requirements.txt
    if ($LASTEXITCODE -ne 0) { Fail "pip install failed." }
}
if (-not (Test-Path "node_modules")) {
    Write-Host "    installing npm packages..." -ForegroundColor Gray
    npm install --silent
    if ($LASTEXITCODE -ne 0) { Fail "npm install failed." }
}
Write-Ok "dependencies installed"

python -c "import main" 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    python -c "import main"
    Fail "main.py does not import cleanly."
}
Write-Ok "main.py imports cleanly"

# ── [2/7] tests ──────────────────────────────────────────────────────────────

Write-Phase 2 $total "Tests"

if ($SkipTests) {
    Write-Warn "skipped (-SkipTests) - you are shipping unverified code"
} else {
    # The API tests write a throwaway account into ib_positions.db. Back the real
    # database up first and restore it afterwards so a deploy never mutates live data.
    $dbSaved = $false
    if (Test-Path $DbFile) {
        Copy-Item $DbFile $DbBackup -Force
        $dbSaved = $true
        Write-Ok "backed up ib_positions.db"
    }

    $tempBackend = $null
    try {
        python init_db.py | Out-Null

        Write-Host "    running integration tests..." -ForegroundColor Gray
        python tests\test_integration.py
        if ($LASTEXITCODE -ne 0) { Fail "integration tests failed." }
        Write-Ok "integration tests passed"

        python -c "import requests" 2>$null
        if ($LASTEXITCODE -ne 0) {
            Write-Warn "'requests' not installed - skipping API tests (pip install -r requirements-dev.txt)"
        } else {
            if (Test-PortListening 8000) {
                Write-Ok "reusing the backend already on :8000"
            } else {
                Write-Host "    starting a temporary backend on :8000..." -ForegroundColor Gray
                $tempBackend = Start-TempBackend -Port 8000
                if (-not $tempBackend) { Fail "temporary backend never became healthy." }
            }
            python tests\test_api.py
            if ($LASTEXITCODE -ne 0) { Fail "API tests failed." }
            Write-Ok "API tests passed"
        }
    } finally {
        Stop-TempBackend $tempBackend
        if ($dbSaved) {
            Copy-Item $DbBackup $DbFile -Force
            Remove-Item $DbBackup -Force -ErrorAction SilentlyContinue
            Write-Ok "restored ib_positions.db"
        }
    }
}

# ── [3/7] build ──────────────────────────────────────────────────────────────

Write-Phase 3 $total "Frontend build"

if (Test-Path "web") { Remove-Item "web" -Recurse -Force }
npm run build
if ($LASTEXITCODE -ne 0) { Fail "vite build failed." }
if (-not (Test-Path "web\index.html")) { Fail "build produced no web\index.html." }

$bundleKb = [math]::Round((Get-ChildItem "web" -Recurse -File | Measure-Object -Property Length -Sum).Sum / 1KB, 1)
Write-Ok "built web/ ($bundleKb KB)"

# The production bundle must call /api relatively - an absolute localhost:8000
# URL would break the moment the package is opened from another host.
$jsFiles = Get-ChildItem "web\assets" -Filter "*.js" -ErrorAction SilentlyContinue
if ($jsFiles) {
    $leaked = $jsFiles | Where-Object { (Get-Content $_.FullName -Raw) -match "http://localhost:8000" }
    if ($leaked) { Fail "bundle hardcodes http://localhost:8000 - the API base did not fall back to /api." }
    Write-Ok "bundle uses a relative /api base"
}

# ── [4/7] smoke test ─────────────────────────────────────────────────────────

Write-Phase 4 $total "Smoke test (production bundle on :8010)"

$smoke = $null
try {
    $smoke = Start-TempBackend -Port 8010
    if (-not $smoke) { Fail "production backend did not start." }

    $health = Wait-ForHttp -Url "http://localhost:8010/health" -TimeoutSec 10
    if (-not $health) { Fail "/health did not return 200." }
    Write-Ok "/health -> 200"

    $index = Wait-ForHttp -Url "http://localhost:8010/" -TimeoutSec 10
    if (-not $index) { Fail "/ did not serve the built frontend (StaticFiles mount missing?)." }
    if ($index.Content -notmatch "<div id=`"root`">") { Fail "/ served something that is not the React shell." }
    Write-Ok "/ serves the React bundle ($($index.RawContentLength) bytes)"
} finally {
    Stop-TempBackend $smoke
}

# ── [5/7] package ────────────────────────────────────────────────────────────

Write-Phase 5 $total "Package"

if ($NoZip) {
    Write-Host "    skipped (-NoZip)" -ForegroundColor Gray
} else {
    # Self-contained: backend + built UI + the vendored IB Gateway distribution.
    # No node_modules, no source .jsx, no database.
    $payload = @(
        "main.py", "init_db.py", "requirements.txt",
        "_launch_gateway.bat", "run.bat", "run.ps1",
        "README.md", "DEPLOYMENT.md", "CHANGELOG.md",
        "web", "dist", "build", "root", "bin", "doc"
    ) | Where-Object { Test-Path $_ }

    if (Test-Path $ZipName) { Remove-Item $ZipName -Force }
    Compress-Archive -Path $payload -DestinationPath $ZipName -CompressionLevel Optimal
    $zipMb = [math]::Round((Get-Item $ZipName).Length / 1MB, 1)
    Write-Ok "$ZipName ($zipMb MB)"
}

# ── [6/7] commit ─────────────────────────────────────────────────────────────

Write-Phase 6 $total "Commit"

git add -A
git status --short

git diff --cached --quiet
$hasStaged = ($LASTEXITCODE -ne 0)

if (-not $hasStaged) {
    Write-Ok "nothing to commit - working tree already matches HEAD"
} else {
    if (-not $Message) {
        if ($Force) {
            $Message = "Deploy"
        } else {
            $Message = Read-Host "    Commit message [Deploy]"
            if (-not $Message) { $Message = "Deploy" }
        }
    }
    git commit -m $Message
    if ($LASTEXITCODE -ne 0) { Fail "git commit failed." }
    Write-Ok "committed: $Message"
}

# ── [7/7] push ───────────────────────────────────────────────────────────────

Write-Phase 7 $total "Push"

if ($NoPush) {
    Write-Host "    skipped (-NoPush) - commit stayed local" -ForegroundColor Gray
} else {
    $branch = (git rev-parse --abbrev-ref HEAD).Trim()
    $remote = (git remote get-url origin 2>$null)
    if (-not $remote) {
        Write-Warn "no 'origin' remote configured - nothing pushed"
    } else {
        $ahead = (git rev-list --count "origin/$branch..$branch" 2>$null)
        if (-not $ahead) { $ahead = "?" }
        Write-Host "    $branch -> $remote  ($ahead commit(s) ahead)" -ForegroundColor Gray

        $go = $true
        if (-not $Force) {
            $answer = Read-Host "    Push to the remote? [y/N]"
            $go = ($answer -eq "y" -or $answer -eq "Y")
        }

        if (-not $go) {
            Write-Host "    push cancelled - commit stayed local" -ForegroundColor Gray
        } else {
            git push origin $branch
            if ($LASTEXITCODE -ne 0) { Fail "git push failed." }
            Write-Ok "pushed $branch to origin"
        }
    }
}

Write-Host ""
Write-Host "========================================" -ForegroundColor Cyan
Write-Host " DEPLOY COMPLETE" -ForegroundColor Green
Write-Host "========================================" -ForegroundColor Cyan
if (-not $NoZip) {
    Write-Host "  Package:  $ZipName" -ForegroundColor Gray
    Write-Host "            unzip, then run.bat -Prod on the target machine" -ForegroundColor Gray
}
Write-Host "  Local:    .\run.ps1 -Prod   ->   http://localhost:8000" -ForegroundColor Gray
Write-Host ""
