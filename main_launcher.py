# -*- coding: utf-8 -*-
"""
===============================================================================
 Wistrs Team | PC & Real-Time Game Optimization Suite
 File    : main_launcher.py
 Author  : Wistrs Team
 Website : https://wistrscrack.netlify.app
 Contact : Zalo 939498828  |  TikTok @wistrscrackadmin_02
 Purpose : Professional dark GUI (auto-elevates to Administrator):
             * Tong quan: hardware dashboard + live CPU/RAM/GPU monitor
             * Toi uu hoa: 1-Click Smart Optimize + individual module toggles
             * Che do Game: Game Mode Boost + Virtual FrameGen / FPS Pacer
             * Danh sach chuc nang: every function, side effects, RED danger flags
             * Huong dan / FAQ: detailed usage ("which button for which function")
             * Khoi phuc: Restore Defaults + Verify
             * Lien he & Mien tru trach nhiem
           EVERY action shows a Confirm / Cancel dialog; high-risk actions need an
           explicit acknowledgement checkbox. The same file is the module
           dispatcher inside the compiled .exe:
             WistrsTeam_PC_Game_Optimizer.exe --run-module <script.py> [args]
===============================================================================
"""
from __future__ import annotations

import json
import logging
import os
import queue
import runpy
import sys
import threading
import time
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.admin_guard import (APP_NAME, DATA_DIR, LOG_DIR, TEAM, TIKTOK, TIKTOK_URL, VERSION,
                              WEBSITE, WEBSITE_LABEL, ZALO, banner, ensure_admin, ensure_dirs,
                              get_logger, run_script, setup_logging, spawn_script)

ensure_admin()          # UAC self-elevation (no-op when already Administrator)
ensure_dirs()

# --- .exe module dispatcher: run a bundled .py module in this interpreter ---
if "--run-module" in sys.argv:
    _i = sys.argv.index("--run-module")
    _target = sys.argv[_i + 1]
    sys.argv = [_target] + sys.argv[_i + 2:]
    sys.path.insert(0, str(Path(_target).resolve().parent.parent.parent))
    runpy.run_path(_target, run_name="__main__")
    sys.exit(0)

import customtkinter as ctk
import psutil

from core import hardware_detector as hd
from core.decision_engine import (MODULES, RUNTIME_MODULES, build_plan, execute_plan,
                                  load_plan, run_module)
from core.realtime_game_monitor import GameMonitor
from core.realtime_ram_cleaner import RamCleaner

log = get_logger("gui")

# --------------------------------------------------------------------------- #
# Theme: neutral charcoal + ONE muted accent. Red is reserved for danger only.
# --------------------------------------------------------------------------- #
BG, SIDEBAR, PANEL, PANEL2, BORDER = "#14171c", "#0e1014", "#1a1e25", "#232932", "#2a303a"
TEXT, MUTED = "#e6e9ef", "#8b93a1"
ACCENT, ACCENT_H = "#4a7fd4", "#3d6cb8"
AMBER, RED, RED_H = "#c99a3b", "#d24b4b", "#b03a3a"
RED_BG, RED_BORDER = "#2a1416", "#7a2b2f"
RISK = {"low": ("Thấp", MUTED), "mid": ("Trung bình", AMBER), "high": ("CAO", RED)}

DISCLAIMER = (
    "MIỄN TRỪ TRÁCH NHIỆM\n\n"
    "Công cụ này do Wistrs Team cung cấp \"nguyên trạng\" (as-is), không kèm bất kỳ bảo hành nào.\n\n"
    "Một số chức năng được gắn CẢNH BÁO ĐỎ (mức CAO) có thể gây lỗi hệ thống, mất dữ liệu, không khởi động được "
    "Windows, màn hình đen/nháy, mất kết nối mạng, treo máy hoặc bị khóa tài khoản game (anti-cheat) nếu bạn "
    "dùng sai cách, không đọc hướng dẫn, hoặc dùng trên cấu hình/phiên bản Windows không phù hợp.\n\n"
    "Khi sử dụng, bạn tự chịu hoàn toàn trách nhiệm về mọi hậu quả. Wistrs Team KHÔNG chịu trách nhiệm đối với "
    "hư hỏng máy, mất mát dữ liệu, gián đoạn công việc, hoặc bất kỳ thiệt hại nào phát sinh từ việc sử dụng "
    "công cụ này.\n\n"
    "Hãy sao lưu dữ liệu quan trọng, đọc mục \"Danh sách chức năng\" và \"Hướng dẫn / FAQ\" trước khi dùng. "
    "Điểm khôi phục và chức năng Khôi phục giúp hoàn tác nhưng không bảo đảm 100% trong mọi trường hợp."
)

ANTICHEAT = ("Can thiệp vào tiến trình game (đổi ưu tiên, ghim lõi CPU, tắt power throttling, đọc frame time) có thể bị "
             "anti-cheat (Vanguard, Easy Anti-Cheat, BattlEye...) nghi ngờ → nguy cơ bị khóa tài khoản game. "
             "Không bật khi chơi game online có anti-cheat nếu bạn không chấp nhận rủi ro này.")

# --------------------------------------------------------------------------- #
# Function catalog (drives: Functions page, confirm dialogs, module rows)
# --------------------------------------------------------------------------- #
GROUPS = [("main", "Chức năng chính"), ("pc", "Tối ưu Windows"), ("game", "Tối ưu Game"),
          ("safe", "An toàn, khôi phục & tệp hệ thống")]

