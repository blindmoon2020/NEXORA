@echo off
setlocal
cd /d "%~dp0..\.."
python -m pip install -e .
if errorlevel 1 (
  echo Failed to install NEXORA in editable mode.
  exit /b 1
)
python -m nexora.web.local_server %*
