@echo off
REM Menjalankan mock scoring service + test integrasi AI anomaly detection.
REM Pakai: tests\run_ai_test.bat   (dari folder backend)

setlocal
cd /d "%~dp0\.."

echo [1/3] Mengecek venv...
if not exist ".venv\Scripts\python.exe" (
    echo !! .venv tidak ditemukan. Buat dulu: python -m venv .venv ^&^& .venv\Scripts\pip install -r requirements.txt
    exit /b 1
)

echo [2/3] Menjalankan mock scoring service di port 8001 (background)...
start "mock-forest" /min .venv\Scripts\python.exe -m uvicorn tests.mock_forest:app --host 127.0.0.1 --port 8001

REM Tunggu server siap
powershell -NoProfile -Command "Start-Sleep -Seconds 3"

echo [3/3] Menjalankan test integrasi...
set PYTHONPATH=.
.venv\Scripts\python.exe -m tests.test_ai_flow

REM Matikan mock server
taskkill /FI "WINDOWTITLE eq mock-forest*" /T /F

endlocal
