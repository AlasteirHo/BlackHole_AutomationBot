@echo off
title Black Hole Bot
cd /d "%~dp0"
rem Same environment VS Code uses (.venv); created on first run.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup_venv.ps1" || goto failed
set "PY=%~dp0.venv\Scripts\python.exe"
set "BLACKHOLE_BOT_AUTORESTART=1"
:run
"%PY%" -u blackhole_bot.py %*
if "%errorlevel%"=="3" goto run
echo.
echo Bot stopped. Press any key to close this window.
pause >nul
exit /b
:failed
echo.
echo Could not set up the Python environment. Press any key to close this window.
pause >nul
