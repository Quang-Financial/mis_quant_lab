@echo off
chcp 65001 >nul
setlocal

echo ==================================================
echo   MIS QUANT LAB V2 - TU DONG DAY CODE LEN GITHUB
echo ==================================================
echo.

cd /d "%~dp0"

git --version >nul 2>&1
if errorlevel 1 (
    echo [LOI] May chua cai Git. Tai tai: https://git-scm.com/download/win
    pause
    exit /b 1
)

if exist ".gitignore" goto skip_gitignore
echo .venv/> ".gitignore"
echo __pycache__/>> ".gitignore"
echo *.pyc>> ".gitignore"
echo data/>> ".gitignore"
echo .env>> ".gitignore"
echo [OK] Da tao .gitignore - bo qua .venv va data de repo nhe.
:skip_gitignore

if exist ".git" goto skip_git_init
echo [1/4] Khoi tao Git repository...
git init
git branch -M main
:skip_git_init

git remote get-url origin >nul 2>&1
if not errorlevel 1 goto has_origin
echo.
set /p REPO_URL="Dan link GitHub repo cua anh - vd https://github.com/username/mis_quant_lab.git : "
if "%REPO_URL%"=="" (
    echo [LOI] Chua nhap link GitHub repo.
    pause
    exit /b 1
)
git remote add origin "%REPO_URL%"
:has_origin

echo [2/4] Dang dong goi file scripts, .github, reports...
git add .

git diff --staged --quiet
if not errorlevel 1 (
    echo [THONG BAO] Khong co thay doi moi de commit. Dang thu push...
) else (
    echo [3/4] Dang luu phien ban commit...
    git commit -m "feat(quant): deploy MIS Quant Lab V2 auto backtest"
)

echo [4/4] Dang day len GitHub...
for /f "delims=" %%b in ('git branch --show-current') do set "CUR_BRANCH=%%b"
if "%CUR_BRANCH%"=="" set "CUR_BRANCH=main"
git push -u origin "%CUR_BRANCH%"

if errorlevel 1 (
    echo.
    echo [LOI] Push len GitHub that bai. Kiem tra lai dang nhap Git hoac quyen truy cap repo.
    pause
    exit /b 1
)

echo.
echo ==================================================
echo   THANH CONG! Da day xong len GitHub.
echo   Buoc cuoi tren trinh duyet GitHub:
echo   1. Vao Settings ^> Actions ^> General ^> Workflow permissions
echo      Chon "Read and write permissions" -^> Save.
echo   2. Vao tab Actions -^> chon "MIS Quant Lab - Daily Auto Audit"
echo      -^> Bam "Run workflow" de chay thu ngay.
echo ==================================================
pause
