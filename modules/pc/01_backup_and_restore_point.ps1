<#
===============================================================================
 Wistrs Team | PC & Real-Time Game Optimization Suite
 File    : modules/pc/01_backup_and_restore_point.ps1
 Author  : Wistrs Team
 Purpose : Runs BEFORE any modification:
             * creates a Windows System Restore Point
             * exports every registry key the suite touches (.reg)
             * exports the active Power Plan (.pow) and plan list
             * snapshots service start types, scheduled-task states,
               MMAgent, pagefile, NTFS, TCP and BCD settings
           Backups go to  %ProgramData%\WistrsTeam\PCGameOptimizer\backups\<timestamp>
           and the FIRST backup is also kept forever as  backups\original
           (the Full Restore module always restores from "original", so running
           the optimizer twice can never overwrite your true baseline).
 Usage   : powershell -ExecutionPolicy Bypass -File 01_backup_and_restore_point.ps1 [-Silent]
===============================================================================
#>
param([switch]$Silent)
$ErrorActionPreference = 'Continue'

# ---- Administrator enforcement (auto-relaunch with RunAs) -------------------
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $relaunch = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"{0}"' -f $PSCommandPath))
    foreach ($k in $PSBoundParameters.Keys) {
        $v = $PSBoundParameters[$k]
        if ($v -is [System.Management.Automation.SwitchParameter]) { if ($v.IsPresent) { $relaunch += "-$k" } }
        else { $relaunch += "-$k"; $relaunch += ('"{0}"' -f $v) }
    }
    Start-Process -FilePath 'powershell.exe' -ArgumentList $relaunch -Verb RunAs
    exit 0
}

$Team = 'Wistrs Team'
function Say([string]$m, [string]$c = 'Cyan') { Write-Host "[$Team] $m" -ForegroundColor $c }

$Data = $env:WISTRS_DATA_DIR
if (-not $Data) { $Data = Join-Path $env:ProgramData 'WistrsTeam\PCGameOptimizer' }
$BackupRoot = Join-Path $Data 'backups'
$Stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$Dir = Join-Path $BackupRoot $Stamp
$RegDir = Join-Path $Dir 'registry'
try { New-Item -ItemType Directory -Force -Path $RegDir | Out-Null }
catch { Say "Cannot create backup folder: $($_.Exception.Message)" 'Red'; exit 1 }

Write-Host "============================================================"
Write-Host "  $Team - Backup & Restore Point"
Write-Host "============================================================"

# ---- 1. System Restore Point -------------------------------------------------
$rpStatus = 'not attempted'
$rpKey = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\SystemRestore'
$oldFreq = $null
try {
    $oldFreq = (Get-ItemProperty -Path $rpKey -Name SystemRestorePointCreationFrequency -ErrorAction SilentlyContinue).SystemRestorePointCreationFrequency
    Enable-ComputerRestore -Drive "$($env:SystemDrive)\" -ErrorAction Stop
    # Windows normally allows one restore point per 24h; allow ours now.
    Set-ItemProperty -Path $rpKey -Name SystemRestorePointCreationFrequency -Value 0 -Type DWord -ErrorAction SilentlyContinue
    Checkpoint-Computer -Description "Wistrs Team Optimizer - Before Tweaks $Stamp" -RestorePointType MODIFY_SETTINGS -ErrorAction Stop
    $rpStatus = 'created'
    Say 'System Restore Point created.' 'Green'
}
catch {
    $rpStatus = "failed: $($_.Exception.Message)"
    Say "Restore point NOT created ($($_.Exception.Message)). Registry/service backups continue." 'Yellow'
}
finally {
    if ($null -ne $oldFreq) { Set-ItemProperty -Path $rpKey -Name SystemRestorePointCreationFrequency -Value $oldFreq -Type DWord -ErrorAction SilentlyContinue }
    else { Remove-ItemProperty -Path $rpKey -Name SystemRestorePointCreationFrequency -ErrorAction SilentlyContinue }
}

