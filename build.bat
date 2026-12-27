@echo off
rem Makes dist\Lyric Overlay, a folder that runs without Python.
rem   install.bat, then build.bat         without machine learning
rem   install-ml.bat, then build.bat ml   with it
cd /d "%~dp0"
set EXTRA=--exclude-module torch --exclude-module transformers
if /i "%~1"=="ml" set EXTRA=--hidden-import torch --hidden-import transformers --collect-data kernels --collect-submodules transformers.models.wav2vec2 --collect-submodules transformers.models.auto
.venv\Scripts\python -m pip install -q "pyinstaller>=6.6" || exit /b 1
.venv\Scripts\pyinstaller --noconfirm --clean --log-level WARN --windowed --name "Lyric Overlay" --icon icon.ico ^
  --add-data "fonts;fonts" --collect-all unidic_lite --collect-submodules winrt %EXTRA% ^
  --exclude-module tkinter --exclude-module matplotlib --exclude-module pandas ^
  overlay.py || exit /b 1
copy /y LICENSE "dist\Lyric Overlay\" >nul
