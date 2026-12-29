@echo off
:: ===========================================================================
::  Wistrs Team | PC & Real-Time Game Optimization Suite
::  File   : modules\pc\06_storage_and_fs_tweak.bat
::  Author : Wistrs Team
::  Purpose: NTFS + storage tuning adapted to detected hardware:
::             - fsutil behavior set disablelastaccess 1
::             - fsutil behavior set memoryusage 2         (only when RAM >= 8GB)
::             - SSD : TRIM enabled + Optimize-Volume -ReTrim
::             - HDD : analysis only (Windows scheduled defrag stays enabled)
::             - Pagefile sized dynamically from physical RAM (fixed size on C:,
::               clamped to 25%% of free space; RAM > 32GB keeps system-managed)
::  Usage  : 06_storage_and_fs_tweak.bat [/ssd|/hdd] [/ram<GB>] [/silent]
::           (without /ssd|/hdd and /ram<GB> the script detects them itself)
::  Note   : pagefile changes take effect after a restart.
:: ===========================================================================
setlocal EnableExtensions EnableDelayedExpansion
title Wistrs Team - Storage and File System Tweaks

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
set "WISTRS_STORAGE=auto"
set "WISTRS_RAMGB=0"
for %%A in (%*) do (
    set "ARG=%%A"
    if /i "%%A"=="/silent" set "SILENT=1"
    if /i "%%A"=="/ssd" set "WISTRS_STORAGE=ssd"
    if /i "%%A"=="/hdd" set "WISTRS_STORAGE=hdd"
    if /i "!ARG:~0,4!"=="/ram" set "WISTRS_RAMGB=!ARG:~4!"
)
set "RC=0"
set "HERE=%~dp0"
set "DATA=%ProgramData%\WistrsTeam\PCGameOptimizer"
if defined WISTRS_DATA_DIR set "DATA=%WISTRS_DATA_DIR%"
set "WISTRS_DATA_DIR=!DATA!"

echo ============================================================
echo   Wistrs Team - Storage and File System Tweaks
echo ============================================================

:: ---- Safety: ensure a baseline backup exists --------------------------------
if not exist "!DATA!\backups\original\manifest.json" (
    echo [Wistrs Team] No baseline backup found - creating one first...
    powershell -NoProfile -ExecutionPolicy Bypass -File "!HERE!01_backup_and_restore_point.ps1" -Silent
)

:: ---- Detect RAM if not provided ---------------------------------------------------
if "!WISTRS_RAMGB!"=="0" (
    for /f %%R in ('powershell -NoProfile -Command "[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB)"') do set "WISTRS_RAMGB=%%R"
)
echo [INFO] Storage mode: !WISTRS_STORAGE!   RAM: !WISTRS_RAMGB! GB

:: ---- 1. NTFS behavior ------------------------------------------------------------------
echo [1/3] NTFS behavior...
fsutil behavior set disablelastaccess 1 >nul 2>&1
if errorlevel 1 (echo     [skip] disablelastaccess) else (echo     [ok]   disablelastaccess = 1)
set /a RAMN=!WISTRS_RAMGB! 2>nul
if !RAMN! GEQ 8 (
    fsutil behavior set memoryusage 2 >nul 2>&1
    if errorlevel 1 (echo     [skip] memoryusage) else (echo     [ok]   memoryusage = 2)
) else (
    echo     [info] memoryusage left at default ^(RAM below 8GB^)
)

:: ---- 2 + 3. TRIM / defrag policy and pagefile (embedded PowerShell) ---------------------
echo [2/3] TRIM / defrag policy and pagefile sizing...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$t=[IO.File]::ReadAllText('%~f0'); $m=$t.LastIndexOf('::PSBEGIN'); & ([scriptblock]::Create($t.Substring($m+9)))"
if errorlevel 1 set "RC=1"

echo [3/3] Result:
fsutil behavior query disablelastaccess
fsutil behavior query memoryusage
echo ------------------------------------------------------------
echo   Done - Wistrs Team. Restart Windows to apply pagefile changes.
echo ------------------------------------------------------------
if "%SILENT%"=="0" pause
exit /b !RC!

::PSBEGIN
$ErrorActionPreference = 'SilentlyContinue'
$Team = 'Wistrs Team'

