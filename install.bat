@echo off
rem Sets everything up in a .venv folder next to this file. Nothing else on the PC is changed.
cd /d "%~dp0"
set PY=py -3
%PY% --version >nul 2>&1 || set PY=python
%PY% -c "import sys; sys.exit(sys.version_info < (3, 10))" 2>nul || (
  echo Python 3.10 or newer is needed. Get it from https://www.python.org/downloads/ and run this again.
  pause & exit /b 1
)
if not exist .venv %PY% -m venv .venv || (pause & exit /b 1)
set REQ=requirements.txt
if /i "%~1"=="ml" set REQ=requirements-ml.txt
.venv\Scripts\python -m pip install --upgrade pip -q
.venv\Scripts\python -m pip install -r %REQ% || (echo Something failed above. & pause & exit /b 1)
echo.
echo Done. Double-click start.bat to run it.
if not "%~2"=="nopause" pause
