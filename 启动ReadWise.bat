@echo off
cd /d "%~dp0"
title ReadWise
echo Starting ReadWise at http://127.0.0.1:8137
echo (close this window to stop the server)
echo.
start "" cmd /c "timeout /t 4 >nul && start "" http://127.0.0.1:8137"
where python >nul 2>nul
if %errorlevel%==0 (
    python run.py --port 8137
) else (
    py run.py --port 8137
)
echo.
echo Server stopped. Press any key to close.
pause >nul
