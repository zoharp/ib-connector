@echo off
color 0A
title IB Dashboard Backend
echo ========================================
echo Stopping old backend processes...
echo ========================================
taskkill /F /IM python.exe 2>nul
timeout /t 2 /nobreak
echo.
echo ========================================
echo Starting backend on port 8000...
echo ========================================
cd /d "C:\AI Projects\IB_Connector"
python -m uvicorn main:app --reload --port 8000
pause
