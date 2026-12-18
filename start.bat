@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
    set "PY=%~dp0.venv\Scripts\python.exe"
) else (
    set "PY=python"
)

echo Starting Screen Time Tracker API on http://127.0.0.1:8765 ...
start "Screen Time API" "%PY%" -m uvicorn server.app:app --host 127.0.0.1 --port 8765

echo Starting Windows foreground tracker daemon ...
start "Screen Time Daemon" "%PY%" tracker\daemon.py

REM Optional system tray helper (uncomment to launch alongside daemon)
REM start "Screen Time Tray" "%PY%" tracker\tray.py

echo.
echo Dashboard: http://127.0.0.1:8765
echo Close the spawned terminal windows to stop tracking.
endlocal
