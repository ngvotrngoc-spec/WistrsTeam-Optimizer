# -*- coding: utf-8 -*-
"""
===============================================================================
 Wistrs Team | PC & Real-Time Game Optimization Suite
 File    : core/realtime_game_monitor.py
 Author  : Wistrs Team
 Purpose : Detects game launches and, while a game runs:
             * sets CPU priority = High and I/O priority = High
             * pins the game to optimal cores (avoids Core 0/1 OS contention)
             * suspends non-essential background apps (OneDrive, Teams ...)
           Everything is reverted automatically when the game closes (and on
           exit), so nothing stays suspended.
           Extra games: add exe names to  %ProgramData%\\WistrsTeam\\PCGameOptimizer\\games.json
           as {"extra_exes": ["mygame.exe"]}
===============================================================================
"""
from __future__ import annotations

import atexit
import json
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psutil

from core.admin_guard import DATA_DIR, banner, ensure_admin, get_logger

log = get_logger("gamemonitor")

KNOWN_GAMES: Set[str] = {
    "valorant-win64-shipping.exe", "cs2.exe", "csgo.exe", "fortniteclient-win64-shipping.exe",
    "gta5.exe", "gtav.exe", "eldenring.exe", "r5apex.exe", "league of legends.exe", "dota2.exe",
    "overwatch.exe", "tslgame.exe", "rocketleague.exe", "robloxplayerbeta.exe", "cod.exe",
    "modernwarfare.exe", "hogwartslegacy.exe", "cyberpunk2077.exe", "witcher3.exe", "rdr2.exe",
    "destiny2.exe", "rustclient.exe", "escapefromtarkov.exe", "bf2042.exe", "genshinimpact.exe",
    "yuanshen.exe", "minecraft.windows.exe", "pathofexile_x64.exe",
    "warframe.x64.exe", "paladins.exe", "fallout4.exe", "skyrimse.exe", "starfield.exe",
}
GAME_DIR_HINTS = ("\\steamapps\\common\\", "\\epic games\\", "\\riot games\\", "\\gog galaxy\\games\\",
                  "\\ea games\\", "\\origin games\\", "\\ubisoft game launcher\\games\\",
                  "\\xboxgames\\", "\\battle.net\\games\\")
NOT_GAME_TOKENS = ("helper", "launcher", "crash", "unins", "setup", "redist", "webhelper", "overlay",
                   "service", "updater", "installer", "vcredist", "easyanticheat", "beclient", "bootstrap")
SUSPEND_CANDIDATES: Set[str] = {
    "onedrive.exe", "teams.exe", "ms-teams.exe", "dropbox.exe", "googledrivefs.exe", "skype.exe",
    "widgets.exe", "yourphone.exe", "phoneexperiencehost.exe", "adobeupdateservice.exe",
    "creative cloud.exe", "ccxprocess.exe", "acrotray.exe", "officeclicktorun.exe",
}


class _State:
    def __init__(self, name: str, prio: int, affinity: Optional[List[int]], ionice: Optional[int]):
        self.name, self.prio, self.affinity, self.ionice = name, prio, affinity, ionice