CATALOG = [
    # ------------------------------ MAIN -------------------------------------
    dict(id="smart", group="main", name="Tối ưu thông minh 1 chạm", file="main_launcher.py · core/decision_engine.py",
         risk="high", short="Quét phần cứng rồi chạy các module đã bật theo cấu hình máy.",
         what="Quét phần cứng (CPU/GPU/RAM/ổ đĩa), phân loại máy (yếu / trung bình / mạnh), tạo điểm khôi phục rồi chạy "
              "tuần tự các module bạn đã bật trong tab Tối ưu hóa với tham số phù hợp máy.",
         effects=["Thay đổi nhiều thiết lập: registry, dịch vụ, nguồn điện, mạng, ổ đĩa, đồ họa.",
                  "Chạy vài phút; không tắt máy hay rút điện trong lúc chạy.",
                  "Cần khởi động lại Windows sau khi hoàn tất."],
         danger="Gộp nhiều thay đổi hệ thống trong một lần bấm. Tắt mọi module mức CAO mà bạn chưa hiểu, cắm sạc (laptop) "
                "và lưu công việc trước khi chạy.",
         when="Lần đầu tối ưu máy khi đã đọc danh sách chức năng. Không dùng khi máy đang chạy việc quan trọng."),
    dict(id="scan", group="main", name="Quét phần cứng", file="core/hardware_detector.py", risk="low",
         short="Nhận diện CPU, GPU, VRAM, RAM, loại ổ đĩa.",
         what="Đọc thông tin phần cứng qua CIM/WMI, psutil và registry; lưu hardware_profile.json và đưa ra gợi ý.",
         effects=["Chỉ đọc dữ liệu, không thay đổi hệ thống.", "Mất khoảng 5–10 giây (PowerShell chạy ngầm)."],
         danger=None, when="Sau khi nâng cấp phần cứng/driver hoặc khi thông tin ở Tổng quan sai."),
    dict(id="ramclean", group="main", name="Dọn RAM thời gian thực", file="core/realtime_ram_cleaner.py", risk="mid",
         short="Thu gọn RAM ứng dụng nền khi RAM sắp đầy.",
         what="Khi RAM vượt ngưỡng, thu gọn working set của ứng dụng nền (không đụng game đang chạy/tiến trình hệ thống); "
              "chỉ dọn standby list khi RAM ở mức nguy cấp.",
         effects=["Ứng dụng nền có thể nạp lại dữ liệu từ ổ đĩa → mở lại hơi chậm.",
                  "Dọn standby list có thể gây giật nhẹ thoáng qua."],
         danger=None, when="Máy RAM 4–8 GB hay đầy RAM khi chơi game. Máy RAM lớn (≥ 32 GB) thường không cần."),
    dict(id="gamemon", group="main", name="Giám sát & tăng tốc game", file="core/realtime_game_monitor.py", risk="high",
         short="Tự nhận diện game: ưu tiên CPU/IO cao, ghim lõi, tạm dừng app nền.",
         what="Khi phát hiện game: đặt ưu tiên CPU High và I/O High, ghim game tránh lõi 0/1, tạm dừng (suspend) "
              "OneDrive/Teams/Dropbox…; tự khôi phục khi thoát game.",
         effects=["Tin nhắn Teams, đồng bộ OneDrive bị trễ trong lúc chơi.",
                  "Ghim lõi không phù hợp có thể giảm hiệu năng; ưu tiên High khi game treo có thể làm máy đơ.",
                  "Ứng dụng bị tạm dừng sẽ tiếp tục khi game đóng."],
         danger=ANTICHEAT, when="Game offline hoặc game không dùng anti-cheat, máy nhiều ứng dụng nền."),
    dict(id="governor", group="main", name="Bộ điều tiết FPS (Governor)", file="modules/game/12_realtime_fps_governor.py",
         risk="mid", short="Đo frame time, RAM/CPU/GPU khi chơi; ghi telemetry.",
         what="Đo frame time thật qua PresentMon (nếu có), xác định nghẽn CPU/GPU, dọn RAM khi tăng đột biến, ghi CSV và "
              "gợi ý hạ/tăng độ phân giải cho module Độ phân giải động.",
         effects=["Chạy tiến trình PresentMon (ETW) trong lúc chơi; tốn ít CPU.", "Không có PresentMon thì FPS hiện N/A."],
         danger=None, when="Muốn theo dõi giật lag, tìm nguyên nhân (CPU hay GPU)."),
    dict(id="framegen", group="main", name="FPS Pacer / Virtual FrameGen", file="modules/game/15_virtual_framegen_and_fps_pacer.py",
         risk="high", short="Ổn định nhịp khung hình + overlay FPS thật / FPS ảo (ước tính).",
         what="Đặt timer hệ thống 0.5 ms, tắt power throttling cho game, đo độ ổn định frame, hiển thị overlay: FPS THẬT "
              "(đo được) và FPS ẢO (ước tính = thật × hệ số). KHÔNG tạo khung hình nội suy cho game khác.",
         effects=["Timer 0.5 ms làm tăng nhẹ điện năng/nhiệt.", "FPS ảo chỉ là con số ước tính, không phải FPS thật.",
                  "Cần PresentMon để có FPS thật."],
         danger=ANTICHEAT, when="Muốn nhịp khung hình đều hơn / xem overlay. Muốn frame-gen thật: dùng DLSS FG, AFMF/FSR 3 hoặc Lossless Scaling."),
    dict(id="scaler", group="game", name="Độ phân giải động & Mip Bias", file="modules/game/11_dynamic_resolution_and_mipbias.py",
         risk="high", short="Hạ độ phân giải render/LOD trong file cấu hình game để tăng FPS.",
         what="Dựa trên RAM/GPU, sửa file cấu hình game (Unreal Engine.ini/GameUserSettings.ini, GTA V settings.xml, "
              "cs2_video.txt, Unity) để giảm pixel scale, tăng LOD/mip bias. Sao lưu file gốc lần đầu.",
         effects=["Hình ảnh mờ/xấu hơn, vật thể xa ít chi tiết.", "Game có thể ghi đè lại cấu hình khi cập nhật.",
                  "Chỉ sửa file đã tồn tại: cần mở game ít nhất một lần."],
         danger="Một số game online coi việc sửa Engine.ini/cvar là vi phạm điều khoản hoặc bị anti-cheat chặn → nguy cơ khóa "
                "tài khoản. Chỉ dùng cho game offline hoặc game cho phép chỉnh cấu hình.",
         when="Máy yếu cần thêm FPS ở game offline."),
    # ------------------------------ PC ---------------------------------------
    dict(id="backup", group="pc", name="Sao lưu & Điểm khôi phục", file="modules/pc/01_backup_and_restore_point.ps1", risk="low",
         short="Tạo restore point và sao lưu registry/dịch vụ/nguồn điện/BCD.",
         what="Tạo System Restore Point, xuất các khóa registry sẽ bị thay đổi, gói nguồn điện, trạng thái dịch vụ/tác vụ, "
              "pagefile, NTFS, TCP, BCD. Bản đầu tiên được giữ vĩnh viễn trong backups\\original.",
         effects=["Chiếm dung lượng ổ C (restore point vài trăm MB đến vài GB).", "Có thể tự bật System Protection."],
         danger=None, when="Luôn chạy trước mọi tối ưu (các module khác tự gọi nếu chưa có bản sao lưu)."),
    dict(id="power", group="pc", name="Gói nguồn Ultimate Performance", file="modules/pc/02_ultimate_power_plan.bat", risk="mid",
         short="CPU luôn ở xung cao, tắt core parking (khi cắm điện).",
         what="Kích hoạt gói Ultimate Performance, tắt core parking, trạng thái CPU min/max 100%, tắt PCIe ASPM và USB "
              "selective suspend (chỉ nguồn AC).",
         effects=["Máy nóng hơn, quạt ồn hơn, tốn điện hơn.", "Laptop hao pin nhanh nếu bạn tự đổi sang chạy pin với gói này."],
         danger=None, when="PC để bàn / laptop luôn cắm sạc khi chơi game. Không phù hợp máy tản nhiệt kém."),
    dict(id="debloat", group="pc", name="Giảm dịch vụ nền / telemetry", file="modules/pc/03_debloat_background_services.ps1",
         risk="mid", short="Tắt telemetry, gợi ý ứng dụng, một số dịch vụ không cần thiết.",
         what="Tắt DiagTrack, báo lỗi Windows, Delivery Optimization P2P, gợi ý ứng dụng; tắt SysMain chỉ khi SSD + RAM ≥ 8 GB. "
              "KHÔNG đụng Xbox, Steam, Âm thanh, Mạng, Windows Update, Defender.",
         effects=["Không còn báo lỗi/telemetry gửi về Microsoft; một số tính năng Maps/Fax/Phone mất.",
                  "Tắt SysMain: lần mở app đầu có thể chậm hơn trên máy RAM thấp."],
         danger=None, when="Máy yếu bị tốn tài nguyên nền. Có thể hoàn tác bằng Khôi phục."),
    dict(id="junk", group="pc", name="Dọn rác sâu", file="modules/pc/04_deep_junk_cleaner.bat", risk="low",
         short="Xóa temp, Prefetch, cache Windows Update/trình duyệt, DISM.",
         what="Xóa %TEMP%, Windows\\Temp, Prefetch, cache shader cũ (> 14 ngày), cache Windows Update, cache trình duyệt "
              "(không xóa mật khẩu/cookie), chạy DISM StartComponentCleanup.",
         effects=["Lần mở ứng dụng/game đầu sau khi dọn sẽ chậm hơn.", "DISM mất vài phút.",
                  "Tệp đã xóa không thể khôi phục."],
         danger=None, when="Ổ C gần đầy hoặc muốn dọn định kỳ. Đóng trình duyệt/game trước khi chạy."),
    dict(id="network", group="pc", name="Tối ưu mạng / giảm ping", file="modules/pc/05_network_latency_optimizer.bat", risk="mid",
         short="Tinh chỉnh TCP/IP, tắt Nagle, tinh chỉnh card mạng.",
         what="netsh TCP (RSC, ECN, timestamps, autotuning), tắt thuật toán Nagle trên card đang hoạt động, chỉnh buffer và tiết kiệm "
              "điện card mạng, xả DNS.",
         effects=["Card mạng có thể ngắt kết nối 1–2 giây khi chỉnh.", "Hiệu quả khác nhau theo driver card mạng.",
                  "Trên một số driver/Wi-Fi có thể làm kết nối kém ổn định."],
         danger=None, when="Ping cao/nhảy khi chơi online qua dây mạng. Nếu mạng lỗi sau đó: chạy Khôi phục."),
    dict(id="storage", group="pc", name="NTFS, TRIM & Pagefile", file="modules/pc/06_storage_and_fs_tweak.bat", risk="high",
         short="Tắt last-access, TRIM SSD, đặt pagefile cố định theo RAM.",
         what="fsutil disablelastaccess, memoryusage; TRIM (SSD); chuyển pagefile sang kích thước cố định tính theo RAM "
              "(RAM > 32 GB giữ tự động).",
         effects=["Pagefile cố định: cần khởi động lại để áp dụng.", "Chiếm dung lượng ổ C theo mức đã đặt.",
                  "Có thể tăng/giảm nhẹ khả năng chịu tải bộ nhớ."],
         danger="Đặt pagefile sai (quá nhỏ, ổ C gần đầy) có thể gây treo máy, crash game, lỗi \"thiếu bộ nhớ\". Không chạy khi ổ C "
                "trống dưới ~15 GB hoặc RAM ≤ 4 GB mà bạn chạy nhiều ứng dụng nặng.",
         when="Máy có ổ SSD/HDD đã biết rõ loại, ổ C còn trống dư dả."),
    dict(id="visual", group="pc", name="Hiệu ứng giao diện & độ trễ nhập", file="modules/pc/07_visual_effects_latency.reg", risk="mid",
         short="Tắt animation/trong suốt, giảm hàng đợi chuột-bàn phím, bỏ tăng tốc chuột.",
         what="Tắt hiệu ứng, trong suốt; MouseDataQueueSize/KeyboardDataQueueSize = 16; tắt tăng tốc con trỏ; tắt popup Sticky Keys.",
         effects=["Giao diện đơn giản hơn; cần đăng xuất/khởi động lại.", "Cảm giác chuột thay đổi (không còn tăng tốc).",
                  "Nạp .reg vào HKCU của tài khoản đang chạy."],
         danger=None, when="Muốn giao diện nhẹ và chuột 1:1 khi chơi game."),
    dict(id="bcd", group="pc", name="Timer hệ thống (bcdedit)", file="modules/pc/08_bcdedit_timer_resolution.bat", risk="high",
         short="Đặt useplatformtick / disabledynamictick trong cấu hình khởi động.",
         what="Sửa BCD: useplatformtick=yes, disabledynamictick=yes để giảm input lag; gỡ useplatformclock nếu bị ép bật. "
              "Tự bỏ qua trên máy ảo và laptop đang dùng pin; xuất bản sao BCD trước khi sửa.",
         effects=["Cần khởi động lại.", "Tăng nhẹ mức tiêu thụ điện khi rảnh.", "Lợi ích khác nhau theo CPU/game."],
         danger="Sửa cấu hình khởi động. Trên máy bật BitLocker/Secure Boot/TPM có thể bị yêu cầu khóa khôi phục BitLocker hoặc lỗi khởi "
                "động. Hãy chắc chắn có khóa BitLocker (nếu đang bật) và đã sao lưu trước khi chạy.",
         when="Chỉ khi bạn hiểu rõ và đã có bản sao lưu/khóa khôi phục."),
    # ------------------------------ GAME -------------------------------------
    dict(id="gpu", group="game", name="Tinh chỉnh driver GPU", file="modules/game/09_gpu_driver_tweaks.ps1", risk="high",
         short="Khóa registry driver NVIDIA/AMD/Intel, ULPS, MPO, giới hạn shader cache.",
         what="NVIDIA: tắt Ansel/telemetry, Prefer Max Performance, MPO (chỉ driver cũ). AMD: tắt ULPS, FlipQueueSize. Intel: nguồn "
              "đồ họa tối đa, sửa PSR (laptop), tăng TDR. Cắt shader cache theo dung lượng.",
         effects=["Cần khởi động lại để nạp khóa driver.", "GPU chạy xung cao hơn → nóng/ồn hơn, tốn điện hơn.",
                  "Shader cache bị cắt: game build lại shader (giật thoáng qua)."],
         danger="Sửa khóa registry của driver đồ họa. Dùng sai hãng/phiên bản có thể gây màn hình đen, nháy, treo driver hoặc phải "
                "cài lại driver. Không chạy khi driver đang lỗi hoặc dùng card/driver đặc thù.",
         when="Máy dùng driver chính hãng ổn định. Nếu lỗi hiển thị: Khôi phục rồi khởi động lại."),
    dict(id="mmcss", group="game", name="Ưu tiên game (MMCSS)", file="modules/game/10_game_priority_and_mmcss.reg", risk="mid",
         short="Hồ sơ MMCSS Games, bỏ network throttling, tăng ưu tiên foreground.",
         what="SystemResponsiveness=0, NetworkThrottlingIndex tắt, hồ sơ Tasks\\Games ưu tiên cao, Win32PrioritySeparation=0x26, bật Game Mode.",
         effects=["Tác vụ nền (stream, tải, ghi âm) có thể bị chậm khi chơi.", "Cần khởi động lại."],
         danger=None, when="PC chơi game là chính. Không phù hợp máy vừa chơi vừa stream/render nặng."),
    dict(id="shader", group="game", name="DirectX / Vulkan / HAGS & shader cache", file="modules/game/13_directx_vulkan_shader_tweak.ps1",
         risk="mid", short="Flip Model, HAGS (nếu GPU hỗ trợ), xóa shader cache hỏng.",
         what="Bật SwapEffectUpgrade, bật HAGS chỉ trên GPU/Windows phù hợp, xóa file shader cache hỏng/rỗng (xóa toàn bộ nếu driver crash gần đây).",
         effects=["Game giật ngắn khi build lại shader lần đầu.", "HAGS trên GPU không phù hợp có thể gây lỗi hình/giật.",
                  "HAGS cần khởi động lại."],
         danger=None, when="Game giật cục bộ sau khi cập nhật driver."),
    dict(id="presets", group="game", name="CSDL preset đồ họa", file="modules/game/14_potato_pc_universal_presets.json", risk="low",
         short="Dữ liệu preset (Unreal, GTA V, Source 2, Unity).",
         what="Tệp dữ liệu JSON cho module Độ phân giải động. Không tự chạy.",
         effects=["Chỉ là dữ liệu; không thay đổi hệ thống."], danger=None, when="Không cần thao tác."),
    # ------------------------------ SAFE -------------------------------------
    dict(id="restore", group="safe", name="Khôi phục mặc định", file="modules/restore/16_full_system_restore.ps1", risk="mid",
         short="Hoàn tác registry, dịch vụ, nguồn điện, mạng, pagefile, cấu hình game.",
         what="Dùng bản sao lưu gốc (backups\\original) để trả lại registry, dịch vụ, tác vụ, gói nguồn (Balanced), BCD, mạng, NTFS, pagefile "
              "và file cấu hình game.",
         effects=["Cần khởi động lại.", "Thiết lập bạn tự chỉnh SAU khi tối ưu có thể bị ghi đè lại giá trị gốc.",
                  "Không bảo đảm khôi phục 100% nếu bạn đã tự sửa thêm hoặc xóa thư mục sao lưu."],
         danger=None, when="Có lỗi/không hài lòng sau tối ưu. Nếu không vào được ứng dụng: xem FAQ."),
    dict(id="verify", group="safe", name="Kiểm tra tối ưu hóa", file="modules/restore/17_verify_optimizations.py", risk="low",
         short="Báo cáo trước/sau của các tinh chỉnh.",
         what="Đối chiếu giá trị hiện tại với bản sao lưu gốc, lập báo cáo (reports\\verification_*.txt).",
         effects=["Chỉ đọc; không thay đổi hệ thống."], danger=None, when="Sau khi tối ưu và khởi động lại."),
    dict(id="build", group="safe", name="Build file EXE", file="build_exe.bat", risk="low",
         short="Cài thư viện và biên dịch ra .exe bằng PyInstaller.",
         what="Tự nâng quyền Admin, cài gói pip, biên dịch main_launcher.py thành WistrsTeam_PC_Game_Optimizer.exe (manifest Admin).",
         effects=["Tải/cài gói Python từ Internet.", "File EXE yêu cầu Admin có thể bị antivirus cảnh báo giả."],
         danger=None, when="Khi muốn tạo bản chạy độc lập."),
    dict(id="infra", group="safe", name="Tệp nền tảng", file="core/admin_guard.py · core/decision_engine.py · requirements.txt · README.md",
         risk="low", short="Nâng quyền Admin, logging, bộ quyết định, tài liệu.",
         what="Hạ tầng dùng chung: kiểm tra/nâng quyền Admin, nhật ký, chạy script, quyết định module theo phần cứng, danh sách thư viện, tài liệu.",
         effects=["Không tự thay đổi hệ thống."], danger=None, when="Không cần thao tác."),
]
CAT = {c["id"]: c for c in CATALOG}
DANGER_FILES = [c for c in CATALOG if c["risk"] == "high"]

