@echo off
rem Builds a standalone app folder: dist\ComicReader\ComicReader.exe (needs the .venv from run.bat)
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    py -3 -m venv .venv 2>nul || python -m venv .venv
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)
".venv\Scripts\python.exe" -m pip install pyinstaller
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --windowed --name ComicReader main.py
echo.
echo Done. Run dist\ComicReader\ComicReader.exe
