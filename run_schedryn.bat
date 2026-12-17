@echo off
rem ---------------------------------------------------------------------------
rem run_schedryn.bat - start Schedryn with the project's own Python (.venv).
rem
rem Works from any folder: paths are found from where this file is saved
rem (the project root). Double-click it, or run it from PowerShell:
rem     .\run_schedryn.bat
rem It starts the program only; it never runs the test suite.
rem ---------------------------------------------------------------------------
setlocal
set "ROOT=%~dp0"
set "PYTHON=%ROOT%.venv\Scripts\python.exe"
set "APP=%ROOT%Legal_Management_System\legal_management_system\main.py"

if not exist "%PYTHON%" (
    echo Schedryn's virtual environment was not found:
    echo     %ROOT%.venv
    echo.
    echo Create it and install the requirements once, from the project root:
    echo     python -m venv .venv
    echo     .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    echo Then run run_schedryn.bat again.
    pause
    exit /b 1
)

if not exist "%APP%" (
    echo Schedryn's program file was not found:
    echo     %APP%
    pause
    exit /b 1
)

"%PYTHON%" "%APP%"
set "RESULT=%ERRORLEVEL%"
rem Keep the window open after a failed start, so the message can be read.
if not "%RESULT%"=="0" pause
exit /b %RESULT%
