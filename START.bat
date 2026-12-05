@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
chcp 65001 >nul

REM ===== 0) update from GitHub =====
REM  ASCII only in this block: it is parsed before git pull may rewrite START.bat.
REM  After pulling, restart once with the new START.bat.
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

REM ===== kinletter =====
REM   START.bat          自己診断して、コマンドを打てる窓を開く
REM   START.bat worker   クラウド（または手元）のキューを見て、手紙を書き続ける
REM   START.bat setup    ライブラリを入れ直す

set PY=
where py >nul 2>&1 && set PY=py -3
if "!PY!"=="" ( where python >nul 2>&1 && set PY=python )
if "!PY!"=="" (
  echo [エラー] Python が見つかりません。https://www.python.org/downloads/ から入れてください。
  pause & exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [初回準備] 仮想環境を作っています...
  !PY! -m venv .venv || ( echo [エラー] 仮想環境を作れませんでした & pause & exit /b 1 )
)
set VPY=.venv\Scripts\python.exe

REM pyproject.toml が変わったときだけライブラリを入れ直す
for /f %%h in ('powershell -NoProfile -Command "(Get-FileHash pyproject.toml).Hash"') do set PHASH=%%h
set OLDHASH=
if exist ".venv\.deps_ok" set /p OLDHASH=<".venv\.deps_ok"
if /i "%~1"=="setup" set OLDHASH=
if not "!PHASH!"=="!OLDHASH!" (
  echo [セットアップ] ライブラリを入れています...
  "%VPY%" -m pip install --upgrade pip >nul
  "%VPY%" -m pip install -e ".[ai,sheets,dev]" || ( echo [エラー] 導入に失敗。ネット接続を確認 & pause & exit /b 1 )
  echo !PHASH!> ".venv\.deps_ok"
)

if not exist "calibration.json" (
  copy /y "calibration.example.json" "calibration.json" >nul
  echo [初回] calibration.json を見本から作りました。枠は python -m kinletter frame で確かめてください。
)

"%VPY%" -m kinletter check
echo.

if /i "%~1"=="worker" (
  "%VPY%" -m kinletter worker
  pause
  exit /b
)

echo  使い方:  python -m kinletter --help   ／  書き始める: START.bat worker
echo  （この窓でそのままコマンドを打てます）
cmd /k ".venv\Scripts\activate.bat"
