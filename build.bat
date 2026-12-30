@echo off
rem Makes dist\Show Your Lyrics, a folder that runs without Python.
rem   install.bat, then build.bat         without machine learning
rem   install-ml.bat, then build.bat ml   with it
cd /d "%~dp0"
set EXTRA=--exclude-module onnxruntime
if /i "%~1"=="ml" set EXTRA=--hidden-import onnxruntime --collect-binaries onnxruntime --exclude-module sympy
.venv\Scripts\python -m pip install -q "pyinstaller>=6.6" || exit /b 1
.venv\Scripts\pyinstaller --noconfirm --clean --log-level WARN --windowed --name "Show Your Lyrics" --icon icon.ico ^
  --add-data "fonts;fonts" --collect-all unidic_lite --collect-submodules winrt %EXTRA% ^
  --exclude-module tkinter --exclude-module matplotlib --exclude-module pandas ^
  overlay.py || exit /b 1
copy /y LICENSE "dist\Show Your Lyrics\" >nul
