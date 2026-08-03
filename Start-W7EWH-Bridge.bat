@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH="

set "VENV_PY=%~dp0.venv\Scripts\python.exe"

if not exist "%VENV_PY%" (
    echo Creating local Python environment...
    where py >nul 2>nul
    if not errorlevel 1 (
        py -3 -m venv ".venv"
    ) else (
        python -m venv ".venv"
    )
    if errorlevel 1 goto :setup_failed
)

echo Checking required Python packages...
"%VENV_PY%" -m pip install --disable-pip-version-check -r "requirements.txt"
if errorlevel 1 goto :setup_failed

echo Starting W7EWH MeshCore Discord Bridge...
"%VENV_PY%" "main.py" %*
if errorlevel 1 (
    echo.
    echo The application exited with an error.
    pause
)
exit /b %errorlevel%

:setup_failed
echo.
echo Setup failed. Confirm that Python 3.10 or newer and Internet access are available.
pause
exit /b 1
