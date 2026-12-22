@echo off
setlocal
cd /d "%~dp0\..\.."
if errorlevel 1 exit /b 2
where python >nul 2>nul
if errorlevel 1 (
  echo ERROR: Python was not found. Install Python 3.12 and reopen Command Prompt.
  exit /b 2
)
if not exist "ops\local-s3\artifacts" mkdir "ops\local-s3\artifacts"
set "NEXORA_S3_ENDPOINT=http://127.0.0.1:8333"
set "NEXORA_S3_ALLOW_INSECURE_ENDPOINT=1"
set "NEXORA_S3_REGION=us-east-1"
set "NEXORA_S3_ACCESS_KEY_ID=nexora-local-access"
set "NEXORA_S3_SECRET_ACCESS_KEY=nexora-local-secret-not-for-production"
set "AWS_ACCESS_KEY_ID=nexora-local-access"
set "AWS_SECRET_ACCESS_KEY=nexora-local-secret-not-for-production"
set "S3_BUCKET=nexora-local-bootstrap"
python -m pytest -q -ra -s tests/integration/test_s3_object_lock.py tests/integration/test_s3_encrypted_backup_roundtrip.py tests/test_s3_backup_provider.py --junitxml=ops/local-s3/artifacts/s3-integration.xml
set "TEST_EXIT=%ERRORLEVEL%"
echo.
if "%TEST_EXIT%"=="0" (
  echo PASS: local S3-compatible integration suite.
) else (
  echo FAIL: inspect the pytest output and ops\local-s3\artifacts\s3-integration.xml.
)
exit /b %TEST_EXIT%
