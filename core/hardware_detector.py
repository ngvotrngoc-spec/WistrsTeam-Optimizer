# -*- coding: utf-8 -*-
"""
===============================================================================
 Wistrs Team | PC & Real-Time Game Optimization Suite
 File    : core/hardware_detector.py
 Author  : Wistrs Team
 Purpose : Deep hardware scan (CPU / GPU / RAM / Storage / System) using
           CIM (WMI), psutil and registry queries. Produces
           hardware_profile.json with smart recommendations and a hardware
           tier (ultra_low / balanced / competitive).
===============================================================================
"""
from __future__ import annotations

import base64
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psutil

from core.admin_guard import (CREATE_NO_WINDOW, PROFILE_PATH, TEAM, banner,
                              ensure_admin, ensure_dirs, get_logger)

log = get_logger("hardware")

_PS_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$o = [ordered]@{}
$o.cpu   = @(Get-CimInstance Win32_Processor | Select-Object Name,Manufacturer,NumberOfCores,NumberOfLogicalProcessors,MaxClockSpeed,CurrentClockSpeed,LoadPercentage,L3CacheSize)
$o.gpu   = @(Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM,DriverVersion,CurrentRefreshRate,CurrentHorizontalResolution,CurrentVerticalResolution)
$o.ram   = @(Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity,Speed,ConfiguredClockSpeed,BankLabel,DeviceLocator,SMBIOSMemoryType)
$o.sys   = @(Get-CimInstance Win32_ComputerSystem | Select-Object Manufacturer,Model)
$o.enc   = @(Get-CimInstance Win32_SystemEnclosure | Select-Object ChassisTypes)
$o.disks = @(Get-PhysicalDisk | Select-Object DeviceId,FriendlyName,MediaType,BusType,Size)
$o.cdisk = $null
try { $o.cdisk = (Get-Partition -DriveLetter C -ErrorAction Stop).DiskNumber } catch {}
$o.temp  = @(Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature | Select-Object CurrentTemperature)
$o | ConvertTo-Json -Depth 5 -Compress
"""


def _run_ps(script: str, timeout: int = 90) -> str:
    script = "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;\n" + script
    enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, creationflags=CREATE_NO_WINDOW)
        return (r.stdout or "").strip()
    except Exception as exc:  # noqa: BLE001
        log.warning("PowerShell query failed: %s", exc)
        return ""


def _as_list(v: Any) -> List[dict]:
    if v is None:
        return []
    if isinstance(v, list):
        return [x for x in v if isinstance(x, dict)]
    return [v] if isinstance(v, dict) else []


def _registry_vram() -> Dict[str, int]:
    """Accurate dedicated VRAM (bytes) from the display class registry keys."""
    out: Dict[str, int] = {}
    try:
        import winreg
        base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as k:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(k, i)
                except OSError:
                    break
                i += 1
                if not sub.isdigit():
                    continue
                try:
                    with winreg.OpenKey(k, sub) as sk:
                        desc = winreg.QueryValueEx(sk, "DriverDesc")[0]
                        raw = winreg.QueryValueEx(sk, "HardwareInformation.qwMemorySize")[0]
                        val = int.from_bytes(raw, "little") if isinstance(raw, (bytes, bytearray)) else int(raw)
                        out[str(desc)] = val
                except OSError:
                    continue
    except Exception:  # noqa: BLE001
        pass
    return out


def _classify_gpu(name: str) -> Dict[str, Any]:
    n = name.lower()
    if any(x in n for x in ("nvidia", "geforce", "quadro", "rtx", "gtx")):
        return {"vendor": "NVIDIA", "integrated": False}
    if any(x in n for x in ("amd", "radeon", "ati ")):
        discrete = re.search(r"\brx\b|\br[579]\b\s*\d{3}|\bpro\b|\bvii\b|\bfury\b|\bhd\s*\d{4}", n)
        return {"vendor": "AMD", "integrated": not bool(discrete)}
    if "intel" in n:
        discrete = "arc" in n and re.search(r"\ba\d{3}\b|\bb\d{3}\b", n)
        return {"vendor": "Intel", "integrated": not bool(discrete)}
    return {"vendor": "Unknown", "integrated": True}


_SKIP_ADAPTERS = ("microsoft basic", "remote", "virtual", "displaylink", "parsec", "meta virtual")


# --------------------------------------------------------------------------- #
def detect_all(save: bool = True) -> Dict[str, Any]:
    log.info("Scanning hardware (CPU / GPU / RAM / Storage)...")
    raw_text = _run_ps(_PS_SCRIPT)
    try:
        raw = json.loads(raw_text) if raw_text else {}
    except json.JSONDecodeError:
        raw = {}
        log.warning("Could not parse CIM output; using psutil fallbacks.")

    profile: Dict[str, Any] = {
        "generated_by": TEAM,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "cpu": _cpu(raw),
        "gpu": {},
        "ram": {},
        "storage": {},
        "system": _system(raw),
    }
    profile["ram"] = _ram(raw)
    profile["gpu"] = _gpu(raw, profile["ram"]["total_gb"])
    profile["storage"] = _storage(raw)
    profile["tier"] = classify_tier(profile)
    profile["recommendations"] = build_recommendations(profile)

    if save:
        ensure_dirs()
        PROFILE_PATH.write_text(json.dumps(profile, indent=2), encoding="utf-8")
        log.info("Hardware profile saved: %s", PROFILE_PATH)
    log.info("Detected tier: %s", profile["tier"])
    return profile


def load_profile() -> Optional[Dict[str, Any]]:
    try:
        return json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


# --------------------------------------------------------------------------- #
def _cpu(raw: dict) -> Dict[str, Any]:
    rows = _as_list(raw.get("cpu"))
    r = rows[0] if rows else {}
    name = (r.get("Name") or platform.processor() or "Unknown CPU").strip()
    blob = f"{r.get('Manufacturer', '')} {name}".lower()
    vendor = "Intel" if "intel" in blob else "AMD" if ("amd" in blob or "ryzen" in blob) else "Unknown"
    freq = psutil.cpu_freq()
    base = int(r.get("MaxClockSpeed") or (freq.max if freq else 0) or 0)
    boost = int(max(base, (freq.max if freq else 0) or 0))
    temp_c = None
    t = _as_list(raw.get("temp"))
    if t and t[0].get("CurrentTemperature"):
        temp_c = round(t[0]["CurrentTemperature"] / 10.0 - 273.15, 1)
    plan = ""
    try:
        out = subprocess.run(["powercfg", "/getactivescheme"], capture_output=True, text=True,
                             errors="replace", creationflags=CREATE_NO_WINDOW).stdout
        m = re.search(r"\((.+?)\)", out)
        plan = m.group(1) if m else out.strip()
    except Exception:  # noqa: BLE001
        pass
    batt = psutil.sensors_battery()
    return {
        "vendor": vendor,
        "name": re.sub(r"\s+", " ", name),
        "architecture": platform.machine(),
        "physical_cores": psutil.cpu_count(logical=False) or int(r.get("NumberOfCores") or 1),
        "logical_cores": psutil.cpu_count(logical=True) or int(r.get("NumberOfLogicalProcessors") or 1),
        "base_clock_mhz": base,
        "boost_clock_mhz": boost,
        "current_clock_mhz": int(freq.current) if freq else int(r.get("CurrentClockSpeed") or 0),
        "load_percent": psutil.cpu_percent(interval=0.3),
        "temperature_c": temp_c,
        "power_plan": plan,
        "on_ac_power": True if batt is None else bool(batt.power_plugged),
    }


def _ram(raw: dict) -> Dict[str, Any]:
    vm = psutil.virtual_memory()
    mods = _as_list(raw.get("ram"))
    speeds = [int(m.get("ConfiguredClockSpeed") or m.get("Speed") or 0) for m in mods]
    speed = max(speeds) if speeds else 0
    types = {24: "DDR3", 26: "DDR4", 34: "DDR5", 35: "LPDDR5", 29: "LPDDR3", 30: "LPDDR4"}
    mtype = types.get(int(mods[0].get("SMBIOSMemoryType") or 0), "Unknown") if mods else "Unknown"
    count = len(mods)
    if count >= 2:
        channel = "Dual-channel (probable)"
    elif count == 1:
        channel = "Single-channel"
    else:
        channel = "Unknown"
    total_gb = round(vm.total / 1024 ** 3, 1)
    label = next((f"{s}GB" for s in (4, 8, 16, 32, 64, 128) if total_gb <= s * 1.05), f"{int(total_gb)}GB")
    return {
        "total_gb": total_gb,
        "capacity_class": label,
        "speed_mhz": speed,
        "type": mtype,
        "modules": count,
        "channel_mode": channel,
        "available_gb": round(vm.available / 1024 ** 3, 2),
        "used_percent": vm.percent,
        "swap_used_percent": psutil.swap_memory().percent,
    }


def _gpu(raw: dict, ram_gb: float) -> Dict[str, Any]:
    vram_reg = _registry_vram()
    adapters = []
    for r in _as_list(raw.get("gpu")):
        name = (r.get("Name") or "").strip()
        if not name or any(s in name.lower() for s in _SKIP_ADAPTERS):
            continue
        cls = _classify_gpu(name)
        vram_b = vram_reg.get(name) or int(r.get("AdapterRAM") or 0)
        if vram_b < 0:
            vram_b += 2 ** 32
        adapters.append({
            "name": name, **cls,
            "vram_gb": round(vram_b / 1024 ** 3, 2),
            "driver_version": r.get("DriverVersion") or "Unknown",
            "refresh_rate_hz": int(r.get("CurrentRefreshRate") or 60),
            "resolution": f"{r.get('CurrentHorizontalResolution') or '?'}x{r.get('CurrentVerticalResolution') or '?'}",
        })
    if not adapters:
        return {"vendor": "Unknown", "name": "Unknown GPU", "integrated": True, "vram_gb": 0.0,
                "shared_ram_gb_estimate": round(ram_gb / 2, 1), "driver_version": "Unknown",
                "refresh_rate_hz": 60, "resolution": "?", "all_adapters": []}
    discrete = [a for a in adapters if not a["integrated"]]
    primary = max(discrete, key=lambda a: a["vram_gb"]) if discrete else adapters[0]
    out = dict(primary)
    out["shared_ram_gb_estimate"] = round(ram_gb / 2, 1) if primary["integrated"] else 0.0
    out["all_adapters"] = adapters
    out["has_hybrid_graphics"] = bool(discrete) and any(a["integrated"] for a in adapters)
    return out


def _storage(raw: dict) -> Dict[str, Any]:
    disks = _as_list(raw.get("disks"))
    cdisk = raw.get("cdisk")
    drives = []
    sys_type = "Unknown"
    for d in disks:
        bus = str(d.get("BusType") or "")
        media = str(d.get("MediaType") or "")
        if bus.lower() == "nvme":
            kind = "NVMe SSD"
        elif media.upper() == "SSD":
            kind = "SATA SSD"
        elif media.upper() == "HDD":
            kind = "HDD"
        else:
            kind = "Unknown"
        item = {"id": str(d.get("DeviceId")), "name": d.get("FriendlyName"), "type": kind,
                "bus": bus, "size_gb": round(int(d.get("Size") or 0) / 1024 ** 3, 1)}
        drives.append(item)
        if cdisk is not None and str(cdisk) == item["id"]:
            sys_type = kind
    if sys_type == "Unknown" and drives:
        sys_type = drives[0]["type"]
    try:
        du = shutil.disk_usage("C:\\")
        free, total = round(du.free / 1024 ** 3, 1), round(du.total / 1024 ** 3, 1)
    except OSError:
        free = total = 0.0
    return {"system_drive_type": sys_type, "is_ssd": "SSD" in sys_type,
            "free_gb": free, "total_gb": total, "drives": drives}


def _system(raw: dict) -> Dict[str, Any]:
    s = (_as_list(raw.get("sys")) or [{}])[0]
    enc = (_as_list(raw.get("enc")) or [{}])[0]
    chassis = enc.get("ChassisTypes") or []
    if not isinstance(chassis, list):
        chassis = [chassis]
    blob = f"{s.get('Manufacturer', '')} {s.get('Model', '')}".lower()
    is_vm = any(x in blob for x in ("vmware", "virtualbox", "qemu", "kvm", "virtual machine", "xen", "parallels"))
    return {
        "manufacturer": s.get("Manufacturer") or "Unknown",
        "model": s.get("Model") or "Unknown",
        "is_laptop": any(int(c) in (8, 9, 10, 11, 12, 14, 18, 21, 30, 31, 32) for c in chassis if str(c).isdigit()),
        "is_vm": is_vm,
        "os": f"{platform.system()} {platform.release()} ({platform.version()})",
    }


# --------------------------------------------------------------------------- #
def classify_tier(p: Dict[str, Any]) -> str:
    ram, g = p["ram"]["total_gb"], p["gpu"]
    vram, logical = g.get("vram_gb", 0), p["cpu"]["logical_cores"]
    if g.get("integrated") or vram < 2 or ram <= 6.5:
        return "ultra_low"
    if vram >= 6 and ram >= 15 and logical >= 8:
        return "competitive"
    return "balanced"


def build_recommendations(p: Dict[str, Any]) -> List[str]:
    r: List[str] = []
    ram, g, st, cpu = p["ram"], p["gpu"], p["storage"], p["cpu"]
    if g["integrated"]:
        r.append(f"Integrated {g['vendor']} GPU: use the Ultra-Low iGPU preset (50-75% pixel scale, aggressive LOD bias).")
        if ram["modules"] == 1:
            r.append("Single-channel RAM halves iGPU bandwidth; adding a 2nd matching stick is the biggest FPS upgrade.")
    if ram["total_gb"] <= 8:
        r.append("8GB or less RAM: enable aggressive real-time RAM cleaning and keep memory compression ON.")
    if st["is_ssd"]:
        r.append("SSD system drive: run TRIM, keep defrag OFF; SysMain can be disabled when RAM >= 8GB.")
    else:
        r.append("HDD/unknown system drive: keep SysMain ON, skip TRIM, schedule defrag instead.")
    if st["free_gb"] and st["free_gb"] < 15:
        r.append("Low free space on C: (<15GB): run the deep junk cleaner and consider moving games.")
    if cpu["logical_cores"] >= 8:
        r.append("8+ logical cores: game monitor will keep games off Core 0/1 to avoid OS thread contention.")
    if p["system"]["is_laptop"]:
        r.append("Laptop detected: Ultimate Performance plan applies to AC power only; keep it plugged in for gaming.")
    if p["system"]["is_vm"]:
        r.append("Virtual machine detected: bcdedit timer tweaks will be skipped for safety.")
    if g.get("refresh_rate_hz", 60) >= 120 and p.get("tier") != "ultra_low":
        r.append("High-refresh display: Virtual FrameGen 2.0x is viable when real FPS stays above ~50% of refresh.")
    return r


def gpu_utilization() -> Optional[float]:
    """Best-effort GPU load (%). NVIDIA via nvidia-smi, others via perf counters."""
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=4, creationflags=CREATE_NO_WINDOW)
        if r.returncode == 0 and r.stdout.strip():
            return float(r.stdout.strip().splitlines()[0])
    except Exception:  # noqa: BLE001
        pass
    out = _run_ps(
        "$s=(Get-Counter '\\GPU Engine(*engtype_3D*)\\Utilization Percentage' -ErrorAction SilentlyContinue)"
        ".CounterSamples | Measure-Object -Property CookedValue -Sum; [math]::Round($s.Sum,1)", timeout=15)
    try:
        return min(100.0, float(out.replace(",", ".")))
    except ValueError:
        return None


def format_summary(p: Dict[str, Any]) -> str:
    c, g, r, s = p["cpu"], p["gpu"], p["ram"], p["storage"]
    lines = [
        f"CPU     : {c['name']} [{c['vendor']}] {c['physical_cores']}C/{c['logical_cores']}T, "
        f"{c['base_clock_mhz']}-{c['boost_clock_mhz']} MHz",
        f"GPU     : {g['name']} [{g['vendor']}{' iGPU' if g['integrated'] else ''}] "
        f"VRAM {g['vram_gb']}GB" + (f" (+~{g['shared_ram_gb_estimate']}GB shared)" if g["integrated"] else "")
        + f", driver {g['driver_version']}",
        f"RAM     : {r['total_gb']}GB {r['type']} @ {r['speed_mhz']} MHz, {r['channel_mode']}, "
        f"{r['available_gb']}GB free",
        f"Storage : {s['system_drive_type']} - C: {s['free_gb']}GB free of {s['total_gb']}GB",
        f"Tier    : {p['tier']}",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    ensure_admin()
    banner("Hardware Detector")
    prof = detect_all(save=True)
    print(format_summary(prof))
    print("\nRecommendations:")
    for rec in prof["recommendations"]:
        print(" -", rec)
    if "--silent" not in sys.argv:
        try:
            input("\nPress Enter to exit...")
        except EOFError:
            pass
