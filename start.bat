@echo off
title IB Dashboard Launcher
cd /d "%~dp0"

echo.
echo  =============================================
echo   IB Dashboard -- Starting all services
echo  =============================================
echo.

REM ── Kill previous instances on all 3 ports ───
echo  [1/4] Stopping previous instances...

for /f "tokens=5" %%a in ('netstat -aon 2^>nul ^| findstr ":8000 "') do taskkill /F /PID %%a >nul 2>&1
for /f "tokens=5" %%a in ('netstat -aon 2^>nul ^| findstr ":5173 "') do taskkill /F /PID %%a >nul 2>&1
for /f "tokens=5" %%a in ('netstat -aon 2^>nul ^| findstr ":5000 "') do taskkill /F /PID %%a >nul 2>&1

timeout /t 1 /nobreak >nul

REM ── IB Gateway ───────────────────────────────
echo  [2/4] Starting IB Gateway (port 5000)...
start "IB Gateway" cmd /k "call "%~dp0_launch_gateway.bat""

timeout /t 3 /nobreak >nul

REM ── FastAPI Backend ───────────────────────────
echo  [3/4] Starting FastAPI backend (port 8000)...
start "IB Backend" cmd /k "cd /d "%~dp0" && python -m uvicorn main:app --reload --port 8000"

timeout /t 2 /nobreak >nul

REM ── React Frontend ────────────────────────────
echo  [4/4] Starting React frontend (port 5173)...
start "IB Frontend" cmd /k "cd /d "%~dp0" && npm run dev"

REM ── Open browser ──────────────────────────────
echo.
echo  Waiting for frontend to start...
timeout /t 6 /nobreak >nul
start "" "http://localhost:5173"

echo.
echo  =============================================
echo   All services launched:
echo    Gateway:  https://localhost:5000
echo    Backend:  http://localhost:8000
echo    Frontend: http://localhost:5173
echo  =============================================
echo.
echo  Log in at https://localhost:5000 to activate
echo  your IB session, then the dashboard loads.
echo.
pause
