@echo off
rem Start the my-ftp system tray app (needs PySide6 or another Qt binding).
cd /d %~dp0

where pythonw.exe >nul 2>nul
if errorlevel 1 (
    echo Python was not found. Install it from https://www.python.org/downloads/
    pause
    exit /b 1
)

python -c "import PySide6" >nul 2>nul
if errorlevel 1 (
    echo PySide6 is required for the tray app.
    echo     pip install -r requirements.txt
    pause
    exit /b 1
)

set "PYW=%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe"
if not exist "%PYW%" set "PYW=pythonw.exe"

start "" "%PYW%" "%~dp0tray.pyw" %*
exit /b 0
