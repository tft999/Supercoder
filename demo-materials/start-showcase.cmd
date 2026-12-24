@echo off
setlocal
cd /d "%~dp0.."
set "APP_PYTHON=%USERPROFILE%\miniconda3\envs\supercoder\python.exe"
if not exist "%APP_PYTHON%" set "APP_PYTHON=python"
if exist "%USERPROFILE%\miniconda3\python.exe" set "SHOWCASE_BROWSER_PYTHON=%USERPROFILE%\miniconda3\python.exe"
"%APP_PYTHON%" -X utf8 -c "import socket; s=socket.socket(); s.bind(('127.0.0.1',8032))" 2>nul
if errorlevel 1 (
 "%APP_PYTHON%" -X utf8 demo-materials\final_showcase.py --open --port 8033
) else (
 "%APP_PYTHON%" -X utf8 demo-materials\final_showcase.py --open --port 8032
)
if errorlevel 1 pause
