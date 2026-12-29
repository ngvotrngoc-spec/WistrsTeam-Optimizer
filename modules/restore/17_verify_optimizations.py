# -*- coding: utf-8 -*-
"""
===============================================================================
 Wistrs Team | PC & Real-Time Game Optimization Suite
 File    : modules/restore/17_verify_optimizations.py
 Author  : Wistrs Team
 Purpose : Diagnostic audit (auto-elevates to Administrator). Checks whether every
           applied tweak is active and builds a clean BEFORE / AFTER report:
             BEFORE = value stored in the baseline backup (backups\\original)
             AFTER  = value read live from Windows right now
           Covers: Administrator rights, registry tweaks, services, power plan
           (core parking, min/max CPU state), bcdedit timer, TCP globals, NTFS,
           Nagle, HAGS, game-config backups.
           Output: console table + reports\\verification_<time>.txt / .json
 Usage   : 17_verify_optimizations.py [--silent]
===============================================================================
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from core.admin_guard import (BACKUP_DIR, CREATE_NO_WINDOW, DATA_DIR, banner, ensure_admin,
                              ensure_dirs, get_logger, is_admin)

log = get_logger("verify")
ORIG = BACKUP_DIR / "original"
REPORT_DIR = DATA_DIR / "reports"

try:
    import winreg
    HIVES = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}
except ImportError:  # not Windows
    winreg = None  # type: ignore[assignment]
    HIVES = {}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def run(cmd: List[str]) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                           timeout=60, creationflags=CREATE_NO_WINDOW)
        return (r.stdout or "") + (r.stderr or "")
    except Exception:  # noqa: BLE001
        return ""


def live_value(hive: str, path: str, name: str) -> Optional[Any]:
    if winreg is None:
        return None
    try:
        with winreg.OpenKey(HIVES[hive], path, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            val, _ = winreg.QueryValueEx(k, name)
            if isinstance(val, (bytes, bytearray)):
                return val.hex()
            return val
    except OSError:
        return None


def parse_reg_exports() -> Dict[str, Dict[str, str]]:
    """Parse baseline .reg exports -> {KEYPATH_UPPER: {valuename_lower: display}}."""
    out: Dict[str, Dict[str, str]] = {}
    d = ORIG / "registry"
    if not d.is_dir():
        return out
    for f in d.glob("*.reg"):
        try:
            try:
                text = f.read_text(encoding="utf-16")
            except UnicodeError:
                text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        text = re.sub(r"\\\r?\n\s*", "", text)
        key = ""
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("[") and line.endswith("]"):
                key = line[1:-1].upper()
                out.setdefault(key, {})
                continue
            m = re.match(r'^"((?:[^"\\]|\\.)+)"=(.*)$', line)
            if not key or not m:
                continue
            name = m.group(1).replace('\\"', '"').replace("\\\\", "\\").lower()
            raw = m.group(2)
            if raw.startswith("dword:"):
                disp = str(int(raw[6:], 16))
            elif raw.startswith('"'):
                disp = raw.strip('"').replace("\\\\", "\\")
            else:
                disp = raw[:40]
            out[key][name] = disp
    return out


def before_value(exports: Dict[str, Dict[str, str]], hive: str, path: str, name: str) -> str:
    full = ("HKEY_CURRENT_USER" if hive == "HKCU" else "HKEY_LOCAL_MACHINE") + "\\" + path
    vals = exports.get(full.upper())
    if vals is None:
        return "(key absent)"
    return vals.get(name.lower(), "(absent)")


def norm(v: Any) -> str:
    if v is None:
        return "(absent)"
    if isinstance(v, int):
        return str(v & 0xFFFFFFFF)
    return str(v)


# --------------------------------------------------------------------------- #
# Checks
# --------------------------------------------------------------------------- #
REG_CHECKS: List[Tuple[str, str, str, Any, str]] = [
    ("HKCU", r"Control Panel\Desktop", "MenuShowDelay", "0", "Menu show delay = 0"),
    ("HKCU", r"Control Panel\Desktop", "AutoEndTasks", "1", "Fast app shutdown"),
    ("HKCU", r"Control Panel\Desktop", "WaitToKillAppTimeout", "2000", "Faster app kill timeout"),
    ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\VisualEffects", "VisualFXSetting", 2, "Best-performance visual FX"),
    ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "EnableTransparency", 0, "Transparency off"),
    ("HKCU", r"Software\Microsoft\Windows\DWM", "EnableAeroPeek", 0, "Aero Peek off"),
    ("HKCU", r"Control Panel\Mouse", "MouseSpeed", "0", "Pointer acceleration off"),
    ("HKLM", r"SYSTEM\CurrentControlSet\Services\mouclass\Parameters", "MouseDataQueueSize", 16, "Mouse input queue = 16"),
    ("HKLM", r"SYSTEM\CurrentControlSet\Services\kbdclass\Parameters", "KeyboardDataQueueSize", 16, "Keyboard input queue = 16"),
    ("HKLM", r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile", "NetworkThrottlingIndex", 0xFFFFFFFF, "MMCSS network throttling off"),
    ("HKLM", r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile", "SystemResponsiveness", 0, "MMCSS responsiveness = 0"),
    ("HKLM", r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile\Tasks\Games", "GPU Priority", 8, "MMCSS Games: GPU priority 8"),
    ("HKLM", r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile\Tasks\Games", "Priority", 6, "MMCSS Games: CPU priority 6"),
    ("HKLM", r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile\Tasks\Games", "Scheduling Category", "High", "MMCSS Games: scheduling High"),
    ("HKLM", r"SYSTEM\CurrentControlSet\Control\PriorityControl", "Win32PrioritySeparation", 38, "Foreground priority boost (0x26)"),
    ("HKLM", r"SOFTWARE\Policies\Microsoft\Windows\DataCollection", "AllowTelemetry", 0, "Telemetry policy off"),
    ("HKLM", r"SOFTWARE\Policies\Microsoft\Windows\CloudContent", "DisableWindowsConsumerFeatures", 1, "Consumer features off"),
    ("HKLM", r"SOFTWARE\Policies\Microsoft\Windows\DeliveryOptimization", "DODownloadMode", 0, "Delivery Optimization P2P off"),
    ("HKCU", r"System\GameConfigStore", "GameDVR_Enabled", 0, "Background game recording off"),
]
SERVICE_CHECKS = [("DiagTrack", 4), ("dmwappushservice", 4), ("WerSvc", 4), ("DoSvc", 3)]


def collect() -> List[Dict[str, str]]:
    exports = parse_reg_exports()
    rows: List[Dict[str, str]] = []

    def add(area: str, item: str, before: str, after: str, ok: Optional[bool]) -> None:
        status = "APPLIED" if ok else ("N/A" if ok is None else "NOT APPLIED")
        rows.append({"area": area, "item": item, "before": before, "after": after, "status": status})

    add("Privileges", "Running as Administrator", "-", "yes" if is_admin() else "no", is_admin())

    for hive, path, name, expected, label in REG_CHECKS:
        live = live_value(hive, path, name)
        if live is None and winreg is None:
            add("Registry", label, "-", "n/a (not Windows)", None)
            continue
        ok = norm(live) == norm(expected)
        add("Registry", label, before_value(exports, hive, path, name), norm(live), ok)

    # DirectX flip model string
    dx = live_value("HKCU", r"Software\Microsoft\DirectX\UserGpuPreferences", "DirectXUserGlobalSettings")
    add("DirectX", "Flip Model upgrade (SwapEffectUpgradeEnable=1)",
        before_value(exports, "HKCU", r"Software\Microsoft\DirectX\UserGpuPreferences", "DirectXUserGlobalSettings"),
        str(dx), bool(dx and "SwapEffectUpgradeEnable=1" in str(dx)))

    # HAGS (optional)
    hags = live_value("HKLM", r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers", "HwSchMode")
    add("GPU", "Hardware GPU scheduling (HwSchMode, 2=on)", before_value(exports, "HKLM", r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers", "HwSchMode"),
        norm(hags), (hags == 2) if hags is not None else None)

    # Services
    try:
        orig_svc = {s["Name"]: s for s in json.loads((ORIG / "services_state.json").read_text(encoding="utf-8"))}
    except Exception:  # noqa: BLE001
        orig_svc = {}
    for name, exp in SERVICE_CHECKS:
        start = live_value("HKLM", rf"SYSTEM\CurrentControlSet\Services\{name}", "Start")
        before = str(orig_svc[name]["Start"]) if name in orig_svc else "-"
        add("Services", f"{name} start type = {exp}", before, norm(start), None if start is None else norm(start) == str(exp))
    sm = live_value("HKLM", r"SYSTEM\CurrentControlSet\Services\SysMain", "Start")
    add("Services", "SysMain (disabled only on SSD + >=8GB RAM)",
        str(orig_svc["SysMain"]["Start"]) if "SysMain" in orig_svc else "-", norm(sm), None)

    # Power plan
    ult_file = DATA_DIR / "ultimate_plan_guid.txt"
    active = run(["powercfg", "/getactivescheme"])
    guid_active = re.search(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", active)
    ult = ult_file.read_text(encoding="utf-8").strip().lower() if ult_file.exists() else ""
    ga = guid_active.group(0).lower() if guid_active else ""
    add("Power", "Ultimate/High Performance plan active", "(see power_plans.txt)", ga or "?", bool(ult) and ga == ult)
    if ga:
        for label, setting, want in (("CPU core parking disabled (min cores 100%)", "0cc5b647-c1df-4637-891a-dec35c318583", 100),
                                     ("Min processor state 100% (AC)", "893dee8e-2bef-41e0-89c6-b55d0929964c", 100),
                                     ("Max processor state 100% (AC)", "bc5038f7-23e0-4960-96da-33abaf5935ec", 100)):
            out = run(["powercfg", "/query", ga, "54533251-82be-4824-96c1-47b60b740d00", setting])
            m = re.search(r"AC Power Setting Index:\s*0x([0-9a-fA-F]+)", out)
            val = int(m.group(1), 16) if m else None
            add("Power", label, "-", "?" if val is None else str(val), None if val is None else val == want)

    # bcdedit
    bcd = run(["bcdedit", "/enum", "{current}"])
    for opt in ("useplatformtick", "disabledynamictick"):
        m = re.search(rf"(?im)^\s*{opt}\s+(\S+)", bcd)
        add("Timer", f"bcdedit {opt}", "(absent)", m.group(1) if m else "(absent)", None if not bcd else bool(m and m.group(1).lower() == "yes"))

    # TCP
    tcp = run(["netsh", "int", "tcp", "show", "global"])
    for label, rx in (("RSC disabled", r"Receive Segment Coalescing State\s*:\s*(\S+)"),
                      ("TCP heuristics disabled", r"Receive Window Auto-Tuning Level\s*:\s*(\S+)")):
        m = re.search(rx, tcp, re.I)
        if label == "RSC disabled":
            add("Network", "Receive Segment Coalescing disabled", "enabled (Windows default)", m.group(1) if m else "?",
                None if not m else m.group(1).lower() == "disabled")
        else:
            add("Network", "TCP auto-tuning level normal", "normal", m.group(1) if m else "?", None if not m else m.group(1).lower() == "normal")

    # Nagle
    hit = 0
    try:
        base = r"SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces"
        if winreg:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as k:
                i = 0
                while True:
                    try:
                        sub = winreg.EnumKey(k, i)
                    except OSError:
                        break
                    i += 1
                    if live_value("HKLM", f"{base}\\{sub}", "TcpAckFrequency") == 1 and live_value("HKLM", f"{base}\\{sub}", "TCPNoDelay") == 1:
                        hit += 1
    except OSError:
        pass
    add("Network", "Nagle disabled (TcpAckFrequency/TCPNoDelay)", "(absent)", f"{hit} interface(s)", hit > 0 if winreg else None)

    # NTFS
    fs = run(["fsutil", "behavior", "query", "disablelastaccess"])
    m = re.search(r"=\s*(\d+)", fs)
    add("Storage", "NTFS last-access updates disabled", "2 (system managed)", m.group(1) if m else "?",
        None if not m else m.group(1) in ("1", "3"))

    # Game configs
    try:
        state = json.loads((BACKUP_DIR / "game_config_backups.json").read_text(encoding="utf-8"))
        n = len(state.get("files", [])) + len(state.get("unity", []))
    except Exception:  # noqa: BLE001
        n = 0
    add("Games", "Game configs patched (backed up)", "-", f"{n} item(s)", n > 0 if n else None)
    return rows


def render(rows: List[Dict[str, str]]) -> Tuple[str, int, int]:
    applied = sum(1 for r in rows if r["status"] == "APPLIED")
    judged = sum(1 for r in rows if r["status"] in ("APPLIED", "NOT APPLIED"))
    lines = ["Wistrs Team - Optimization Verification Report", time.strftime("%Y-%m-%d %H:%M:%S"), "=" * 100,
             f"{'AREA':<10} {'ITEM':<50} {'BEFORE':<18} {'AFTER':<18} STATUS", "-" * 100]
    for r in rows:
        lines.append(f"{r['area']:<10} {r['item'][:50]:<50} {r['before'][:18]:<18} {r['after'][:18]:<18} {r['status']}")
    lines.append("-" * 100)
    pct = int(100 * applied / judged) if judged else 0
    lines.append(f"SUMMARY: {applied}/{judged} checks applied ({pct}%). N/A = not applicable or not measurable on this PC.")
    if not (ORIG / "manifest.json").exists():
        lines.append("NOTE: no baseline backup found - BEFORE column is incomplete. Run Smart Optimize first.")
    return "\n".join(lines), applied, judged


def main() -> int:
    ap = argparse.ArgumentParser(description="Wistrs Team - Verify Optimizations")
    ap.add_argument("--silent", action="store_true")
    a = ap.parse_args()
    ensure_admin()
    if not a.silent:
        banner("Verify Optimizations")
    ensure_dirs()
    rows = collect()
    text, applied, judged = render(rows)
    try:
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        (REPORT_DIR / f"verification_{stamp}.txt").write_text(text, encoding="utf-8")
        (REPORT_DIR / f"verification_{stamp}.json").write_text(json.dumps(
            {"team": "Wistrs Team", "applied": applied, "checked": judged, "rows": rows}, indent=2), encoding="utf-8")
    except OSError as exc:
        log.warning("Could not write report: %s", exc)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
