@echo off
rem Stop every running my-ftp server (serve.py) and tray app (tray.pyw).
set PORT=%1
if "%PORT%"=="" set PORT=8999

echo Looking for running my-ftp processes...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$procs = Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and ($_.CommandLine -like '*serve.py*' -or $_.CommandLine -like '*tray.pyw*') }; if (-not $procs) { Write-Output 'No running server or tray app found.' } else { foreach ($p in $procs) { Write-Output ('pid=' + $p.ProcessId + ' :: ' + $p.CommandLine); try { Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop; Write-Output ('  stopped pid ' + $p.ProcessId) } catch { Write-Output ('  FAILED to stop pid ' + $p.ProcessId + ': ' + $_.Exception.Message) } } }; Start-Sleep -Milliseconds 500; $port = [int]$env:PORT; $listening = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue; if ($listening) { Write-Output ('Port ' + $port + ' is still in use.') } else { Write-Output ('Port ' + $port + ' is now free.') }"

echo.
pause
