@echo off
rem Double-click this file to start Coach Mike. The first start sets everything up (about a minute).
title Coach Mike
cd /d "%~dp0"

set "PY="
where py >nul 2>nul && py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo Coach Mike needs Python 3.10 or newer.
  echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH",
  echo then double-click this file again.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo First start: setting up Coach Mike. This takes about a minute...
  %PY% -m venv .venv || goto :fail
)

rem Install or update the app when it's new or its requirements changed.
fc /b pyproject.toml .venv\installed-pyproject.toml >nul 2>nul
if errorlevel 1 (
  echo Installing Coach Mike...
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -e . || goto :fail
  copy /y pyproject.toml .venv\installed-pyproject.toml >nul
)

echo.
".venv\Scripts\python.exe" -m coach_mike.cli serve
exit /b 0

:fail
echo.
echo Something went wrong while setting up Coach Mike. Check your internet connection and try again.
pause
exit /b 1
