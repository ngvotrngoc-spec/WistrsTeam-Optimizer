<#
===============================================================================
 Wistrs Team | PC & Real-Time Game Optimization Suite
 File    : modules/game/09_gpu_driver_tweaks.ps1
 Author  : Wistrs Team
 Purpose : GPU registry / driver optimizer tailored to the detected vendor.
             NVIDIA : disables Ansel + telemetry container/tasks, sets Prefer
                      Maximum Performance (PowerMizer keys), prunes the shader
                      cache to a sane size, disables MPO only when needed
                      (old drivers with the known MPO stutter bug).
             AMD    : disables ULPS (Ultra Low Power State), sets FlipQueueSize,
                      switchable-graphics = maximum performance, prunes shader cache.
             Intel  : maximum graphics power plan setting (AC), laptop panel
                      self-refresh (PSR) stutter fix, TDR timeouts for slow
                      iGPU command queues, prunes shader cache.
           Every registry value changed is logged with its OLD value in
           backups\registry_changes.json; services/tasks/Ansel state goes to
           backups\gpu_state.json. The Restore module reverts all of it.
 Usage   : 09_gpu_driver_tweaks.ps1 [-Vendor Auto|NVIDIA|AMD|Intel|Unknown]
                                    [-Tier ultra_low|balanced|competitive]
                                    [-MPO Auto|Disable|Keep] [-Silent]
===============================================================================
#>
param(
    [ValidateSet('Auto', 'NVIDIA', 'AMD', 'Intel', 'Unknown')][string]$Vendor = 'Auto',
    [ValidateSet('ultra_low', 'balanced', 'competitive')][string]$Tier = 'balanced',
    [ValidateSet('Auto', 'Disable', 'Keep')][string]$MPO = 'Auto',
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
New-Item -ItemType Directory -Force -Path $BackupRoot | Out-Null

Write-Host "============================================================"
Write-Host "  $Team - GPU Driver Tweaks"
Write-Host "============================================================"

if (-not (Test-Path (Join-Path $BackupRoot 'original\manifest.json'))) {
    Say 'No baseline backup found - creating one first...' 'Yellow'
    & (Join-Path $PSScriptRoot '..\pc\01_backup_and_restore_point.ps1') -Silent
}

# ---- Change log (shared with the Restore module) -----------------------------------
$Changes = @(); $RegOk = 0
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
    foreach ($c in $script:Changes) { if (-not $seen.ContainsKey("$($c.Path)|$($c.Name)")) { $merged += $c } }
    ConvertTo-Json -InputObject @($merged) -Depth 4 | Set-Content $file -Encoding UTF8
}

# GPU state (services / tasks / Ansel) - first-seen values are kept
$GpuStateFile = Join-Path $BackupRoot 'gpu_state.json'
$GpuState = [ordered]@{ services = @(); tasks = @(); ansel = $false }
if (Test-Path $GpuStateFile) {
    try {
        $o = Get-Content $GpuStateFile -Raw | ConvertFrom-Json
        $GpuState.services = @($o.services); $GpuState.tasks = @($o.tasks); $GpuState.ansel = [bool]$o.ansel
    } catch {}
}

# ---- GPU class-key helper ------------------------------------------------------------
$ClassPath = 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}'
function Get-GpuKeys([string]$Pattern) {
    Get-ChildItem $ClassPath -ErrorAction SilentlyContinue | Where-Object { $_.PSChildName -match '^\d{4}$' } | ForEach-Object {
        $p = Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue
        if (("$($p.DriverDesc) $($p.ProviderName)") -match $Pattern) { $_ }
    }
}

# ---- Shader cache pruning ---------------------------------------------------------------
function Limit-Folder([string]$Path, [long]$CapBytes) {
    if (-not (Test-Path $Path)) { return 0 }
    $files = @(Get-ChildItem $Path -Recurse -File -Force -ErrorAction SilentlyContinue | Sort-Object LastWriteTime)
    $total = ($files | Measure-Object Length -Sum).Sum
    $removed = 0
    foreach ($f in $files) {
        if ($total -le $CapBytes) { break }
        try { Remove-Item $f.FullName -Force -ErrorAction Stop; $total -= $f.Length; $removed += $f.Length } catch {}
    }
    return $removed
}
function Optimize-ShaderCaches([string[]]$Paths) {
    $capGB = switch ($Tier) { 'ultra_low' { 2 } 'balanced' { 4 } default { 8 } }
    $freed = 0
    foreach ($p in $Paths) { $freed += (Limit-Folder $p ([long]$capGB * 1GB)) }
    Say ("Shader cache limit {0} GB per folder; trimmed {1} MB of the oldest entries." -f $capGB, [math]::Round($freed / 1MB)) 'Gray'
}

