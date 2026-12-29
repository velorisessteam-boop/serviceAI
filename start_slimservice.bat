@echo off
setlocal
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Python\bin\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" --version >nul 2>nul
if errorlevel 1 (
  echo Python 3.10+ is required. Install it from python.org.
  pause
  exit /b 1
)
echo Open http://127.0.0.1:8766/client in your browser.
"%PY%" app.py --slimservice --port 8766 --open
pause
