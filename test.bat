@echo off
cd /d "%~dp0"
set FAIL=0
".venv\Scripts\python.exe" tests\smoke_test.py
if errorlevel 1 set FAIL=1
".venv\Scripts\python.exe" tests\test_gdrive.py
if errorlevel 1 set FAIL=1
".venv\Scripts\python.exe" tests\test_gdrive_covers.py
if errorlevel 1 set FAIL=1
".venv\Scripts\python.exe" tests\test_liquid_glass.py
if errorlevel 1 set FAIL=1
exit /b %FAIL%
