@echo off
rem Start the my-ftp tray app (tray.pyw) detached. Its Preferences window
rem chooses the served folders (default D:\Downloads); see tray.sh on
rem Linux/macOS.
cd /d %~dp0

where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found. Install it from https://www.python.org/downloads/
    pause
    exit /b 1
)

set "PYW=%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe"
if not exist "%PYW%" set "PYW=pythonw.exe"

start "" "%PYW%" "%~dp0tray.pyw" %*
exit /b 0
