@echo off
:: ===========================================================================
::  Wistrs Team | PC & Real-Time Game Optimization Suite
::  File   : modules\pc\05_network_latency_optimizer.bat
::  Author : Wistrs Team
::  Purpose: Lower gaming ping / packet loss:
::             - TCP/IP stack tuning with netsh (RSC off, ECN off, timestamps off,
::               heuristics off, autotuning normal, initial RTO 2000)
::             - Disables Nagle's algorithm on every ACTIVE interface
::               (TcpAckFrequency=1, TCPNoDelay=1, TcpDelAckTicks=0)
::             - Network adapter tuning: receive/transmit buffers, Energy
::               Efficient Ethernet / green modes off, power-off-device disabled
::             - Flushes DNS cache
::           Original adapter/interface values are saved once to
::           backups\network_adapter_state.json and backups\nagle_state.json.
::  Note   : a physical adapter may reconnect for 1-2 seconds when tuned.
::  Usage  : 05_network_latency_optimizer.bat [/silent]
:: ===========================================================================
setlocal EnableExtensions EnableDelayedExpansion
title Wistrs Team - Network Latency Optimizer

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
set "WISTRS_DATA_DIR=!DATA!"

echo ============================================================
echo   Wistrs Team - Network Latency Optimizer
echo ============================================================

:: ---- Safety: ensure a baseline backup exists --------------------------------
if not exist "!DATA!\backups\original\manifest.json" (
    echo [Wistrs Team] No baseline backup found - creating one first...
    powershell -NoProfile -ExecutionPolicy Bypass -File "!HERE!01_backup_and_restore_point.ps1" -Silent
)

:: ---- 1. TCP/IP global tuning --------------------------------------------------
echo [1/4] Tuning TCP/IP stack...
call :Net "int tcp set global autotuninglevel=normal"
call :Net "int tcp set global rss=enabled"
call :Net "int tcp set global rsc=disabled"
call :Net "int tcp set global ecncapability=disabled"
call :Net "int tcp set global timestamps=disabled"
call :Net "int tcp set global initialRto=2000"
call :Net "int tcp set global nonsackrttresiliency=disabled"
call :Net "int tcp set heuristics disabled"

:: ---- 2. Nagle off + adapter tuning (embedded PowerShell) -----------------------
echo [2/4] Disabling Nagle's algorithm and tuning adapters...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$t=[IO.File]::ReadAllText('%~f0'); $m=$t.LastIndexOf('::PSBEGIN'); & ([scriptblock]::Create($t.Substring($m+9)))"
if errorlevel 1 set "RC=1"

:: ---- 3. DNS ----------------------------------------------------------------------
echo [3/4] Flushing DNS cache...
ipconfig /flushdns >nul 2>&1

:: ---- 4. Report ---------------------------------------------------------------------
echo [4/4] Current TCP global settings:
netsh int tcp show global | findstr /i "Autotuning Receive-Side RSC ECN Timestamps Initial"
echo ------------------------------------------------------------
echo   Done - Wistrs Team. A restart is recommended for registry changes.
echo ------------------------------------------------------------
if "%SILENT%"=="0" pause
exit /b !RC!

:Net
netsh %~1 >nul 2>&1
if errorlevel 1 (echo     [skip] netsh %~1) else (echo     [ok]   netsh %~1)
exit /b 0

::PSBEGIN
$ErrorActionPreference = 'SilentlyContinue'
$Team = 'Wistrs Team'
$Data = $env:WISTRS_DATA_DIR
if (-not $Data) { $Data = Join-Path $env:ProgramData 'WistrsTeam\PCGameOptimizer' }
$BackupRoot = Join-Path $Data 'backups'
New-Item -ItemType Directory -Force -Path $BackupRoot | Out-Null

