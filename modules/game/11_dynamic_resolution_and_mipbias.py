# -*- coding: utf-8 -*-
"""
===============================================================================
 Wistrs Team | PC & Real-Time Game Optimization Suite
 File    : modules/game/11_dynamic_resolution_and_mipbias.py
 Author  : Wistrs Team
 Purpose : Pre-launch / real-time graphics scaler (auto-elevates to Administrator).
           Inspects RAM pressure + GPU capability, then locates game configuration
           files and injects the matching preset from
           14_potato_pc_universal_presets.json :
             * Unreal Engine  : Engine.ini / GameUserSettings.ini
                                (r.ScreenPercentage, r.MipMapLODBias, r.ViewDistanceScale,
                                 r.SkeletalMeshLODBias, foliage / shadow distances ...)
             * Rockstar RAGE  : GTA V settings.xml (LodScale, texture / shadow quality ...)
             * Source 2       : cs2_video.txt (existing keys only)
             * Unity          : UnityGraphicsQuality_* registry values
           Every touched file is backed up ONCE (first original) to
           backups\\game_configs and listed in backups\\game_config_backups.json
           so the Restore module / --revert can put everything back.
 Usage   : 11_dynamic_resolution_and_mipbias.py [--tier ultra_low|balanced|competitive]
              [--scale 50-100] [--mip-bias N] [--watch] [--revert] [--dry-run] [--silent]
           --watch keeps re-evaluating RAM/GPU pressure and refreshes the configs
           so the NEXT game launch always uses the best values.
===============================================================================
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

import psutil

from core.admin_guard import (BACKUP_DIR, BASE_DIR, DATA_DIR, banner, ensure_admin,
                              ensure_dirs, get_logger)
from core.hardware_detector import detect_all, load_profile

log = get_logger("scaler")
PRESET_FILE = BASE_DIR / "modules" / "game" / "14_potato_pc_universal_presets.json"
STATE_FILE = BACKUP_DIR / "game_config_backups.json"
CFG_BACKUP_DIR = BACKUP_DIR / "game_configs"
GOV_STATE = DATA_DIR / "governor_state.json"


# --------------------------------------------------------------------------- #
# Backup state
# --------------------------------------------------------------------------- #
def load_state() -> Dict[str, list]:
    try:
        d = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        d.setdefault("files", [])
        d.setdefault("unity", [])
        return d
    except Exception:  # noqa: BLE001
        return {"files": [], "unity": []}


def save_state(state: Dict[str, list]) -> None:
    ensure_dirs()
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def backup_once(state: Dict[str, list], path: Path, dry: bool) -> None:
    key = str(path)
    if any(f["path"].lower() == key.lower() for f in state["files"]):
        return
    if path.exists():
        CFG_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        dest = CFG_BACKUP_DIR / f"{len(state['files']):03d}_{path.name}.bak"
        if not dry:
            shutil.copy2(path, dest)
        state["files"].append({"path": key, "backup": str(dest), "existed": True})
    else:
        state["files"].append({"path": key, "backup": "", "existed": False})


# --------------------------------------------------------------------------- #
# Dynamic parameter computation (RAM + GPU aware)
# --------------------------------------------------------------------------- #
def compute_params(tier: str, scale: int, mip: float, profile: Dict[str, Any]) -> Dict[str, Any]:
    vm = psutil.virtual_memory()
    gpu = profile.get("gpu", {})
    reasons: List[str] = []
    vram = float(gpu.get("vram_gb", 0) or 0)
    integrated = bool(gpu.get("integrated", True))

    if vm.percent >= 88:
        scale -= 10
        reasons.append(f"RAM pressure {vm.percent:.0f}% (-10)")
    elif vm.percent >= 80:
        scale -= 5
        reasons.append(f"RAM pressure {vm.percent:.0f}% (-5)")
    if vm.available < 1.5 * 1024 ** 3:
        scale -= 5
        reasons.append("less than 1.5GB RAM free (-5)")
    if integrated or vram < 2:
        if scale > 75:
            reasons.append("weak GPU: capped at 75%")
        scale = min(scale, 75)

    try:  # live hint written by 12_realtime_fps_governor.py (valid for 3 minutes)
        g = json.loads(GOV_STATE.read_text(encoding="utf-8"))
        if time.time() - float(g.get("timestamp", 0)) < 180 and g.get("game"):
            delta = int(g.get("recommended_scale_delta", 0))
            if delta:
                scale += delta
                reasons.append(f"governor hint ({delta:+d})")
    except Exception:  # noqa: BLE001
        pass

    scale = int(max(50, min(100, scale)))
    if scale <= 60:
        mip = max(mip, 2.0)
    elif scale <= 75:
        mip = max(mip, 1.0)
    view = round(min(1.0, max(0.4, 0.45 + (scale - 50) / 50.0 * 0.55)), 2)
    base_mem = vram if not integrated else float(gpu.get("shared_ram_gb_estimate", 2.0)) / 2.0
    pool = int(max(300, min(3000, base_mem * 1024 * 0.6)))
    return {"scale": scale, "mip": float(mip), "view": view, "pool": pool, "reasons": reasons}


def fill(obj: Any, params: Dict[str, Any]) -> Any:
    """Replace placeholders in preset values."""
    mapping = {"{SCALE}": str(params["scale"]), "{MIPBIAS}": str(params["mip"]),
               "{VIEWDIST}": str(params["view"]), "{POOL}": str(params["pool"])}
    if isinstance(obj, dict):
        return {k: fill(v, params) for k, v in obj.items()}
    if isinstance(obj, str):
        for k, v in mapping.items():
            obj = obj.replace(k, v)
        return obj
    return obj


# --------------------------------------------------------------------------- #
# File helpers
# --------------------------------------------------------------------------- #
def read_text(path: Path) -> Tuple[str, str]:
    raw = path.read_bytes()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16"), "utf-16"
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig"), "utf-8-sig"
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace"), "cp1252"


def write_text(path: Path, text: str, enc: str) -> None:
    try:
        os.chmod(path, 0o666)
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode(enc))


def ini_apply(text: str, section: str, settings: Dict[str, str]) -> str:
    """Set keys inside [section] (replace existing, otherwise append). Keeps all other lines."""
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    sec_re = re.compile(r"^\s*\[(.+?)\]\s*$")
    start: Optional[int] = None
    end = len(lines)
    for i, line in enumerate(lines):
        m = sec_re.match(line)
        if not m:
            continue
        if start is not None:
            end = i
            break
        if m.group(1).strip().lower() == section.lower():
            start = i
    if start is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(f"[{section}]")
        start = len(lines) - 1
        end = len(lines)
    for key, val in settings.items():
        pat = re.compile(rf"^\s*{re.escape(key)}\s*=", re.I)
        idx = next((i for i in range(start + 1, end) if pat.match(lines[i])), None)
        new = f"{key}={val}"
        if idx is not None:
            lines[idx] = new
        else:
            lines.insert(end, new)
            end += 1
    return nl.join(lines) + nl


# --------------------------------------------------------------------------- #
# Engines
# --------------------------------------------------------------------------- #
def unreal_dirs() -> List[Path]:
    out: List[Path] = []
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    if not local.is_dir():
        return out
    names = {"WindowsNoEditor", "Windows", "WindowsClient", "WinGDK"}
    try:
        for game in local.iterdir():
            cfg = game / "Saved" / "Config"
            if cfg.is_dir():
                for sub in cfg.iterdir():
                    if sub.is_dir() and sub.name in names and (sub / "GameUserSettings.ini").exists():
                        out.append(sub)
    except OSError:
        pass
    return out


def apply_unreal(presets: Dict, tier: str, params: Dict, state: Dict, dry: bool) -> int:
    count = 0
    ue = presets.get("unreal_engine", {})
    for d in unreal_dirs():
        for fname in ("Engine.ini", "GameUserSettings.ini"):
            sections = fill(ue.get(fname, {}).get(tier, {}), params)
            if not sections:
                continue
            path = d / fname
            backup_once(state, path, dry)
            text, enc = read_text(path) if path.exists() else ("", "utf-8")
            for sec, kv in sections.items():
                text = ini_apply(text, sec, kv)
            if not dry:
                write_text(path, text, enc)
            log.info("Unreal: %s %s", "would patch" if dry else "patched", path)
            count += 1
    return count


def documents_dirs() -> List[Path]:
    dirs = [Path.home() / "Documents"]
    one = os.environ.get("OneDrive")
    if one:
        dirs.append(Path(one) / "Documents")
    return [d for d in dirs if d.is_dir()]


def apply_gta5(presets: Dict, tier: str, params: Dict, state: Dict, dry: bool) -> int:
    values = fill(presets.get("rage_gta5", {}).get("settings_xml", {}).get(tier, {}), params)
    count = 0
    for doc in documents_dirs():
        path = doc / "Rockstar Games" / "GTA V" / "settings.xml"
        if not path.exists():
            continue
        backup_once(state, path, dry)
        text, enc = read_text(path)
        changed = 0
        for tag, val in values.items():
            new, n = re.subn(rf'(<{re.escape(tag)}\s+value=")[^"]*(")', rf"\g<1>{val}\g<2>", text)
            if n:
                text, changed = new, changed + n
        if not dry:
            write_text(path, text, enc)
        log.info("GTA V: %s %s (%d values)", "would patch" if dry else "patched", path, changed)
        count += 1
    return count


def steam_path() -> Optional[Path]:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            return Path(winreg.QueryValueEx(k, "SteamPath")[0])
    except Exception:  # noqa: BLE001
        return None


def apply_source2(presets: Dict, tier: str, params: Dict, state: Dict, dry: bool) -> int:
    values = fill(presets.get("source2", {}).get("video_txt", {}).get(tier, {}), params)
    sp = steam_path()
    count = 0
    if not sp or not (sp / "userdata").is_dir():
        return 0
    for path in (sp / "userdata").glob("*/730/local/cfg/cs2_video.txt"):
        backup_once(state, path, dry)
        text, enc = read_text(path)
        changed = 0
        for key, val in values.items():
            new, n = re.subn(rf'("{re.escape(key)}"\s+")[^"]*(")', rf"\g<1>{val}\g<2>", text)
            if n:
                text, changed = new, changed + n
        if not dry:
            write_text(path, text, enc)
        log.info("Source 2: %s %s (%d values)", "would patch" if dry else "patched", path, changed)
        count += 1
    return count


def apply_unity(presets: Dict, tier: str, state: Dict, dry: bool) -> int:
    level = presets.get("unity", {}).get("quality_level", {}).get(tier)
    if level is None:
        return 0
    try:
        import winreg
    except ImportError:
        return 0
    count = 0
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software")
    except OSError:
        return 0
    with root:
        i = 0
        while True:
            try:
                company = winreg.EnumKey(root, i)
            except OSError:
                break
            i += 1
            if company.lower() in ("microsoft", "classes", "policies", "wow6432node"):
                continue
            try:
                with winreg.OpenKey(root, company) as ck:
                    j = 0
                    while True:
                        try:
                            product = winreg.EnumKey(ck, j)
                        except OSError:
                            break
                        j += 1
                        sub = f"Software\\{company}\\{product}"
                        try:
                            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub, 0,
                                                winreg.KEY_READ | winreg.KEY_SET_VALUE) as pk:
                                n = 0
                                while True:
                                    try:
                                        name, val, typ = winreg.EnumValue(pk, n)
                                    except OSError:
                                        break
                                    n += 1
                                    if name.startswith("UnityGraphicsQuality_h") and typ == winreg.REG_DWORD:
                                        if not any(u["key"] == sub and u["name"] == name for u in state["unity"]):
                                            state["unity"].append({"key": sub, "name": name, "old": int(val)})
                                        if not dry:
                                            winreg.SetValueEx(pk, name, 0, winreg.REG_DWORD, int(level))
                                        log.info("Unity: %s %s\\%s -> quality %s", "would set" if dry else "set", sub, name, level)
                                        count += 1
                        except OSError:
                            continue
            except OSError:
                continue
    return count


# --------------------------------------------------------------------------- #
def apply_all(tier: str, scale: int, mip: float, dry: bool) -> Dict[str, Any]:
    profile = load_profile() or detect_all(save=True)
    presets = json.loads(PRESET_FILE.read_text(encoding="utf-8"))
    params = compute_params(tier, scale, mip, profile)
    log.info("Preset '%s': pixel scale %d%%, mip bias %.1f, view distance %.2f, texture pool %d MB%s",
             tier, params["scale"], params["mip"], params["view"], params["pool"],
             (" [" + "; ".join(params["reasons"]) + "]") if params["reasons"] else "")
    state = load_state()
    n = apply_unreal(presets, tier, params, state, dry)
    n += apply_gta5(presets, tier, params, state, dry)
    n += apply_source2(presets, tier, params, state, dry)
    n += apply_unity(presets, tier, state, dry)
    if not dry:
        save_state(state)
    if n == 0:
        log.info("No supported game configs found yet. Launch each game once so it creates its "
                 "config files, then run this module again (or use --watch).")
    else:
        log.info("Configs processed: %d", n)
    params["configs"] = n
    return params


def revert() -> int:
    state = load_state()
    n = 0
    for f in state["files"]:
        p = Path(f["path"])
        try:
            if f["existed"] and f["backup"] and Path(f["backup"]).exists():
                os.chmod(p, 0o666) if p.exists() else None
                shutil.copy2(f["backup"], p)
                n += 1
            elif not f["existed"] and p.exists():
                p.unlink()
                n += 1
        except OSError as exc:
            log.warning("Could not restore %s: %s", p, exc)
    try:
        import winreg
        for u in state["unity"]:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, u["key"], 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, u["name"], 0, winreg.REG_DWORD, int(u["old"]))
                n += 1
    except Exception as exc:  # noqa: BLE001
        log.debug("unity revert: %s", exc)
    log.info("Reverted %d game config item(s).", n)
    return n


def set_display(scale: int, dry: bool) -> None:
    """Temporarily lower the desktop resolution (any game in borderless/windowed-fullscreen follows it).
    Not written to the registry: a reboot, --revert or Restore brings the original back."""
    import ctypes
    import ctypes.wintypes as wt

    class DEVMODE(ctypes.Structure):
        _fields_ = [("dmDeviceName", wt.WCHAR * 32), ("dmSpecVersion", wt.WORD), ("dmDriverVersion", wt.WORD),
                    ("dmSize", wt.WORD), ("dmDriverExtra", wt.WORD), ("dmFields", wt.DWORD),
                    ("dmUnion", ctypes.c_byte * 16), ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short),
                    ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short), ("dmCollate", ctypes.c_short),
                    ("dmFormName", wt.WCHAR * 32), ("dmLogPixels", wt.WORD), ("dmBitsPerPel", wt.DWORD),
                    ("dmPelsWidth", wt.DWORD), ("dmPelsHeight", wt.DWORD), ("dmDisplayFlags", wt.DWORD),
                    ("dmDisplayFrequency", wt.DWORD), ("dmTail", wt.DWORD * 8)]

    user32 = ctypes.windll.user32

    def query(index: int):
        dm = DEVMODE()
        dm.dmSize = ctypes.sizeof(DEVMODE)
        return dm if user32.EnumDisplaySettingsW(None, index, ctypes.byref(dm)) else None

    native = query(-2)                      # ENUM_REGISTRY_SETTINGS = the user's own resolution
    if native is None:
        return
    try:                                    # user's own choice: "1280x720" or "off"
        choice = (DATA_DIR / "resolution.txt").read_text(encoding="utf-8-sig").strip().lower()
    except OSError:
        choice = ""
    if choice == "off" or (not choice and scale >= 100):
        return
    wanted = re.fullmatch(r"(\d+)\s*x\s*(\d+)", choice)
    w, h = native.dmPelsWidth, native.dmPelsHeight
    best, i = None, 0
    while (m := query(i)) is not None:
        i += 1
        if wanted:
            if (m.dmPelsWidth, m.dmPelsHeight) == (int(wanted[1]), int(wanted[2])):
                if best is None or m.dmDisplayFrequency > best.dmDisplayFrequency:
                    best = m
            continue
        same_shape = abs(m.dmPelsWidth / m.dmPelsHeight - w / h) < 0.02
        if same_shape and 720 <= m.dmPelsHeight < h and m.dmPelsHeight <= max(720, h * scale / 100):
            key = (m.dmPelsHeight, m.dmDisplayFrequency)
            if best is None or key > (best.dmPelsHeight, best.dmDisplayFrequency):
                best = m
    if best is None:
        log.info("Display: requested resolution not available, left at %dx%d", w, h)
        return
    log.info("Display: %dx%d -> %dx%d%s", w, h, best.dmPelsWidth, best.dmPelsHeight, " (dry run)" if dry else "")
    if not dry and user32.ChangeDisplaySettingsW(ctypes.byref(best), 2) == 0:      # CDS_TEST first
        user32.ChangeDisplaySettingsW(ctypes.byref(best), 0)


def main() -> int:
    ap = argparse.ArgumentParser(description="Wistrs Team - Dynamic Resolution & MipBias scaler")
    ap.add_argument("--tier", choices=["ultra_low", "balanced", "competitive"])
    ap.add_argument("--scale", type=int, default=None)
    ap.add_argument("--mip-bias", type=float, default=None, dest="mip")
    ap.add_argument("--watch", action="store_true")
    ap.add_argument("--revert", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--silent", action="store_true")
    a = ap.parse_args()

    ensure_admin()
    if not a.silent:
        banner("Dynamic Resolution & MipBias")
    ensure_dirs()
    if a.revert:
        revert()
        import ctypes
        ctypes.windll.user32.ChangeDisplaySettingsW(None, 0)
        return 0
    profile = load_profile() or detect_all(save=True)
    tier = a.tier or profile.get("tier", "balanced")
    defaults = {"ultra_low": (60, 2.0), "balanced": (85, 1.0), "competitive": (100, 0.0)}[tier]
    scale = a.scale if a.scale is not None else defaults[0]
    mip = a.mip if a.mip is not None else defaults[1]

    last = apply_all(tier, scale, mip, a.dry_run)
    set_display(last["scale"], a.dry_run)
    if a.watch:
        log.info("Watch mode: re-evaluating every 30 s (Ctrl+C to stop).")
        try:
            while True:
                time.sleep(30)
                cur = compute_params(tier, scale, mip, load_profile() or profile)
                if abs(cur["scale"] - last["scale"]) >= 5:
                    last = apply_all(tier, scale, mip, a.dry_run)
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
