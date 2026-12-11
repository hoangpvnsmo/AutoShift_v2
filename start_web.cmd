@echo off
cd /d "%~dp0"
echo AutoShift Web - http://127.0.0.1:8000
python run_web.py
if errorlevel 1 pause
