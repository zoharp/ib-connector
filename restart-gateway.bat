@echo off
for /f "tokens=5" %%a in ('netstat -aon 2^>nul ^| findstr ":5000 "') do taskkill /F /PID %%a >nul 2>&1
timeout /t 1 /nobreak >nul
call _launch_gateway.bat
