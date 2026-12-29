# -*- coding: utf-8 -*-
"""
===============================================================================
 Wistrs Team | PC & Real-Time Game Optimization Suite
 File    : core/admin_guard.py
 Author  : Wistrs Team
 Purpose : Shared utility imported by every Python module:
             * Administrator detection + automatic UAC self-elevation
             * Wistrs Team banner
             * Unified logging (file + console + GUI queue via "wistrs" logger)
             * Script runner for .ps1 / .bat / .reg / .py modules
             * Paths that work both from source and from the PyInstaller .exe
===============================================================================
"""
from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import List, Optional, Sequence, Tuple, Union

TEAM = "Wistrs Team"
APP_NAME = "Wistrs Team PC & Game Optimization Suite"
VERSION = "1.1.0"
WEBSITE = "https://wistrscrack.netlify.app"
WEBSITE_LABEL = "wistrscrack.netlify.app"
ZALO = "939498828"
TIKTOK = "wistrscrackadmin_02"
TIKTOK_URL = "https://www.tiktok.com/@wistrscrackadmin_02"

FROZEN = bool(getattr(sys, "frozen", False))
# Project root (source) or PyInstaller extraction dir (frozen exe)
BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
DATA_DIR = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "WistrsTeam" / "PCGameOptimizer"
LOG_DIR = DATA_DIR / "logs"
BACKUP_DIR = DATA_DIR / "backups"
PROFILE_PATH = DATA_DIR / "hardware_profile.json"
PLAN_PATH = DATA_DIR / "decision_plan.json"

CREATE_NO_WINDOW = 0x08000000


# --------------------------------------------------------------------------- #
# Administrator enforcement
# --------------------------------------------------------------------------- #
def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def ensure_admin() -> None:
    """Relaunch the current program elevated (UAC) if not already Administrator."""
    if os.name != "nt" or is_admin():
        return
    exe = sys.executable
    if FROZEN:
        params = subprocess.list2cmdline(sys.argv[1:])
    else:
        params = subprocess.list2cmdline([os.path.abspath(sys.argv[0])] + sys.argv[1:])
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)
    sys.exit(0 if rc > 32 else 1)


def ensure_dirs() -> None:
    for d in (DATA_DIR, LOG_DIR, BACKUP_DIR):
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass


# --------------------------------------------------------------------------- #
# Banner + logging
# --------------------------------------------------------------------------- #
def banner(title: str = "") -> None:
    line = "=" * 72
    text = f"\n{line}\n  {APP_NAME}  v{VERSION}\n  Author: {TEAM}\n"
    if title:
        text += f"  Module: {title}\n"
    text += f"  Admin : {'YES' if is_admin() else 'NO'}\n{line}\n"
    try:
        if sys.stdout is not None:
            print(text)
    except Exception:
        pass


_configured = False


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    global _configured
    root = logging.getLogger("wistrs")
    if _configured:
        return root
    ensure_dirs()
    root.setLevel(level)
    root.propagate = False
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s", "%H:%M:%S")
    try:
        fh = RotatingFileHandler(LOG_DIR / "wistrs_optimizer.log", maxBytes=1_000_000,
                                 backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError:
        pass
    if sys.stdout is not None:
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        root.addHandler(sh)
    _configured = True
    return root


def get_logger(name: str) -> logging.Logger:
    setup_logging()
    return logging.getLogger(f"wistrs.{name}")


# --------------------------------------------------------------------------- #
# Script runner (.ps1 / .bat / .reg / .py)
#   Argument contract used by every module in the suite:
#     .ps1 -> receives  -Silent          .bat -> receives  /silent
#     .py  -> receives  --silent         .reg -> imported with "reg import"
# --------------------------------------------------------------------------- #
Command = Union[str, List[str]]


def build_command(rel_path: str, extra: Optional[Sequence[str]] = None,
                  silent: bool = True) -> Optional[Command]:
    p = BASE_DIR / rel_path
    extra = list(extra or [])
    ext = p.suffix.lower()
    if ext == ".ps1":
        cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(p)]
        if silent:
            cmd.append("-Silent")
        return cmd + extra
    if ext == ".bat":
        tail = (" /silent" if silent else "") + "".join(f' "{a}"' if " " in a else f" {a}" for a in extra)
        return f'cmd.exe /c ""{p}"{tail}"'
    if ext == ".reg":
        return ["reg.exe", "import", str(p)]
    if ext == ".py":
        base = [sys.executable, "--run-module", str(p)] if FROZEN else [sys.executable, str(p)]
        if silent:
            base.append("--silent")
        return base + extra
    return None


def _env() -> dict:
    env = os.environ.copy()
    env["WISTRS_DATA_DIR"] = str(DATA_DIR)
    env["WISTRS_BASE_DIR"] = str(BASE_DIR)
    env["WISTRS_TEAM"] = TEAM
    return env


def run_script(rel_path: str, extra: Optional[Sequence[str]] = None,
               logger: Optional[logging.Logger] = None, timeout: int = 1200,
               silent: bool = True) -> Tuple[int, str]:
    """Run a module and wait. Returns (return_code, combined_output)."""
    log = logger or get_logger("runner")
    if not (BASE_DIR / rel_path).exists():
        log.warning("Module not found (skipped): %s", rel_path)
        return -1, "missing"
    cmd = build_command(rel_path, extra, silent)
    if cmd is None:
        log.error("Unsupported module type: %s", rel_path)
        return -2, "unsupported"
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                           timeout=timeout, env=_env(), creationflags=CREATE_NO_WINDOW)
        out = (r.stdout or "") + (r.stderr or "")
        return r.returncode, out.strip()
    except subprocess.TimeoutExpired:
        log.error("Timeout running %s", rel_path)
        return -3, "timeout"
    except Exception as exc:  # noqa: BLE001
        log.error("Failed running %s: %s", rel_path, exc)
        return -4, str(exc)


def spawn_script(rel_path: str, extra: Optional[Sequence[str]] = None,
                 logger: Optional[logging.Logger] = None,
                 silent: bool = False) -> Optional[subprocess.Popen]:
    """Start a long-running module without waiting (returns the Popen)."""
    log = logger or get_logger("runner")
    if not (BASE_DIR / rel_path).exists():
        log.warning("Module not found (not started): %s", rel_path)
        return None
    cmd = build_command(rel_path, extra, silent)
    if cmd is None:
        return None
    try:
        return subprocess.Popen(cmd, env=_env(), creationflags=CREATE_NO_WINDOW,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as exc:  # noqa: BLE001
        log.error("Failed starting %s: %s", rel_path, exc)
        return None


if __name__ == "__main__":
    ensure_admin()
    banner("admin_guard self-test")
    get_logger("admin_guard").info("Administrator check passed. Data dir: %s", DATA_DIR)