# ---- A. Nagle's algorithm off on active interfaces ----------------------------
$ifRoot = 'HKLM:\SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces'
$nagleState = @()
$count = 0
foreach ($k in (Get-ChildItem $ifRoot)) {
    $p = Get-ItemProperty $k.PSPath
    $ips = (@($p.DhcpIPAddress) + @($p.IPAddress)) | Where-Object { $_ -and $_ -ne '0.0.0.0' }
    if (@($ips).Count -gt 0) {
        $nagleState += [pscustomobject]@{
            Key = $k.Name; TcpAckFrequency = $p.TcpAckFrequency; TCPNoDelay = $p.TCPNoDelay; TcpDelAckTicks = $p.TcpDelAckTicks
        }
        New-ItemProperty -Path $k.PSPath -Name 'TcpAckFrequency' -Value 1 -PropertyType DWord -Force | Out-Null
        New-ItemProperty -Path $k.PSPath -Name 'TCPNoDelay' -Value 1 -PropertyType DWord -Force | Out-Null
        New-ItemProperty -Path $k.PSPath -Name 'TcpDelAckTicks' -Value 0 -PropertyType DWord -Force | Out-Null
        $count++
    }
}
$nagleFile = Join-Path $BackupRoot 'nagle_state.json'
if (-not (Test-Path $nagleFile)) { ConvertTo-Json -InputObject @($nagleState) -Depth 3 | Set-Content $nagleFile -Encoding UTF8 }
Write-Host "     [ok]   Nagle disabled on $count active interface(s)"

# ---- B. Physical adapter tuning -------------------------------------------------
$adState = @()
$tuned = 0
$powerKeywords = @('*EEE', 'EEE', 'EnableGreenEthernet', 'GreenEthernet', 'AdvancedEEE', 'PowerSavingMode', 'ULPMode')
$bufferTargets = @{ '*ReceiveBuffers' = 512; '*TransmitBuffers' = 256 }

foreach ($a in (Get-NetAdapter -Physical | Where-Object { $_.Status -eq 'Up' })) {
    $props = @(Get-NetAdapterAdvancedProperty -Name $a.Name)
    foreach ($kw in $powerKeywords) {
        $pr = $props | Where-Object { $_.RegistryKeyword -eq $kw } | Select-Object -First 1
        if ($pr -and "$($pr.RegistryValue)" -ne '0') {
            $adState += [pscustomobject]@{ Adapter = $a.Name; Keyword = $kw; Old = "$($pr.RegistryValue)" }
            Set-NetAdapterAdvancedProperty -Name $a.Name -RegistryKeyword $kw -RegistryValue '0' -NoRestart
            $tuned++
        }
    }
    foreach ($kw in $bufferTargets.Keys) {
        $pr = $props | Where-Object { $_.RegistryKeyword -eq $kw } | Select-Object -First 1
        if ($pr) {
            $target = [int]$bufferTargets[$kw]
            if ($pr.NumericParameterMaxValue -and $target -gt [int]$pr.NumericParameterMaxValue) { $target = [int]$pr.NumericParameterMaxValue }
            if ($pr.NumericParameterMinValue -and $target -lt [int]$pr.NumericParameterMinValue) { $target = [int]$pr.NumericParameterMinValue }
            if ("$($pr.RegistryValue)" -ne "$target") {
                $adState += [pscustomobject]@{ Adapter = $a.Name; Keyword = $kw; Old = "$($pr.RegistryValue)" }
                Set-NetAdapterAdvancedProperty -Name $a.Name -RegistryKeyword $kw -RegistryValue "$target" -NoRestart
                $tuned++
            }
        }
    }
    $pm = Get-NetAdapterPowerManagement -Name $a.Name
    if ($pm -and "$($pm.AllowComputerToTurnOffDevice)" -eq 'Enabled') {
        $adState += [pscustomobject]@{ Adapter = $a.Name; Keyword = 'AllowComputerToTurnOffDevice'; Old = 'Enabled' }
        Set-NetAdapterPowerManagement -Name $a.Name -AllowComputerToTurnOffDevice Disabled
        $tuned++
    }
}
$adFile = Join-Path $BackupRoot 'network_adapter_state.json'
if (-not (Test-Path $adFile)) { ConvertTo-Json -InputObject @($adState) -Depth 3 | Set-Content $adFile -Encoding UTF8 }
Write-Host "     [ok]   $tuned adapter setting(s) tuned (buffers / power saving)"
exit 0