# ---- Storage type ----------------------------------------------------------------
$mode = $env:WISTRS_STORAGE
if ($mode -ne 'ssd' -and $mode -ne 'hdd') {
    $isSsd = $false
    try {
        $dn = (Get-Partition -DriveLetter C -ErrorAction Stop).DiskNumber
        $pd = Get-PhysicalDisk | Where-Object { $_.DeviceId -eq "$dn" } | Select-Object -First 1
        $isSsd = ($pd.MediaType -eq 'SSD') -or ($pd.BusType -eq 'NVMe')
    } catch {}
    $mode = $(if ($isSsd) { 'ssd' } else { 'hdd' })
}

if ($mode -eq 'ssd') {
    fsutil behavior set DisableDeleteNotify 0 | Out-Null
    try {
        Optimize-Volume -DriveLetter C -ReTrim -ErrorAction Stop | Out-Null
        Write-Host '     [ok]   SSD: TRIM enabled and ReTrim executed on C:'
    } catch { Write-Host "     [skip] ReTrim failed: $($_.Exception.Message)" }
}
else {
    try {
        $an = Optimize-Volume -DriveLetter C -Analyze -Verbose 4>&1 | Out-String
        $line = ($an -split "`r?`n" | Where-Object { $_ -match '%' } | Select-Object -First 1)
        Write-Host "     [ok]   HDD: no TRIM. Fragmentation analysis: $line"
    } catch { Write-Host '     [info] HDD: analysis unavailable; scheduled defrag remains enabled.' }
}

# ---- Pagefile sizing -------------------------------------------------------------------
$ramGB = 0
[int]::TryParse($env:WISTRS_RAMGB, [ref]$ramGB) | Out-Null
if ($ramGB -le 0) { $ramGB = [int][math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB) }
$ramMB = $ramGB * 1024

if ($ramGB -gt 32) {
    Write-Host "     [info] RAM $ramGB GB: pagefile left system-managed."
    exit 0
}
if ($ramGB -le 4) { $init = [int](1.5 * $ramMB); $max = [int](3 * $ramMB) }
elseif ($ramGB -le 8) { $init = $ramMB; $max = [int](1.5 * $ramMB) }
elseif ($ramGB -le 16) { $init = 4096; $max = 8192 }
else { $init = 4096; $max = 4096 }

$freeMB = [int]((Get-PSDrive C).Free / 1MB)
$cap = [int]($freeMB * 0.25)
if ($max -gt $cap) { $max = $cap }
if ($init -gt $max) { $init = $max }
if ($max -lt 1024) {
    Write-Host "     [skip] Not enough free space on C: for a safe pagefile change."
    exit 0
}

try {
    $cs = Get-CimInstance Win32_ComputerSystem
    if ($cs.AutomaticManagedPagefile) { Set-CimInstance -InputObject $cs -Property @{ AutomaticManagedPagefile = $false } -ErrorAction Stop }
    $pf = Get-CimInstance Win32_PageFileSetting | Where-Object { $_.Name -like 'C:*' } | Select-Object -First 1
    if (-not $pf) {
        New-CimInstance -ClassName Win32_PageFileSetting -Property @{ Name = 'C:\pagefile.sys' } -ErrorAction Stop | Out-Null
        $pf = Get-CimInstance Win32_PageFileSetting | Where-Object { $_.Name -like 'C:*' } | Select-Object -First 1
    }
    Set-CimInstance -InputObject $pf -Property @{ InitialSize = [uint32]$init; MaximumSize = [uint32]$max } -ErrorAction Stop
    Write-Host "     [ok]   Pagefile C: fixed $init MB - $max MB (RAM $ramGB GB). Restart required."
}
catch {
    Write-Host "     [skip] Pagefile change failed: $($_.Exception.Message)"
    # SAFETY: never leave the PC without a pagefile - switch back to system-managed.
    try {
        $cs2 = Get-CimInstance Win32_ComputerSystem
        if (-not $cs2.AutomaticManagedPagefile) {
            Set-CimInstance -InputObject $cs2 -Property @{ AutomaticManagedPagefile = $true } -ErrorAction Stop
            Write-Host "     [ok]   Pagefile returned to system-managed (no change applied)."
        }
    }
    catch { Write-Host "     [WARN] Could not re-enable automatic pagefile. Open System Properties > Advanced > Performance > Virtual memory and tick 'Automatically manage'." }
    exit 1
}
exit 0
