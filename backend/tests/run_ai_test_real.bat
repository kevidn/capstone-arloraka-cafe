@echo off
REM Menjalankan ISOLATION FOREST ASLI (folder forest/) + test integrasi AI di backend.
REM Persyaratan: Python 3.13 + venv sudah dibuat di forest\.venv
REM   py -3.13 -m venv ..\forest\.venv
REM   ..\forest\.venv\Scripts\pip install -r ..\forest\requirements.txt
REM Pakai: tests\run_ai_test_real.bat   (dari folder backend)

setlocal
cd /d "%~dp0\.."

echo [1/4] Cek venv backend dan forest...
if not exist ".venv\Scripts\python.exe" (
    echo !! Backend .venv tidak ditemukan.
    exit /b 1
)
if not exist "..\forest\.venv\Scripts\python.exe" (
    echo !! Forest .venv belum ada. Buat dulu dengan Python 3.13.
    exit /b 1
)

echo [2/4] Menjalankan FOREST ASLI di port 8000 (background)...
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1 | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }" >nul 2>&1
start "forest-asli" /min "..\forest\.venv\Scripts\python.exe" -m uvicorn api:app --host 127.0.0.1 --port 8000 --app-dir "..\forest"
timeout /t 5 /nobreak >nul

echo [3/4] Cek forest service sudah siap...
.venv\Scripts\python.exe -c "import httpx; r=httpx.get('http://127.0.0.1:8000/health',timeout=5); print('  forest service:', r.json())"
if errorlevel 1 (
    echo !! Forest service belum siap. Pastikan port 8000 tidak dipakai proses lain.
    taskkill /FI "WINDOWTITLE eq forest-asli*" /T /F >nul 2>&1
    exit /b 1
)

echo [4/4] Menjalankan test integrasi terhadap FOREST ASLI...
set PYTHONPATH=.
.venv\Scripts\python.exe -m tests.test_ai_flow

echo.
echo Menonaktifkan forest service...
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1 | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }" >nul 2>&1

endlocal