# --------------------------------------------------------------------------- #
# FAQ
# --------------------------------------------------------------------------- #
FAQ = [
    ("Lần đầu dùng, tôi phải làm gì?",
     "1) Chấp nhận Miễn trừ trách nhiệm khi mở ứng dụng.\n"
     "2) Tab \"Tổng quan\": kiểm tra phần cứng nhận diện đúng (bấm \"Quét lại phần cứng\" nếu cần).\n"
     "3) Tab \"Danh sách chức năng\": đọc kỹ các mục nhãn CAO (đỏ).\n"
     "4) Tab \"Tối ưu hóa\": module mức CAO mặc định TẮT. Chỉ bật khi hiểu rõ tác dụng phụ.\n"
     "5) Bấm \"Tối ưu thông minh 1 chạm\" → đọc hộp thoại → \"Xác nhận\" (hoặc \"Hủy\"). Chờ chạy xong, không tắt máy.\n"
     "6) Khởi động lại Windows, rồi vào \"Khôi phục\" → \"Kiểm tra tối ưu hóa\" để xem báo cáo trước/sau."),
    ("Muốn làm việc X thì bấm nút nào?",
     "• Tăng hiệu năng chung, an toàn nhất: Tối ưu hóa → tắt module CAO → \"Tối ưu thông minh 1 chạm\".\n"
     "• Chỉ dọn rác: Tối ưu hóa → \"Dọn rác sâu\" → Chạy → Xác nhận.\n"
     "• Giảm ping: Tối ưu hóa → \"Tối ưu mạng\" → Chạy.\n"
     "• Game yếu cần thêm FPS (game offline): mở game 1 lần → Tối ưu hóa → \"Độ phân giải động & Mip Bias\" → Chạy.\n"
     "• Giữ RAM ổn khi chơi: Chế độ Game → bật \"Game Mode Boost\".\n"
     "• Xem FPS thật / ước tính FPS ảo: Chế độ Game → FPS Pacer → Bắt đầu (cần PresentMon).\n"
     "• Hoàn tác: Khôi phục → \"Khôi phục mặc định\".\n"
     "• Kiểm tra đã áp dụng chưa: Khôi phục → \"Kiểm tra tối ưu hóa\"."),
    ("Hộp thoại \"Xác nhận / Hủy\" nghĩa là gì?",
     "Mỗi thao tác thay đổi hệ thống đều hiện hộp thoại mô tả tác dụng, tác dụng phụ và (nếu có) CẢNH BÁO ĐỎ. "
     "\"Hủy\" = không làm gì. Với chức năng mức CAO bạn phải tick ô \"Tôi đã đọc cảnh báo và tự chịu trách nhiệm\" "
     "thì nút Xác nhận mới bật."),
    ("Làm sao hoàn tác mọi thay đổi?",
     "Cách 1: Khôi phục → \"Khôi phục mặc định\" → Xác nhận → khởi động lại.\n"
     "Cách 2 (không mở được ứng dụng): PowerShell (Admin): powershell -ExecutionPolicy Bypass -File "
     "modules\\restore\\16_full_system_restore.ps1\n"
     "Cách 3: Khôi phục hệ thống Windows (rstrui.exe) → chọn điểm \"Wistrs Team Optimizer - Before Tweaks\".\n"
     "Cách 4 (không vào được Windows): khởi động vào Chế độ an toàn / WinRE → Troubleshoot → System Restore."),
    ("FPS thật và FPS ảo khác nhau thế nào?",
     "FPS THẬT (màu xanh) là số đo được từ frame time. FPS ẢO (màu cam, nhãn ESTIMATE) chỉ là ước tính = FPS thật × hệ số "
     "(1.5x/2.0x), tối đa bằng tần số quét màn hình. Công cụ KHÔNG tạo khung hình nội suy cho game. Muốn frame-gen thật hãy dùng "
     "DLSS Frame Generation, AMD AFMF/FSR 3 hoặc Lossless Scaling."),
    ("Vì sao FPS hiển thị N/A?",
     "Cần PresentMon để đo frame time. Đặt PresentMon.exe vào thư mục modules/game, hoặc cài bằng lệnh: "
     "winget install Intel.PresentMon.Console. Khi thiếu PresentMon, công cụ hiển thị N/A chứ không đoán số."),
    ("Tôi chơi game online có anti-cheat, dùng có sao không?",
     "Các chức năng can thiệp tiến trình game (Giám sát & tăng tốc game, FPS Pacer) và chỉnh file cấu hình game (Độ phân giải động) "
     "có thể bị anti-cheat nghi ngờ hoặc vi phạm điều khoản → nguy cơ khóa tài khoản. Với game online: KHÔNG bật Game Mode Boost / "
     "FPS Pacer / Độ phân giải động nếu bạn không chấp nhận rủi ro. Các tối ưu hệ thống chung (dọn rác, nguồn điện) ít rủi ro hơn."),
    ("Laptop nên dùng thế nào?",
     "Luôn cắm sạc khi chơi game. Gói Ultimate Performance và timer bcdedit tăng nhiệt/điện năng; bcdedit tự bỏ qua khi chạy pin. "
     "Máy nóng nhanh: tránh Ultimate Performance và FPS Pacer."),
    ("Màn hình đen/nháy sau \"Tinh chỉnh driver GPU\"?",
     "Khởi động lại; nếu vẫn lỗi: vào Chế độ an toàn → chạy 16_full_system_restore.ps1 (hoặc Khôi phục hệ thống). "
     "Nếu cần, cài lại driver bằng DDU/bản chính hãng."),
    ("Mất mạng sau \"Tối ưu mạng\"?",
     "Chạy Khôi phục mặc định. Thủ công: Cài đặt → Mạng → Đặt lại mạng, hoặc Device Manager → card mạng → Properties → Advanced → "
     "Restore defaults."),
    ("Máy đòi khóa BitLocker / lỗi khởi động sau \"Timer (bcdedit)\"?",
     "Nhập khóa khôi phục BitLocker (lưu trong tài khoản Microsoft). Sau đó chạy Khôi phục mặc định hoặc: "
     "bcdedit /deletevalue useplatformtick và bcdedit /deletevalue disabledynamictick."),
    ("Game giật nặng sau khi xóa shader cache?",
     "Bình thường ở lần chạy đầu vì game build lại shader. Chơi vài phút là ổn."),
    ("Nhật ký, bản sao lưu và báo cáo nằm ở đâu?",
     "%ProgramData%\\WistrsTeam\\PCGameOptimizer\\ (logs, backups, reports). Bấm \"Mở thư mục dữ liệu\" ở tab Khôi phục."),
    ("Antivirus cảnh báo file EXE?",
     "File EXE yêu cầu quyền Admin và thao tác hệ thống nên đôi khi bị cảnh báo giả. Tự build từ mã nguồn bằng build_exe.bat "
     "để kiểm soát hoàn toàn."),
    ("Liên hệ hỗ trợ / báo lỗi?",
     f"Website: {WEBSITE}\nZalo: {ZALO}\nTikTok: @{TIKTOK}\n(Xem tab \"Liên hệ & Miễn trừ\".)"),
]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
class QueueLogHandler(logging.Handler):
    def __init__(self, q: "queue.Queue[str]"):
        super().__init__(logging.INFO)
        self.q = q
        self.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.q.put_nowait(self.format(record))
        except Exception:  # noqa: BLE001
            pass


