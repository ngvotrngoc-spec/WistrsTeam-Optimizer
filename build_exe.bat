@echo off
:: ===========================================================================
::  Wistrs Team | PC & Real-Time Game Optimization Suite
::  File   : build_exe.bat
::  Author : Wistrs Team
::  Purpose: Self-elevates to Administrator, verifies/install dependencies and
::           compiles main_launcher.py (+ all project files) into a standalone
::           WistrsTeam_PC_Game_Optimizer.exe with a UAC Administrator manifest.
:: ===========================================================================
setlocal EnableExtensions EnableDelayedExpansion
title Wistrs Team - Build Standalone EXE

:: ---- Administrator self-elevation -----------------------------------------
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo [Wistrs Team] Administrator rights required. Requesting elevation...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList '%*' -Verb RunAs -WorkingDirectory '%~dp0'"
    exit /b
)

cd /d "%~dp0"
echo ============================================================
echo   Wistrs Team - PC ^& Game Optimization Suite : EXE Builder
echo ============================================================

:: ---- Locate Python --------------------------------------------------------
set "PY="
where py >nul 2>&1 && set "PY=py -3"
if not defined PY (
    where python >nul 2>&1 && set "PY=python"
)
if not defined PY (
    echo [ERROR] Python 3.9+ was not found. Install it from https://www.python.org/downloads/
    echo         and tick "Add Python to PATH", then run this script again.
    goto :fail
)
echo [OK] Using: %PY%
%PY% --version

:: ---- Verify project files -------------------------------------------------
for %%F in (main_launcher.py core\admin_guard.py core\hardware_detector.py core\decision_engine.py core\realtime_ram_cleaner.py core\realtime_game_monitor.py) do (
    if not exist "%%F" (
        echo [ERROR] Missing required file: %%F
        goto :fail
    )
)
if not exist "modules" (
    echo [WARN] "modules" folder not found - the EXE will build without optimization modules.
    mkdir modules >nul 2>&1
)

:: ---- Install / verify dependencies ---------------------------------------
echo.
echo [1/3] Installing dependencies...
%PY% -m pip install --upgrade pip >nul 2>&1
if exist requirements.txt (
    %PY% -m pip install -r requirements.txt
) else (
    %PY% -m pip install psutil customtkinter pywin32 wmi pyinstaller
)
if errorlevel 1 (
    echo [ERROR] Dependency installation failed.
    goto :fail
)

:: ---- Build C++ overlay (optional: a prebuilt exe is included) --------------
call "%~dp0native\build_native.bat"
cd /d "%~dp0"

:: ---- Build ----------------------------------------------------------------
echo.
echo [2/3] Compiling with PyInstaller (this can take a few minutes)...
set "ADD=--add-data core;core --add-data modules;modules"
if exist native set "ADD=!ADD! --add-data native;native"
if exist README.md set "ADD=!ADD! --add-data README.md;."
if exist requirements.txt set "ADD=!ADD! --add-data requirements.txt;."
set "ADD=!ADD! --add-data build_exe.bat;."

%PY% -m PyInstaller --noconfirm --clean --onefile --noconsole --uac-admin ^
    --name WistrsTeam_PC_Game_Optimizer ^
    --paths . ^
    !ADD! ^
    --collect-all customtkinter ^
    --collect-submodules core ^
    --hidden-import psutil --hidden-import wmi --hidden-import pythoncom --hidden-import pywintypes ^
    --hidden-import win32api --hidden-import win32con --hidden-import win32gui --hidden-import win32process ^
    --hidden-import tkinter --hidden-import ctypes.wintypes ^
    main_launcher.py
if errorlevel 1 (
    echo [ERROR] PyInstaller build failed. Review the messages above.
    goto :fail
)

:: ---- Result ---------------------------------------------------------------
echo.
echo [3/3] Verifying output...
if exist "dist\WistrsTeam_PC_Game_Optimizer.exe" (
    copy /y "dist\WistrsTeam_PC_Game_Optimizer.exe" "%~dp0WistrsTeam_PC_Game_Optimizer.exe" >nul
    echo.
    echo ============================================================
    echo   BUILD SUCCESSFUL - by Wistrs Team
    echo   %~dp0WistrsTeam_PC_Game_Optimizer.exe
    echo   The EXE requests Administrator rights automatically (UAC).
    echo ============================================================
    goto :done
)
echo [ERROR] EXE not found in dist\ after build.

:fail
echo.
echo Build did not complete.
if /i not "%~1"=="/silent" pause
exit /b 1

:done
if /i not "%~1"=="/silent" pause
exit /b 0
