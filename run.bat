@echo off
rem Set up the virtual environment on first run, then start the OBD reader GUI.
setlocal
cd /d "%~dp0"

if not exist .venv\Scripts\python.exe (
    echo Creating virtual environment in .venv ...
    where py >nul 2>nul
    if errorlevel 1 (
        python -m venv .venv
    ) else (
        py -3 -m venv .venv
    )
    if errorlevel 1 (
        echo Failed to create venv. Install Python 3.12 or newer from python.org.
        exit /b 1
    )
)

.venv\Scripts\python.exe -m pip install --quiet -r requirements.txt
if errorlevel 1 (
    echo Installing requirements failed. Check your internet connection and try again.
    exit /b 1
)

.venv\Scripts\python.exe -c "import tkinter" 2>nul
if errorlevel 1 (
    echo Tkinter is missing. Reinstall Python from python.org with the tcl/tk option enabled.
    exit /b 1
)

.venv\Scripts\python.exe -m obd_reader.launcher

.venv\Scripts\python.exe main.py %*
