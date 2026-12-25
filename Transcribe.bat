@echo off
REM Command-line mode: drag audio/video files or folders onto this file.
cd /d "%~dp0"
if "%~1"=="" (
  echo Drag audio or video files onto Transcribe.bat to transcribe them.
  pause
  exit /b
)
REM Ignore Python settings meant for other installs (they can stop a Python from starting).
set "PYTHONHOME="
set "PYTHONPATH="
set "TCL_LIBRARY="
set "TK_LIBRARY="
set "PY=python"
if exist python_cmd.txt set /p PY=<python_cmd.txt
%PY% earshot_cli.py %*
pause
