@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  set "PY=python"
) else (
  set "PY=py -3"
)
%PY% -c "import sys; assert sys.version_info >= (3,10), 'Python 3.10+ required'"
if errorlevel 1 (
  echo Install Python 3.10 or newer from python.org.
  pause
  exit /b 1
)
if not exist ".env" copy ".env.example" ".env" >nul
%PY% app.py --check
if errorlevel 1 (pause & exit /b 1)
echo Ready. Start demo_windows.bat to try without API keys.
pause
