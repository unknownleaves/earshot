@echo off
setlocal
REM Downloads the latest Earshot from GitHub and replaces the app files.
REM Runs from a temp copy so it can safely overwrite itself.
if /i not "%~1"=="--run" (
  copy /y "%~f0" "%TEMP%\earshot_update.bat" >nul
  "%TEMP%\earshot_update.bat" --run "%~dp0"
  exit /b
)
set "DEST=%~2"
title Updating Earshot
echo Downloading the latest Earshot from GitHub...
set "T=%TEMP%\earshot_update"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $t='%T%'; if (Test-Path $t) { Remove-Item $t -Recurse -Force }; New-Item -ItemType Directory $t | Out-Null; Invoke-WebRequest 'https://github.com/unknownleaves/earshot/archive/refs/heads/main.zip' -OutFile ($t+'\e.zip') -UseBasicParsing; Expand-Archive ($t+'\e.zip') $t -Force"
if errorlevel 1 (
  echo Download failed. Check your internet connection and try again.
  pause
  exit /b 1
)
robocopy "%T%\earshot-main" "%DEST%." /E /XF python_cmd.txt /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 (
  echo Could not copy the new files. Close Earshot and run Update.bat again.
  pause
  exit /b 1
)
cd /d "%DEST%"
REM Ignore Python settings meant for other installs (they can stop a Python from starting).
set "PYTHONHOME="
set "PYTHONPATH="
set "TCL_LIBRARY="
set "TK_LIBRARY="
set "PY=python"
if exist python_cmd.txt set /p PY=<python_cmd.txt
echo Checking components...
%PY% -m pip install -q --only-binary=av -r requirements.txt
set /p NEWV=<VERSION
echo Updated to Earshot v%NEWV%. Starting...
call "%DEST%Earshot.bat"
timeout /t 2 >nul
