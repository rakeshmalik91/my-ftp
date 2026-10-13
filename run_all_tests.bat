@echo off
rem Run every test in this repository: the Python tests for serve.py and a
rem local server, and the client tests for the static JavaScript.
cd /d %~dp0

where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found. Install it from https://www.python.org/downloads/
    pause
    exit /b 1
)

python test\run_tests.py %*
if errorlevel 1 (
    echo.
    echo TESTS FAILED
    pause
    exit /b 1
)

echo.
echo ALL TESTS PASSED
pause
