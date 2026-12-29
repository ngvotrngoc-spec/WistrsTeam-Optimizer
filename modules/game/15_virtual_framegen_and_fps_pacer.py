# -*- coding: utf-8 -*-
"""
===============================================================================
 Wistrs Team | PC & Real-Time Game Optimization Suite
 File    : modules/game/15_virtual_framegen_and_fps_pacer.py
 Author  : Wistrs Team
 Purpose : Virtual FrameGen & Frame Pacing Engine (auto-elevates to Administrator).

   WHAT IT REALLY DOES (transparent by design)
   -------------------------------------------
   1. Hardware check first: CPU / GPU / RAM / refresh rate decide whether a
      virtual multiplier is allowed (ultra-low hardware => pacing only).
   2. FRAME PACING (real effects):
        * requests a 0.5 ms system timer (NtSetTimerResolution) while running
        * disables Windows power throttling (EcoQoS) for the running game
        * measures frame-time consistency and shows a Pacing Score 0-100
        * recommends the real-FPS cap to set in your driver / RTSS
   3. VIRTUAL FPS MODE (1.5x / 2.0x) is an ESTIMATE overlay:
        Virtual FPS = Real FPS x multiplier (limited by your refresh rate).
        This tool does NOT inject or render interpolated frames into other
        games. For genuine frame generation enable the native option listed in
        the overlay (DLSS Frame Generation, AMD AFMF / FSR 3, Lossless Scaling).
        The overlay always labels REAL (measured) and VIRTUAL (estimated)
        separately so the telemetry is never misleading.
   Real FPS comes from PresentMon (see 12_realtime_fps_governor.py). Without
   PresentMon the overlay shows "N/A" instead of guessing.

 Usage   : 15_virtual_framegen_and_fps_pacer.py [--multiplier 1.0|1.5|2.0]
              [--no-overlay] [--duration SECONDS] [--silent]
===============================================================================
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import importlib.util
import json
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

import psutil

from core.admin_guard import DATA_DIR, banner, ensure_admin, ensure_dirs, get_logger
from core.hardware_detector import gpu_utilization, load_profile
from core.realtime_game_monitor import GameMonitor

log = get_logger("framegen")
STATE_FILE = DATA_DIR / "framegen_state.json"


# --------------------------------------------------------------------------- #
# Shared frame-time source (from the governor module)
# --------------------------------------------------------------------------- #
def load_frame_source():
    path = Path(__file__).resolve().parent / "12_realtime_fps_governor.py"
    try:
        spec = importlib.util.spec_from_file_location("wistrs_governor", path)
        mod = importlib.util.module_from_spec(spec)          # type: ignore[arg-type]
        sys.modules["wistrs_governor"] = mod
        spec.loader.exec_module(mod)                          # type: ignore[union-attr]
        return mod.FrameTimeSource(session="WistrsPacer")
    except Exception as exc:  # noqa: BLE001
        log.warning("Frame-time source unavailable: %s", exc)
        return None


# --------------------------------------------------------------------------- #
# Frame pacing engine (real system-level effects)
# --------------------------------------------------------------------------- #
_ntdll = ctypes.WinDLL("ntdll")
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.OpenProcess.restype = wt.HANDLE
_kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
_kernel32.CloseHandle.argtypes = [wt.HANDLE]
_kernel32.SetProcessInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
_kernel32.SetProcessInformation.restype = wt.BOOL


class _PowerThrottling(ctypes.Structure):
    _fields_ = [("Version", wt.ULONG), ("ControlMask", wt.ULONG), ("StateMask", wt.ULONG)]


class PacingEngine:
    def __init__(self) -> None:
        self.timer_active = False
        self.timer_ms = 0.0
        self.throttle_off: set = set()

    def start_timer(self) -> None:
        cur = wt.ULONG(0)
        try:
            status = _ntdll.NtSetTimerResolution(wt.ULONG(5000), wt.BOOLEAN(True), ctypes.byref(cur))
            self.timer_active = status == 0
            self.timer_ms = cur.value / 10000.0
        except Exception:  # noqa: BLE001
            self.timer_active = False

    def stop_timer(self) -> None:
        if self.timer_active:
            cur = wt.ULONG(0)
            try:
                _ntdll.NtSetTimerResolution(wt.ULONG(5000), wt.BOOLEAN(False), ctypes.byref(cur))
            except Exception:  # noqa: BLE001
                pass
            self.timer_active = False

    def disable_power_throttling(self, pid: int) -> bool:
        if pid in self.throttle_off:
            return True
        h = _kernel32.OpenProcess(0x0200, False, pid)          # PROCESS_SET_INFORMATION
        if not h:
            return False
        try:
            st = _PowerThrottling(1, 1, 0)                      # EXECUTION_SPEED controlled, state = off
            ok = bool(_kernel32.SetProcessInformation(h, 4, ctypes.byref(st), ctypes.sizeof(st)))
            if ok:
                self.throttle_off.add(pid)
            return ok
        finally:
            _kernel32.CloseHandle(h)


# --------------------------------------------------------------------------- #
# Decisions
# --------------------------------------------------------------------------- #
def native_fg_option(profile: Dict[str, Any]) -> str:
    g = profile.get("gpu", {})
    name = str(g.get("name", "")).lower()
    if g.get("integrated", True):
        return "None recommended (integrated GPU has no headroom)"
    if re.search(r"rtx\s*[45]\d{3}", name):
        return "DLSS Frame Generation (in-game option)"
    if "rtx" in name:
        return "DLSS Super Resolution + FSR 3 Frame Gen where supported"
    if re.search(r"rx\s*[679]\d{3}", name):
        return "AMD Fluid Motion Frames (AFMF) in Adrenalin / FSR 3 Frame Gen"
    return "Lossless Scaling (third party) or in-game FSR 3 Frame Gen"


def effective_multiplier(requested: float, tier: str, real_fps: Optional[float],
                         gpu_util: Optional[float], refresh: int) -> Tuple[float, str]:
    if requested <= 1.0:
        return 1.0, "Pacing only"
    if tier == "ultra_low":
        return 1.0, "Ultra-low hardware: no headroom for interpolation"
    if real_fps is not None and real_fps < 30:
        return 1.0, "Real FPS below 30: too low for interpolation"
    if gpu_util is not None and gpu_util >= 96:
        return 1.0, "GPU saturated: interpolation would reduce real FPS"
    m = requested
    if real_fps and refresh and real_fps * m > refresh * 1.02:
        m = max(1.0, round(refresh / real_fps, 2))
        return m, f"Limited by {refresh} Hz display"
    return m, "Virtual mode active"


# --------------------------------------------------------------------------- #
# Live data
# --------------------------------------------------------------------------- #
class Telemetry:
    def __init__(self, requested: float) -> None:
        self.requested = requested
        prof = load_profile() or {}
        self.profile = prof
        self.tier = prof.get("tier", "balanced")
        self.refresh = int(prof.get("gpu", {}).get("refresh_rate_hz", 60) or 60)
        self.native = native_fg_option(prof)
        self.src = load_frame_source()
        self.pacing = PacingEngine()
        self.detector = GameMonitor()
        self.gpu_val: Optional[float] = None
        self.data: Dict[str, Any] = {"game": "", "real": None, "low1": None, "pace": None,
                                     "virtual": None, "mult": 1.0, "reason": "Waiting for a game...",
                                     "cap": None}
        self.stop = threading.Event()

    def _gpu_loop(self) -> None:
        while not self.stop.is_set():
            try:
                self.gpu_val = gpu_utilization()
            except Exception:  # noqa: BLE001
                self.gpu_val = None
            self.stop.wait(5)

    def run(self) -> None:
        self.pacing.start_timer()
        threading.Thread(target=self._gpu_loop, daemon=True).start()
        last_write = 0.0
        while not self.stop.is_set():
            game = None
            for p in psutil.process_iter(["pid", "name"]):
                if self.detector.is_game_process(p):
                    game = (p.info["pid"], p.info["name"])
                    break
            d = self.data
            if game:
                self.pacing.disable_power_throttling(game[0])
                if self.src and self.src.available and (not self.src.running or self.src.target.lower() != game[1].lower()):
                    self.src.start(game[1])
                snap = self.src.snapshot() if self.src and self.src.available else None
                real = snap["fps"] if snap else None
                mult, why = effective_multiplier(self.requested, self.tier, real, self.gpu_val, self.refresh)
                d.update(game=game[1], real=real, low1=snap["low1"] if snap else None,
                         pace=snap["pacing"] if snap else None, mult=mult, reason=why,
                         virtual=(min(real * mult, float(self.refresh)) if (real and mult > 1.0) else None),
                         cap=int(max(30, round(self.refresh / mult - (3 if mult == 1.0 else 0)))))
                if not (self.src and self.src.available):
                    d["reason"] = "PresentMon not found - real FPS unavailable (no guessing)"
            else:
                if self.src and self.src.running:
                    self.src.stop()
                d.update(game="", real=None, low1=None, pace=None, virtual=None, mult=1.0,
                         reason="Waiting for a game...", cap=None)
            now = time.time()
            if now - last_write > 2:
                last_write = now
                try:
                    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
                    STATE_FILE.write_text(json.dumps({**d, "timestamp": now, "timer_ms": self.pacing.timer_ms,
                                                      "native_option": self.native}), encoding="utf-8")
                except OSError:
                    pass
            self.stop.wait(0.5)
        self.pacing.stop_timer()
        if self.src:
            self.src.stop()


# --------------------------------------------------------------------------- #
# Overlay (tkinter) - REAL vs VIRTUAL clearly separated
# --------------------------------------------------------------------------- #
def fmt(v: Optional[float], digits: int = 1) -> str:
    return "N/A" if v is None else f"{v:.{digits}f}"


def run_overlay(tel: Telemetry) -> None:
    import tkinter as tk
    root = tk.Tk()
    root.title("Wistrs Team FPS Pacer")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.attributes("-alpha", 0.88)
    root.configure(bg="#0b0f17")
    root.geometry("+20+20")
    font_b = ("Consolas", 12, "bold")
    font_s = ("Consolas", 9)
    rows = {}
    for key, color, font in (("title", "#60a5fa", font_s), ("real", "#22c55e", font_b), ("low", "#a3e635", font_s),
                             ("virt", "#f59e0b", font_b), ("note", "#fbbf24", font_s), ("pace", "#38bdf8", font_s),
                             ("native", "#94a3b8", font_s)):
        lab = tk.Label(root, text="", fg=color, bg="#0b0f17", font=font, anchor="w", justify="left")
        lab.pack(fill="x", padx=10, pady=1)
        rows[key] = lab
    drag = {"x": 0, "y": 0}
    root.bind("<ButtonPress-1>", lambda e: drag.update(x=e.x, y=e.y))
    root.bind("<B1-Motion>", lambda e: root.geometry(f"+{e.x_root - drag['x']}+{e.y_root - drag['y']}"))
    root.bind("<Button-3>", lambda e: (tel.stop.set(), root.destroy()))
    root.bind("<Escape>", lambda e: (tel.stop.set(), root.destroy()))

    def refresh() -> None:
        d = tel.data
        rows["title"].config(text=f"WISTRS TEAM  |  {d['game'] or 'no game'}  |  tier {tel.tier}  |  {tel.refresh} Hz")
        rows["real"].config(text=f"REAL FPS     {fmt(d['real'])}   (measured)")
        rows["low"].config(text=f"1% low       {fmt(d['low1'])}")
        if d["virtual"] is not None:
            rows["virt"].config(text=f"VIRTUAL FPS  ~{d['virtual']:.0f}  [ESTIMATE x{d['mult']:.2f}]")
            rows["note"].config(text="not rendered by this tool - estimate only")
        else:
            rows["virt"].config(text="VIRTUAL FPS  off")
            rows["note"].config(text=d["reason"])
        cap = f"   suggested real-FPS cap: {d['cap']}" if d["cap"] else ""
        rows["pace"].config(text=f"Pacing score {fmt(d['pace'], 0)}/100   timer {tel.pacing.timer_ms:.2f} ms{cap}")
        rows["native"].config(text=f"Real frame-gen: {tel.native}")
        if not tel.stop.is_set():
            root.after(500, refresh)

    refresh()
    root.mainloop()
    tel.stop.set()


def main() -> int:
    ap = argparse.ArgumentParser(description="Wistrs Team - Virtual FrameGen & FPS Pacer")
    ap.add_argument("--multiplier", type=float, default=1.0, choices=[1.0, 1.5, 2.0])
    ap.add_argument("--no-overlay", action="store_true")
    ap.add_argument("--duration", type=float, default=0.0)
    ap.add_argument("--silent", action="store_true")
    a = ap.parse_args()

    ensure_admin()
    if not a.silent:
        banner("Virtual FrameGen & FPS Pacer")
    ensure_dirs()
    tel = Telemetry(a.multiplier)
    log.info("Tier %s | display %d Hz | requested %.1fx | native option: %s",
             tel.tier, tel.refresh, a.multiplier, tel.native)
    if tel.src is None or not tel.src.available:
        log.warning("PresentMon not found: Real FPS will show N/A (place PresentMon.exe in modules/game).")

    worker = threading.Thread(target=tel.run, name="WistrsPacer", daemon=True)
    worker.start()
    end = time.time() + a.duration if a.duration > 0 else None
    try:
        native = ROOT / "native" / "WistrsOverlay.exe"
        if not a.no_overlay and a.multiplier <= 1.0 and native.exists():
            import subprocess
            proc = subprocess.Popen([str(native)], cwd=str(native.parent))
            while proc.poll() is None and not tel.stop.is_set() and (end is None or time.time() < end):
                time.sleep(0.5)
            if proc.poll() is None:
                proc.kill()
        elif not a.no_overlay:
            try:
                if end:
                    threading.Timer(a.duration, tel.stop.set).start()
                run_overlay(tel)
            except Exception as exc:  # noqa: BLE001
                log.warning("Overlay unavailable (%s) - running headless.", exc)
                a.no_overlay = True
        if a.no_overlay:
            while not tel.stop.is_set() and (end is None or time.time() < end):
                d = tel.data
                if not a.silent:
                    print(f"[{time.strftime('%H:%M:%S')}] game={d['game'] or '-'} REAL={fmt(d['real'])} "
                          f"1%low={fmt(d['low1'])} VIRTUAL(est)={fmt(d['virtual'], 0)} x{d['mult']:.2f} "
                          f"pacing={fmt(d['pace'], 0)} | {d['reason']}")
                time.sleep(2)
    except KeyboardInterrupt:
        pass
    tel.stop.set()
    worker.join(timeout=3)
    return 0


if __name__ == "__main__":
    sys.exit(main())
