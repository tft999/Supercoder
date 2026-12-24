@echo off
setlocal
cd /d "%~dp0.."
set "PY=%USERPROFILE%\miniconda3\envs\supercoder\python.exe"
if not exist "%PY%" set "PY=python"
if not exist "web\dist\index.html" (
  echo Build web first: cd web ^&^& npm run build
  pause
  exit /b 1
)
echo Supercoder preview - http://127.0.0.1:8056/#market
echo Temporary accounts below. Press Ctrl+C to stop.
"%PY%" -X utf8 -u demo-materials\space_preview.py --port 8056
if errorlevel 1 pause
