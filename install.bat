@echo off
rem Sets everything up in a .venv folder next to this file. Nothing else on the PC is changed.
cd /d "%~dp0"
set PY=
for %%v in (3.14 3.13 3.12 3.11 3.10) do if not defined PY (py -%%v -c "" >nul 2>&1 && set PY=py -%%v)
if not defined PY python -c "import sys; sys.exit(not (3, 10) <= sys.version_info[:2] <= (3, 14))" >nul 2>&1 && set PY=python
if not defined PY (
  echo Python 3.10 to 3.14 is needed. Newer ones don't work yet, but can stay installed next to it.
  echo Get it from https://www.python.org/downloads/release/python-31411/ and run this again.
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
