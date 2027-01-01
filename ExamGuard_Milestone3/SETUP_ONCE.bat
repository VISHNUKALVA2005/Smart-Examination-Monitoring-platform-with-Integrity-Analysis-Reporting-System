@echo off
setlocal
cd /d "%~dp0backend"
echo ==========================================
echo ExamGuard - One-time setup
echo ==========================================

if not exist ".venv\Scripts\python.exe" (
    where py >nul 2>nul
    if errorlevel 1 (
        python -m venv .venv
    ) else (
        py -3 -m venv .venv
    )
    if errorlevel 1 goto failed
)

call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
if errorlevel 1 goto failed
python -m pip install -r requirements.txt
if errorlevel 1 goto failed

if not exist ".env" (
    python -c "from pathlib import Path; import secrets; Path('.env').write_text('EXAMGUARD_SECRET_KEY=' + secrets.token_urlsafe(48) + '\n', encoding='utf-8')"
    if errorlevel 1 goto failed
)

echo.
echo Setup completed successfully.
echo You can now double-click START_DEMO.bat.
pause
exit /b 0

:failed
echo.
echo Setup failed. Check the error above and confirm Python and internet access are available.
pause
exit /b 1
