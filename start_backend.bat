@echo off
cd /d "%~dp0"
"C:\Users\zohar\AppData\Roaming\Python\Python314\Scripts\uvicorn.exe" main:app --reload --port 8000
