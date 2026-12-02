@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto dependencies
py -3.12 -c "import sys" >nul 2>&1
if not errorlevel 1 (
  py -3.12 -m venv .venv
  goto checkenv
)
if exist "%LocalAppData%\Programs\Python\Python312\python.exe" (
  "%LocalAppData%\Programs\Python\Python312\python.exe" -m venv .venv
  goto checkenv
)
echo PetCam needs Python 3.12 once. No admin rights are normally required.
echo Installing Python through Microsoft's winget package manager...
winget install --exact --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
if errorlevel 1 goto pythonhelp
if exist "%LocalAppData%\Programs\Python\Python312\python.exe" (
  "%LocalAppData%\Programs\Python\Python312\python.exe" -m venv .venv
) else (
  py -3.12 -m venv .venv
)
:checkenv
if not exist ".venv\Scripts\python.exe" goto pythonhelp
:dependencies
if exist ".venv\petcam-ready-v1" goto run
echo Setting up PetCam. This first launch requires internet access...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --only-binary=:all: -r requirements.txt
if errorlevel 1 goto failed
echo ready>".venv\petcam-ready-v1"
:run
".venv\Scripts\python.exe" petcam.py
if errorlevel 1 goto failed
exit /b 0
:pythonhelp
echo.
echo Install Python 3.12 for Windows from https://www.python.org/downloads/windows/
echo Use the 64-bit installer with Tcl/Tk enabled, then reopen this file.
pause
exit /b 1
:failed
echo.
echo PetCam could not start. Please copy the error above for troubleshooting.
pause
exit /b 1
