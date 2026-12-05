@echo off
chcp 65001 >nul
title Member Registry Portal
cd /d "%~dp0"

set "PY=C:\Users\BEM-TECH\AppData\Local\Python\pythoncore-3.14-64\python.exe"

echo ==========================================
echo       MEMBER REGISTRY PORTAL
echo ==========================================

if not exist "%PY%" (
    echo Python not found at:
    echo   %PY%
    echo.
    echo Edit this .bat and change the PY= line to your python.exe location.
    pause
    exit /b 1
)

if not exist "server.py" (
    echo server.py not found in %CD%
    pause
    exit /b 1
)

if not exist "data\members.db" (
    echo data\members.db not found in %CD%
    pause
    exit /b 1
)

echo Checking server code...

"%PY%" -m py_compile server.py
if errorlevel 1 (
    echo Server code contains an error.
    pause
    exit /b 1
)

echo Starting portal...

"%PY%" server.py

pause