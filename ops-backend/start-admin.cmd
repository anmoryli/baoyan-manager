@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%~dp0..\resources\backend\site-packages"
set "PYTHONUTF8=1"
"%~dp0..\resources\backend\python\python.exe" run_local.py --http --host 127.0.0.1 --port 8766
if errorlevel 1 pause
