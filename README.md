# Wistrs Team — PC & Real-Time Game Optimization Suite

**Author / Team: Wistrs Team** · Windows 10 / 11 (64-bit) · Python 3.9+

A modular, hardware-aware optimizer: it **scans your PC first** (CPU, GPU, RAM, storage),
decides what is worth applying, creates a **restore point + full backups**, applies the
tweaks, and can **revert everything** with one click.
Every script and module enforces **Administrator rights** automatically
(`.bat` / `.ps1` / `.py` self-elevate via UAC; `.reg` files are imported from an elevated prompt).

---

## 1. Quick start

| Goal | What to do |
|------|-----------|
| Run from source | `pip install -r requirements.txt` → `python main_launcher.py` (accept the UAC prompt) |
| Build the standalone EXE | Double-click **`build_exe.bat`** → get `WistrsTeam_PC_Game_Optimizer.exe` (UAC-admin manifest) |
| Optimize | Open the app → **⚡ 1-Click Smart Optimize** |
| Undo everything | **↩ Restore Defaults** (or run `modules\restore\16_full_system_restore.ps1`) |

> Restart Windows after optimizing: registry, pagefile, `bcdedit` and driver-key changes load at boot.

---

## 2. The 26 files, in execution order

### A. Launcher, build and hardware intelligence
| # | File | Role |
|---|------|------|
| 1 | `main_launcher.py` | Dark-mode GUI: hardware dashboard, Smart Optimize, Game Mode, FPS Pacer control, module toggles, live CPU/RAM/GPU monitor, Restore. Also the module dispatcher inside the EXE (`--run-module`). |
| 2 | `core/admin_guard.py` | Admin detection + UAC self-elevation, banner, logging, script runner. |
| 3 | `core/hardware_detector.py` | CIM/psutil/registry scan → `hardware_profile.json`, tier + recommendations. |
| 4 | `core/decision_engine.py` | Rules → which modules/arguments/presets to apply (`decision_plan.json`). |
| 5 | `core/realtime_ram_cleaner.py` | `EmptyWorkingSet` + `NtSetSystemInformation` stutter-safe RAM manager. |
| 6 | `core/realtime_game_monitor.py` | Detects games: High CPU/I/O priority, core pinning, suspends background apps, reverts on exit. |
| 7 | `build_exe.bat` | PyInstaller build with `--uac-admin`, bundles `core/`, `modules/`, docs. |

### B. Windows & PC modules (`modules/pc`)
| # | File | Role |
|---|------|------|
| 8 | `01_backup_and_restore_point.ps1` | Restore point + registry/power/service/task/BCD/pagefile backups (+ permanent `original` baseline). |
| 9 | `02_ultimate_power_plan.bat` | Ultimate Performance plan, no core parking, 100% CPU state, PCIe ASPM off (AC). |
| 10 | `03_debloat_background_services.ps1` | Telemetry/consumer bloat/Delivery Optimization off; SysMain only on SSD + ≥8 GB. |
| 11 | `04_deep_junk_cleaner.bat` | Temp, Prefetch, safe shader-cache trim, WU cache, browser caches, DISM cleanup. |
| 12 | `05_network_latency_optimizer.bat` | TCP tuning, Nagle off, adapter buffers/power saving, DNS flush. |
| 13 | `06_storage_and_fs_tweak.bat` | NTFS tweaks, TRIM (SSD), RAM-based pagefile sizing. |
| 14 | `07_visual_effects_latency.reg` | Animations/transparency off, smaller input queues, raw mouse input. |
| 15 | `08_bcdedit_timer_resolution.bat` | `useplatformtick`, `disabledynamictick` with VM / battery safety checks. |

### C. Game graphics / engine modules (`modules/game`)
| # | File | Role |
|---|------|------|
| 16 | `09_gpu_driver_tweaks.ps1` | NVIDIA / AMD / Intel specific tweaks + shader-cache size limit. |
| 17 | `10_game_priority_and_mmcss.reg` | MMCSS “Games” profile, network throttling off, foreground boost, Game Mode. |
| 18 | `11_dynamic_resolution_and_mipbias.py` | RAM/GPU-aware pixel scale + LOD/MipMap bias injected into game configs. |
| 19 | `12_realtime_fps_governor.py` | Live frame-time/RAM/CPU/GPU governor, telemetry CSV, scale hints. |
| 20 | `13_directx_vulkan_shader_tweak.ps1` | Flip Model upgrade, HAGS (only where sensible), corrupted shader-cache cleanup. |
| 21 | `14_potato_pc_universal_presets.json` | Preset database (Unreal, RAGE/GTA V, Source 2, Unity). |
| 22 | `15_virtual_framegen_and_fps_pacer.py` | Frame pacing + REAL vs VIRTUAL FPS overlay. |

