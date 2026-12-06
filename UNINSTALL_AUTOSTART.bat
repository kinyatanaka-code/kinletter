@echo off
REM Remove the old auto start entry (kinletter no longer registers anything in the Startup folder,
REM because company security software blocks it). Safe to run even if nothing was registered.
set TARGET=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\kinletter-worker.bat
if exist "%TARGET%" ( del "%TARGET%" & echo [ok] removed "%TARGET%" ) else ( echo [ok] auto start was not registered. )
echo The worker window that is already running keeps running until you close it.
pause
