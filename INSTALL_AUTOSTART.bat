@echo off
REM Register kinletter worker to start automatically when this PC signs in.
REM It writes one small loop file into the Windows Startup folder (outside this folder, so git pull
REM never rewrites it while it runs), then starts it now.
REM The loop: START.bat autostart -> (exit 10 = restart requested from the web) -> pull and start again.
REM To stop auto start: run UNINSTALL_AUTOSTART.bat
setlocal
set STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup
set TARGET=%STARTUP%\kinletter-worker.bat
> "%TARGET%" (
  echo @echo off
  echo if not "%%~1"=="min" ^( start "kinletter worker" /min "%%~f0" min ^& exit /b ^)
  echo title kinletter worker
  echo cd /d "%~dp0."
  echo :loop
  echo call START.bat autostart
  echo set RC=%%errorlevel%%
  echo if "%%RC%%"=="0" exit /b
  echo if "%%RC%%"=="10" goto loop
  echo echo [autostart] worker stopped with code %%RC%%. restarting in 15 seconds ...
  echo timeout /t 15 /nobreak ^>nul
  echo goto loop
)
if errorlevel 1 (
  echo [error] could not write "%TARGET%"
  pause
  exit /b 1
)
echo [ok] registered: "%TARGET%"
echo [ok] the worker starts (paused) every time this PC signs in.
echo      Press "Resume" on the web screen to start writing.
echo.
echo Starting it now (minimized window "kinletter worker") ...
start "" "%TARGET%"
timeout /t 5 >nul