# ---- Facts ----------------------------------------------------------------------------------
$video = @(Get-CimInstance Win32_VideoController | Where-Object { $_.Name -and $_.Name -notmatch 'Microsoft Basic|Remote|Virtual|DisplayLink' })
if ($Vendor -eq 'Auto') {
    $names = ($video | ForEach-Object { $_.Name }) -join ' '
    if ($names -match 'NVIDIA|GeForce|RTX|GTX') { $Vendor = 'NVIDIA' }
    elseif ($names -match 'AMD|Radeon') { $Vendor = 'AMD' }
    elseif ($names -match 'Intel') { $Vendor = 'Intel' }
    else { $Vendor = 'Unknown' }
}
$isLaptop = $false
try { $isLaptop = [bool](Get-CimInstance Win32_Battery) } catch {}
Say "Vendor: $Vendor   Tier: $Tier   Laptop: $isLaptop" 'White'
$local = $env:LOCALAPPDATA

# ================================ NVIDIA ====================================================
function Optimize-Nvidia {
    # 1) Telemetry opt-out flags
    Set-Reg 'HKLM:\SOFTWARE\NVIDIA Corporation\Global\FTS' 'EnableRID44231' 0
    Set-Reg 'HKLM:\SOFTWARE\NVIDIA Corporation\Global\FTS' 'EnableRID64640' 0
    Set-Reg 'HKLM:\SOFTWARE\NVIDIA Corporation\Global\FTS' 'EnableRID66610' 0
    Set-Reg 'HKLM:\SOFTWARE\NVIDIA Corporation\NvControlPanel2\Client' 'OptInOrOutPreference' 0

    # 2) Telemetry container service + scheduled tasks
    $svc = Get-Service -Name 'NvTelemetryContainer' -ErrorAction SilentlyContinue
    if ($svc) {
        $start = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\NvTelemetryContainer').Start
        if (-not ($GpuState.services | Where-Object { $_.Name -eq 'NvTelemetryContainer' })) {
            $GpuState.services += [pscustomobject]@{ Name = 'NvTelemetryContainer'; Start = $start; Running = ($svc.Status -eq 'Running') }
        }
        Stop-Service 'NvTelemetryContainer' -Force -ErrorAction SilentlyContinue
        Set-Service 'NvTelemetryContainer' -StartupType Disabled -ErrorAction SilentlyContinue
        Say 'NVIDIA telemetry container disabled.' 'Gray'
    }
    foreach ($t in (Get-ScheduledTask -TaskName 'NvTm*' -ErrorAction SilentlyContinue)) {
        if ($t.State -ne 'Disabled') {
            if (-not ($GpuState.tasks | Where-Object { $_.Name -eq $t.TaskName })) { $GpuState.tasks += [pscustomobject]@{ Path = $t.TaskPath; Name = $t.TaskName } }
            Disable-ScheduledTask -TaskPath $t.TaskPath -TaskName $t.TaskName -ErrorAction SilentlyContinue | Out-Null
        }
    }

    # 3) Ansel
    $ansel = Join-Path $env:ProgramFiles 'NVIDIA Corporation\Ansel\Tools\NvCameraConfiguration.exe'
    if (Test-Path $ansel) {
        & $ansel disable 2>$null | Out-Null
        $GpuState.ansel = $true
        Say 'NVIDIA Ansel disabled.' 'Gray'
    }

    # 4) Prefer Maximum Performance (PowerMizer keys, all NVIDIA adapters)
    foreach ($k in (Get-GpuKeys 'NVIDIA')) {
        Set-Reg $k.PSPath 'PerfLevelSrc' 0x2222
        Set-Reg $k.PSPath 'PowerMizerEnable' 1
        Set-Reg $k.PSPath 'PowerMizerLevel' 1
        Set-Reg $k.PSPath 'PowerMizerLevelAC' 1
    }
    Say 'Power management: Prefer Maximum Performance keys applied (also set it in NVIDIA Control Panel for the new driver model).' 'Gray'

    # 5) MPO only when needed (old drivers with the Multi-Plane Overlay stutter bug)
    $disableMpo = ($MPO -eq 'Disable')
    if ($MPO -eq 'Auto') {
        $nv = $video | Where-Object { $_.Name -match 'NVIDIA|GeForce' } | Select-Object -First 1
        if ($nv -and $nv.DriverVersion) {
            $digits = ($nv.DriverVersion -replace '\.', '')
            if ($digits.Length -ge 5) {
                $n = $digits.Substring($digits.Length - 5)
                $ver = [double]($n.Insert(3, '.'))
                Say "NVIDIA driver version: $ver" 'Gray'
                if ($ver -lt 461.40) { $disableMpo = $true }
            }
        }
    }
    if ($disableMpo) {
        Set-Reg 'HKLM:\SOFTWARE\Microsoft\Windows\Dwm' 'OverlayTestMode' 5
        Say 'MPO (Multi-Plane Overlay) disabled - old driver detected.' 'Gray'
    }
    else { Say 'MPO left enabled (not needed for this driver).' 'Gray' }

    # 6) Shader caches
    Optimize-ShaderCaches @("$local\NVIDIA\DXCache", "$local\NVIDIA\GLCache", "$($env:USERPROFILE)\AppData\LocalLow\NVIDIA\PerDriverVersion\DXCache")
}

