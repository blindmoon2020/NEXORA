@echo off
setlocal
cd /d "%~dp0\..\.."
if errorlevel 1 (
  echo ERROR: Could not enter the NEXORA repository root.
  exit /b 1
)
where python >nul 2>nul
if errorlevel 1 (
  echo ERROR: Python was not found in PATH.
  echo Install or enable Python 3.10+ and reopen CMD.
  exit /b 1
)
python --version
python ops\local-web\server.py
