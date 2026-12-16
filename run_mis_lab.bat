@echo off
cd /d "%~dp0"
echo ============================================
echo   MIS Quant Lab v2.5 - Khoi chay nhanh
echo ============================================

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Dang tao moi truong Python 3.12 ao .venv ^(chi chay 1 lan dau^)...
    py -3.12 -m venv .venv
    if errorlevel 1 (
        echo Khong thay py -3.12, thu dung python mac dinh...
        python -m venv .venv
    )
)

if not exist ".venv\.deps_ok" (
    echo [2/3] Kiem tra & cai dat thu vien ^(chi chay 1 lan dau^)...
    .venv\Scripts\python.exe -c "import fastapi, uvicorn, ccxt, pandas, pyarrow, openpyxl; from fastapi.testclient import TestClient" 2>nul
    if errorlevel 1 (
        .venv\Scripts\python.exe -m pip install -r requirements.txt
        if errorlevel 1 (
            echo LOI: Khong the cai dat thu vien.
            pause
            exit /b 1
        )
    )
    echo ok > ".venv\.deps_ok"
)

if "%1"=="--test" (
    echo [TEST] Dang chay kiem chung tu dong 3 chang + CKVN...
    .venv\Scripts\python.exe tests\verify_ch1.py || (pause & exit /b 1)
    .venv\Scripts\python.exe tests\verify_ch2.py || (pause & exit /b 1)
    .venv\Scripts\python.exe tests\verify_ch3_api.py || (pause & exit /b 1)
    .venv\Scripts\python.exe tests\verify_vnstock.py || (pause & exit /b 1)
)

echo [3/3] Don cong 8000 cu ^(neu co^) va mo Web Server tai http://127.0.0.1:8000 ...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8000 " ^| findstr "LISTENING"') do taskkill /F /PID %%a >nul 2>&1
start "" http://127.0.0.1:8000
.venv\Scripts\python.exe -m uvicorn app:app --host 0.0.0.0 --port 8000
pause