def font(size: int = 13, weight: str = "normal", family: str = "Segoe UI") -> ctk.CTkFont:
    return ctk.CTkFont(family=family, size=size, weight=weight)


class Dialog(ctk.CTkToplevel):
    """Confirm / Cancel dialog. result=True only when the user confirms."""

    def __init__(self, master, title: str, body: str = "", effects=None, risk: str = "low",
                 danger: str | None = None, file: str | None = None, when: str | None = None,
                 confirm_text: str = "Xác nhận", cancel_text: str = "Hủy", info_only: bool = False,
                 require_ack: bool = False, ack_text: str = "Tôi đã đọc cảnh báo và tự chịu trách nhiệm") -> None:
        super().__init__(master)
        self.result = False
        self.need_ack = bool(require_ack and not info_only)
        self.title(title)
        self.configure(fg_color=BG)
        self.resizable(False, False)
        w, h = 620, 600
        try:
            x = master.winfo_rootx() + max(0, (master.winfo_width() - w) // 2)
            y = master.winfo_rooty() + max(0, (master.winfo_height() - h) // 2)
        except Exception:  # noqa: BLE001
            x, y = 200, 100
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.transient(master)

        scroll = ctk.CTkScrollableFrame(self, fg_color=BG)
        scroll.pack(fill="both", expand=True, padx=10, pady=(10, 0))
        head = ctk.CTkFrame(scroll, fg_color="transparent")
        head.pack(fill="x", pady=(4, 6))
        ctk.CTkLabel(head, text=title, font=font(17, "bold"), text_color=TEXT, anchor="w",
                     wraplength=440, justify="left").pack(side="left")
        rl, rc = RISK[risk]
        ctk.CTkLabel(head, text=f"Mức rủi ro: {rl}", font=font(12, "bold"), text_color=rc).pack(side="right")
        if file:
            ctk.CTkLabel(scroll, text=file, font=font(11, family="Consolas"), text_color=MUTED, anchor="w",
                         wraplength=560, justify="left").pack(fill="x", pady=(0, 8))
        if danger:
            box = ctk.CTkFrame(scroll, fg_color=RED_BG, border_width=1, border_color=RED_BORDER, corner_radius=6)
            box.pack(fill="x", pady=(0, 10))
            ctk.CTkLabel(box, text="CẢNH BÁO NGUY HIỂM", font=font(13, "bold"), text_color=RED, anchor="w"
                         ).pack(fill="x", padx=12, pady=(8, 2))
            ctk.CTkLabel(box, text=danger, font=font(12), text_color="#f0b4b4", anchor="w", wraplength=550,
                         justify="left").pack(fill="x", padx=12, pady=(0, 10))
        if body:
            ctk.CTkLabel(scroll, text=body, font=font(13), text_color=TEXT, anchor="w", wraplength=570,
                         justify="left").pack(fill="x", pady=(0, 10))
        if effects:
            ctk.CTkLabel(scroll, text="Tác dụng phụ / lưu ý", font=font(13, "bold"), text_color=TEXT, anchor="w"
                         ).pack(fill="x")
            for e in effects:
                ctk.CTkLabel(scroll, text="•  " + e, font=font(12), text_color=MUTED, anchor="w", wraplength=560,
                             justify="left").pack(fill="x", pady=1)
        if when:
            ctk.CTkLabel(scroll, text="Khi nào nên dùng", font=font(13, "bold"), text_color=TEXT, anchor="w"
                         ).pack(fill="x", pady=(10, 0))
            ctk.CTkLabel(scroll, text=when, font=font(12), text_color=MUTED, anchor="w", wraplength=560,
                         justify="left").pack(fill="x")

        foot = ctk.CTkFrame(self, fg_color=PANEL, corner_radius=0)
        foot.pack(fill="x")
        self.ack = ctk.BooleanVar(value=False)
        self.btn_ok = None
        if require_ack and not info_only:
            ctk.CTkCheckBox(foot, text=ack_text, variable=self.ack, command=self._sync, font=font(12),
                            text_color=TEXT, border_color=RED if risk == "high" else BORDER,
                            fg_color=RED if risk == "high" else ACCENT).pack(anchor="w", padx=16, pady=(12, 0))
        row = ctk.CTkFrame(foot, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=12)
        if info_only:
            ctk.CTkButton(row, text="Đóng", width=110, fg_color=PANEL2, hover_color=BORDER,
                          command=self._cancel).pack(side="right")
        else:
            self.btn_ok = ctk.CTkButton(row, text=confirm_text, width=130,
                                        fg_color=RED if risk == "high" else ACCENT,
                                        hover_color=RED_H if risk == "high" else ACCENT_H, command=self._ok)
            self.btn_ok.pack(side="right")
            ctk.CTkButton(row, text=cancel_text, width=110, fg_color=PANEL2, hover_color=BORDER,
                          command=self._cancel).pack(side="right", padx=(0, 8))
            self._sync()
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.after(150, self._grab)

    def _grab(self) -> None:
        try:
            self.grab_set()
            self.focus_force()
        except Exception:  # noqa: BLE001
            pass

    def _sync(self) -> None:
        if self.btn_ok is not None:
            ok = self.ack.get() or not self.need_ack
            self.btn_ok.configure(state="normal" if ok else "disabled")

    def _ok(self) -> None:
        self.result = True
        self.destroy()

    def _cancel(self) -> None:
        self.result = False
        self.destroy()


# --------------------------------------------------------------------------- #
# Application
# --------------------------------------------------------------------------- #
class App(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        self.title(f"{TEAM} · PC & Game Optimization Suite")
        self.geometry("1200x780")
        self.minsize(1060, 680)
        self.configure(fg_color=BG)

        self.log_q: "queue.Queue[str]" = queue.Queue()
        self.ui_q: "queue.Queue" = queue.Queue()
        setup_logging().addHandler(QueueLogHandler(self.log_q))

        self.profile = hd.load_profile()
        self.plan = load_plan()
        self.gpu_val = None
        self.busy = False
        self._stop = threading.Event()
        self.framegen_proc = None
        self.governor_proc = None
        self.cleaner = RamCleaner()
        self.monitor = GameMonitor(on_event=lambda m: self.ui(self._set_game_status))
        self.mod_vars: dict = {}
        self.nav: dict = {}
        self.pages: dict = {}
        psutil.cpu_percent(None)

        self._build_shell()
        self.show("overview")
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(120, self._pump)
        self.after(1000, self._tick)
        self.after(300, self._startup_disclaimer)
        threading.Thread(target=self._gpu_loop, daemon=True).start()
        if self.profile:
            self._render_profile()
        threading.Thread(target=self._initial_scan, daemon=True).start()
        log.info("%s v%s - Administrator mode active.", APP_NAME, VERSION)

    # ------------------------------------------------------------------ #
    # shell: sidebar + top monitor + pages + status bar
    # ------------------------------------------------------------------ #
    def _build_shell(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        side = ctk.CTkFrame(self, width=232, fg_color=SIDEBAR, corner_radius=0)
        side.grid(row=0, column=0, sticky="nsw")
        side.grid_propagate(False)
        ctk.CTkLabel(side, text="WISTRS TEAM", font=font(20, "bold"), text_color=TEXT, anchor="w"
                     ).pack(fill="x", padx=20, pady=(24, 0))
        ctk.CTkLabel(side, text=f"PC & Game Optimization Suite · v{VERSION}", font=font(11), text_color=MUTED,
                     anchor="w").pack(fill="x", padx=20, pady=(0, 18))
        items = [("overview", "Tổng quan"), ("optimize", "Tối ưu hóa"), ("game", "Chế độ Game"),
                 ("catalog", "Danh sách chức năng"), ("faq", "Hướng dẫn / FAQ"), ("restore", "Khôi phục"),
                 ("log", "Nhật ký"), ("about", "Liên hệ & Miễn trừ")]
        for key, label in items:
            b = ctk.CTkButton(side, text=label, anchor="w", height=36, corner_radius=6, font=font(13),
                              fg_color="transparent", hover_color=PANEL, text_color=MUTED,
                              command=lambda k=key: self.show(k))
            b.pack(fill="x", padx=12, pady=1)
            self.nav[key] = b
        ctk.CTkFrame(side, fg_color="transparent").pack(fill="both", expand=True)
        ctk.CTkButton(side, text=WEBSITE_LABEL, anchor="w", height=28, fg_color="transparent", hover_color=PANEL,
                      text_color=ACCENT, font=font(12), command=lambda: webbrowser.open(WEBSITE)
                      ).pack(fill="x", padx=12)
        ctk.CTkLabel(side, text="Chức năng mức CAO có thể gây hỏng máy nếu dùng sai.\nXem mục Miễn trừ.",
                     font=font(11), text_color=RED, anchor="w", justify="left", wraplength=200
                     ).pack(fill="x", padx=20, pady=(4, 16))

        main = ctk.CTkFrame(self, fg_color="transparent")
        main.grid(row=0, column=1, sticky="nsew", padx=(16, 16), pady=(12, 10))
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(1, weight=1)

        top = ctk.CTkFrame(main, fg_color=PANEL, corner_radius=8, border_width=1, border_color=BORDER)
        top.grid(row=0, column=0, sticky="ew")
        top.grid_columnconfigure((0, 1, 2), weight=1)
        self.bars: dict = {}
        for i, key in enumerate(("CPU", "RAM", "GPU")):
            f = ctk.CTkFrame(top, fg_color="transparent")
            f.grid(row=0, column=i, padx=16, pady=10, sticky="ew")
            lab = ctk.CTkLabel(f, text=f"{key}  --%", font=font(12, "bold"), text_color=TEXT, anchor="w")
            lab.pack(fill="x")
            bar = ctk.CTkProgressBar(f, height=6, corner_radius=3, fg_color=PANEL2, progress_color=ACCENT)
            bar.set(0)
            bar.pack(fill="x", pady=(4, 0))
            self.bars[key] = (lab, bar)

        self.container = ctk.CTkFrame(main, fg_color="transparent")
        self.container.grid(row=1, column=0, sticky="nsew", pady=(10, 0))
        self.container.grid_columnconfigure(0, weight=1)
        self.container.grid_rowconfigure(0, weight=1)

        for name, builder in (("overview", self._page_overview), ("optimize", self._page_optimize),
                              ("game", self._page_game), ("catalog", self._page_catalog),
                              ("faq", self._page_faq), ("restore", self._page_restore),
                              ("log", self._page_log), ("about", self._page_about)):
            self.pages[name] = builder()

        stat = ctk.CTkFrame(main, fg_color="transparent")
        stat.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        stat.grid_columnconfigure(0, weight=1)
        self.progress = ctk.CTkProgressBar(stat, height=4, corner_radius=2, fg_color=PANEL2, progress_color=ACCENT)
        self.progress.set(0)
        self.progress.grid(row=0, column=0, sticky="ew")
        self.lbl_status = ctk.CTkLabel(stat, text="Sẵn sàng", anchor="w", font=font(12), text_color=MUTED)
        self.lbl_status.grid(row=1, column=0, sticky="ew", pady=(2, 0))

    def show(self, name: str) -> None:
        for k, p in self.pages.items():
            p.grid_remove()
        self.pages[name].grid(row=0, column=0, sticky="nsew")
        for k, b in self.nav.items():
            b.configure(fg_color=PANEL2 if k == name else "transparent",
                        text_color=TEXT if k == name else MUTED)

    # ------------------------------------------------------------------ #
    # small widget helpers
    # ------------------------------------------------------------------ #
    def _page(self, scroll: bool = True):
        f = (ctk.CTkScrollableFrame if scroll else ctk.CTkFrame)(self.container, fg_color="transparent")
        return f

    def _header(self, parent, title: str, subtitle: str = "") -> None:
        ctk.CTkLabel(parent, text=title, font=font(22, "bold"), text_color=TEXT, anchor="w"
                     ).pack(fill="x", padx=4, pady=(0, 2))
        if subtitle:
            ctk.CTkLabel(parent, text=subtitle, font=font(12), text_color=MUTED, anchor="w", justify="left",
                         wraplength=840).pack(fill="x", padx=4, pady=(0, 12))

    def _card(self, parent, danger: bool = False) -> ctk.CTkFrame:
        return ctk.CTkFrame(parent, fg_color=PANEL, corner_radius=8, border_width=1,
                            border_color=RED_BORDER if danger else BORDER)

    def _btn(self, parent, text: str, cmd, primary: bool = False, danger: bool = False, width: int = 0):
        kw = dict(text=text, command=cmd, font=font(13), height=34, corner_radius=6)
        if width:
            kw["width"] = width
        if danger:
            kw.update(fg_color=RED, hover_color=RED_H)
        elif primary:
            kw.update(fg_color=ACCENT, hover_color=ACCENT_H)
        else:
            kw.update(fg_color=PANEL2, hover_color=BORDER, text_color=TEXT)
        return ctk.CTkButton(parent, **kw)

    def ask(self, **kw) -> bool:
        d = Dialog(self, **kw)
        self.wait_window(d)
        return d.result

    @staticmethod
    def entry_kw(e: dict) -> dict:
        return dict(title=e["name"], body=e["what"], effects=e["effects"], risk=e["risk"],
                    danger=e["danger"], file=e["file"], when=e["when"])

    def ui(self, fn, *args) -> None:
        self.ui_q.put((fn, args))

    # ------------------------------------------------------------------ #
    # pages
    # ------------------------------------------------------------------ #
    def _page_overview(self):
        p = self._page()
        self._header(p, "Tổng quan", "Thông tin phần cứng được nhận diện và gợi ý cấu hình tối ưu cho máy của bạn.")
        grid = ctk.CTkFrame(p, fg_color="transparent")
        grid.pack(fill="x")
        grid.grid_columnconfigure((0, 1), weight=1)
        self.cards: dict = {}
        for i, (key, title) in enumerate((("cpu", "CPU"), ("gpu", "Card đồ họa"), ("ram", "RAM"), ("storage", "Lưu trữ"))):
            c = self._card(grid)
            c.grid(row=i // 2, column=i % 2, padx=4, pady=4, sticky="nsew")
            ctk.CTkLabel(c, text=title.upper(), font=font(11, "bold"), text_color=MUTED, anchor="w"
                         ).pack(fill="x", padx=14, pady=(10, 2))
            lab = ctk.CTkLabel(c, text="Đang quét...", font=font(12), text_color=TEXT, anchor="w", justify="left",
                               wraplength=380)
            lab.pack(fill="x", padx=14, pady=(0, 12))
            self.cards[key] = lab
        self.lbl_tier = ctk.CTkLabel(p, text="", font=font(14, "bold"), text_color=TEXT, anchor="w")
        self.lbl_tier.pack(fill="x", padx=4, pady=(14, 2))
        self.lbl_recs = ctk.CTkLabel(p, text="", font=font(12), text_color=MUTED, anchor="w", justify="left", wraplength=840)
        self.lbl_recs.pack(fill="x", padx=4)
        self._btn(p, "Quét lại phần cứng", self._rescan, width=170).pack(anchor="w", padx=4, pady=14)
        return p

    def _page_optimize(self):
        p = self._page()
        self._header(p, "Tối ưu hóa", "Bật/tắt từng module, bấm \"Chạy\" để chạy riêng hoặc dùng nút tối ưu 1 chạm. "
                                     "Module mức CAO mặc định TẮT. Mọi thao tác đều có hộp thoại Xác nhận / Hủy.")
        top = self._card(p)
        top.pack(fill="x", pady=(0, 10))
        top.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(top, text="Tối ưu thông minh 1 chạm", font=font(15, "bold"), text_color=TEXT, anchor="w"
                     ).grid(row=0, column=0, sticky="w", padx=16, pady=(12, 0))
        ctk.CTkLabel(top, text=CAT["smart"]["short"] + " Tạo điểm khôi phục trước khi thay đổi.", font=font(12),
                     text_color=MUTED, anchor="w", wraplength=620).grid(row=1, column=0, sticky="w", padx=16, pady=(0, 12))
        self.btn_smart = self._btn(top, "Bắt đầu tối ưu", self._smart_optimize, primary=True, width=160)
        self.btn_smart.grid(row=0, column=1, rowspan=2, padx=16)
        for m in MODULES:
            c = CAT[m["id"]]
            high = c["risk"] == "high"
            row = self._card(p, danger=high)
            row.pack(fill="x", pady=3)
            row.grid_columnconfigure(1, weight=1)
            var = ctk.BooleanVar(value=not high)
            self.mod_vars[m["id"]] = var
            ctk.CTkSwitch(row, text="", variable=var, width=44, progress_color=ACCENT
                          ).grid(row=0, column=0, rowspan=2, padx=(14, 6), pady=10)
            idx = MODULES.index(m) + 1
            ctk.CTkLabel(row, text=f"{idx:02d}  {c['name']}", font=font(13, "bold"), text_color=TEXT, anchor="w"
                         ).grid(row=0, column=1, sticky="w", pady=(8, 0))
            ctk.CTkLabel(row, text=c["short"], font=font(11), text_color=MUTED, anchor="w", wraplength=470, justify="left"
                         ).grid(row=1, column=1, sticky="w", pady=(0, 8))
            rl, rc = RISK[c["risk"]]
            ctk.CTkLabel(row, text=rl, font=font(12, "bold"), text_color=rc, width=80).grid(row=0, column=2, rowspan=2, padx=6)
            self._btn(row, "Chi tiết", lambda e=c: self.ask(**self.entry_kw(e), info_only=True), width=76
                      ).grid(row=0, column=3, rowspan=2, padx=4)
            self._btn(row, "Chạy", lambda mid=m["id"]: self._run_module(mid), primary=not high, danger=high, width=72
                      ).grid(row=0, column=4, rowspan=2, padx=(4, 14))
        return p

    def _page_game(self):
        p = self._page()
        self._header(p, "Chế độ Game", "Các chức năng chạy nền khi chơi game. Cả hai đều can thiệp tiến trình game và mang rủi ro "
                                       "anti-cheat — đọc cảnh báo trước khi bật.")
        c1 = self._card(p, danger=True)
        c1.pack(fill="x", pady=4)
        ctk.CTkLabel(c1, text="Game Mode Boost", font=font(15, "bold"), text_color=TEXT, anchor="w"
                     ).pack(fill="x", padx=16, pady=(12, 0))
        ctk.CTkLabel(c1, text="Dọn RAM thời gian thực + giám sát & tăng tốc game + bộ điều tiết FPS.", font=font(12),
                     text_color=MUTED, anchor="w").pack(fill="x", padx=16)
        ctk.CTkLabel(c1, text="Rủi ro: CAO với game có anti-cheat", font=font(12, "bold"), text_color=RED, anchor="w"
                     ).pack(fill="x", padx=16, pady=(2, 6))
        r = ctk.CTkFrame(c1, fg_color="transparent")
        r.pack(fill="x", padx=16, pady=(0, 12))
        self.game_var = ctk.BooleanVar(value=False)
        ctk.CTkSwitch(r, text="Bật Game Mode Boost", variable=self.game_var, command=self._toggle_game_mode,
                      font=font(13), progress_color=ACCENT).pack(side="left")
        self.lbl_game = ctk.CTkLabel(r, text="Đang tắt", font=font(12), text_color=MUTED)
        self.lbl_game.pack(side="left", padx=16)
        for k in ("ramclean", "gamemon", "governor"):
            self._btn(r, f"Chi tiết: {CAT[k]['name']}", lambda e=CAT[k]: self.ask(**self.entry_kw(e), info_only=True)
                      ).pack(side="right", padx=3)
        r_res = ctk.CTkFrame(c1, fg_color="transparent")
        r_res.pack(fill="x", padx=16, pady=(0, 12))
        ctk.CTkLabel(r_res, text="Độ phân giải khi chơi game", font=font(13), text_color=TEXT).pack(side="left")
        try:
            saved = (DATA_DIR / "resolution.txt").read_text(encoding="utf-8-sig").strip()
        except OSError:
            saved = ""
        self.res_var = ctk.StringVar(value={"": "Tự động", "off": "Không đổi"}.get(saved, saved))
        ctk.CTkOptionMenu(r_res, variable=self.res_var, width=180, fg_color=PANEL2, button_color=BORDER,
                          values=["Tự động", "Không đổi"] + self._resolutions(), command=self._set_resolution
                          ).pack(side="left", padx=10)

        c2 = self._card(p, danger=True)
        c2.pack(fill="x", pady=8)
        ctk.CTkLabel(c2, text="FPS Pacer / Virtual FrameGen", font=font(15, "bold"), text_color=TEXT, anchor="w"
                     ).pack(fill="x", padx=16, pady=(12, 0))
        ctk.CTkLabel(c2, text="Overlay phân biệt FPS THẬT (đo được) và FPS ẢO (chỉ là ước tính). Không tạo khung hình nội suy cho game khác.",
                     font=font(12), text_color=MUTED, anchor="w", wraplength=800, justify="left").pack(fill="x", padx=16)
        ctk.CTkLabel(c2, text="Rủi ro: CAO với game có anti-cheat", font=font(12, "bold"), text_color=RED, anchor="w"
                     ).pack(fill="x", padx=16, pady=(2, 6))
        r2 = ctk.CTkFrame(c2, fg_color="transparent")
        r2.pack(fill="x", padx=16, pady=(0, 12))
        self.fg_mode = ctk.StringVar(value="Chỉ ổn định nhịp (1.0x)")
        ctk.CTkOptionMenu(r2, variable=self.fg_mode, width=220, fg_color=PANEL2, button_color=BORDER,
                          values=["Chỉ ổn định nhịp (1.0x)", "FPS ảo ước tính 1.5x", "FPS ảo ước tính 2.0x"]
                          ).pack(side="left")
        self.btn_fg = self._btn(r2, "Bắt đầu FPS Pacer", self._toggle_framegen, primary=True, width=170)
        self.btn_fg.pack(side="left", padx=10)
        self._btn(r2, "Chi tiết", lambda: self.ask(**self.entry_kw(CAT["framegen"]), info_only=True), width=80
                  ).pack(side="left")
        return p

    def _page_catalog(self):
        p = self._page()
        self._header(p, "Danh sách chức năng", "Tất cả chức năng, tác dụng, tác dụng phụ và mức rủi ro. Đọc kỹ trước khi sử dụng.")
        box = ctk.CTkFrame(p, fg_color=RED_BG, border_width=1, border_color=RED_BORDER, corner_radius=8)
        box.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(box, text="CẢNH BÁO ĐỎ — TỆP / CHỨC NĂNG CÓ THỂ GÂY NGUY HIỂM NẾU DÙNG SAI CÁCH",
                     font=font(13, "bold"), text_color=RED, anchor="w", wraplength=800, justify="left"
                     ).pack(fill="x", padx=14, pady=(10, 4))
        for c in DANGER_FILES:
            ctk.CTkLabel(box, text=f"•  {c['file']}   —   {c['name']}", font=font(12, family="Segoe UI"),
                         text_color="#f0b4b4", anchor="w", wraplength=800, justify="left").pack(fill="x", padx=14, pady=1)
        ctk.CTkLabel(box, text="Dùng sai cách hoặc không làm theo hướng dẫn có thể gây hỏng hệ điều hành, mất dữ liệu hoặc khóa tài khoản "
                               "game. Wistrs Team không chịu trách nhiệm đối với mọi hậu quả.",
                     font=font(12, "bold"), text_color=RED, anchor="w", wraplength=800, justify="left"
                     ).pack(fill="x", padx=14, pady=(6, 12))
        for gid, gname in GROUPS:
            ctk.CTkLabel(p, text=gname, font=font(15, "bold"), text_color=TEXT, anchor="w").pack(fill="x", padx=4, pady=(10, 4))
            for c in [x for x in CATALOG if x["group"] == gid]:
                card = self._card(p, danger=c["risk"] == "high")
                card.pack(fill="x", pady=3)
                head = ctk.CTkFrame(card, fg_color="transparent")
                head.pack(fill="x", padx=14, pady=(10, 0))
                ctk.CTkLabel(head, text=c["name"], font=font(14, "bold"), text_color=TEXT, anchor="w").pack(side="left")
                rl, rc = RISK[c["risk"]]
                ctk.CTkLabel(head, text=f"Rủi ro: {rl}", font=font(12, "bold"), text_color=rc).pack(side="right")
                ctk.CTkLabel(card, text=c["file"], font=font(11, family="Consolas"), text_color=MUTED, anchor="w",
                             wraplength=800, justify="left").pack(fill="x", padx=14, pady=(0, 4))
                ctk.CTkLabel(card, text="Tác dụng: " + c["what"], font=font(12), text_color=TEXT, anchor="w",
                             wraplength=800, justify="left").pack(fill="x", padx=14, pady=2)
                ctk.CTkLabel(card, text="Tác dụng phụ:\n" + "\n".join("  •  " + e for e in c["effects"]), font=font(12),
                             text_color=MUTED, anchor="w", wraplength=800, justify="left").pack(fill="x", padx=14, pady=2)
                if c["danger"]:
                    b = ctk.CTkFrame(card, fg_color=RED_BG, border_width=1, border_color=RED_BORDER, corner_radius=6)
                    b.pack(fill="x", padx=14, pady=(4, 2))
                    ctk.CTkLabel(b, text="CẢNH BÁO: " + c["danger"], font=font(12), text_color="#f0b4b4", anchor="w",
                                 wraplength=770, justify="left").pack(fill="x", padx=10, pady=8)
                ctk.CTkLabel(card, text="Khi nào nên dùng: " + c["when"], font=font(12), text_color=MUTED, anchor="w",
                             wraplength=800, justify="left").pack(fill="x", padx=14, pady=(2, 12))
        return p

    def _page_faq(self):
        p = self._page()
        self._header(p, "Hướng dẫn / FAQ", "Bấm vào câu hỏi để xem hướng dẫn chi tiết: khi dùng chức năng nào thì bấm nút nào.")
        for q, a in FAQ:
            card = self._card(p)
            card.pack(fill="x", pady=3)
            body = ctk.CTkLabel(card, text=a, font=font(12), text_color=MUTED, anchor="w", justify="left", wraplength=800)
            state = {"open": False}
            head = ctk.CTkButton(card, text="+   " + q, anchor="w", height=38, font=font(13, "bold"), fg_color="transparent",
                                 hover_color=PANEL2, text_color=TEXT, corner_radius=8)

            def toggle(h=head, b=body, s=state, question=q):
                s["open"] = not s["open"]
                h.configure(text=("–   " if s["open"] else "+   ") + question)
                if s["open"]:
                    b.pack(fill="x", padx=18, pady=(0, 12))
                else:
                    b.pack_forget()
            head.configure(command=toggle)
            head.pack(fill="x", padx=4, pady=2)
        return p

    def _page_restore(self):
        p = self._page()
        self._header(p, "Khôi phục", "Hoàn tác thay đổi và kiểm tra trạng thái. Bản sao lưu gốc được giữ trong thư mục dữ liệu.")
        c = self._card(p)
        c.pack(fill="x", pady=4)
        ctk.CTkLabel(c, text="Khôi phục mặc định", font=font(15, "bold"), text_color=TEXT, anchor="w").pack(fill="x", padx=16, pady=(12, 0))
        ctk.CTkLabel(c, text=CAT["restore"]["short"], font=font(12), text_color=MUTED, anchor="w", wraplength=800
                     ).pack(fill="x", padx=16, pady=(0, 8))
        r = ctk.CTkFrame(c, fg_color="transparent")
        r.pack(fill="x", padx=16, pady=(0, 12))
        self._btn(r, "Khôi phục mặc định", self._restore, danger=True, width=170).pack(side="left")
        self._btn(r, "Chi tiết", lambda: self.ask(**self.entry_kw(CAT["restore"]), info_only=True), width=80).pack(side="left", padx=8)
        c2 = self._card(p)
        c2.pack(fill="x", pady=4)
        ctk.CTkLabel(c2, text="Kiểm tra tối ưu hóa", font=font(15, "bold"), text_color=TEXT, anchor="w").pack(fill="x", padx=16, pady=(12, 0))
        ctk.CTkLabel(c2, text=CAT["verify"]["short"] + " Chỉ đọc, không thay đổi hệ thống.", font=font(12), text_color=MUTED,
                     anchor="w").pack(fill="x", padx=16, pady=(0, 8))
        r2 = ctk.CTkFrame(c2, fg_color="transparent")
        r2.pack(fill="x", padx=16, pady=(0, 12))
        self._btn(r2, "Chạy kiểm tra", self._verify, primary=True, width=150).pack(side="left")
        self._btn(r2, "Mở thư mục dữ liệu", lambda: self._open_path(DATA_DIR), width=170).pack(side="left", padx=8)
        ctk.CTkLabel(p, text="Nếu không mở được ứng dụng: xem FAQ \"Làm sao hoàn tác mọi thay đổi?\" (PowerShell, rstrui.exe, Chế độ an toàn).",
                     font=font(12), text_color=MUTED, anchor="w", wraplength=800, justify="left").pack(fill="x", padx=4, pady=10)
        return p

    def _page_log(self):
        p = self._page(scroll=False)
        self._header(p, "Nhật ký", "Nhật ký hoạt động của các module trong phiên làm việc này.")
        self.txt_log = ctk.CTkTextbox(p, font=font(12, family="Consolas"), fg_color=PANEL, text_color=TEXT,
                                      border_width=1, border_color=BORDER)
        self.txt_log.pack(fill="both", expand=True)
        self.txt_log.configure(state="disabled")
        self._btn(p, "Mở thư mục nhật ký", lambda: self._open_path(LOG_DIR), width=170).pack(anchor="w", pady=8)
        return p

    def _page_about(self):
        p = self._page()
        self._header(p, "Liên hệ & Miễn trừ trách nhiệm", "Hỗ trợ, báo lỗi và điều khoản sử dụng.")
        c = self._card(p)
        c.pack(fill="x", pady=4)
        ctk.CTkLabel(c, text="Liên hệ Wistrs Team", font=font(15, "bold"), text_color=TEXT, anchor="w").pack(fill="x", padx=16, pady=(12, 6))
        rows = [("Website", WEBSITE, [("Mở website", lambda: webbrowser.open(WEBSITE))]),
                ("Zalo", ZALO, [("Sao chép số", lambda: self._copy(ZALO))]),
                ("TikTok", "@" + TIKTOK, [("Mở TikTok", lambda: webbrowser.open(TIKTOK_URL)),
                                          ("Sao chép tên", lambda: self._copy(TIKTOK))])]
        for label, value, btns in rows:
            r = ctk.CTkFrame(c, fg_color="transparent")
            r.pack(fill="x", padx=16, pady=3)
            ctk.CTkLabel(r, text=label, font=font(12, "bold"), text_color=MUTED, width=80, anchor="w").pack(side="left")
            ctk.CTkLabel(r, text=value, font=font(13), text_color=TEXT, anchor="w").pack(side="left", padx=6)
            for t, cmd in reversed(btns):
                self._btn(r, t, cmd, width=110).pack(side="right", padx=3)
        ctk.CTkFrame(c, height=8, fg_color="transparent").pack()
        d = ctk.CTkFrame(p, fg_color=RED_BG, border_width=1, border_color=RED_BORDER, corner_radius=8)
        d.pack(fill="x", pady=10)
        ctk.CTkLabel(d, text=DISCLAIMER, font=font(12), text_color="#f0b4b4", anchor="w", justify="left", wraplength=800
                     ).pack(fill="x", padx=16, pady=14)
        return p

    # ------------------------------------------------------------------ #
    # plumbing
    # ------------------------------------------------------------------ #
    def _pump(self) -> None:
        try:
            while True:
                fn, args = self.ui_q.get_nowait()
                try:
                    fn(*args)
                except Exception as exc:  # noqa: BLE001
                    log.debug("ui error: %s", exc)
        except queue.Empty:
            pass
        lines = []
        try:
            while True:
                lines.append(self.log_q.get_nowait())
        except queue.Empty:
            pass
        if lines:
            self.txt_log.configure(state="normal")
            self.txt_log.insert("end", "\n".join(lines) + "\n")
            self.txt_log.see("end")
            self.txt_log.configure(state="disabled")
        self.after(120, self._pump)

    def _tick(self) -> None:
        self._bar("CPU", psutil.cpu_percent(None))
        self._bar("RAM", psutil.virtual_memory().percent)
        if self.gpu_val is None:
            self.bars["GPU"][0].configure(text="GPU  N/A")
            self.bars["GPU"][1].set(0)
        else:
            self._bar("GPU", self.gpu_val)
        self.after(1000, self._tick)

    def _bar(self, key: str, val: float) -> None:
        lab, bar = self.bars[key]
        lab.configure(text=f"{key}  {val:.0f}%")
        bar.set(max(0.0, min(1.0, val / 100.0)))
        bar.configure(progress_color=RED if val >= 92 else AMBER if val >= 78 else ACCENT)

    def _gpu_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.gpu_val = hd.gpu_utilization()
            except Exception:  # noqa: BLE001
                self.gpu_val = None
            self._stop.wait(5)

    def _status(self, text: str, frac: float | None = None) -> None:
        self.lbl_status.configure(text=text)
        if frac is not None:
            self.progress.set(frac)

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.btn_smart.configure(state="disabled" if busy else "normal")

    def _copy(self, text: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text)
        self._status(f"Đã sao chép: {text}")

    def _open_path(self, path: Path) -> None:
        try:
            path.mkdir(parents=True, exist_ok=True)
            os.startfile(str(path))  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            self._status(f"Không mở được thư mục: {exc}")

    def _startup_disclaimer(self) -> None:
        flag = DATA_DIR / "disclaimer_accepted.json"
        try:
            if json.loads(flag.read_text(encoding="utf-8")).get("version") == VERSION.split(".")[0]:
                return
        except Exception:  # noqa: BLE001
            pass
        ok = self.ask(title="Miễn trừ trách nhiệm", body=DISCLAIMER, risk="high", confirm_text="Tôi đồng ý",
                      cancel_text="Thoát", require_ack=True,
                      ack_text="Tôi đã đọc, hiểu và đồng ý — tự chịu trách nhiệm khi sử dụng")
        if not ok:
            self._on_close()
            return
        try:
            flag.write_text(json.dumps({"version": VERSION.split(".")[0], "time": time.strftime("%Y-%m-%d %H:%M:%S")}),
                            encoding="utf-8")
        except OSError:
            pass

    # ------------------------------------------------------------------ #
    # hardware
    # ------------------------------------------------------------------ #
    def _initial_scan(self) -> None:
        if self.profile is None:
            self.profile = hd.detect_all(save=True)
        self.plan = load_plan() or build_plan(self.profile)
        self.ui(self._render_profile)

    def _rescan(self) -> None:
        def work():
            self.ui(self._status, "Đang quét phần cứng...", 0.3)
            self.profile = hd.detect_all(save=True)
            self.plan = build_plan(self.profile)
            self.ui(self._render_profile)
            self.ui(self._status, "Quét xong", 1.0)
        threading.Thread(target=work, daemon=True).start()

    def _render_profile(self) -> None:
        p = self.profile
        if not p:
            return
        c, g, r, s = p["cpu"], p["gpu"], p["ram"], p["storage"]
        temp = f"{c['temperature_c']} °C" if c["temperature_c"] else "n/a"
        self.cards["cpu"].configure(text=f"{c['name']}\n{c['vendor']} · {c['physical_cores']} nhân / {c['logical_cores']} luồng\n"
                                         f"Xung {c['base_clock_mhz']}–{c['boost_clock_mhz']} MHz · Nhiệt độ {temp}\n"
                                         f"Gói nguồn: {c['power_plan']}")
        shared = f" (+~{g['shared_ram_gb_estimate']} GB dùng chung)" if g["integrated"] else ""
        self.cards["gpu"].configure(text=f"{g['name']}\n{g['vendor']} · {'Tích hợp' if g['integrated'] else 'Rời'} · VRAM {g['vram_gb']} GB{shared}\n"
                                         f"Driver {g['driver_version']}\nMàn hình {g['resolution']} @ {g['refresh_rate_hz']} Hz")
        self.cards["ram"].configure(text=f"{r['total_gb']} GB {r['type']} @ {r['speed_mhz']} MHz\n{r['channel_mode']} · {r['modules']} thanh\n"
                                         f"Trống {r['available_gb']} GB · Đang dùng {r['used_percent']}%")
        self.cards["storage"].configure(text=f"Ổ hệ thống: {s['system_drive_type']}\nC: trống {s['free_gb']} GB / {s['total_gb']} GB\n"
                                             + ", ".join(f"{d['type']} {d['size_gb']} GB" for d in s["drives"][:4]))
        names = {"ultra_low": "Ultra-Low (máy yếu / iGPU)", "balanced": "Balanced (tầm trung)", "competitive": "Competitive (máy mạnh)"}
        self.lbl_tier.configure(text=f"Phân loại máy: {names.get(p['tier'], p['tier'])}")
        self.lbl_recs.configure(text="\n".join("•  " + x for x in p.get("recommendations", [])[:6]))

    def _ensure_plan(self) -> dict:
        if not self.profile:
            self.profile = hd.detect_all(save=True)
        if not self.plan:
            self.plan = build_plan(self.profile)
        return self.plan

    # ------------------------------------------------------------------ #
    # actions (every one asks Confirm / Cancel first)
    # ------------------------------------------------------------------ #
    def _smart_optimize(self) -> None:
        if self.busy:
            return
        sel = [m for m in MODULES if self.mod_vars[m["id"]].get()]
        if not sel:
            self.ask(title="Chưa chọn module", body="Hãy bật ít nhất một module trong danh sách.", info_only=True)
            return
        highs = [CAT[m["id"]] for m in sel if CAT[m["id"]]["risk"] == "high"]
        body = "Sẽ chạy lần lượt các module đã bật:\n" + "\n".join(f"•  {CAT[m['id']]['name']}  [{RISK[CAT[m['id']]['risk']][0]}]" for m in sel)
        danger = None
        if highs:
            danger = ("Bạn đã chọn module mức CAO:\n" + "\n".join(f"- {c['name']} ({c['file']})" for c in highs) +
                      "\nĐọc kỹ mục Danh sách chức năng. Dùng sai có thể gây hỏng hệ thống.")
        ok = self.ask(title="Xác nhận: Tối ưu thông minh 1 chạm", body=body, risk="high" if highs else "mid", danger=danger,
                      effects=CAT["smart"]["effects"], require_ack=bool(highs))
        if not ok:
            self._status("Đã hủy")
            return
        self._set_busy(True)

        def work():
            try:
                self.ui(self._status, "Đang quét phần cứng...", 0.05)
                self.profile = hd.detect_all(save=True)
                self.plan = build_plan(self.profile)
                self.ui(self._render_profile)

                def prog(label, i, n):
                    self.ui(self._status, f"[{i}/{n}] {label}", i / (n + 1))
                execute_plan(self.plan, selected=[m["id"] for m in sel], progress=prog)
                self.ui(self._status, "Hoàn tất. Hãy khởi động lại Windows. (Game Mode bật riêng ở tab Chế độ Game)", 1.0)
                log.info("Smart Optimize finished. Restart Windows to apply all changes.")
            except Exception as exc:  # noqa: BLE001
                log.error("Smart Optimize error: %s", exc)
                self.ui(self._status, f"Lỗi: {exc}")
            finally:
                self.ui(self._set_busy, False)
        threading.Thread(target=work, daemon=True).start()

    def _run_module(self, mid: str) -> None:
        c = CAT[mid]
        if not self.ask(**self.entry_kw(c), confirm_text="Chạy module", require_ack=c["risk"] == "high"):
            self._status("Đã hủy")
            return

        def work():
            plan = self._ensure_plan()
            self.ui(self._status, f"Đang chạy: {c['name']}...", 0.4)
            rc = run_module(mid, plan, force=True)
            self.ui(self._status, f"{c['name']}: xong (mã {rc}). Có thể cần khởi động lại.", 1.0)
        threading.Thread(target=work, daemon=True).start()

    def _toggle_game_mode(self) -> None:
        if not self.game_var.get():
            self._stop_game_mode()
            return
        effects = []
        for k in ("ramclean", "gamemon", "governor"):
            effects += [f"[{CAT[k]['name']}] {e}" for e in CAT[k]["effects"]]
        ok = self.ask(title="Xác nhận: Bật Game Mode Boost",
                      body="Bật đồng thời: Dọn RAM thời gian thực, Giám sát & tăng tốc game, Bộ điều tiết FPS. "
                           "Tắt công tắc để dừng và hoàn nguyên mọi thứ đã đổi.",
                      effects=effects, risk="high", danger=ANTICHEAT, require_ack=True, confirm_text="Bật")
        if not ok:
            self.game_var.set(False)
            self._status("Đã hủy")
            return
        self._start_game_mode()

    def _start_game_mode(self) -> None:
        plan = self.plan or {}
        rc = plan.get("ram_cleaner", {})
        self.cleaner.configure(rc.get("threshold_percent"), rc.get("cooldown_s"), rc.get("interval_s"))
        cores = plan.get("game_monitor", {}).get("exclude_cores")
        if cores is not None:
            self.monitor.exclude_cores = [x for x in cores if x < (psutil.cpu_count() or 1)]
        self.cleaner.start()
        self.monitor.start()
        if self.governor_proc is None or self.governor_proc.poll() is not None:
            self.governor_proc = spawn_script(RUNTIME_MODULES["governor"], logger=log)
        self._set_game_status()

    def _stop_game_mode(self) -> None:
        self.cleaner.stop()
        self.monitor.stop()
        if self.governor_proc and self.governor_proc.poll() is None:
            self.governor_proc.terminate()
        self.governor_proc = None
        self._set_game_status()

    def _set_game_status(self) -> None:
        if not self.monitor.running:
            self.lbl_game.configure(text="Đang tắt", text_color=MUTED)
            return
        names = self.monitor.active_names()
        self.lbl_game.configure(text=("Đang tăng tốc: " + ", ".join(names)) if names else "Đang bật · chờ game khởi chạy",
                                text_color=TEXT)

    def _toggle_framegen(self) -> None:
        if self.framegen_proc and self.framegen_proc.poll() is None:
            self._kill_tree(self.framegen_proc)
            self.framegen_proc = None
            self.btn_fg.configure(text="Bắt đầu FPS Pacer", fg_color=ACCENT, hover_color=ACCENT_H)
            self._status("Đã dừng FPS Pacer")
            return
        mult = {"Chỉ ổn định nhịp (1.0x)": "1.0", "FPS ảo ước tính 1.5x": "1.5", "FPS ảo ước tính 2.0x": "2.0"}[self.fg_mode.get()]
        if not self.ask(**self.entry_kw(CAT["framegen"]), confirm_text="Bắt đầu", require_ack=True):
            self._status("Đã hủy")
            return
        self.framegen_proc = spawn_script(RUNTIME_MODULES["framegen"], ["--multiplier", mult], logger=log)
        if self.framegen_proc:
            self.btn_fg.configure(text="Dừng FPS Pacer", fg_color=PANEL2, hover_color=BORDER)
            log.info("FPS Pacer started (x%s). Virtual FPS is an estimate; real FPS needs PresentMon.", mult)
        else:
            self.ask(title="Chưa có module", body="Không tìm thấy module FrameGen (file 15).", info_only=True)

    @staticmethod
    def _kill_tree(proc) -> None:
        """Stop a module and its children (PresentMon would otherwise keep running)."""
        try:
            parent = psutil.Process(proc.pid)
            for child in parent.children(recursive=True):
                child.kill()
            parent.kill()
        except psutil.Error:
            pass

    @staticmethod
    def _resolutions() -> list:
        """Resolutions this screen and driver actually support, largest first."""
        found = set()
        try:
            import win32api
            i = 0
            while True:
                m = win32api.EnumDisplaySettings(None, i)
                if m.PelsHeight >= 720:
                    found.add((m.PelsWidth, m.PelsHeight))
                i += 1
        except Exception:  # noqa: BLE001  (raised after the last mode)
            pass
        return [f"{w}x{h}" for w, h in sorted(found, reverse=True)]

    def _set_resolution(self, choice: str) -> None:
        value = {"Tự động": "", "Không đổi": "off"}.get(choice, choice)
        try:
            ensure_dirs()
            (DATA_DIR / "resolution.txt").write_text(value, encoding="utf-8")
        except OSError as exc:
            log.warning("Cannot save resolution: %s", exc)
            return
        if self.monitor.active:                       # a game is running: apply now
            self.monitor._display(False)
            self.monitor._display(True)
        self._status(f"Độ phân giải khi chơi game: {choice}")

    def _restore(self) -> None:
        if not self.ask(**self.entry_kw(CAT["restore"]), confirm_text="Khôi phục"):
            self._status("Đã hủy")
            return

        def work():
            self.ui(self._stop_game_mode)
            if self.framegen_proc and self.framegen_proc.poll() is None:
                self._kill_tree(self.framegen_proc)
            self.ui(self._status, "Đang khôi phục mặc định...", 0.5)
            rc, out = run_script(RUNTIME_MODULES["restore"], logger=log)
            import ctypes
            ctypes.windll.user32.ChangeDisplaySettingsW(None, 0)
            self.ui(self._status, "Khôi phục xong. Hãy khởi động lại Windows." if rc == 0 else f"Khôi phục kết thúc (mã {rc})", 1.0)
        threading.Thread(target=work, daemon=True).start()

    def _verify(self) -> None:
        def work():
            self.ui(self._status, "Đang kiểm tra...", 0.4)
            rc, out = run_script(RUNTIME_MODULES["verify"], logger=log)
            for line in (out or "").splitlines()[-14:]:
                log.info("  %s", line)
            self.ui(self._status, "Kiểm tra xong - xem tab Nhật ký", 1.0)
            self.ui(self.show, "log")
        threading.Thread(target=work, daemon=True).start()

    def _on_close(self) -> None:
        self._stop.set()
        try:
            self.monitor.stop()
            self.cleaner.stop()
            for proc in (self.framegen_proc, self.governor_proc):
                if proc and proc.poll() is None:
                    self._kill_tree(proc)
        finally:
            self.destroy()


def main() -> None:
    banner("Main Launcher")
    App().mainloop()


if __name__ == "__main__":
    main()