# ---- 2. Registry exports -----------------------------------------------------
$RegKeys = @(
    'HKCU\Control Panel\Desktop',
    'HKCU\Control Panel\Mouse',
    'HKCU\Control Panel\Keyboard',
    'HKCU\Control Panel\Accessibility\StickyKeys',
    'HKCU\Control Panel\Accessibility\ToggleKeys',
    'HKCU\Control Panel\Accessibility\Keyboard Response',
    'HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\VisualEffects',
    'HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced',
    'HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize',
    'HKCU\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager',
    'HKCU\Software\Microsoft\Windows\CurrentVersion\GameDVR',
    'HKCU\Software\Microsoft\Windows\DWM',
    'HKCU\Software\Microsoft\GameBar',
    'HKCU\System\GameConfigStore',
    'HKLM\SYSTEM\CurrentControlSet\Services\mouclass\Parameters',
    'HKLM\SYSTEM\CurrentControlSet\Services\kbdclass\Parameters',
    'HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile',
    'HKLM\SYSTEM\CurrentControlSet\Services\Tcpip\Parameters',
    'HKLM\SYSTEM\CurrentControlSet\Control\GraphicsDrivers',
    'HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management',
    'HKLM\SYSTEM\CurrentControlSet\Control\FileSystem',
    'HKLM\SYSTEM\CurrentControlSet\Control\PriorityControl',
    'HKLM\SYSTEM\CurrentControlSet\Control\Power',
    'HKLM\SOFTWARE\Policies\Microsoft\Windows\DataCollection',
    'HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\DataCollection',
    'HKLM\SOFTWARE\Policies\Microsoft\Windows\CloudContent',
    'HKLM\SOFTWARE\Policies\Microsoft\Windows\DeliveryOptimization',
    'HKLM\SOFTWARE\Policies\Microsoft\Windows\AdvertisingInfo',
    'HKLM\SOFTWARE\Policies\Microsoft\Windows\GameDVR',
    'HKLM\SOFTWARE\Microsoft\Windows\Windows Error Reporting',
    'HKLM\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}',
    'HKLM\SOFTWARE\Microsoft\DirectX\UserGpuPreferences',
    'HKCU\Software\Microsoft\DirectX\UserGpuPreferences'
)
$regOk = 0
foreach ($key in $RegKeys) {
    $file = Join-Path $RegDir ((($key -replace '[\\:\s{}]', '_')) + '.reg')
    & reg.exe export $key $file /y 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0 -and (Test-Path $file)) { $regOk++ }
}
Say "Registry keys exported: $regOk / $($RegKeys.Count) (missing keys are normal)." 'Green'

# ---- 3. Power plan -----------------------------------------------------------
$planGuid = ''
try {
    $active = (powercfg /getactivescheme | Out-String)
    $planGuid = [regex]::Match($active, '[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}').Value
    if ($planGuid) {
        powercfg /export (Join-Path $Dir 'active_power_plan.pow') $planGuid | Out-Null
        Set-Content -Path (Join-Path $Dir 'power_plan_guid.txt') -Value $planGuid -Encoding ASCII
    }
    powercfg /list | Out-File (Join-Path $Dir 'power_plans.txt') -Encoding UTF8
    Say "Power plan backed up: $planGuid" 'Green'
}
catch { Say "Power plan backup issue: $($_.Exception.Message)" 'Yellow' }

# ---- 4. Services (start type incl. delayed-auto) -----------------------------
$Services = @('DiagTrack', 'dmwappushservice', 'SysMain', 'WerSvc', 'DoSvc', 'MapsBroker', 'RetailDemo', 'Fax',
    'WMPNetworkSvc', 'lfsvc', 'diagnosticshub.standardcollector.service', 'wisvc', 'PhoneSvc')
$svcState = @()
foreach ($n in $Services) {
    $p = "HKLM:\SYSTEM\CurrentControlSet\Services\$n"
    if (Test-Path $p) {
        $pr = Get-ItemProperty $p
        $st = (Get-Service -Name $n -ErrorAction SilentlyContinue)
        $svcState += [pscustomobject]@{
            Name = $n; Start = $pr.Start; DelayedAutostart = $pr.DelayedAutostart
            Status = $(if ($st) { $st.Status.ToString() } else { 'Unknown' })
        }
    }
}
ConvertTo-Json -InputObject @($svcState) -Depth 3 | Set-Content (Join-Path $Dir 'services_state.json') -Encoding UTF8