### D. Safety, restore and verification (`modules/restore`) + project files
| # | File | Role |
|---|------|------|
| 23 | `16_full_system_restore.ps1` | Reverts registry, services, tasks, power, BCD, network, NTFS, pagefile, game configs. |
| 24 | `17_verify_optimizations.py` | Before/after audit report. |
| 25 | `requirements.txt` | `psutil`, `customtkinter`, `pywin32`, `wmi`, `pyinstaller`. |
| 26 | `README.md` | This document. |

---

## 3. How the decision engine adapts

| Tier | Typical hardware | Preset applied |
|------|------------------|----------------|
| `ultra_low` | iGPU (Intel UHD/Iris Xe, AMD Vega iGPU), <2 GB VRAM, or ≤ 6 GB RAM | Ultra-Low iGPU: ~60% pixel scale, mip bias +2, aggressive RAM cleaning, pacing only |
| `balanced` | Mid-range dGPU / 8–16 GB | Balanced Mid-Range: ~85% scale, mip bias +1 |
| `competitive` | dGPU ≥ 6 GB VRAM, ≥ 16 GB RAM, ≥ 8 threads | Competitive High-FPS: 100% scale, lowest latency, 1.5×/2.0× virtual allowed |

Other rules: SysMain disabled only with SSD + ≥ 8 GB RAM · TRIM only on SSD · pagefile sized
from RAM (system-managed above 32 GB) · `bcdedit` skipped in VMs and on laptop battery ·
core pinning keeps games off Core 0/1 when the CPU has ≥ 8 threads.

---

## 4. Real FPS vs Virtual FPS (read this)

* **REAL FPS** (green) is *measured*: the governor/pacer read frame times through
  **PresentMon**. Put `PresentMon.exe` in `modules/game/` (or install it:
  `winget install Intel.PresentMon.Console`). Without PresentMon the overlay shows **N/A** —
  it never guesses.
* **VIRTUAL FPS** (amber, labelled **ESTIMATE**) = `Real FPS × multiplier` (1.5× or 2.0×),
  capped at your refresh rate. The multiplier is refused automatically on ultra-low hardware,
  when real FPS is below 30, or when the GPU is saturated.
* **This suite does not inject or render interpolated frames into other games.** For genuine frame generation use the native option the overlay recommends for your GPU
  (DLSS Frame Generation, AMD AFMF / FSR 3, or Lossless Scaling).
* **Frame pacing (real effect):** 0.5 ms system timer, Windows power-throttling (EcoQoS) disabled
  for the game process, a Pacing Score (0–100) from frame-time variance, and a suggested
  real-FPS cap to set in your driver or RTSS.
* Overlay: drag with the left mouse button; right-click or `Esc` closes it.

---

## 5. Safety & rollback

1. **Restore point** (`Wistrs Team Optimizer - Before Tweaks …`) is created first.
2. The first backup is also stored forever as `backups\original` — running the optimizer
   repeatedly can never overwrite your true defaults.
3. Registry changes made by the PowerShell modules are logged with their old value in
   `backups\registry_changes.json`; game configs are saved in `backups\game_configs`.
4. **Revert:** GUI **Restore Defaults**, or in an elevated PowerShell:
   `powershell -ExecutionPolicy Bypass -File modules\restore\16_full_system_restore.ps1`
   (`-PowerPlan Original` restores your previous power plan instead of Balanced).
5. Worst case: `rstrui.exe` → choose the Wistrs Team restore point.

