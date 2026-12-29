@echo off
:: ===========================================================================
::  Wistrs Team | PC & Real-Time Game Optimization Suite
::  File   : modules\pc\04_deep_junk_cleaner.bat
::  Author : Wistrs Team
::  Purpose: Safe deep clean:
::             %TEMP% (all users), C:\Windows\Temp, Prefetch,
::             DirectX Shader Cache (SAFE MODE: only files older than 14 days,
::             so games do not have to recompile shaders = no new stutter),
::             Windows Update download cache, WER report queue,
::             browser caches (Chrome / Edge / Brave / Firefox - cache only,
::             never cookies, passwords or history),
::             DISM component store cleanup (no /ResetBase).
::  Usage  : 04_deep_junk_cleaner.bat [/silent]
:: ===========================================================================
setlocal EnableExtensions EnableDelayedExpansion
title Wistrs Team - Deep Junk Cleaner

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

echo ============================================================
echo   Wistrs Team - Deep Junk Cleaner
echo ============================================================

set "FREE_BEFORE=0"
for /f %%F in ('powershell -NoProfile -Command "[math]::Round((Get-PSDrive C).Free/1MB)"') do set "FREE_BEFORE=%%F"

:: ---- 1. Temp folders ---------------------------------------------------------
echo [1/7] Temporary files...
call :CleanDir "%TEMP%"
call :CleanDir "%SystemRoot%\Temp"
for /d %%U in ("%SystemDrive%\Users\*") do call :CleanDir "%%U\AppData\Local\Temp"

:: ---- 2. Prefetch -------------------------------------------------------------
echo [2/7] Prefetch...
call :CleanDir "%SystemRoot%\Prefetch"

:: ---- 3. Shader cache (safe mode: older than 14 days only) -----------------------
echo [3/7] DirectX shader cache (safe mode, files older than 14 days)...
if exist "%LOCALAPPDATA%\D3DSCache" forfiles /p "%LOCALAPPDATA%\D3DSCache" /s /d -14 /c "cmd /c del /f /q @path" >nul 2>&1

:: ---- 4. Windows Update download cache + WER queue ---------------------------------
echo [4/7] Windows Update cache and error-report queue...
set "WU_WAS=0"
set "BITS_WAS=0"
sc query wuauserv | find "RUNNING" >nul && set "WU_WAS=1"
sc query bits | find "RUNNING" >nul && set "BITS_WAS=1"
net stop wuauserv >nul 2>&1
net stop bits >nul 2>&1
call :CleanDir "%SystemRoot%\SoftwareDistribution\Download"
if "!WU_WAS!"=="1" net start wuauserv >nul 2>&1
if "!BITS_WAS!"=="1" net start bits >nul 2>&1
call :CleanDir "%ProgramData%\Microsoft\Windows\WER\ReportQueue"
call :CleanDir "%ProgramData%\Microsoft\Windows\WER\Temp"

:: ---- 5. Browser caches ----------------------------------------------------------
echo [5/7] Browser caches (cache only)...
for %%B in ("Google\Chrome" "Microsoft\Edge" "BraveSoftware\Brave-Browser") do (
    if exist "%LOCALAPPDATA%\%%~B\User Data" (
        for /d %%P in ("%LOCALAPPDATA%\%%~B\User Data\*") do (
            call :CleanDir "%%P\Cache"
            call :CleanDir "%%P\Code Cache"
            call :CleanDir "%%P\GPUCache"
        )
    )
)
if exist "%LOCALAPPDATA%\Mozilla\Firefox\Profiles" (
    for /d %%P in ("%LOCALAPPDATA%\Mozilla\Firefox\Profiles\*") do call :CleanDir "%%P\cache2"
)

:: ---- 6. DISM component cleanup -----------------------------------------------------
echo [6/7] Component store cleanup (DISM) - this can take several minutes...
Dism.exe /Online /Cleanup-Image /StartComponentCleanup /NoRestart /Quiet
if errorlevel 1 (
    echo [WARN] DISM reported a warning/error ^(non-fatal^).
    set "RC=0"
)

:: ---- 7. Report ----------------------------------------------------------------------
echo [7/7] Calculating freed space...
set "FREE_AFTER=0"
for /f %%F in ('powershell -NoProfile -Command "[math]::Round((Get-PSDrive C).Free/1MB)"') do set "FREE_AFTER=%%F"
set /a FREED=FREE_AFTER-FREE_BEFORE
if !FREED! LSS 0 set "FREED=0"
echo ------------------------------------------------------------
echo   Freed approximately !FREED! MB on C:  - Wistrs Team
echo ------------------------------------------------------------
if "%SILENT%"=="0" pause
exit /b !RC!

:: ---------------------------------------------------------------------------
:CleanDir
if not exist "%~1" exit /b 0
:: Never touch _MEI* folders: the running app unpacks its own modules there
del /f /q "%~1\*" >nul 2>&1
for /d %%D in ("%~1\*") do (echo %%~nxD| findstr /b /i "_MEI" >nul || rd /s /q "%%D" >nul 2>&1)
exit /b 0