# ================================ AMD =======================================================
function Optimize-Amd {
    $keys = @(Get-GpuKeys 'AMD|ATI|Radeon')
    foreach ($k in $keys) {
        Set-Reg $k.PSPath 'EnableUlps' 0
        Set-Reg $k.PSPath 'EnableUlps_NA' '0' 'String'
        Set-Reg (Join-Path $k.PSPath 'UMD') 'FlipQueueSize' ([byte[]](0x31, 0x00)) 'Binary'
    }
    Say "ULPS disabled and FlipQueueSize set on $($keys.Count) AMD adapter key(s)." 'Gray'
    # Switchable graphics: maximum performance (AC)
    powercfg -setacvalueindex SCHEME_CURRENT e276e160-7cb0-43c6-b20b-73f5dce39954 a1662ab2-9d34-4e53-ba8b-2639b9e20857 3 2>$null | Out-Null
    powercfg -setactive SCHEME_CURRENT 2>$null | Out-Null
    Optimize-ShaderCaches @("$local\AMD\DxCache", "$local\AMD\DxcCache", "$local\AMD\GLCache", "$local\AMD\VkCache")
}

# ================================ INTEL =====================================================
function Optimize-Intel {
    # Intel Graphics power plan: maximum performance on AC
    powercfg -setacvalueindex SCHEME_CURRENT 44f3beca-a7c0-460e-9df2-bb8b99e0cba6 3619c3f2-afb2-4afc-b0e9-e7fef372de36 2 2>$null | Out-Null
    powercfg -setactive SCHEME_CURRENT 2>$null | Out-Null
    Say 'Intel Graphics power plan: Maximum Performance (AC).' 'Gray'

    if ($isLaptop) {
        foreach ($k in (Get-GpuKeys 'Intel')) { Set-Reg $k.PSPath 'FeatureTestControl' 0x9240 }
        Say 'Panel Self-Refresh stutter fix applied (best-effort; restored by the Restore module).' 'Gray'
    }
    if ($Tier -eq 'ultra_low') {
        # Slow iGPUs under heavy load can hit the 2s TDR timeout and reset the DX11/DX12 command queue.
        $gd = 'HKLM:\SYSTEM\CurrentControlSet\Control\GraphicsDrivers'
        Set-Reg $gd 'TdrDelay' 8
        Set-Reg $gd 'TdrDdiDelay' 8
        Say 'TDR timeouts raised (prevents DX11/DX12 command-queue resets on weak iGPUs).' 'Gray'
    }
    Optimize-ShaderCaches @("$local\Intel\ShaderCache", "$local\D3DSCache")
}

# ---- Dispatch ---------------------------------------------------------------------------------
switch ($Vendor) {
    'NVIDIA' { Optimize-Nvidia }
    'AMD' { Optimize-Amd }
    'Intel' { Optimize-Intel }
    default { Say 'Unknown GPU vendor: applying only generic shader cache trimming.' 'Yellow'; Optimize-ShaderCaches @("$local\D3DSCache") }
}
# Hybrid laptops: also tune the integrated Intel GPU power setting when a dGPU was the primary
if ($Vendor -ne 'Intel' -and ($video | Where-Object { $_.Name -match 'Intel' }) -and $isLaptop) {
    powercfg -setacvalueindex SCHEME_CURRENT 44f3beca-a7c0-460e-9df2-bb8b99e0cba6 3619c3f2-afb2-4afc-b0e9-e7fef372de36 2 2>$null | Out-Null
    powercfg -setactive SCHEME_CURRENT 2>$null | Out-Null
}

Save-Changes
ConvertTo-Json -InputObject $GpuState -Depth 4 | Set-Content $GpuStateFile -Encoding UTF8
Write-Host "------------------------------------------------------------"
Say "Done: $RegOk registry value(s) changed. Restart recommended (driver keys load at boot)." 'Green'
if (-not $Silent) { Read-Host 'Press Enter to close' | Out-Null }
exit 0
