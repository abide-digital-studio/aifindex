@echo off
rem ============================================================
rem  Start (Windows)
rem  1st run: create venv + install + ask which folder to index + scan
rem  then: update changed files + watch for changes (Ctrl+C to stop)
rem  Options:  start.bat --once           scan only, no watching
rem            start.bat --root FOLDER    1st run: use this folder, do not ask
rem ============================================================
setlocal
cd /d "%~dp0"
set "APP=aifindex"
set "PYCHECK=import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"

if not exist ".venv\Scripts\python.exe" goto :find_python
".venv\Scripts\python.exe" -c "%PYCHECK%" >nul 2>nul
if not errorlevel 1 goto :install
echo [%APP%] The .venv folder uses a Python older than 3.11.
echo Delete the .venv folder, then run start.bat again.
pause
exit /b 1

:find_python
set "PY="
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  where python >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY goto :no_python
%PY% -c "%PYCHECK%" >nul 2>nul
if errorlevel 1 goto :old_python

echo [%APP%] Creating virtual environment...
%PY% -m venv .venv || goto :fail

:install
if exist ".venv\.installed" goto :run
echo [%APP%] Installing dependencies...
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -c constraints.txt -e . || goto :fail
echo ok> ".venv\.installed"

:run
".venv\Scripts\python.exe" -X utf8 -m %APP% start %*
exit /b %errorlevel%

:no_python
echo [%APP%] Python not found. Python 3.11 or later is required.
echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
pause
exit /b 1

:old_python
echo [%APP%] Python 3.11 or later is required. Found:
%PY% --version
echo Install a newer version from https://www.python.org/downloads/
pause
exit /b 1

:fail
echo [%APP%] Setup failed. Delete the .venv folder and run start.bat again.
pause
exit /b 1
