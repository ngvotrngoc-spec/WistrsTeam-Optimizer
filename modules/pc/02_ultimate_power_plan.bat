@echo off
:: ===========================================================================
::  Wistrs Team | PC & Real-Time Game Optimization Suite
::  File   : modules\pc\02_ultimate_power_plan.bat
::  Author : Wistrs Team
::  Purpose: Unlocks + activates the hidden "Ultimate Performance" power plan
::           (falls back to High Performance if unsupported) and, on AC power:
::             - disables CPU core parking  (CPMINCORES 0cc5b647-...-318583 = 100%)
::             - min/max processor state = 100%
::             - PCIe Link State Power Management = Off
::             - USB selective suspend = Disabled
::  Usage  : 02_ultimate_power_plan.bat [/silent]
:: ===========================================================================
setlocal EnableExtensions EnableDelayedExpansion
title Wistrs Team - Ultimate Power Plan

:: ---- Administrator self-elevation ------------------------------------------
set "ALLARGS=%*"
set "PSARGS="
if defined ALLARGS set "PSARGS=-ArgumentList '%ALLARGS%'"
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo [Wistrs Team] Administrator rights required. Requesting elevation...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs %PSARGS%"
    exit /b
)

set "SILENT=0"
for %%A in (%*) do if /i "%%A"=="/silent" set "SILENT=1"
set "RC=0"
set "HERE=%~dp0"
set "DATA=%ProgramData%\WistrsTeam\PCGameOptimizer"
if defined WISTRS_DATA_DIR set "DATA=%WISTRS_DATA_DIR%"

echo ============================================================
echo   Wistrs Team - Ultimate Performance Power Plan
echo ============================================================

:: ---- Safety: ensure a baseline backup exists --------------------------------
if not exist "!DATA!\backups\original\manifest.json" (
    echo [Wistrs Team] No baseline backup found - creating one first...
    powershell -NoProfile -ExecutionPolicy Bypass -File "!HERE!01_backup_and_restore_point.ps1" -Silent
)
if not exist "!DATA!" mkdir "!DATA!" >nul 2>&1

:: ---- Find / create the Ultimate Performance plan ----------------------------
set "BASE=e9a42b02-d5df-448d-aa00-03f14749eb61"
set "HIGHPERF=8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
set "GUIDFILE=!DATA!\ultimate_plan_guid.txt"
set "ULT="
if exist "!GUIDFILE!" set /p ULT=<"!GUIDFILE!"
if defined ULT (
    powercfg /query !ULT! >nul 2>&1
    if errorlevel 1 set "ULT="
)
if not defined ULT (
    powercfg /setactive %BASE% >nul 2>&1
    if not errorlevel 1 set "ULT=%BASE%"
)
if not defined ULT (
    for /f "tokens=2 delims=:(" %%G in ('powercfg -duplicatescheme %BASE% 2^>nul') do for %%X in (%%G) do set "ULT=%%X"
)
if defined ULT (
    powercfg /query !ULT! >nul 2>&1
    if errorlevel 1 set "ULT="
)
if not defined ULT (
    echo [WARN] Ultimate Performance is not available on this system. Using High Performance.
    set "ULT=%HIGHPERF%"
)
>"!GUIDFILE!" echo !ULT!
echo [OK] Target power plan: !ULT!

:: ---- Unlock + configure settings (AC power) ---------------------------------
set "SUB_PROC=54533251-82be-4824-96c1-47b60b740d00"
set "SUB_PCIE=501a4d13-42af-4429-9fd1-a8218c268e20"
set "SUB_USB=2a737441-1930-4402-8d77-b2bebba308a3"

:: Reveal hidden processor settings in the Power Options UI
powercfg -attributes %SUB_PROC% 0cc5b647-c1df-4637-891a-dec35c318583 -ATTRIB_HIDE >nul 2>&1
powercfg -attributes %SUB_PROC% ea062031-0e34-4ff1-9b6d-eb1059334028 -ATTRIB_HIDE >nul 2>&1

echo [..] Disabling CPU core parking (min cores 100%%)...
powercfg -setacvalueindex !ULT! %SUB_PROC% 0cc5b647-c1df-4637-891a-dec35c318583 100
if errorlevel 1 set "RC=1"
powercfg -setacvalueindex !ULT! %SUB_PROC% ea062031-0e34-4ff1-9b6d-eb1059334028 100 >nul 2>&1

echo [..] Processor state min/max = 100%% on AC...
powercfg -setacvalueindex !ULT! %SUB_PROC% 893dee8e-2bef-41e0-89c6-b55d0929964c 100
if errorlevel 1 set "RC=1"
powercfg -setacvalueindex !ULT! %SUB_PROC% bc5038f7-23e0-4960-96da-33abaf5935ec 100
if errorlevel 1 set "RC=1"

echo [..] PCIe Link State Power Management = Off...
powercfg -setacvalueindex !ULT! %SUB_PCIE% ee12f906-d277-404b-b6da-e5fa1a576df5 0 >nul 2>&1
if errorlevel 1 echo [INFO] PCIe ASPM setting not exposed by this firmware (skipped).

echo [..] USB selective suspend = Disabled (input devices stay awake)...
powercfg -setacvalueindex !ULT! %SUB_USB% 48e6b7a6-50f5-4782-a5d4-53bb8f07e226 0 >nul 2>&1

:: ---- Activate ----------------------------------------------------------------
powercfg -setactive !ULT!
if errorlevel 1 (
    echo [ERROR] Could not activate the power plan.
    set "RC=1"
) else (
    powercfg /getactivescheme | find /i "!ULT!" >nul 2>&1 && echo [OK] Plan active: !ULT!
)
echo [INFO] Laptops: these values apply to AC power only - keep the charger connected while gaming.

echo ------------------------------------------------------------
if "!RC!"=="0" (echo Done - Wistrs Team) else (echo Finished with warnings - Wistrs Team)
if "%SILENT%"=="0" pause
exit /b !RC!
