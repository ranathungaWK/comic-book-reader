@echo off
rem Comic Reader launcher. First run creates a local .venv and installs the requirements.
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo First run: setting up Comic Reader, this takes a minute...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)
rem Install new dependencies (e.g. Google Drive support) if they are missing.
".venv\Scripts\python.exe" -c "import googleapiclient, google_auth_oauthlib" 2>nul || ".venv\Scripts\python.exe" -m pip install -r requirements.txt
start "" ".venv\Scripts\pythonw.exe" main.py %*
