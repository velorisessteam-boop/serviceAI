@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (set "PY=python") else (set "PY=py -3")
echo Dashboard: open http://127.0.0.1:8765 in your browser.
%PY% app.py --dashboard
pause
