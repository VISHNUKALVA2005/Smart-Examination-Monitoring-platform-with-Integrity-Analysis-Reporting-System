@echo off
setlocal
cd /d "%~dp0"

if not exist "%~dp0backend\.venv\Scripts\python.exe" (
    echo First-time setup is required.
    call "%~dp0SETUP_ONCE.bat"
    if errorlevel 1 exit /b 1
)

echo.
echo Launching ExamGuard...
"%~dp0backend\.venv\Scripts\python.exe" "%~dp0run_demo.py"
if errorlevel 1 (
    echo.
    echo ExamGuard did not start. Read the error message above.
    pause
)
