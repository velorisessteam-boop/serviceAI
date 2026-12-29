@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
  py -3 app.py --dashboard
  if not errorlevel 1 goto done
  echo Python Launcher could not start Python. Trying python from PATH.
)
python app.py --dashboard
:done
pause
