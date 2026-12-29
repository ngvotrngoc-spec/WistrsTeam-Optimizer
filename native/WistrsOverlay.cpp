// Wistrs overlay: real FPS (Windows ETW), 1% low, frame time, CPU, RAM. F9 hide/show, F10 quit.
#define NOMINMAX
#include <windows.h>
#include <evntrace.h>
#include <evntcons.h>
#include <cstddef>
#include <map>
#include <cstdlib>
#include <algorithm>
#include <atomic>
#include <cstdio>
#include <deque>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

struct Frame { ULONGLONG t; DWORD pid; double ms; };
static std::deque<Frame> g_frames;
static std::mutex g_lock;
static std::atomic<bool> g_alive{false};
static std::wstring g_text = L"Starting...";

// Frame events come straight from Windows (ETW), no external tool needed. Requires Administrator.
static const GUID DXGI_ID = {0xCA11C036, 0x0102, 0x4A2D, {0xA6, 0xAD, 0xF0, 0x3C, 0xFE, 0xD5, 0xD3, 0xC9}};
static const GUID D3D9_ID = {0x783ACA0A, 0x790E, 0x4D7F, {0x84, 0x51, 0xAA, 0x85, 0x05, 0x11, 0xC6, 0xB9}};
static wchar_t SESSION[] = L"WistrsFps";
static TRACEHANDLE g_session;
struct Props { EVENT_TRACE_PROPERTIES p; wchar_t name[64]; };

static void Fill(Props& x) {
    ZeroMemory(&x, sizeof x);
    x.p.Wnode.BufferSize = sizeof x; x.p.Wnode.Flags = WNODE_FLAG_TRACED_GUID;
    x.p.LogFileMode = EVENT_TRACE_REAL_TIME_MODE; x.p.LoggerNameOffset = offsetof(Props, name);
    x.p.FlushTimer = 1;
}
static void StopEtw() { Props x; Fill(x); ControlTraceW(0, SESSION, &x.p, EVENT_TRACE_CONTROL_STOP); }

static void WINAPI OnEvent(PEVENT_RECORD e) {
    const USHORT id = e->EventHeader.EventDescriptor.Id;
    const bool dxgi = IsEqualGUID(e->EventHeader.ProviderId, DXGI_ID) && (id == 42 || id == 55);
    const bool d3d9 = IsEqualGUID(e->EventHeader.ProviderId, D3D9_ID) && id == 1;
    if (!dxgi && !d3d9) return;
    static std::map<DWORD, LONGLONG> last;           // used by the trace thread only
    DWORD pid = e->EventHeader.ProcessId; LONGLONG now = e->EventHeader.TimeStamp.QuadPart;
    auto it = last.find(pid);
    double ms = it == last.end() ? 0 : (now - it->second) / 10000.0;
    last[pid] = now;
    if (ms > 0.1 && ms < 2000) {
        std::lock_guard<std::mutex> l(g_lock);
        g_frames.push_back({GetTickCount64(), pid, ms});
        while (!g_frames.empty() && GetTickCount64() - g_frames.front().t > 5000) g_frames.pop_front();
    }
}

static bool StartEtw() {
    StopEtw();                                        // clear a session left by a crash
    Props x; Fill(x);
    if (StartTraceW(&g_session, SESSION, &x.p) != ERROR_SUCCESS) return false;
    for (const GUID* g : {&DXGI_ID, &D3D9_ID})
        EnableTraceEx2(g_session, g, EVENT_CONTROL_CODE_ENABLE_PROVIDER, TRACE_LEVEL_INFORMATION, 0, 0, 0, nullptr);
    EVENT_TRACE_LOGFILEW log{};
    log.LoggerName = SESSION;
    log.ProcessTraceMode = PROCESS_TRACE_MODE_REAL_TIME | PROCESS_TRACE_MODE_EVENT_RECORD;
    log.EventRecordCallback = OnEvent;
    TRACEHANDLE t = OpenTraceW(&log);
    if (t == (TRACEHANDLE)INVALID_HANDLE_VALUE) { StopEtw(); return false; }
    g_alive = true;
    std::thread([t]() mutable { ProcessTrace(&t, 1, nullptr, nullptr); CloseTrace(t); g_alive = false; }).detach();
    return true;
}

static ULONGLONG Ft(const FILETIME& f) { return ((ULONGLONG)f.dwHighDateTime << 32) | f.dwLowDateTime; }

