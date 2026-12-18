@echo off
REM ============================================================
REM  IB Dashboard - Deployment Builder
REM
REM    deploy.bat                       full pipeline (prompts before push)
REM    deploy.bat -m "Fix delta calc"   supply the commit message
REM    deploy.bat -NoPush               build + test + package only
REM    deploy.bat -SkipTests            skip the test phase
REM
REM  All logic lives in deploy.ps1; this is just a double-click shim.
REM ============================================================
title IB Dashboard Deploy
cd /d "%~dp0"

powershell -ExecutionPolicy Bypass -NoProfile -File "%~dp0deploy.ps1" %*

if errorlevel 1 (
    echo.
    echo  Deploy FAILED - see the message above. Nothing was pushed.
    pause
    exit /b 1
)

pause