# ---- 5. Scheduled tasks ------------------------------------------------------
$Tasks = @(
    '\Microsoft\Windows\Application Experience\Microsoft Compatibility Appraiser',
    '\Microsoft\Windows\Application Experience\ProgramDataUpdater',
    '\Microsoft\Windows\Application Experience\StartupAppTask',
    '\Microsoft\Windows\Customer Experience Improvement Program\Consolidator',
    '\Microsoft\Windows\Customer Experience Improvement Program\UsbCeip',
    '\Microsoft\Windows\Customer Experience Improvement Program\KernelCeipTask',
    '\Microsoft\Windows\Feedback\Siuf\DmClient',
    '\Microsoft\Windows\Feedback\Siuf\DmClientOnScenarioDownload',
    '\Microsoft\Windows\Windows Error Reporting\QueueReporting',
    '\Microsoft\Windows\DiskDiagnostic\Microsoft-Windows-DiskDiagnosticDataCollector',
    '\Microsoft\Windows\Maps\MapsUpdateTask',
    '\Microsoft\Windows\Maps\MapsToastTask',
    '\Microsoft\Windows\NetTrace\GatherNetworkInfo'
)
$taskState = @()
foreach ($t in $Tasks) {
    $tp = (Split-Path $t -Parent) + '\'
    $tn = Split-Path $t -Leaf
    $task = Get-ScheduledTask -TaskPath $tp -TaskName $tn -ErrorAction SilentlyContinue
    if ($task) { $taskState += [pscustomobject]@{ Path = $tp; Name = $tn; State = $task.State.ToString() } }
}
ConvertTo-Json -InputObject @($taskState) -Depth 3 | Set-Content (Join-Path $Dir 'tasks_state.json') -Encoding UTF8

# ---- 6. MMAgent, pagefile, NTFS, TCP, BCD ------------------------------------
try { Get-MMAgent | Select-Object ApplicationLaunchPrefetching, ApplicationPreLaunch, MemoryCompression, PageCombining |
        ConvertTo-Json | Set-Content (Join-Path $Dir 'mmagent.json') -Encoding UTF8 } catch {}
try {
    $cs = Get-CimInstance Win32_ComputerSystem
    $pf = @(Get-CimInstance Win32_PageFileSetting | Select-Object Name, InitialSize, MaximumSize)
    [pscustomobject]@{ AutomaticManagedPagefile = $cs.AutomaticManagedPagefile; Settings = $pf } |
        ConvertTo-Json -Depth 4 | Set-Content (Join-Path $Dir 'pagefile.json') -Encoding UTF8
}
catch {}
try {
    $fs = @()
    foreach ($q in 'disablelastaccess', 'memoryusage', 'disabledeletenotify', 'disable8dot3') { $fs += (fsutil behavior query $q 2>&1 | Out-String).Trim() }
    $fs | Set-Content (Join-Path $Dir 'fsutil_state.txt') -Encoding UTF8
}
catch {}
try { netsh int tcp show global | Out-File (Join-Path $Dir 'netsh_tcp_global.txt') -Encoding UTF8 } catch {}
try {
    bcdedit /enum "{current}" | Out-File (Join-Path $Dir 'bcd_current.txt') -Encoding UTF8
    bcdedit /export (Join-Path $Dir 'bcd_store.bak') | Out-Null
}
catch {}

# ---- 7. Manifest + baseline ("original") -------------------------------------
$manifest = [pscustomobject]@{
    Team = $Team; Timestamp = (Get-Date).ToString('s'); Computer = $env:COMPUTERNAME
    RestorePoint = $rpStatus; RegistryKeysExported = $regOk; PowerPlanGuid = $planGuid
    ServicesTracked = $svcState.Count; TasksTracked = $taskState.Count; Folder = $Dir
}
$manifest | ConvertTo-Json | Set-Content (Join-Path $Dir 'manifest.json') -Encoding UTF8
Set-Content -Path (Join-Path $BackupRoot 'latest.txt') -Value $Dir -Encoding UTF8

$orig = Join-Path $BackupRoot 'original'
if (-not (Test-Path (Join-Path $orig 'manifest.json'))) {
    New-Item -ItemType Directory -Force -Path $orig | Out-Null
    Copy-Item -Path (Join-Path $Dir '*') -Destination $orig -Recurse -Force
    Say "Baseline ('original') backup saved: $orig" 'Green'
}
else { Say 'Baseline backup already exists - kept untouched.' 'Gray' }

Write-Host "------------------------------------------------------------"
Say "Backup complete: $Dir" 'Green'
if ($regOk -eq 0) { Say 'WARNING: no registry keys could be exported.' 'Yellow' }
if (-not $Silent) { Read-Host 'Press Enter to close' | Out-Null }
exit 0
