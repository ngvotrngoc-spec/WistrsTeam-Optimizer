# -*- coding: utf-8 -*-
"""
===============================================================================
 Wistrs Team | PC & Real-Time Game Optimization Suite
 File    : modules/game/12_realtime_fps_governor.py
 Author  : Wistrs Team
 Purpose : Real-time frame-time / RAM / CPU / GPU governor (auto-elevates to Admin).
             * Detects a running game and reads LIVE frame times through
               PresentMon (Intel, free). Place PresentMon.exe next to this file,
               in the project root, in %ProgramData%\\WistrsTeam\\PCGameOptimizer
               or on PATH  (winget install Intel.PresentMon.Console).
               Without PresentMon the governor still manages RAM/CPU/GPU and
               reports FPS as "N/A" - it never invents frame rates.
             * Smart decisions: trims background working sets when RAM spikes,
               purges the standby list only when critical, classifies the load
               (GPU-bound / CPU-bound / balanced) and writes a scale hint that
               11_dynamic_resolution_and_mipbias.py picks up.
             * Logs performance telemetry to  logs\\telemetry_YYYYMMDD.csv
               and the live state to  governor_state.json.
 Usage   : 12_realtime_fps_governor.py [--interval 1.0] [--threshold 85]
              [--duration SECONDS] [--silent]
===============================================================================
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import shutil
import statistics
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Deque, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

import psutil

from core.admin_guard import (BASE_DIR, CREATE_NO_WINDOW, DATA_DIR, LOG_DIR, banner,
                              ensure_admin, ensure_dirs, get_logger)
from core.hardware_detector import gpu_utilization, load_profile
from core.realtime_game_monitor import GameMonitor
from core.realtime_ram_cleaner import (MemoryPurgeStandbyList, RamCleaner, enable_privilege,
                                       memory_list_command)

log = get_logger("governor")
STATE_FILE = DATA_DIR / "governor_state.json"


# --------------------------------------------------------------------------- #
# Frame-time source (PresentMon)
# --------------------------------------------------------------------------- #
def find_presentmon() -> Optional[str]:
    here = Path(__file__).resolve().parent
    folders = [here, BASE_DIR, ROOT, DATA_DIR]
    if getattr(sys, "frozen", False):          # folder holding the .exe
        folders.append(Path(sys.executable).resolve().parent)
    for folder in folders:
        for pattern in ("PresentMon*.exe", "presentmon*.exe"):
            hits = sorted(glob.glob(str(folder / pattern)))
            if hits:
                return hits[-1]
    for name in ("PresentMon.exe", "PresentMon-2.exe", "PresentMonConsole.exe"):
        p = shutil.which(name)
        if p:
            return p
    return None


class FrameTimeSource:
    """Streams msBetweenPresents samples of one process from PresentMon."""

    def __init__(self, session: str = "WistrsGovernor") -> None:
        self.session = session
        self.exe = find_presentmon()
        self.proc: Optional[subprocess.Popen] = None
        self.target = ""
        self.samples: Deque[Tuple[float, float]] = deque(maxlen=6000)
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    @property
    def available(self) -> bool:
        return self.exe is not None

    @property
    def running(self) -> bool:
        return bool(self.proc and self.proc.poll() is None)

    def start(self, process_name: str) -> bool:
        if not self.exe:
            return False
        self.stop()
        self.target = process_name
        variants = (
            [self.exe, "-process_name", process_name, "-output_stdout", "-stop_existing_session", "-no_top",
             "-session_name", self.session],
            [self.exe, "--process_name", process_name, "--output_stdout", "--stop_existing_session",
             "--no_console_stats", "--session_name", self.session],
        )
        for cmd in variants:
            try:
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                        text=True, bufsize=1, creationflags=CREATE_NO_WINDOW)
            except OSError as exc:
                log.warning("PresentMon start failed: %s", exc)
                return False
            time.sleep(1.2)
            if proc.poll() is None:
                self.proc = proc
                self.samples.clear()
                self._stop.clear()
                self._thread = threading.Thread(target=self._reader, name="WistrsPresentMon", daemon=True)
                self._thread.start()
                log.info("PresentMon attached to %s", process_name)
                return True
        log.warning("PresentMon could not be started for %s (unsupported version/flags).", process_name)
        return False

    def _reader(self) -> None:
        col = -1
        assert self.proc and self.proc.stdout
        for line in self.proc.stdout:
            if self._stop.is_set():
                break
            parts = line.strip().split(",")
            if col < 0:
                low = [p.strip().lower() for p in parts]
                for key in ("msbetweenpresents", "frametime"):   # column name varies by version
                    if key in low:
                        col = low.index(key)
                        break
                continue
            try:
                ms = float(parts[col])
                if 0.1 < ms < 2000:
                    self.samples.append((time.time(), ms))
            except (ValueError, IndexError):
                continue

    def stop(self) -> None:
        self._stop.set()
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except OSError:
                pass
        self.proc = None
        self.target = ""

    def snapshot(self, window: float = 5.0) -> Optional[Dict[str, float]]:
        now = time.time()
        ms = [m for t, m in list(self.samples) if now - t <= window]
        if len(ms) < 8:
            return None
        mean = statistics.fmean(ms)
        srt = sorted(ms)
        k = max(1, int(len(srt) * 0.01))
        worst = srt[-k:]
        median = statistics.median(ms)
        cv = statistics.pstdev(ms) / mean if mean else 0.0
        return {
            "fps": 1000.0 / mean,
            "low1": 1000.0 / statistics.fmean(worst),
            "avg_ms": mean,
            "p99_ms": srt[min(len(srt) - 1, int(len(srt) * 0.99))],
            "stutters": float(sum(1 for m in ms if m > 2.5 * median)),
            "pacing": float(max(0, min(100, round(100 - cv * 200)))),
            "samples": float(len(ms)),
        }


# --------------------------------------------------------------------------- #
# Governor
# --------------------------------------------------------------------------- #
class Governor:
    def __init__(self, interval: float = 1.0, threshold: float = 85.0) -> None:
        self.interval = interval
        self.threshold = threshold
        self.cleaner = RamCleaner(threshold=threshold)
        self.cleaner.priv_ok = enable_privilege("SeProfileSingleProcessPrivilege")
        self.detector = GameMonitor()          # used only for is_game_process()
        self.frames = FrameTimeSource()
        self.gpu_val: Optional[float] = None
        self._stop = threading.Event()
        self._last_clean = 0.0
        self._last_state = 0.0
        self._last_print = 0.0
        prof = load_profile() or {}
        self.refresh = int(prof.get("gpu", {}).get("refresh_rate_hz", 60) or 60)
        threading.Thread(target=self._gpu_loop, daemon=True).start()
        self._csv_path = LOG_DIR / f"telemetry_{time.strftime('%Y%m%d')}.csv"

    def stop(self) -> None:
        self._stop.set()
        self.frames.stop()

    def _gpu_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.gpu_val = gpu_utilization()
            except Exception:  # noqa: BLE001
                self.gpu_val = None
            self._stop.wait(5)

    def find_game(self) -> Optional[Tuple[int, str]]:
        for p in psutil.process_iter(["pid", "name"]):
            if self.detector.is_game_process(p):
                return p.info["pid"], p.info["name"]
        return None

    def _log_csv(self, row: List) -> None:
        new = not self._csv_path.exists()
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            with open(self._csv_path, "a", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                if new:
                    w.writerow(["time", "game", "ram_percent", "cpu_percent", "gpu_percent", "fps",
                                "one_percent_low", "stutters", "pacing_score", "bound", "action"])
                w.writerow(row)
        except OSError:
            pass

    def cycle(self, silent: bool) -> None:
        game = self.find_game()
        vm = psutil.virtual_memory()
        cpu = psutil.cpu_percent(None)
        gpu = self.gpu_val
        snap: Optional[Dict[str, float]] = None
        action = "idle" if not game else "monitor"

        if game:
            if not self.frames.running or self.frames.target.lower() != game[1].lower():
                if self.frames.available:
                    self.frames.start(game[1])
            snap = self.frames.snapshot()
        elif self.frames.running:
            self.frames.stop()

        now = time.time()
        if game and vm.percent >= self.threshold and now - self._last_clean > 30:
            freed = self.cleaner.manual_clean()
            action = f"ram_clean({freed:.0f}MB)"
            self._last_clean = now
            if (snap and snap["stutters"] >= 3 and self.cleaner.priv_ok
                    and psutil.virtual_memory().percent >= self.threshold + 7):
                if memory_list_command(MemoryPurgeStandbyList):
                    action += "+standby_purge"
            log.info("RAM %.0f%% during gameplay -> %s", vm.percent, action)

        bound = "unknown"
        delta = 0
        if game:
            if gpu is not None and gpu >= 95:
                bound = "GPU"
            elif cpu >= 90:
                bound = "CPU"
            else:
                bound = "balanced"
            if snap:
                target = max(30, min(self.refresh, 144))
                if bound == "GPU" and snap["fps"] < target * 0.9:
                    delta = -5
                elif gpu is not None and gpu < 70 and snap["fps"] > target * 1.2:
                    delta = 5

        if now - self._last_state >= 2:
            self._last_state = now
            state = {
                "timestamp": now, "game": game[1] if game else "", "ram_percent": vm.percent,
                "cpu_percent": cpu, "gpu_percent": gpu,
                "fps": round(snap["fps"], 1) if snap else None,
                "one_percent_low": round(snap["low1"], 1) if snap else None,
                "stutters": int(snap["stutters"]) if snap else None,
                "pacing_score": int(snap["pacing"]) if snap else None,
                "bound": bound, "recommended_scale_delta": delta, "action": action,
                "frame_source": "PresentMon" if self.frames.available else "unavailable",
            }
            try:
                STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
                STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
            except OSError:
                pass
            if game:
                self._log_csv([time.strftime("%H:%M:%S"), game[1], vm.percent, cpu,
                               "" if gpu is None else gpu, state["fps"] or "", state["one_percent_low"] or "",
                               state["stutters"] if state["stutters"] is not None else "",
                               state["pacing_score"] if state["pacing_score"] is not None else "", bound, action])

        if not silent and now - self._last_print >= 5:
            self._last_print = now
            fps_txt = f"{snap['fps']:.1f} (1% low {snap['low1']:.1f})" if snap else "N/A"
            print(f"[{time.strftime('%H:%M:%S')}] game={game[1] if game else '-'} RAM={vm.percent:.0f}% "
                  f"CPU={cpu:.0f}% GPU={'n/a' if gpu is None else f'{gpu:.0f}%'} FPS={fps_txt} bound={bound} {action}")

    def run(self, duration: float, silent: bool) -> None:
        end = time.time() + duration if duration > 0 else None
        if not self.frames.available:
            log.warning("PresentMon not found: FPS shows N/A. RAM/CPU/GPU governing is still active.")
        psutil.cpu_percent(None)
        while not self._stop.is_set() and (end is None or time.time() < end):
            try:
                self.cycle(silent)
            except Exception as exc:  # noqa: BLE001
                log.debug("governor cycle error: %s", exc)
            self._stop.wait(self.interval if self.find_game() else max(self.interval, 3.0))
        self.stop()


def main() -> int:
    ap = argparse.ArgumentParser(description="Wistrs Team - Real-Time FPS Governor")
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--threshold", type=float, default=None)
    ap.add_argument("--duration", type=float, default=0.0)
    ap.add_argument("--silent", action="store_true")
    a = ap.parse_args()
    ensure_admin()
    if not a.silent:
        banner("Real-Time FPS Governor")
    ensure_dirs()
    thr = a.threshold
    if thr is None:
        total_gb = psutil.virtual_memory().total / 1024 ** 3
        thr = 78.0 if total_gb <= 8.5 else 84.0 if total_gb <= 16.5 else 90.0
        try:
            plan = json.loads((DATA_DIR / "decision_plan.json").read_text(encoding="utf-8"))
            thr = float(plan["ram_cleaner"]["threshold_percent"])
        except Exception:  # noqa: BLE001
            pass
    gov = Governor(a.interval, thr)
    try:
        gov.run(a.duration, a.silent)
    except KeyboardInterrupt:
        gov.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
