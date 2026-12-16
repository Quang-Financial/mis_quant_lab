@echo off
chcp 65001 >nul
setlocal

echo ==================================================
echo   MIS QUANT LAB V2 - TU DONG SAP XEP VA BACKTEST
echo ==================================================
echo.

cd /d "%~dp0"

if exist "auto_quant_ci.py" (
    if not exist "scripts" mkdir "scripts"
    move /y "auto_quant_ci.py" "scripts\auto_quant_ci.py" >nul
    echo [OK] Da chuyen auto_quant_ci.py vao thu muc scripts\
)

if exist "daily_quant_audit.yml" (
    if not exist ".github\workflows" mkdir ".github\workflows"
    move /y "daily_quant_audit.yml" ".github\workflows\daily_quant_audit.yml" >nul
    echo [OK] Da chuyen daily_quant_audit.yml vao .github\workflows\
)

if not exist "scripts\auto_quant_ci.py" (
    echo [LOI] Khong tim thay scripts\auto_quant_ci.py trong %cd%
    pause
    exit /b 1
)

set "PY_CMD=python"
if exist ".venv\Scripts\python.exe" (
    set "PY_CMD=.venv\Scripts\python.exe"
    echo [OK] Su dung moi truong ao .venv
) else (
    python --version >nul 2>&1
    if errorlevel 1 (
        echo [LOI] May chua cai Python hoac chua co .venv.
        pause
        exit /b 1
    )
    if exist "requirements.txt" (
        echo [1/2] Dang kiem tra thu vien Python...
        python -m pip install -r requirements.txt
    )
)

echo.
echo [CHAY] Dang Backtest V2 cho FPT, MBB, GMD, HPG, MWG...
"%PY_CMD%" scripts\auto_quant_ci.py --symbols FPT,MBB,GMD,HPG,MWG --timeframes 1d,1w --sizes 1,2,3,4

if errorlevel 1 (
    echo.
    echo [LOI] Qua trinh chay backtest gap su co. Vui long chup man hinh loi gui lai toi.
    pause
    exit /b 1
)

echo.
echo ==================================================
echo   HOAN TAT! Ket qua da luu tai thu muc reports\
echo   - reports\quant_audit_latest.md
echo   - reports\quant_audit_latest.csv
echo   - reports\quant_audit_latest.json
echo ==================================================
if exist "reports\quant_audit_latest.md" (
    start "" notepad "reports\quant_audit_latest.md"
)
pause
