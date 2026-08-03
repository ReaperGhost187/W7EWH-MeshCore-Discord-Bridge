@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH="

if not exist ".venv\Scripts\python.exe" (
  echo ERROR: Run Start-W7EWH-Bridge.bat once to create the local environment.
  exit /b 1
)

for /f "usebackq delims=" %%P in (`.venv\Scripts\python.exe -c "import os,sys; print(os.path.join(sys.base_prefix, 'python.exe'))"`) do set "BASE_PYTHON=%%P"
if not exist "%BASE_PYTHON%" (
  echo ERROR: A clean base Python interpreter could not be found.
  exit /b 1
)

if exist ".build-venv" rmdir /s /q ".build-venv"
"%BASE_PYTHON%" -m venv ".build-venv"
if errorlevel 1 exit /b 1

.build-venv\Scripts\python.exe -m pip install -r requirements-build.txt
if errorlevel 1 exit /b 1

.build-venv\Scripts\python.exe -m pip check
if errorlevel 1 exit /b 1

.build-venv\Scripts\python.exe build_tools\verify_release_clean.py --root .
if errorlevel 1 exit /b 1

.build-venv\Scripts\python.exe build_tools\build_icon.py
if errorlevel 1 exit /b 1

.build-venv\Scripts\python.exe -m PyInstaller --clean --noconfirm W7EWH-MeshCore-Discord-Bridge.spec
if errorlevel 1 exit /b 1

set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist ".tools\Inno Setup 6\ISCC.exe" set "ISCC=%CD%\.tools\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
  echo ERROR: Inno Setup 6 is not installed.
  echo Install it from https://jrsoftware.org/isdl.php then rerun this file.
  exit /b 1
)

"%ISCC%" installer\W7EWH-MeshCore-Discord-Bridge.iss || exit /b 1
.build-venv\Scripts\python.exe build_tools\verify_release_clean.py --root .
if errorlevel 1 exit /b 1

echo.
echo Installer created in: %CD%\release
endlocal
