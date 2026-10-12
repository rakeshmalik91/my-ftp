@echo off
rem Serve D:\Downloads over the local network with in-browser media previews.
cd /d %~dp0scripts

where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found. Install it from https://www.python.org/downloads/
    pause
    exit /b 1
)

set "PYW=%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe"
if not exist "%PYW%" set "PYW=pythonw.exe"

start "" "%PYW%" "%~dp0scripts\serve.py" "D:\Downloads" %*
exit /b 0
