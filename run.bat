@echo off
rem Serve D:\Downloads over the local network with in-browser media previews.
cd /d %~dp0

where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found. Install it from https://www.python.org/downloads/
    pause
    exit /b 1
)

python "%~dp0scripts\serve.py" "D:\Downloads" %*
pause
