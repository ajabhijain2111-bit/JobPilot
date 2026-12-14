@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Install the project with uv sync --locked first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m jobpilot.launch
if errorlevel 1 pause
