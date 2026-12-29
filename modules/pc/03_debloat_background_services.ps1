<#
===============================================================================
 Wistrs Team | PC & Real-Time Game Optimization Suite
 File    : modules/pc/03_debloat_background_services.ps1
 Author  : Wistrs Team
 Purpose : Safely reduces background load:
             * telemetry / DiagTrack / feedback / error-reporting services + tasks
             * consumer "suggested apps" content delivery
             * Delivery Optimization (peer-to-peer Windows Update uploads)
             * SysMain (Superfetch) - ONLY when it helps (SSD + >= 8GB RAM)
             * memory compression kept ON for <= 8GB RAM systems
           NEVER touched: Xbox services, Steam, Audio, Network/DHCP/DNS, Windows
           Update core, Defender, Plug and Play, GPU driver services.
           Every registry change is logged (old value) in
           backups\registry_changes.json so the Restore module can undo it exactly.
 Usage   : 03_debloat_background_services.ps1 [-SysMain Auto|Disable|Keep] [-Silent]
===============================================================================
#>
param(
    [ValidateSet('Auto', 'Disable', 'Keep')][string]$SysMain = 'Auto',
    [switch]$Silent
)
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

Write-Host "============================================================"
Write-Host "  $Team - Debloat Background Services"
Write-Host "============================================================"

# ---- Safety: baseline backup must exist --------------------------------------
if (-not (Test-Path (Join-Path $BackupRoot 'original\manifest.json'))) {
    Say 'No baseline backup found - creating one first...' 'Yellow'
    & (Join-Path $PSScriptRoot '01_backup_and_restore_point.ps1') -Silent
}

# ---- Protected services (hard safety list) -----------------------------------
$Protected = @('XblAuthManager', 'XblGameSave', 'XboxNetApiSvc', 'XboxGipSvc', 'GamingServices', 'GamingServicesNet',
    'Steam Client Service', 'SteamService', 'Audiosrv', 'AudioEndpointBuilder', 'AudioSrv', 'Dhcp', 'Dnscache', 'NlaSvc',
    'nsi', 'netprofm', 'WlanSvc', 'Wcmsvc', 'BFE', 'mpssvc', 'RpcSs', 'RpcEptMapper', 'DcomLaunch', 'PlugPlay',
    'wuauserv', 'WinDefend', 'EventLog', 'Winmgmt', 'LanmanWorkstation', 'LanmanServer', 'NVDisplay.ContainerLocalSystem',
    'AMD External Events Utility', 'igfxCUIService2.0.0.0', 'Spooler', 'Themes', 'UserManager', 'ProfSvc')

# ---- Helpers -------------------------------------------------------------------
$Changes = @(); $RegOk = 0; $SvcOk = 0; $TaskOk = 0
function Set-Reg([string]$Path, [string]$Name, $Value, [string]$Type = 'DWord') {
    try {
        if (-not (Test-Path $Path)) { New-Item -Path $Path -Force | Out-Null }
        $old = $null; $oldType = $null
        $item = Get-ItemProperty -Path $Path -Name $Name -ErrorAction SilentlyContinue
        if ($null -ne $item) { $old = $item.$Name; $oldType = (Get-Item -Path $Path).GetValueKind($Name).ToString() }
        New-ItemProperty -Path $Path -Name $Name -Value $Value -PropertyType $Type -Force | Out-Null
        $script:Changes += [pscustomobject]@{ Path = $Path; Name = $Name; Old = $old; OldType = $oldType; New = $Value }
        $script:RegOk++
    }
    catch { Say "Registry skipped: $Path\$Name ($($_.Exception.Message))" 'Yellow' }
}

function Save-Changes {
    $file = Join-Path $BackupRoot 'registry_changes.json'
    $existing = @()
    if (Test-Path $file) { try { $existing = @(Get-Content $file -Raw | ConvertFrom-Json) } catch { $existing = @() } }
    $seen = @{}
    foreach ($e in $existing) { $seen["$($e.Path)|$($e.Name)"] = $true }
    $merged = @($existing)
    foreach ($c in $script:Changes) { if (-not $seen.ContainsKey("$($c.Path)|$($c.Name)")) { $merged += $c } }   # keep FIRST (true original) value
    New-Item -ItemType Directory -Force -Path $BackupRoot | Out-Null
    ConvertTo-Json -InputObject @($merged) -Depth 4 | Set-Content $file -Encoding UTF8
}

function Set-Service-Mode([string]$Name, [string]$Mode) {
    if ($Protected -contains $Name) { Say "Protected service skipped: $Name" 'Yellow'; return }
    $s = Get-Service -Name $Name -ErrorAction SilentlyContinue
    if (-not $s) { return }
    try {
        if ($Mode -eq 'Disabled' -and $s.Status -eq 'Running') { Stop-Service -Name $Name -Force -ErrorAction SilentlyContinue }
        Set-Service -Name $Name -StartupType $Mode -ErrorAction Stop
        $script:SvcOk++
        Say "Service $Name -> $Mode" 'Gray'
    }
    catch {
        try {
            $val = 3; if ($Mode -eq 'Disabled') { $val = 4 }
            Set-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Services\$Name" -Name Start -Value $val -ErrorAction Stop
            $script:SvcOk++
            Say "Service $Name -> $Mode (registry)" 'Gray'
        }
        catch { Say "Service $Name could not be changed ($($_.Exception.Message))" 'Yellow' }
    }
}

