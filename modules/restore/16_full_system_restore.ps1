<#
===============================================================================
 Wistrs Team | PC & Real-Time Game Optimization Suite
 File    : modules/restore/16_full_system_restore.ps1
 Author  : Wistrs Team
 Purpose : Reverts EVERYTHING the suite changed, using the baseline backup
           (%ProgramData%\WistrsTeam\PCGameOptimizer\backups\original):
             1.  registry values logged in registry_changes.json (exact old values)
             2.  registry keys exported before tuning (.reg re-import) + removal
                 of values the suite ADDED (MouseDataQueueSize, MMCSS extras ...)
             3.  services start types / running state
             4.  scheduled tasks
             5.  GPU extras (NVIDIA telemetry service/tasks, Ansel)
             6.  power plan (Balanced by default) + deletion of the Ultimate copy
             7.  bcdedit timer values
             8.  network: TCP globals, Nagle values, adapter properties
             9.  NTFS (fsutil), pagefile, memory compression
             10. game configuration files (.ini / settings.xml / cs2_video.txt / Unity)
 Usage   : 16_full_system_restore.ps1 [-PowerPlan Balanced|Original] [-Silent]
           (without -Silent it asks for confirmation first)
===============================================================================
#>
param(
    [ValidateSet('Balanced', 'Original')][string]$PowerPlan = 'Balanced',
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
$Orig = Join-Path $BackupRoot 'original'

Write-Host "============================================================"
Write-Host "  $Team - Full System Restore / Revert to Default"
Write-Host "============================================================"

if (-not (Test-Path (Join-Path $Orig 'manifest.json'))) {
    Say "No baseline backup found at $Orig - nothing can be restored automatically." 'Red'
    Say 'Use Windows System Restore (rstrui.exe) and pick the "Wistrs Team Optimizer" restore point.' 'Yellow'
    if (-not $Silent) { Read-Host 'Press Enter to close' | Out-Null }
    exit 1
}
if (-not $Silent) {
    $ans = Read-Host 'Type YES to revert all Wistrs Team optimizations'
    if ($ans -ne 'YES') { Say 'Cancelled.' 'Yellow'; exit 0 }
}

$Report = New-Object System.Collections.Generic.List[string]
function Log([string]$m) { $script:Report.Add("$(Get-Date -Format 'HH:mm:ss')  $m"); Say $m 'Gray' }
function Read-Json([string]$file) {
    if (Test-Path $file) { try { return @(Get-Content $file -Raw | ConvertFrom-Json) } catch {} }
    return @()
}
function Convert-ToRegValue($Old, [string]$Type) {
    switch ($Type) {
        'Binary' { return [byte[]]@($Old | ForEach-Object { [byte]$_ }) }
        'DWord' { return [uint32]([int64]$Old -band 0xFFFFFFFF) }
        'QWord' { return [uint64]$Old }
        'MultiString' { return [string[]]@($Old) }
        default { return [string]$Old }
    }
}

# ---- 1. Registry values logged by the PowerShell modules -----------------------------------
Say '[1/10] Restoring logged registry values...'
$n = 0
foreach ($c in (Read-Json (Join-Path $BackupRoot 'registry_changes.json'))) {
    try {
        if ($null -eq $c.Old) {
            Remove-ItemProperty -Path $c.Path -Name $c.Name -ErrorAction SilentlyContinue
        }
        else {
            $type = $(if ($c.OldType) { $c.OldType } else { 'String' })
            $val = Convert-ToRegValue $c.Old $type
            if (-not (Test-Path $c.Path)) { New-Item -Path $c.Path -Force | Out-Null }
            New-ItemProperty -Path $c.Path -Name $c.Name -Value $val -PropertyType $type -Force | Out-Null
        }
        $n++
    }
    catch {}
}
Log "Registry values restored from change log: $n"

# ---- 2. Re-import exported keys + delete values we added --------------------------------------
Say '[2/10] Re-importing original registry exports...'
$RegDir = Join-Path $Orig 'registry'
$skipPattern = 'Control_Class_|Control_Power|Memory_Management|Control_FileSystem|Tcpip_Parameters'
$imp = 0
if (Test-Path $RegDir) {
    foreach ($f in (Get-ChildItem $RegDir -Filter *.reg)) {
        if ($f.Name -match $skipPattern) { continue }
        & reg.exe import $f.FullName 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { $imp++ }
    }
}
Log "Registry exports re-imported: $imp"

function Test-OrigHasValue([string]$KeyLike, [string]$ValueName) {
    if (-not (Test-Path $RegDir)) { return $true }
    foreach ($f in (Get-ChildItem $RegDir -Filter *.reg)) {
        if ($f.Name -like "*$KeyLike*") {
            $txt = Get-Content $f.FullName -Raw -ErrorAction SilentlyContinue
            if ($txt -and ($txt.Contains('"' + $ValueName + '"='))) { return $true }
        }
    }
    return $false
}
$Added = @(
    @('HKLM:\SYSTEM\CurrentControlSet\Services\mouclass\Parameters', 'mouclass_Parameters', 'MouseDataQueueSize'),
    @('HKLM:\SYSTEM\CurrentControlSet\Services\kbdclass\Parameters', 'kbdclass_Parameters', 'KeyboardDataQueueSize'),
    @('HKCU:\Control Panel\Desktop', 'Control_Panel_Desktop', 'AutoEndTasks'),
    @('HKCU:\Control Panel\Desktop', 'Control_Panel_Desktop', 'HungAppTimeout'),
    @('HKCU:\Control Panel\Desktop', 'Control_Panel_Desktop', 'WaitToKillAppTimeout'),
    @('HKCU:\Control Panel\Desktop', 'Control_Panel_Desktop', 'LowLevelHooksTimeout'),
    @('HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced', 'Explorer_Advanced', 'ListviewAlphaSelect'),
    @('HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced', 'Explorer_Advanced', 'ListviewShadow'),
    @('HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\VisualEffects', 'VisualEffects', 'VisualFXSetting'),
    @('HKCU:\Software\Microsoft\Windows\DWM', 'Windows_DWM', 'EnableAeroPeek'),
    @('HKCU:\Software\Microsoft\Windows\DWM', 'Windows_DWM', 'AlwaysHibernateThumbnails'),
    @('HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile', 'Multimedia_SystemProfile', 'NetworkThrottlingIndex'),
    @('HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile\Tasks\Games', 'Multimedia_SystemProfile', 'Latency Sensitive'),
    @('HKCU:\Software\Microsoft\GameBar', 'Microsoft_GameBar', 'AutoGameModeEnabled'),
    @('HKCU:\Software\Microsoft\GameBar', 'Microsoft_GameBar', 'AllowAutoGameMode')
)
$del = 0
foreach ($a in $Added) {
    if (-not (Test-OrigHasValue $a[1] $a[2])) {
        if (Get-ItemProperty -Path $a[0] -Name $a[2] -ErrorAction SilentlyContinue) {
            Remove-ItemProperty -Path $a[0] -Name $a[2] -ErrorAction SilentlyContinue
            $del++
        }
    }
}
Log "Values added by the suite and removed: $del"

# ---- 3. Services -----------------------------------------------------------------------------------
Say '[3/10] Restoring services...'
$cnt = 0
foreach ($s in (Read-Json (Join-Path $Orig 'services_state.json'))) {
    $p = "HKLM:\SYSTEM\CurrentControlSet\Services\$($s.Name)"
    if (-not (Test-Path $p)) { continue }
    try {
        Set-ItemProperty -Path $p -Name Start -Value ([int]$s.Start) -ErrorAction Stop
        if ($null -ne $s.DelayedAutostart) { Set-ItemProperty -Path $p -Name DelayedAutostart -Value ([int]$s.DelayedAutostart) -ErrorAction SilentlyContinue }
        else { Remove-ItemProperty -Path $p -Name DelayedAutostart -ErrorAction SilentlyContinue }
        if ($s.Status -eq 'Running' -and [int]$s.Start -ne 4) { Start-Service -Name $s.Name -ErrorAction SilentlyContinue }
        $cnt++
    }
    catch {}
}
Log "Services restored: $cnt"

# ---- 4. Scheduled tasks -----------------------------------------------------------------------------
Say '[4/10] Restoring scheduled tasks...'
$cnt = 0
foreach ($t in (Read-Json (Join-Path $Orig 'tasks_state.json'))) {
    if ($t.State -ne 'Disabled') {
        try { Enable-ScheduledTask -TaskPath $t.Path -TaskName $t.Name -ErrorAction Stop | Out-Null; $cnt++ } catch {}
    }
}
Log "Scheduled tasks re-enabled: $cnt"

# ---- 5. GPU extras ------------------------------------------------------------------------------------
Say '[5/10] Restoring GPU extras...'
$gpuFile = Join-Path $BackupRoot 'gpu_state.json'
if (Test-Path $gpuFile) {
    try {
        $g = Get-Content $gpuFile -Raw | ConvertFrom-Json
        foreach ($s in @($g.services)) {
            if ($s.Name) {
                Set-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Services\$($s.Name)" -Name Start -Value ([int]$s.Start) -ErrorAction SilentlyContinue
                if ($s.Running -and [int]$s.Start -ne 4) { Start-Service -Name $s.Name -ErrorAction SilentlyContinue }
            }
        }
        foreach ($t in @($g.tasks)) {
            if ($t.Name) { Enable-ScheduledTask -TaskPath $t.Path -TaskName $t.Name -ErrorAction SilentlyContinue | Out-Null }
        }
        if ($g.ansel) {
            $ansel = Join-Path $env:ProgramFiles 'NVIDIA Corporation\Ansel\Tools\NvCameraConfiguration.exe'
            if (Test-Path $ansel) { & $ansel enable 2>$null | Out-Null }
        }
        Log 'GPU services/tasks/Ansel restored.'
    }
    catch { Log "GPU extras: $($_.Exception.Message)" }
}

# ---- 6. Power plan ---------------------------------------------------------------------------------------
Say '[6/10] Restoring power plan...'
$balanced = '381b4222-f694-41f0-9685-ff5bb260df2e'
$target = $balanced
if ($PowerPlan -eq 'Original') {
    $og = Join-Path $Orig 'power_plan_guid.txt'
    if (Test-Path $og) {
        $guid = (Get-Content $og -Raw).Trim()
        if ((powercfg /list | Out-String) -match [regex]::Escape($guid)) { $target = $guid }
    }
}
powercfg /setactive $target 2>$null | Out-Null
$ultFile = Join-Path $Data 'ultimate_plan_guid.txt'
if (Test-Path $ultFile) {
    $ult = (Get-Content $ultFile -Raw).Trim()
    if ($ult -and $ult -ne $target -and $ult -ne '8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c') {
        powercfg /delete $ult 2>$null | Out-Null
    }
    Remove-Item $ultFile -Force -ErrorAction SilentlyContinue
}
Log "Active power plan: $target"

# ---- 7. bcdedit --------------------------------------------------------------------------------------------
Say '[7/10] Restoring timer settings (bcdedit)...'
$bcdOrig = Join-Path $Orig 'bcd_current.txt'
$bcdText = $(if (Test-Path $bcdOrig) { Get-Content $bcdOrig -Raw } else { '' })
foreach ($opt in 'useplatformtick', 'disabledynamictick') {
    $m = [regex]::Match($bcdText, "(?im)^\s*$opt\s+(\S+)")
    if ($m.Success) { bcdedit /set $opt $m.Groups[1].Value 2>$null | Out-Null }
    else { bcdedit /deletevalue $opt 2>$null | Out-Null }
}
Log 'Timer values restored (restart required).'

# ---- 8. Network ---------------------------------------------------------------------------------------------
Say '[8/10] Restoring network settings...'
$tcpTxt = $(if (Test-Path (Join-Path $Orig 'netsh_tcp_global.txt')) { Get-Content (Join-Path $Orig 'netsh_tcp_global.txt') -Raw } else { '' })
function Get-TcpOrig([string]$label, [string]$fallback) {
    $m = [regex]::Match($tcpTxt, "(?im)$label\s*:\s*(\S+)")
    if ($m.Success) { return $m.Groups[1].Value.ToLower().Replace('ms', '') }
    return $fallback
}
netsh int tcp set global autotuninglevel=normal 2>$null | Out-Null
netsh int tcp set global rss=enabled 2>$null | Out-Null
netsh int tcp set global rsc=$(Get-TcpOrig 'Receive Segment Coalescing State' 'enabled') 2>$null | Out-Null
netsh int tcp set global ecncapability=$(Get-TcpOrig 'ECN Capability' 'disabled') 2>$null | Out-Null
netsh int tcp set global timestamps=$(Get-TcpOrig 'RFC 1323 Timestamps' 'disabled') 2>$null | Out-Null
netsh int tcp set global initialRto=$(Get-TcpOrig 'Initial RTO' '1000') 2>$null | Out-Null
netsh int tcp set heuristics enabled 2>$null | Out-Null

foreach ($s in (Read-Json (Join-Path $BackupRoot 'nagle_state.json'))) {
    $p = 'Registry::' + $s.Key
    foreach ($name in 'TcpAckFrequency', 'TCPNoDelay', 'TcpDelAckTicks') {
        if ($null -eq $s.$name) { Remove-ItemProperty -Path $p -Name $name -ErrorAction SilentlyContinue }
        else { Set-ItemProperty -Path $p -Name $name -Value ([int]$s.$name) -ErrorAction SilentlyContinue }
    }
}
foreach ($a in (Read-Json (Join-Path $BackupRoot 'network_adapter_state.json'))) {
    if (-not $a.Adapter) { continue }
    if ($a.Keyword -eq 'AllowComputerToTurnOffDevice') {
        Set-NetAdapterPowerManagement -Name $a.Adapter -AllowComputerToTurnOffDevice Enabled -ErrorAction SilentlyContinue
    }
    else {
        Set-NetAdapterAdvancedProperty -Name $a.Adapter -RegistryKeyword $a.Keyword -RegistryValue "$($a.Old)" -NoRestart -ErrorAction SilentlyContinue
    }
}
ipconfig /flushdns 2>$null | Out-Null
Log 'Network settings restored.'

# ---- 9. NTFS, pagefile, memory compression ---------------------------------------------------------------------
Say '[9/10] Restoring NTFS, pagefile and memory compression...'
$fsTxt = $(if (Test-Path (Join-Path $Orig 'fsutil_state.txt')) { Get-Content (Join-Path $Orig 'fsutil_state.txt') -Raw } else { '' })
$m = [regex]::Match($fsTxt, '(?i)disablelastaccess\s*=\s*(\d+)'); $v = $(if ($m.Success) { $m.Groups[1].Value } else { '2' })
fsutil behavior set disablelastaccess $v 2>$null | Out-Null
$m = [regex]::Match($fsTxt, '(?i)memoryusage\s*=\s*(\d+)'); $v = $(if ($m.Success) { $m.Groups[1].Value } else { '1' })
fsutil behavior set memoryusage $v 2>$null | Out-Null

$pfFile = Join-Path $Orig 'pagefile.json'
if (Test-Path $pfFile) {
    try {
        $pf = Get-Content $pfFile -Raw | ConvertFrom-Json
        if ($pf.AutomaticManagedPagefile) {
            Get-CimInstance Win32_PageFileSetting | Remove-CimInstance -ErrorAction SilentlyContinue
            $cs = Get-CimInstance Win32_ComputerSystem
            Set-CimInstance -InputObject $cs -Property @{ AutomaticManagedPagefile = $true } -ErrorAction SilentlyContinue
        }
        else {
            foreach ($s in @($pf.Settings)) {
                if (-not $s.Name) { continue }
                $cur = Get-CimInstance Win32_PageFileSetting | Where-Object { $_.Name -eq $s.Name } | Select-Object -First 1
                if ($cur) { Set-CimInstance -InputObject $cur -Property @{ InitialSize = [uint32]$s.InitialSize; MaximumSize = [uint32]$s.MaximumSize } -ErrorAction SilentlyContinue }
            }
        }
        Log 'Pagefile configuration restored (restart required).'
    }
    catch { Log "Pagefile: $($_.Exception.Message)" }
}
$mmFile = Join-Path $Orig 'mmagent.json'
if (Test-Path $mmFile) {
    try {
        $mm = Get-Content $mmFile -Raw | ConvertFrom-Json
        if ($mm.MemoryCompression) { Enable-MMAgent -MemoryCompression -ErrorAction SilentlyContinue } else { Disable-MMAgent -MemoryCompression -ErrorAction SilentlyContinue }
    }
    catch {}
}

# ---- 10. Game configuration files -----------------------------------------------------------------------------------
Say '[10/10] Restoring game configuration files...'
$gcFile = Join-Path $BackupRoot 'game_config_backups.json'
$cnt = 0
if (Test-Path $gcFile) {
    try {
        $gc = Get-Content $gcFile -Raw | ConvertFrom-Json
        foreach ($f in @($gc.files)) {
            if (-not $f.path) { continue }
            if ($f.existed -and $f.backup -and (Test-Path $f.backup)) {
                if (Test-Path $f.path) { Set-ItemProperty -Path $f.path -Name IsReadOnly -Value $false -ErrorAction SilentlyContinue }
                Copy-Item -Path $f.backup -Destination $f.path -Force -ErrorAction SilentlyContinue; $cnt++
            }
            elseif (-not $f.existed -and (Test-Path $f.path)) { Remove-Item $f.path -Force -ErrorAction SilentlyContinue; $cnt++ }
        }
        foreach ($u in @($gc.unity)) {
            if ($u.key) {
                Set-ItemProperty -Path ("HKCU:\" + $u.key) -Name $u.name -Value ([int]$u.old) -ErrorAction SilentlyContinue; $cnt++
            }
        }
    }
    catch { Log "Game configs: $($_.Exception.Message)" }
}
Log "Game configuration items restored: $cnt"

# ---- Report ------------------------------------------------------------------------------------------------------------
try {
    $repDir = Join-Path $Data 'reports'
    New-Item -ItemType Directory -Force -Path $repDir | Out-Null
    $Report | Set-Content (Join-Path $repDir ("restore_report_{0}.txt" -f (Get-Date -Format 'yyyyMMdd_HHmmss'))) -Encoding UTF8
}
catch {}
Write-Host "------------------------------------------------------------"
Say 'RESTORE COMPLETE. Please restart Windows to finish reverting boot-level settings.' 'Green'
if (-not $Silent) { Read-Host 'Press Enter to close' | Out-Null }
exit 0