Data folder: `%ProgramData%\WistrsTeam\PCGameOptimizer\` (`hardware_profile.json`, `decision_plan.json`,
`logs\`, `backups\`, `reports\`).

---

## 6. Module argument contract

* `.ps1` accept `-Silent`; `.bat` accept `/silent`; `.py` accept `--silent`.
* `09_gpu_driver_tweaks.ps1 -Vendor <NVIDIA|AMD|Intel|Auto> -Tier <tier> [-MPO Auto|Disable|Keep]`
* `03_debloat_background_services.ps1 -SysMain Auto|Disable|Keep`
* `06_storage_and_fs_tweak.bat /ssd|/hdd /ram<GB>`
* `11_dynamic_resolution_and_mipbias.py --tier <tier> --scale <50-100> --mip-bias <n> [--watch] [--revert] [--dry-run]`
* `15_virtual_framegen_and_fps_pacer.py --multiplier 1.0|1.5|2.0 [--no-overlay]`

Run any module manually from an elevated prompt, e.g. `python modules\game\11_dynamic_resolution_and_mipbias.py --dry-run`.

---

## 7. Notes & limitations

* Windows only. Some tweaks are best-effort and depend on driver version (PowerMizer keys,
  AMD `FlipQueueSize`, Intel PSR fix); the Restore module reverts every logged value.
* Smart Optimize suspends a few background apps (OneDrive, Teams, …) only while a game runs and
  resumes them afterwards.
* Game-config edits need each game to have created its config files at least once.
* Antivirus tools may flag any PyInstaller EXE that requests Administrator; build it yourself
  from this source with `build_exe.bat` to keep full control.
* Use at your own risk; always keep the restore point.

---

## 8. Launcher v1.1 (giao diện tiếng Việt)

| Tab | Nội dung |
|-----|----------|
| Tổng quan | Phần cứng nhận diện được, phân loại máy, gợi ý, đo CPU/RAM/GPU thời gian thực |
| Tối ưu hóa | Tối ưu thông minh 1 chạm + bật/tắt/chạy từng module (module mức CAO mặc định TẮT) |
| Chế độ Game | Game Mode Boost, FPS Pacer / Virtual FrameGen |
| Danh sách chức năng | Mọi chức năng: tác dụng, tác dụng phụ, mức rủi ro, **cảnh báo đỏ** |
| Hướng dẫn / FAQ | Dùng chức năng nào thì bấm nút nào, cách hoàn tác, xử lý sự cố |
| Khôi phục | Khôi phục mặc định, kiểm tra tối ưu hóa, mở thư mục dữ liệu |
| Nhật ký | Log hoạt động |
| Liên hệ & Miễn trừ | Website, Zalo, TikTok, điều khoản miễn trừ trách nhiệm |

Mọi thao tác thay đổi hệ thống đều hiện hộp thoại **Xác nhận / Hủy**; chức năng mức CAO yêu cầu tick
“Tôi đã đọc cảnh báo và tự chịu trách nhiệm”. Lần đầu mở ứng dụng phải đồng ý Miễn trừ trách nhiệm.

## 9. Tệp / chức năng cảnh báo ĐỎ (mức rủi ro CAO)

| Tệp | Rủi ro chính |
|-----|--------------|
| `modules/pc/08_bcdedit_timer_resolution.bat` | Sửa cấu hình khởi động (BCD): có thể bị đòi khóa BitLocker hoặc lỗi khởi động |
| `modules/pc/06_storage_and_fs_tweak.bat` | Pagefile cố định sai có thể gây treo máy, crash game, thiếu bộ nhớ |
| `modules/game/09_gpu_driver_tweaks.ps1` | Sửa khóa registry driver GPU: màn hình đen/nháy, treo driver |
| `modules/game/11_dynamic_resolution_and_mipbias.py` | Sửa cấu hình game: game online có thể coi là vi phạm → khóa tài khoản |
| `core/realtime_game_monitor.py` | Can thiệp tiến trình game: anti-cheat có thể nghi ngờ |
| `modules/game/15_virtual_framegen_and_fps_pacer.py` | Can thiệp tiến trình game: anti-cheat có thể nghi ngờ |
| Tối ưu thông minh 1 chạm | Gộp nhiều thay đổi; chỉ bật module bạn hiểu rõ |

## 10. Liên hệ

* Website: https://wistrscrack.netlify.app
* Zalo: 939498828
* TikTok: @wistrscrackadmin_02 (https://www.tiktok.com/@wistrscrackadmin_02)

## 11. Miễn trừ trách nhiệm

Công cụ được cung cấp “nguyên trạng”, không bảo hành. Một số chức năng mang cảnh báo đỏ có thể gây lỗi
hệ thống, mất dữ liệu, không khởi động được Windows, màn hình đen, mất mạng hoặc bị khóa tài khoản game
nếu dùng sai cách, không đọc hướng dẫn hoặc dùng trên cấu hình không phù hợp. Người dùng tự chịu hoàn
toàn trách nhiệm; **Wistrs Team không chịu trách nhiệm** đối với bất kỳ hư hỏng, mất mát dữ liệu hay
hậu quả nào phát sinh. Hãy sao lưu dữ liệu quan trọng và đọc kỹ mục “Danh sách chức năng” và “Hướng dẫn / FAQ”.

— **Wistrs Team**
