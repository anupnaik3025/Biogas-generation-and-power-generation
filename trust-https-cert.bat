@echo off
cd /d "%~dp0"
if not exist "backend\certs\cert.pem" (
  echo Certificate not found yet. Starting server once to generate backend\certs\cert.pem ...
  if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "from backend.app import ensure_tls_cert; ensure_tls_cert()"
  ) else (
    python -c "from backend.app import ensure_tls_cert; ensure_tls_cert()"
  )
)
echo Installing local HTTPS certificate into Current User Trusted Root Certification Authorities...
echo Accept the Windows Security Warning dialog to remove browser warnings for https://127.0.0.1:5443/
certutil -user -addstore Root "%~dp0backend\certs\cert.pem"
pause
