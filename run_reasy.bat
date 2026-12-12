@echo off
cd /d "%~dp0"
set "PYTHONNOUSERSITE=1"
set "PATH=%CD%\.venv315\Scripts;%PATH%"
".venv315\Scripts\python.exe" -c "import sys; raise SystemExit(sys.version_info[:2] != (3, 15))" 2>nul || call "%~dp0prepare_env.bat" || exit /b 1
if not exist ".cache\gdeflate\libGDeflate.dll" call "%~dp0prepare_env.bat" || exit /b 1
".venv315\Scripts\python.exe" REasy.py
