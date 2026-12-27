@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (set "PY=python") else (set "PY=py -3")
echo Demo: open http://127.0.0.1:8765/client in your browser.
%PY% app.py --demo
pause