static void Update() {
    static ULONGLONG pi = 0, pk = 0, pu = 0;
    FILETIME i, k, u; GetSystemTimes(&i, &k, &u);
    ULONGLONG total = (Ft(k) - pk) + (Ft(u) - pu);
    double cpu = total ? 100.0 * (total - (Ft(i) - pi)) / total : 0;
    pi = Ft(i); pk = Ft(k); pu = Ft(u);
    MEMORYSTATUSEX m{}; m.dwLength = sizeof m; GlobalMemoryStatusEx(&m);

    DWORD pid = 0; GetWindowThreadProcessId(GetForegroundWindow(), &pid);
    std::vector<double> v;
    { std::lock_guard<std::mutex> l(g_lock);
      for (auto& f : g_frames) if (f.pid == pid && GetTickCount64() - f.t <= 2000) v.push_back(f.ms); }

    wchar_t s[256];
    if (!g_alive)
        swprintf(s, 256, L"FPS: N/A (no frame events)");
    else if (v.size() < 8)
        swprintf(s, 256, L"FPS: waiting for game...");
    else {
        double sum = 0; for (double x : v) sum += x;
        std::sort(v.begin(), v.end());
        size_t worst = std::max<size_t>(1, v.size() / 100); double ws = 0;
        for (size_t j = v.size() - worst; j < v.size(); j++) ws += v[j];
        swprintf(s, 256, L"FPS %.0f   1%% low %.0f   %.1f ms", 1000.0 * v.size() / sum, 1000.0 * worst / ws, sum / v.size());
    }
    wchar_t all[384];
    swprintf(all, 384, L"%ls\nCPU %.0f%%   RAM %lu%%\nF9 hide   F10 quit", s, cpu, m.dwMemoryLoad);
    g_text = all;
}

static LRESULT CALLBACK Proc(HWND h, UINT msg, WPARAM w, LPARAM l) {
    switch (msg) {
    case WM_TIMER: Update(); InvalidateRect(h, nullptr, TRUE);
        SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE); return 0;
    case WM_HOTKEY:
        if (w == 1) ShowWindow(h, IsWindowVisible(h) ? SW_HIDE : SW_SHOWNOACTIVATE); else DestroyWindow(h);
        return 0;
    case WM_PAINT: {
        PAINTSTRUCT ps; HDC dc = BeginPaint(h, &ps); RECT r; GetClientRect(h, &r);
        r.left += 10; r.top += 8;
        SetBkMode(dc, TRANSPARENT); SetTextColor(dc, RGB(60, 230, 120));
        HFONT f = CreateFontW(18, 0, 0, 0, FW_BOLD, 0, 0, 0, DEFAULT_CHARSET, 0, 0, CLEARTYPE_QUALITY, FIXED_PITCH, L"Consolas");
        HGDIOBJ old = SelectObject(dc, f);
        DrawTextW(dc, g_text.c_str(), -1, &r, DT_LEFT | DT_NOPREFIX);
        SelectObject(dc, old); DeleteObject(f); EndPaint(h, &ps); return 0;
    }
    case WM_DESTROY: PostQuitMessage(0); return 0;
    }
    return DefWindowProcW(h, msg, w, l);
}

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE, PWSTR, int) {
    if (!StartEtw()) MessageBoxW(nullptr, L"Cannot read frame events. Run as Administrator.", L"Wistrs Overlay", MB_ICONWARNING);

    WNDCLASSW wc{}; wc.lpfnWndProc = Proc; wc.hInstance = inst; wc.lpszClassName = L"WistrsOverlay";
    wc.hbrBackground = CreateSolidBrush(RGB(11, 15, 23));
    RegisterClassW(&wc);
    HWND h = CreateWindowExW(WS_EX_TOPMOST | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
        wc.lpszClassName, L"Wistrs Overlay", WS_POPUP, 20, 20, 330, 76, nullptr, nullptr, inst, nullptr);
    SetLayeredWindowAttributes(h, 0, 215, LWA_ALPHA);
    ShowWindow(h, SW_SHOWNOACTIVATE);
    RegisterHotKey(h, 1, 0, VK_F9); RegisterHotKey(h, 2, 0, VK_F10);
    SetTimer(h, 1, 500, nullptr);
    MSG msg; while (GetMessageW(&msg, nullptr, 0, 0) > 0) { TranslateMessage(&msg); DispatchMessageW(&msg); }
    StopEtw();
    return 0;
}
