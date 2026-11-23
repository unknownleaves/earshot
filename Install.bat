@echo off
setlocal
cd /d "%~dp0"
title Earshot setup
echo ==== Earshot setup ====
echo Looking for a compatible Python (64-bit, 3.10 to 3.13)...

set "PY="
for %%V in (3.12 3.11 3.13 3.10) do (
  if not defined PY (
    py -%%V -c "import sys; sys.exit(0 if sys.maxsize > 2**32 else 1)" >nul 2>&1 && set "PY=py -%%V"
  )
)
if not defined PY (
  python -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,13) and sys.maxsize > 2**32 else 1)" >nul 2>&1 && set "PY=python"
)
if not defined PY (
  echo.
  echo No compatible Python found. Install Python 3.12 by running this command:
  echo     winget install Python.Python.3.12
  echo Then run Install.bat again. You can keep any other Python you have.
  pause
  exit /b 1
)

echo Using: %PY%
> python_cmd.txt echo %PY%

echo.
echo Installing the transcription engine and NVIDIA libraries (about 1-2 GB the first time)...
%PY% -m pip install -U pip -q
%PY% -m pip install --only-binary=av -r requirements.txt
if errorlevel 1 (
  echo.
  echo *** Setup FAILED. Please screenshot this window and send it to Claude. ***
  pause
  exit /b 1
)
%PY% -c "import faster_whisper, av, tkinter" >nul 2>&1
if errorlevel 1 (
  echo *** Install check FAILED. Please screenshot this window. ***
  %PY% -c "import faster_whisper, av, tkinter"
  pause
  exit /b 1
)

echo.
echo Creating Earshot shortcuts on your Desktop and Start menu...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\shortcuts.ps1" -AppDir "%~dp0."

echo.
echo Setup finished. Open Earshot from the Desktop shortcut or the Start menu.
pause
