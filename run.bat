@echo off
REM ============================================================
REM  IB Dashboard - Development Runner
REM
REM    run.bat                 full stack + browser
REM    run.bat -NoGateway      backend + frontend only
REM    run.bat -Prod           build frontend, serve all on :8000
REM    run.bat -NoBrowser      don't open a browser tab
REM
REM  All logic lives in run.ps1; this is just a double-click shim.
REM ============================================================
title IB Dashboard Launcher
cd /d "%~dp0"

powershell -ExecutionPolicy Bypass -NoProfile -File "%~dp0run.ps1" %*

if errorlevel 1 (
    echo.
    echo  Startup FAILED - see the message above.
    pause
    exit /b 1
)

pause