# ---- Hardware facts (SysMain decision) -----------------------------------------
$isSsd = $false
try {
    $dn = (Get-Partition -DriveLetter C -ErrorAction Stop).DiskNumber
    $pd = Get-PhysicalDisk | Where-Object { $_.DeviceId -eq "$dn" } | Select-Object -First 1
    $isSsd = ($pd.MediaType -eq 'SSD') -or ($pd.BusType -eq 'NVMe')
}
catch {}
$ramGB = 8
try { $ramGB = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1) } catch {}
Say "Detected: system drive = $(if ($isSsd) { 'SSD' } else { 'HDD/unknown' }), RAM = $ramGB GB" 'White'

$disableSysMain = $false
switch ($SysMain) {
    'Disable' { $disableSysMain = $true }
    'Keep' { $disableSysMain = $false }
    default { $disableSysMain = ($isSsd -and $ramGB -ge 7.5) }
}

# ---- 1. Telemetry & feedback policies -------------------------------------------
Say 'Applying telemetry / feedback policies...'
$dc = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\DataCollection'
Set-Reg $dc 'AllowTelemetry' 0
Set-Reg $dc 'DoNotShowFeedbackNotifications' 1
Set-Reg 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\DataCollection' 'AllowTelemetry' 0
Set-Reg 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\AdvertisingInfo' 'DisabledByGroupPolicy' 1
Set-Reg 'HKLM:\SOFTWARE\Microsoft\Windows\Windows Error Reporting' 'Disabled' 1

# ---- 2. Consumer bloat / suggested apps ------------------------------------------
Say 'Disabling consumer content delivery (suggested apps, silent installs)...'
$cc = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\CloudContent'
Set-Reg $cc 'DisableWindowsConsumerFeatures' 1
Set-Reg $cc 'DisableSoftLanding' 1
$cdm = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager'
foreach ($n in 'ContentDeliveryAllowed', 'OemPreInstalledAppsEnabled', 'PreInstalledAppsEnabled', 'SilentInstalledAppsEnabled',
    'SystemPaneSuggestionsEnabled', 'SoftLandingEnabled', 'SubscribedContent-310093Enabled', 'SubscribedContent-338388Enabled',
    'SubscribedContent-338389Enabled', 'SubscribedContent-353698Enabled') { Set-Reg $cdm $n 0 }

# ---- 3. Delivery Optimization (background update uploads) ------------------------
Say 'Limiting Delivery Optimization (no peer-to-peer uploads)...'
Set-Reg 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\DeliveryOptimization' 'DODownloadMode' 0
Set-Service-Mode 'DoSvc' 'Manual'

# ---- 4. Background game-recording (Xbox services remain untouched) ---------------
Set-Reg 'HKCU:\System\GameConfigStore' 'GameDVR_Enabled' 0
Set-Reg 'HKCU:\Software\Microsoft\Windows\CurrentVersion\GameDVR' 'AppCaptureEnabled' 0

# ---- 5. Telemetry / diagnostic services ------------------------------------------
Say 'Disabling telemetry and diagnostic services...'
foreach ($n in 'DiagTrack', 'dmwappushservice', 'WerSvc', 'diagnosticshub.standardcollector.service', 'MapsBroker',
    'RetailDemo', 'Fax', 'WMPNetworkSvc', 'lfsvc', 'wisvc', 'PhoneSvc') { Set-Service-Mode $n 'Disabled' }

# ---- 6. SysMain (conditional) -------------------------------------------------------
if ($disableSysMain) {
    Say "SysMain: DISABLE (SSD + $ramGB GB RAM - prefetch adds little, saves I/O + RAM)" 'White'
    Set-Service-Mode 'SysMain' 'Disabled'
}
else { Say "SysMain: KEEP (HDD/unknown drive or < 8GB RAM benefits from prefetching)" 'White' }

# ---- 7. Scheduled telemetry / consumer tasks -------------------------------------
Say 'Disabling telemetry scheduled tasks...'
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
foreach ($t in $Tasks) {
    $tp = (Split-Path $t -Parent) + '\'
    $tn = Split-Path $t -Leaf
    $task = Get-ScheduledTask -TaskPath $tp -TaskName $tn -ErrorAction SilentlyContinue
    if ($task -and $task.State -ne 'Disabled') {
        try { Disable-ScheduledTask -TaskPath $tp -TaskName $tn -ErrorAction Stop | Out-Null; $TaskOk++ } catch {}
    }
}

# ---- 8. Memory compression for low-RAM systems -----------------------------------
if ($ramGB -le 8.5) {
    try {
        if (-not (Get-MMAgent).MemoryCompression) { Enable-MMAgent -MemoryCompression -ErrorAction Stop; Say 'Memory compression enabled (low-RAM profile).' 'Gray' }
        else { Say 'Memory compression already ON (kept for low-RAM profile).' 'Gray' }
    }
    catch { Say "Memory compression unchanged: $($_.Exception.Message)" 'Yellow' }
}

Save-Changes
Write-Host "------------------------------------------------------------"
Say "Done: $RegOk registry values, $SvcOk services, $TaskOk scheduled tasks. Restart recommended." 'Green'
if (-not $Silent) { Read-Host 'Press Enter to close' | Out-Null }
exit 0
