@echo off
setlocal
set "WEED_BIN=weed.exe"
if not "%NEXORA_SEAWEEDFS_BIN%"=="" set "WEED_BIN=%NEXORA_SEAWEEDFS_BIN%"
where "%WEED_BIN%" >nul 2>nul
if errorlevel 1 (
  if not exist "%WEED_BIN%" (
    echo ERROR: weed.exe was not found.
    echo Download the SeaweedFS 4.51 Windows binary and add it to PATH,
    echo or set NEXORA_SEAWEEDFS_BIN to its full path.
    exit /b 2
  )
)
set "DATA_DIR=%~dp0data"
if not exist "%DATA_DIR%" mkdir "%DATA_DIR%"
set "AWS_ACCESS_KEY_ID=nexora-local-access"
set "AWS_SECRET_ACCESS_KEY=nexora-local-secret-not-for-production"
set "S3_BUCKET=nexora-local-bootstrap"
echo Starting disposable local SeaweedFS S3 endpoint on 127.0.0.1:8333
echo Synthetic test data only. Press Ctrl+C to stop.
"%WEED_BIN%" mini -dir="%DATA_DIR%" -ip=127.0.0.1
endlocal
