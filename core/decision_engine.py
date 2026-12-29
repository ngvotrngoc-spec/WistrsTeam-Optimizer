# -*- coding: utf-8 -*-
"""
===============================================================================
 Wistrs Team | PC & Real-Time Game Optimization Suite
 File    : core/decision_engine.py
 Author  : Wistrs Team
 Purpose : Reads hardware_profile.json and decides WHICH scripts / registry
           tweaks / graphics presets to apply and with WHICH arguments.
           Presets: Ultra-Low iGPU  |  Balanced Mid-Range  |  Competitive High-FPS
===============================================================================
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.admin_guard import (PLAN_PATH, TEAM, banner, ensure_admin, ensure_dirs,
                              get_logger, run_script)
from core.hardware_detector import classify_tier, detect_all, load_profile

log = get_logger("decision")

# Ordered module registry (order = execution order). "runtime" modules are
# launched on demand by the GUI and never run by the batch optimizer.
MODULES: List[Dict[str, Any]] = [
    {"id": "backup",  "label": "Restore Point & Backups",   "path": "modules/pc/01_backup_and_restore_point.ps1"},
    {"id": "power",   "label": "Ultimate Power Plan",       "path": "modules/pc/02_ultimate_power_plan.bat"},
    {"id": "debloat", "label": "Debloat Background Services", "path": "modules/pc/03_debloat_background_services.ps1"},
    {"id": "junk",    "label": "Deep Junk Cleaner",         "path": "modules/pc/04_deep_junk_cleaner.bat"},
    {"id": "network", "label": "Network Latency Optimizer", "path": "modules/pc/05_network_latency_optimizer.bat"},
    {"id": "storage", "label": "Storage & NTFS Tweaks",     "path": "modules/pc/06_storage_and_fs_tweak.bat"},
    {"id": "visual",  "label": "Visual Effects / Input Latency", "path": "modules/pc/07_visual_effects_latency.reg"},
    {"id": "bcd",     "label": "Timer Resolution (bcdedit)", "path": "modules/pc/08_bcdedit_timer_resolution.bat"},
    {"id": "gpu",     "label": "GPU Driver Tweaks",         "path": "modules/game/09_gpu_driver_tweaks.ps1"},
    {"id": "mmcss",   "label": "Game Priority / MMCSS",     "path": "modules/game/10_game_priority_and_mmcss.reg"},
    {"id": "scaler",  "label": "Dynamic Resolution & MipBias", "path": "modules/game/11_dynamic_resolution_and_mipbias.py"},
    {"id": "shader",  "label": "DirectX/Vulkan & HAGS Tweaks", "path": "modules/game/13_directx_vulkan_shader_tweak.ps1"},
]
RUNTIME_MODULES: Dict[str, str] = {
    "governor": "modules/game/12_realtime_fps_governor.py",
    "framegen": "modules/game/15_virtual_framegen_and_fps_pacer.py",
    "restore":  "modules/restore/16_full_system_restore.ps1",
    "verify":   "modules/restore/17_verify_optimizations.py",
}

PRESETS: Dict[str, Dict[str, Any]] = {
    "ultra_low": {"name": "Ultra-Low iGPU Preset", "pixel_scale_percent": 60, "mip_bias": 2.0,
                  "view_distance_scale": 0.45, "shadow_quality": 0, "texture_quality": 0,
                  "ram_cleaner_aggressive": True},
    "balanced":  {"name": "Balanced Mid-Range", "pixel_scale_percent": 85, "mip_bias": 1.0,
                  "view_distance_scale": 0.75, "shadow_quality": 1, "texture_quality": 2,
                  "ram_cleaner_aggressive": False},
    "competitive": {"name": "Competitive High-FPS", "pixel_scale_percent": 100, "mip_bias": 0.0,
                    "view_distance_scale": 1.0, "shadow_quality": 0, "texture_quality": 2,
                    "ram_cleaner_aggressive": False},
}


def _framegen(profile: Dict[str, Any], tier: str) -> Dict[str, Any]:
    hz = int(profile["gpu"].get("refresh_rate_hz") or 60)
    if tier == "ultra_low":
        return {"enabled": False, "multiplier": 1.0,
                "reason": "Low headroom: frame pacing only (no interpolation) to avoid extra load."}
    if tier == "competitive" and hz >= 120:
        return {"enabled": True, "multiplier": 2.0, "reason": f"{hz}Hz display and strong GPU/RAM headroom."}
    return {"enabled": True, "multiplier": 1.5, "reason": f"Moderate headroom on {hz}Hz display."}


def build_plan(profile: Optional[Dict[str, Any]] = None, save: bool = True) -> Dict[str, Any]:
    profile = profile or load_profile() or detect_all(save=True)
    tier = classify_tier(profile)
    cpu, gpu, ram, st, sysi = (profile["cpu"], profile["gpu"], profile["ram"],
                               profile["storage"], profile["system"])
    ram_gb = ram["total_gb"]
    preset = PRESETS[tier]
    disable_sysmain = bool(st["is_ssd"] and ram_gb >= 7.5)

    args: Dict[str, List[str]] = {
        "debloat": ["-SysMain", "Disable" if disable_sysmain else "Keep"],
        "storage": ["/ssd" if st["is_ssd"] else "/hdd", f"/ram{int(round(ram_gb))}"],
        "gpu": ["-Vendor", gpu["vendor"], "-Tier", tier],
        "scaler": ["--tier", tier, "--scale", str(preset["pixel_scale_percent"]),
                   "--mip-bias", str(preset["mip_bias"])],
    }
    reasons = {
        "debloat": "SysMain disabled (SSD + >=8GB RAM)." if disable_sysmain else "SysMain kept (HDD or low RAM).",
        "storage": "TRIM on SSD; pagefile sized for " f"{int(round(ram_gb))}GB RAM." if st["is_ssd"]
                   else "HDD: no TRIM; pagefile sized for " f"{int(round(ram_gb))}GB RAM.",
        "gpu": f"{gpu['vendor']} {'iGPU' if gpu['integrated'] else 'discrete'} tweaks.",
        "scaler": f"{preset['name']} ({preset['pixel_scale_percent']}% scale, mip bias {preset['mip_bias']}).",
        "bcd": "Skipped on virtual machines." if sysi["is_vm"] else "Safe on this hardware.",
        "power": "AC power plan; laptops must stay plugged in." if sysi["is_laptop"] else "Desktop-class power profile.",
    }
    steps = []
    for m in MODULES:
        enabled = True
        if m["id"] == "bcd" and sysi["is_vm"]:
            enabled = False
        steps.append({"id": m["id"], "label": m["label"], "path": m["path"],
                      "args": args.get(m["id"], []), "enabled": enabled,
                      "reason": reasons.get(m["id"], "Applies to all hardware.")})

    threshold = 78 if ram_gb <= 8 else 84 if ram_gb <= 16 else 90
    plan = {
        "generated_by": TEAM,
        "tier": tier,
        "preset": preset,
        "steps": steps,
        "ram_cleaner": {"threshold_percent": threshold, "cooldown_s": 45 if ram_gb > 8 else 30,
                        "interval_s": 3, "aggressive": preset["ram_cleaner_aggressive"]},
        "game_monitor": {"exclude_cores": [0, 1] if cpu["logical_cores"] >= 8
                         else [0] if cpu["logical_cores"] >= 6 else []},
        "framegen": _framegen(profile, tier),
        "summary": f"{preset['name']} | {cpu['vendor']} {cpu['logical_cores']}T | "
                   f"{gpu['vendor']} {'iGPU' if gpu['integrated'] else 'dGPU'} | {ram_gb}GB RAM | "
                   f"{st['system_drive_type']}",
    }
    if save:
        ensure_dirs()
        PLAN_PATH.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    log.info("Plan: %s", plan["summary"])
    return plan


def load_plan() -> Optional[Dict[str, Any]]:
    try:
        return json.loads(PLAN_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def execute_plan(plan: Dict[str, Any], selected: Optional[Iterable[str]] = None,
                 progress: Optional[Callable[[str, int, int], None]] = None,
                 force: bool = False) -> Dict[str, int]:
    """Run plan steps in order. A restore point is always created first."""
    sel = set(selected) if selected is not None else None
    if sel is not None and sel and "backup" not in sel:
        sel.add("backup")  # safety: never modify the system without a backup
    steps = [s for s in plan["steps"] if (sel is None or s["id"] in sel) and (s["enabled"] or force)]
    skipped = [s for s in plan["steps"] if not s["enabled"] and not force and (sel is None or s["id"] in sel)]
    for s in skipped:
        log.info("Skipping %s: %s", s["label"], s["reason"])
    results: Dict[str, int] = {}
    for i, s in enumerate(steps, 1):
        if progress:
            progress(s["label"], i, len(steps))
        log.info("[%d/%d] %s - %s", i, len(steps), s["label"], s["reason"])
        rc, out = run_script(s["path"], s["args"], logger=log)
        results[s["id"]] = rc
        if rc == 0:
            log.info("    OK")
        elif rc == -1:
            log.warning("    Module file not present yet (skipped).")
        else:
            tail = out.splitlines()[-1] if out else ""
            log.warning("    Finished with code %s %s", rc, tail)
        if s["id"] == "backup" and rc not in (0, -1):
            log.error("Backup failed - aborting to protect your system.")
            break
    return results


def run_module(module_id: str, plan: Dict[str, Any], force: bool = True) -> int:
    return execute_plan(plan, selected=[module_id], force=force).get(module_id, -1)


if __name__ == "__main__":
    ensure_admin()
    banner("Decision Engine")
    p = build_plan()
    print(json.dumps({k: p[k] for k in ("tier", "summary", "preset", "ram_cleaner", "framegen")}, indent=2))
    if "--apply" in sys.argv:
        execute_plan(p)
