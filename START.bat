@echo off
REM kinletter launcher. ASCII only on purpose: cmd misreads UTF-8 Japanese in .bat files.
REM   START.bat          update, self-check, then open a command prompt here
REM   START.bat worker   update, self-check, then write letters from the cloud queue
REM   START.bat autostart  same as worker, for PC startup: no prompt, starts paused (press Resume on the web).
REM                        Used by the loop that INSTALL_AUTOSTART.bat puts in the Startup folder.
REM   START.bat setup    reinstall libraries
setlocal enabledelayedexpansion
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8

REM ===== 0) update from GitHub, then restart once with the new START.bat =====
if not defined KL_UPDATED (
  set KL_UPDATED=1
  if exist ".git" (
    echo [update] git pull ...
    git pull --ff-only
    if errorlevel 1 echo [update] pull failed - starting with the current version.
  )
  "%~f0" %*
  exit /b
)

chcp 65001 >nul

set PY=
where py >nul 2>&1 && set PY=py -3
if "!PY!"=="" ( where python >nul 2>&1 && set PY=python )
if "!PY!"=="" (
  echo [error] Python not found. Install it from https://www.python.org/downloads/
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [setup] creating .venv ...
  !PY! -m venv .venv
  if errorlevel 1 ( echo [error] could not create .venv & pause & exit /b 1 )
)
set VPY=.venv\Scripts\python.exe

REM reinstall libraries only when pyproject.toml changed
for /f %%h in ('powershell -NoProfile -Command "(Get-FileHash pyproject.toml).Hash"') do set PHASH=%%h
set OLDHASH=
if exist ".venv\.deps_ok" set /p OLDHASH=<".venv\.deps_ok"
if /i "%~1"=="setup" set OLDHASH=
if not "!PHASH!"=="!OLDHASH!" (
  echo [setup] installing libraries ...
  "%VPY%" -m pip install --upgrade pip >nul
  "%VPY%" -m pip install -e ".[ai,sheets,dev]"
  if errorlevel 1 ( echo [error] install failed. Check the network. & pause & exit /b 1 )
  echo !PHASH!> ".venv\.deps_ok"
)

if not exist "calibration.json" (
  copy /y "calibration.example.json" "calibration.json" >nul
  echo [setup] created calibration.json from calibration.example.json
)

"%VPY%" -m kinletter check
echo.

if /i "%~1"=="worker" (
  "%VPY%" -m kinletter worker
  pause
  exit /b
)

if /i "%~1"=="autostart" (
  REM runs the worker once and returns its exit code to the Startup loop
  REM (0 = stopped by hand, 10 = update and restart requested from the web, other = crashed)
  "%VPY%" -m kinletter worker --autostart
  exit /b !errorlevel!
)

echo   help:            python -m kinletter --help
echo   start writing:   START.bat worker   (or double-click WORKER.bat)
cmd /k ".venv\Scripts\activate.bat"
