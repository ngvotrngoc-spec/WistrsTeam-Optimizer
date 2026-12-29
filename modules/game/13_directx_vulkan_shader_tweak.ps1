<#
===============================================================================
 Wistrs Team | PC & Real-Time Game Optimization Suite
 File    : modules/game/13_directx_vulkan_shader_tweak.ps1
 Author  : Wistrs Team
 Purpose : * Enables the DirectX 11/12 Flip Model upgrade for windowed/borderless
             games (SwapEffectUpgradeEnable=1) - lower latency, better frame pacing
           * Hardware-Accelerated GPU Scheduling (HwSchMode) - enabled ONLY on
             GPUs/OS builds that support it well (Auto), never on weak iGPUs
           * Removes corrupted shader caches that cause micro-stutter
             (zero-byte / unreadable / temp files always; the WHOLE cache when
             recent display-driver crashes, Event ID 4101, suggest corruption or
             when -FullClear is passed). Covers DirectX (D3DSCache), NVIDIA
             (DXCache, GLCache - used by OpenGL and Vulkan), AMD (DxCache, DxcCache,
             GLCache, VkCache) and Intel (ShaderCache).
           Registry changes are logged with old values in
           backups\registry_changes.json so the Restore module can revert them.
 Usage   : 13_directx_vulkan_shader_tweak.ps1 [-Hags Auto|On|Off|Keep] [-FullClear] [-Silent]
===============================================================================
#>
param(
    [ValidateSet('Auto', 'On', 'Off', 'Keep')][string]$Hags = 'Auto',
    [switch]$FullClear,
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
Write-Host "  $Team - DirectX / Vulkan / Shader Tweaks"
Write-Host "============================================================"

if (-not (Test-Path (Join-Path $BackupRoot 'original\manifest.json'))) {
    Say 'No baseline backup found - creating one first...' 'Yellow'
    & (Join-Path $PSScriptRoot '..\pc\01_backup_and_restore_point.ps1') -Silent
}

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

# ---- 1. Flip Model upgrade (DirectX 10/11 windowed -> flip model) -----------------------------
Say 'Enabling DirectX Flip Model upgrade...'
$dxKey = 'HKCU:\Software\Microsoft\DirectX\UserGpuPreferences'
$current = ''
try { $current = (Get-ItemProperty -Path $dxKey -Name 'DirectXUserGlobalSettings' -ErrorAction Stop).DirectXUserGlobalSettings } catch {}
$parts = @()
foreach ($p in ($current -split ';')) {
    if ($p.Trim() -and $p -notmatch '^\s*SwapEffectUpgradeEnable\s*=') { $parts += $p.Trim() }
}
$parts += 'SwapEffectUpgradeEnable=1'
Set-Reg $dxKey 'DirectXUserGlobalSettings' (($parts -join ';') + ';') 'String'

# ---- 2. Hardware-Accelerated GPU Scheduling ------------------------------------------------------
$build = [int](Get-CimInstance Win32_OperatingSystem).BuildNumber
$gpus = @(Get-CimInstance Win32_VideoController | Where-Object { $_.Name -and $_.Name -notmatch 'Microsoft Basic|Remote|Virtual' })
$gpuNames = ($gpus | ForEach-Object { $_.Name }) -join ' | '
$hagsGood = ($build -ge 19041) -and ($gpuNames -match 'RTX|GTX 1[0-9]{3}|GTX 16[0-9]{2}|RX\s?(5[6-9]|[6-9])\d{2}')
$hagsKey = 'HKLM:\SYSTEM\CurrentControlSet\Control\GraphicsDrivers'
$mode = $Hags
if ($mode -eq 'Auto') { $mode = $(if ($hagsGood) { 'On' } else { 'Keep' }) }
switch ($mode) {
    'On' { Set-Reg $hagsKey 'HwSchMode' 2; Say 'HAGS enabled (supported GPU + Windows build). Restart required.' 'Gray' }
    'Off' { Set-Reg $hagsKey 'HwSchMode' 1; Say 'HAGS disabled. Restart required.' 'Gray' }
    default { Say "HAGS left unchanged (GPU: $gpuNames)." 'Gray' }
}

# ---- 3. Shader caches -------------------------------------------------------------------------------------
$local = $env:LOCALAPPDATA
$low = Join-Path (Split-Path $local -Parent) 'LocalLow'
$caches = @(
    "$local\D3DSCache",
    "$local\NVIDIA\DXCache", "$local\NVIDIA\GLCache", "$low\NVIDIA\PerDriverVersion\DXCache",
    "$local\AMD\DxCache", "$local\AMD\DxcCache", "$local\AMD\GLCache", "$local\AMD\VkCache",
    "$local\Intel\ShaderCache"
)

$driverCrashes = 0
try {
    $driverCrashes = @(Get-WinEvent -FilterHashtable @{ LogName = 'System'; Id = 4101; StartTime = (Get-Date).AddDays(-7) } -ErrorAction Stop).Count
} catch {}
$full = $FullClear.IsPresent -or ($driverCrashes -gt 0)
if ($driverCrashes -gt 0) { Say "Display driver crashed $driverCrashes time(s) in the last 7 days - clearing ALL shader caches." 'Yellow' }

$removedFiles = 0; $removedBytes = 0
foreach ($c in $caches) {
    if (-not (Test-Path $c)) { continue }
    $files = @(Get-ChildItem $c -Recurse -File -Force -ErrorAction SilentlyContinue)
    foreach ($f in $files) {
        $bad = $full -or ($f.Length -eq 0) -or ($f.Extension -eq '.tmp')
        if (-not $bad) {
            try { $fs = [System.IO.File]::Open($f.FullName, 'Open', 'Read', 'ReadWrite'); $fs.Close() } catch { $bad = $true }
        }
        if ($bad) {
            try { $len = $f.Length; Remove-Item $f.FullName -Force -ErrorAction Stop; $removedFiles++; $removedBytes += $len } catch {}
        }
    }
}
$kind = $(if ($full) { 'ALL cached' } else { 'corrupted/empty' })
Say ("Shader cache: removed {0} {1} file(s), {2} MB. Games rebuild shaders on next launch{3}." -f $removedFiles, $kind, [math]::Round($removedBytes / 1MB, 1), $(if ($full) { ' (expect one short stutter period)' } else { '' })) 'Green'

Save-Changes
Write-Host "------------------------------------------------------------"
Say "Done: $RegOk registry value(s) changed." 'Green'
if (-not $Silent) { Read-Host 'Press Enter to close' | Out-Null }
exit 0
