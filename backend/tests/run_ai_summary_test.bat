@echo off
REM Menjalankan test Generative AI dashboard summary (LLM + fallback template).
REM Menyalakan mock LLM di port 8010, menjalankan test, lalu mematikannya.
REM Pakai: tests\run_ai_summary_test.bat   (dari folder backend)

setlocal
cd /d "%~dp0\.."

echo [1/3] Cek venv backend...
if not exist ".venv\Scripts\python.exe" (
    echo !! Backend .venv tidak ditemukan.
    exit /b 1
)

echo [2/3] Menjalankan mock LLM di port 8010 (background)...
start "mock-llm" /min .venv\Scripts\python.exe -m uvicorn tests.mock_llm:app --host 127.0.0.1 --port 8010
powershell -NoProfile -Command "Start-Sleep -Seconds 4"

echo [3/3] Menjalankan test Generative AI summary...
set PYTHONPATH=.
.venv\Scripts\python.exe -m tests.test_ai_summary

echo.
echo Menonaktifkan mock LLM...
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8010 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1 | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }"

endlocal
