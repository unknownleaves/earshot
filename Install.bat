@echo off
setlocal
cd /d "%~dp0"
title Earshot setup
echo ==== Earshot setup ====
echo Looking for a compatible Python (64-bit, 3.10 to 3.13)...

set "PY="
REM 1) Versions the Windows "py" launcher knows about, best first.
for %%V in (3.12 3.11 3.13 3.10) do if not defined PY call :try py -%%V
REM 2) The usual install folders, in case the launcher can't see a Python.
for %%V in (312 311 313 310) do if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" for %%I in ("%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe") do call :try %%~sI
REM 3) Whatever "python" means on this PC.
if not defined PY call :try python
if not defined PY (
  echo.
  echo No compatible Python with a working pip was found. Pythons on this PC:
  py -0p 2>nul
  echo.
  echo Install Python 3.12 by running this command:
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
exit /b 0

REM ---- :try <python command>  sets PY if it is 64-bit 3.10-3.13 with a working pip
:try
%* -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,13) and sys.maxsize > 2**32 else 1)" >nul 2>&1 || exit /b 0
%* -m pip --version >nul 2>&1 && goto :try_ok
echo   %* has a broken pip. Trying to repair it...
%* -m ensurepip --upgrade >nul 2>&1
%* -m pip --version >nul 2>&1 && goto :try_ok
echo   Could not repair pip for %*. Skipping it.
exit /b 0
:try_ok
set "PY=%*"
exit /b 0