class GameMonitor:
    def __init__(self, exclude_cores: Optional[List[int]] = None, interval: float = 2.0,
                 suspend_background: bool = True, on_event: Optional[Callable[[str], None]] = None):
        n = psutil.cpu_count(logical=True) or 1
        if exclude_cores is None:
            exclude_cores = [0, 1] if n >= 8 else [0] if n >= 6 else []
        self.exclude_cores = [c for c in exclude_cores if c < n]
        self.interval = interval
        self.suspend_background = suspend_background
        self.on_event = on_event
        self.extra: Set[str] = set()
        self.active: Dict[int, _State] = {}
        self.suspended: Dict[int, str] = {}
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._load_extra()
        atexit.register(self.revert_all)

    # ------------------------------------------------------------------ #
    def _emit(self, msg: str) -> None:
        log.info(msg)
        if self.on_event:
            try:
                self.on_event(msg)
            except Exception:  # noqa: BLE001
                pass

    def _load_extra(self) -> None:
        try:
            data = json.loads((DATA_DIR / "games.json").read_text(encoding="utf-8"))
            self.extra = {str(x).lower() for x in data.get("extra_exes", [])}
        except Exception:  # noqa: BLE001
            self.extra = set()

    def active_names(self) -> List[str]:
        return [s.name for s in self.active.values()]

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def is_game_process(self, p: psutil.Process) -> bool:
        try:
            name = (p.name() or "").lower()
            if name in KNOWN_GAMES or name in self.extra:
                return True
            if name == "javaw.exe" and "minecraft" in " ".join(p.cmdline()).lower():
                return True
            if any(t in name for t in NOT_GAME_TOKENS) or not name.endswith(".exe"):
                return False
            exe = (p.exe() or "").lower()
            return any(h in exe for h in GAME_DIR_HINTS)
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            return False

    # ------------------------------------------------------------------ #
    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="WistrsGameMonitor", daemon=True)
        self._thread.start()
        log.info("Game monitor started (excluded cores: %s).", self.exclude_cores or "none")

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=4)
        self.revert_all()
        log.info("Game monitor stopped.")

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self._scan()
            except Exception as exc:  # noqa: BLE001
                log.debug("monitor scan error: %s", exc)

    def _scan(self) -> None:
        running_games: Dict[int, psutil.Process] = {}
        for p in psutil.process_iter(["pid", "name"]):
            if p.info["pid"] in self.active or self.is_game_process(p):
                running_games[p.info["pid"]] = p
        with self._lock:
            for pid, p in running_games.items():
                if pid not in self.active and p.is_running():
                    self._boost(p)
            for pid in [x for x in self.active if x not in running_games or not psutil.pid_exists(x)]:
                self._release(pid)
            if not self.active and self.suspended:
                self._resume_background()

    # ------------------------------------------------------------------ #
    def _display(self, lower: bool) -> None:
        """Lower the screen resolution while a game runs, restore it afterwards."""
        try:
            if lower:
                import importlib.util
                from core.admin_guard import BASE_DIR
                path = BASE_DIR / "modules" / "game" / "11_dynamic_resolution_and_mipbias.py"
                spec = importlib.util.spec_from_file_location("wistrs_scaler", path)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                mod.set_display(75, False)
            else:
                import ctypes
                ctypes.windll.user32.ChangeDisplaySettingsW(None, 0)
        except Exception as exc:  # noqa: BLE001
            log.warning("Display change failed: %s", exc)

    def _boost(self, p: psutil.Process) -> None:
        try:
            name = p.name()
            prio = p.nice()
            try:
                aff = p.cpu_affinity()
            except (psutil.AccessDenied, AttributeError):
                aff = None
            try:
                ion = p.ionice()
            except (psutil.AccessDenied, AttributeError, OSError):
                ion = None
            p.nice(psutil.HIGH_PRIORITY_CLASS)
            try:
                p.ionice(psutil.IOPRIO_HIGH)
            except (psutil.AccessDenied, OSError, ValueError):
                pass
            if aff and self.exclude_cores:
                allowed = [c for c in aff if c not in self.exclude_cores]
                if len(allowed) >= max(2, len(aff) // 2):
                    p.cpu_affinity(allowed)
            self.active[p.pid] = _State(name, prio, aff, ion)
            self._emit(f"GAME DETECTED: {name} (PID {p.pid}) -> High priority, I/O boost, core pinning applied.")
            if len(self.active) == 1:
                self._display(True)
            if self.suspend_background and len(self.active) == 1:
                self._suspend_background()
        except (psutil.NoSuchProcess, psutil.AccessDenied) as exc:
            log.debug("boost failed: %s", exc)

    def _release(self, pid: int) -> None:
        st = self.active.pop(pid, None)
        if not st:
            return
        try:
            p = psutil.Process(pid)
            p.nice(st.prio)
            if st.affinity:
                p.cpu_affinity(st.affinity)
            if st.ionice is not None:
                p.ionice(st.ionice)
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError, ValueError):
            pass
        if not self.active:
            self._display(False)
        self._emit(f"GAME CLOSED: {st.name} -> settings reverted.")

    def _suspend_background(self) -> None:
        me = psutil.Process().pid
        for p in psutil.process_iter(["pid", "name"]):
            try:
                if p.info["pid"] != me and (p.info["name"] or "").lower() in SUSPEND_CANDIDATES:
                    p.suspend()
                    self.suspended[p.info["pid"]] = p.info["name"]
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        if self.suspended:
            self._emit("Suspended background apps: " + ", ".join(sorted(set(self.suspended.values()))))

    def _resume_background(self) -> None:
        for pid, name in list(self.suspended.items()):
            try:
                psutil.Process(pid).resume()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
            self.suspended.pop(pid, None)
        self._emit("Background apps resumed.")

    def revert_all(self) -> None:
        with self._lock:
            for pid in list(self.active):
                self._release(pid)
            if self.suspended:
                self._resume_background()


if __name__ == "__main__":
    ensure_admin()
    banner("Real-Time Game Monitor")
    mon = GameMonitor()
    mon.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        mon.stop()
