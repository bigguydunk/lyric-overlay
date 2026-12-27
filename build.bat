@echo off
rem Makes dist\Lyric Overlay, a folder that runs without Python. Run install.bat first.
cd /d "%~dp0"
.venv\Scripts\python -m pip install -q "pyinstaller>=6.6" || exit /b 1
.venv\Scripts\pyinstaller --noconfirm --clean --log-level WARN --windowed --name "Lyric Overlay" --icon icon.ico ^
  --add-data "fonts;fonts" --collect-all unidic_lite --collect-submodules winrt ^
  --exclude-module torch --exclude-module transformers --exclude-module tkinter overlay.py || exit /b 1
copy /y LICENSE "dist\Lyric Overlay\" >nul
