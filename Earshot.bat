@echo off
REM Opens the Earshot app window.
cd /d "%~dp0"
REM Ignore Python settings meant for other installs (they can stop a Python from starting).
set "PYTHONHOME="
set "PYTHONPATH="
set "TCL_LIBRARY="
set "TK_LIBRARY="
set "PY=python"
if exist python_cmd.txt set /p PY=<python_cmd.txt
REM Use the windowless Python (pyw / pythonw) so no console window stays open.
set "PYW=%PY:py -=pyw -%"
set "PYW=%PYW:python.exe=pythonw.exe%"
if /i "%PYW%"=="python" set "PYW=pythonw"
start "" %PYW% "%~dp0earshot.py"
