@echo off
REM Stop starting the kinletter worker automatically at sign-in.
set TARGET=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\kinletter-worker.bat
if exist "%TARGET%" ( del "%TARGET%" & echo [ok] removed "%TARGET%" ) else ( echo [ok] auto start was not registered. )
echo The worker window that is already running keeps running until you close it.
pause
