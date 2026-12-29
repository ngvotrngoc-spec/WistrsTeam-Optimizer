@echo off
:: ===========================================================================
::  Wistrs Team | PC & Real-Time Game Optimization Suite
::  File   : modules\pc\08_bcdedit_timer_resolution.bat
::  Author : Wistrs Team
::  Purpose: Tunes the Windows timer for lower input lag and steadier frame times
::             bcdedit /set useplatformtick yes
::             bcdedit /set disabledynamictick yes
::           Also removes "useplatformclock" if it was forced on (it hurts
::           latency on modern CPUs).
::  Hardware safety checks (the script SKIPS or WARNS when):
::             - running inside a virtual machine           -> skipped
::             - laptop currently running on battery        -> skipped
::             - bcdedit unavailable                        -> skipped
::           A BCD store backup is exported before any change.
::  Revert : modules\restore\16_full_system_restore.ps1  (deletes both values or
::           restores the original ones) - or manually:
::             bcdedit /deletevalue useplatformtick
::             bcdedit /deletevalue disabledynamictick
::  Usage  : 08_bcdedit_timer_resolution.bat [/silent]     (restart required)
:: ===========================================================================
setlocal EnableExtensions EnableDelayedExpansion
title Wistrs Team - Timer Resolution (bcdedit)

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
echo   Wistrs Team - Timer Resolution Tuning (bcdedit)
echo ============================================================

:: ---- Safety 1: bcdedit available -------------------------------------------------
where bcdedit >nul 2>&1
if errorlevel 1 (
    echo [SKIP] bcdedit was not found on this system.
    goto :finish
)

:: ---- Safety 2: virtual machine ----------------------------------------------------
set "SYSMODEL=unknown"
for /f "usebackq delims=" %%M in (`powershell -NoProfile -Command "$c=Get-CimInstance Win32_ComputerSystem; ($c.Manufacturer+' '+$c.Model)"`) do set "SYSMODEL=%%M"
set "ISVM=0"
echo !SYSMODEL! | findstr /i /c:"vmware" /c:"virtualbox" /c:"virtual machine" /c:"qemu" /c:"kvm" /c:"xen" /c:"parallels" >nul && set "ISVM=1"
if "!ISVM!"=="1" (
    echo [SKIP] Virtual machine detected [!SYSMODEL!] - timer tweaks are not applied in VMs.
    goto :finish
)

:: ---- Safety 3: laptop on battery --------------------------------------------------
set "ONBATT=0"
for /f "usebackq delims=" %%B in (`powershell -NoProfile -Command "$b=Get-CimInstance Win32_Battery; if($b -and $b.BatteryStatus -eq 1){'1'}else{'0'}"`) do set "ONBATT=%%B"
if "!ONBATT!"=="1" (
    echo [SKIP] Laptop is running on battery. Plug in the charger and run again:
    echo        disabling the dynamic tick raises idle power draw.
    goto :finish
)

:: ---- Safety 4: baseline backup + BCD export ----------------------------------------
if not exist "!DATA!\backups\original\manifest.json" (
    echo [Wistrs Team] No baseline backup found - creating one first...
    powershell -NoProfile -ExecutionPolicy Bypass -File "!HERE!01_backup_and_restore_point.ps1" -Silent
)
if not exist "!DATA!\backups" mkdir "!DATA!\backups" >nul 2>&1
set "STAMP=manual"
for /f %%T in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set "STAMP=%%T"
bcdedit /export "!DATA!\backups\bcd_before_timer_!STAMP!.bak" >nul 2>&1
if errorlevel 1 (echo [WARN] BCD export failed - continuing; Windows keeps its own copy.) else (echo [OK] BCD store backed up.)

:: ---- Apply -------------------------------------------------------------------------
bcdedit /enum {current} | findstr /i "useplatformclock" >nul 2>&1
if not errorlevel 1 (
    echo [..] Removing forced useplatformclock...
    bcdedit /deletevalue useplatformclock >nul 2>&1
)

echo [..] useplatformtick = yes
bcdedit /set useplatformtick yes >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Could not set useplatformtick. Secure Boot or policy may block it.
    set "RC=1"
) else (
    echo [OK] useplatformtick enabled
)

echo [..] disabledynamictick = yes
bcdedit /set disabledynamictick yes >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Could not set disabledynamictick.
    set "RC=1"
) else (
    echo [OK] disabledynamictick enabled
)

echo ------------------------------------------------------------
echo Current values:
bcdedit /enum {current} | findstr /i "useplatformtick disabledynamictick useplatformclock"
echo ------------------------------------------------------------
echo A restart is required for the timer changes to take effect.

:finish
if "%SILENT%"=="0" pause
exit /b !RC!
