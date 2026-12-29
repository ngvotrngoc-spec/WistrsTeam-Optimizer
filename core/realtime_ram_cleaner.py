# -*- coding: utf-8 -*-
"""
===============================================================================
 Wistrs Team | PC & Real-Time Game Optimization Suite
 File    : core/realtime_ram_cleaner.py
 Author  : Wistrs Team
 Purpose : Background RAM manager using the Windows API through ctypes:
             * EmptyWorkingSet (psapi)            - trims BACKGROUND processes
             * NtSetSystemInformation (ntdll)     - purges the standby list
           Stutter-safe design:
             - never trims the foreground/game process or critical system ones
             - only acts above a usage threshold, with a cooldown
             - trims in small paced batches; standby purge only when critical
===============================================================================
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Dict, Optional, Set

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psutil

from core.admin_guard import banner, ensure_admin, get_logger

log = get_logger("ramcleaner")

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_SET_QUOTA = 0x0100
SE_PRIVILEGE_ENABLED = 0x2
SystemMemoryListInformation = 80
MemoryEmptyWorkingSets = 2
MemoryFlushModifiedList = 3
MemoryPurgeStandbyList = 4

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
_psapi = ctypes.WinDLL("psapi", use_last_error=True)
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_ntdll = ctypes.WinDLL("ntdll")

_kernel32.GetCurrentProcess.restype = wt.HANDLE
_kernel32.OpenProcess.restype = wt.HANDLE
_kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
_kernel32.CloseHandle.argtypes = [wt.HANDLE]
_psapi.EmptyWorkingSet.argtypes = [wt.HANDLE]
_psapi.EmptyWorkingSet.restype = wt.BOOL
_advapi32.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
_ntdll.NtSetSystemInformation.argtypes = [ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong]
_ntdll.NtSetSystemInformation.restype = ctypes.c_long
_user32.GetForegroundWindow.restype = wt.HWND


class _LUID(ctypes.Structure):
    _fields_ = [("LowPart", wt.DWORD), ("HighPart", wt.LONG)]


class _LUID_AND_ATTR(ctypes.Structure):
    _fields_ = [("Luid", _LUID), ("Attributes", wt.DWORD)]


class _TOKEN_PRIVS(ctypes.Structure):
    _fields_ = [("PrivilegeCount", wt.DWORD), ("Privileges", _LUID_AND_ATTR * 1)]


def enable_privilege(name: str) -> bool:
    token = wt.HANDLE()
    if not _advapi32.OpenProcessToken(_kernel32.GetCurrentProcess(), 0x28, ctypes.byref(token)):
        return False
    try:
        luid = _LUID()
        if not _advapi32.LookupPrivilegeValueW(None, name, ctypes.byref(luid)):
            return False
        tp = _TOKEN_PRIVS()
        tp.PrivilegeCount = 1
        tp.Privileges[0].Luid = luid
        tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED
        ctypes.set_last_error(0)
        _advapi32.AdjustTokenPrivileges(token, False, ctypes.byref(tp), 0, None, None)
        return ctypes.get_last_error() == 0
    finally:
        _kernel32.CloseHandle(token)


def memory_list_command(command: int) -> bool:
    """NtSetSystemInformation(SystemMemoryListInformation, cmd). Needs SeProfileSingleProcessPrivilege."""
    c = ctypes.c_int(command)
    status = _ntdll.NtSetSystemInformation(SystemMemoryListInformation, ctypes.byref(c), ctypes.sizeof(c))
    return status == 0


def trim_process(pid: int) -> bool:
    h = _kernel32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_SET_QUOTA, False, pid)
    if not h:
        return False
    try:
        return bool(_psapi.EmptyWorkingSet(h))
    finally:
        _kernel32.CloseHandle(h)


def foreground_pid() -> int:
    hwnd = _user32.GetForegroundWindow()
    pid = wt.DWORD(0)
    if hwnd:
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


PROTECTED_NAMES: Set[str] = {
    "system", "registry", "smss.exe", "csrss.exe", "wininit.exe", "services.exe", "lsass.exe",
    "winlogon.exe", "dwm.exe", "explorer.exe", "audiodg.exe", "svchost.exe", "fontdrvhost.exe",
    "msmpeng.exe", "memory compression", "ctfmon.exe", "sihost.exe", "taskhostw.exe",
    "nvcontainer.exe", "nvdisplay.container.exe", "radeonsoftware.exe", "igfxem.exe",
}


class RamCleaner:
    """Threaded real-time RAM manager. start()/stop() safe to call repeatedly."""

    def __init__(self, threshold: float = 80.0, cooldown: float = 45.0, interval: float = 3.0,
                 min_trim_mb: int = 60, is_game: Optional[Callable[[psutil.Process], bool]] = None):
        self.threshold = float(threshold)
        self.cooldown = float(cooldown)
        self.interval = float(interval)
        self.min_trim_bytes = min_trim_mb * 1024 * 1024
        self.is_game = is_game
        self.stats: Dict[str, float] = {"cycles": 0, "freed_mb": 0.0, "purges": 0, "last_run": 0.0}
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last = 0.0
        self.priv_ok = False

    def configure(self, threshold: Optional[float] = None, cooldown: Optional[float] = None,
                  interval: Optional[float] = None) -> None:
        if threshold is not None:
            self.threshold = float(threshold)
        if cooldown is not None:
            self.cooldown = float(cooldown)
        if interval is not None:
            self.interval = float(interval)

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> None:
        if self.running:
            return
        self.priv_ok = enable_privilege("SeProfileSingleProcessPrivilege")
        if not self.priv_ok:
            log.warning("SeProfileSingleProcessPrivilege unavailable: standby purge disabled.")
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="WistrsRamCleaner", daemon=True)
        self._thread.start()
        log.info("RAM cleaner started (threshold %.0f%%, cooldown %.0fs).", self.threshold, self.cooldown)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        log.info("RAM cleaner stopped. Freed ~%.0f MB in %d cycles.", self.stats["freed_mb"], self.stats["cycles"])

    # ------------------------------------------------------------------ #
    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self._cycle()
            except Exception as exc:  # noqa: BLE001
                log.debug("cleaner cycle error: %s", exc)

    def _cycle(self) -> None:
        vm = psutil.virtual_memory()
        now = time.time()
        if vm.percent < self.threshold or now - self._last < self.cooldown:
            return
        self._last = now
        before = vm.available
        self._trim_background()
        self._stop.wait(1.5)
        vm2 = psutil.virtual_memory()
        critical = self.threshold + 7
        if self.priv_ok and vm2.percent >= critical:
            # Standby purge can cause re-reads from disk, so it is used only when critical.
            if memory_list_command(MemoryPurgeStandbyList):
                self.stats["purges"] += 1
                log.info("Standby list purged (RAM %.0f%%).", vm2.percent)
            vm2 = psutil.virtual_memory()
        freed = max(0, vm2.available - before) / 1024 ** 2
        self.stats["cycles"] += 1
        self.stats["freed_mb"] += freed
        self.stats["last_run"] = now
        log.info("RAM %.0f%% -> %.0f%% (freed ~%.0f MB)", vm.percent, vm2.percent, freed)

    def _trim_background(self) -> int:
        fg = foreground_pid()
        me = psutil.Process().pid
        trimmed = 0
        for p in psutil.process_iter(["pid", "name", "memory_info"]):
            try:
                pid = p.info["pid"]
                name = (p.info["name"] or "").lower()
                mi = p.info["memory_info"]
                if pid in (0, 4, fg, me) or name in PROTECTED_NAMES or mi is None:
                    continue
                if mi.rss < self.min_trim_bytes:
                    continue
                if self.is_game and self.is_game(p):
                    continue
                if trim_process(pid):
                    trimmed += 1
                time.sleep(0.02)  # paced to avoid a CPU/IO spike (anti micro-stutter)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return trimmed

    def manual_clean(self) -> float:
        """One-shot clean (used by the FPS governor / GUI). Returns MB freed."""
        before = psutil.virtual_memory().available
        self._trim_background()
        self._stop.wait(0.8)
        return max(0, psutil.virtual_memory().available - before) / 1024 ** 2


if __name__ == "__main__":
    ensure_admin()
    banner("Real-Time RAM Cleaner")
    cleaner = RamCleaner(threshold=80 if psutil.virtual_memory().total <= 8.5 * 1024 ** 3 else 85)
    cleaner.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        cleaner.stop()
