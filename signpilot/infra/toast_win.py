"""纯 ctypes 自绘右下角置顶提醒弹窗：不依赖 Windows 通知中心、AppUserModelID 或专注助手，保证可见。

特性：
- 无边框置顶（WS_EX_TOPMOST）+ 不进任务栏和 Alt+Tab（WS_EX_TOOLWINDOW）；
- 默认 8 秒自动关闭，点击窗口任意处立即关闭，多条通知纵向错开；
- 零第三方依赖、零外部进程，毫秒级弹出。
"""
import ctypes
import os
import threading

from ..core.wincompat import WINFUNCTYPE, wintypes

WS_POPUP = 0x80000000
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WM_DESTROY = 0x0002
WM_TIMER = 0x0113
WM_LBUTTONDOWN = 0x0201
WM_CTLCOLORSTATIC = 0x0138
WM_ERASEBKGND = 0x0014
SS_LEFT = 0x0000
SS_LEFTNOWORDWRAP = 0x000C

WNDPROC = WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

_u32 = ctypes.windll.user32 if os.name == "nt" else None
_g32 = ctypes.windll.gdi32 if os.name == "nt" else None
_k32 = ctypes.windll.kernel32 if os.name == "nt" else None


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", ctypes.c_void_p), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HANDLE),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HANDLE),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]


if _u32 is not None:
    _u32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _u32.DefWindowProcW.restype = ctypes.c_ssize_t
    _u32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p]
    _u32.CreateWindowExW.restype = wintypes.HWND
    _u32.RegisterClassW.argtypes = [ctypes.POINTER(_WNDCLASSW)]
    _u32.RegisterClassW.restype = wintypes.ATOM
    _u32.PostQuitMessage.argtypes = [ctypes.c_int]
    _u32.PostQuitMessage.restype = None
    _u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _u32.ShowWindow.restype = wintypes.BOOL
    _u32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    _u32.SetWindowPos.restype = wintypes.BOOL
    _u32.UpdateWindow.argtypes = [wintypes.HWND]
    _u32.UpdateWindow.restype = wintypes.BOOL
    _u32.DestroyWindow.argtypes = [wintypes.HWND]
    _u32.DestroyWindow.restype = wintypes.BOOL
    _u32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
    _u32.SetTimer.restype = ctypes.c_size_t
    _u32.GetMessageW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.UINT]
    _u32.GetMessageW.restype = ctypes.c_int
    _u32.TranslateMessage.argtypes = [ctypes.c_void_p]
    _u32.TranslateMessage.restype = wintypes.BOOL
    _u32.DispatchMessageW.argtypes = [ctypes.c_void_p]
    _u32.DispatchMessageW.restype = ctypes.c_ssize_t
    _u32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _u32.SendMessageW.restype = ctypes.c_ssize_t
    _u32.GetSystemMetrics.argtypes = [ctypes.c_int]
    _u32.GetSystemMetrics.restype = ctypes.c_int
    _u32.FillRect.argtypes = [wintypes.HDC, ctypes.POINTER(_RECT), wintypes.HBRUSH]
    _u32.FillRect.restype = ctypes.c_int
    _g32.CreateSolidBrush.argtypes = [wintypes.DWORD]
    _g32.CreateSolidBrush.restype = wintypes.HBRUSH
    _g32.CreateFontW.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR]
    _g32.CreateFontW.restype = wintypes.HFONT
    _g32.SetTextColor.argtypes = [wintypes.HDC, wintypes.DWORD]
    _g32.SetTextColor.restype = wintypes.DWORD
    _g32.SetBkColor.argtypes = [wintypes.HDC, wintypes.DWORD]
    _g32.SetBkColor.restype = wintypes.DWORD
    _g32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _g32.DeleteObject.restype = wintypes.BOOL


_lock = threading.Lock()
_active_count = 0


def show_desktop_popup(title: str, body: str, duration_ms: int = 9000, ok: bool = True) -> bool:
    if _u32 is None:
        return False
    t = threading.Thread(target=_win_thread, args=(title, body, duration_ms, ok), daemon=True)
    t.start()
    return True


def _win_thread(title: str, body: str, duration_ms: int, ok: bool):
    global _active_count
    with _lock:
        slot = _active_count % 4
        _active_count += 1

    W, H = 380, 126
    # BGR 颜色：成功淡绿白底+深绿标题；失败淡红白底+深红标题
    bg_c = 0x00F3FDF1 if ok else 0x00F2F2FF
    title_c = 0x0040981A if ok else 0x002626DC
    body_c = 0x00252525
    bar_c = 0x004AB823 if ok else 0x004040E0

    bg_brush = _g32.CreateSolidBrush(bg_c)
    bar_brush = _g32.CreateSolidBrush(bar_c)
    font_title = _g32.CreateFontW(-17, 0, 0, 0, 600, 0, 0, 0, 1, 0, 0, 0, 0, "Microsoft YaHei")
    font_body = _g32.CreateFontW(-14, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 0, 0, "Microsoft YaHei")
    lbl_handles = {}

    def wndproc(hwnd, msg, wparam, lparam):
        if msg == WM_TIMER:
            # 定时器 2 是每秒重申置顶；1 是到期关闭
            if wparam == 2:
                _u32.SetWindowPos(hwnd, wintypes.HWND(-1).value, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # NOMOVE|NOSIZE|NOACTIVATE
            else:
                _u32.DestroyWindow(hwnd)
            return 0
        if msg == WM_LBUTTONDOWN:
            _u32.DestroyWindow(hwnd)
            return 0
        if msg == WM_ERASEBKGND:
            rc = _RECT(0, 0, W, H)
            _u32.FillRect(wparam, ctypes.byref(rc), bg_brush)
            rc_l = _RECT(0, 0, 6, H)
            _u32.FillRect(wparam, ctypes.byref(rc_l), bar_brush)
            return 1
        if msg == WM_CTLCOLORSTATIC:
            hdc = wparam
            if hwnd in lbl_handles and lparam == lbl_handles[hwnd].get("t"):
                _g32.SetTextColor(hdc, title_c)
            else:
                _g32.SetTextColor(hdc, body_c)
            _g32.SetBkColor(hdc, bg_c)
            return int(bg_brush)
        if msg == WM_DESTROY:
            global _active_count
            with _lock:
                _active_count = max(0, _active_count - 1)
            lbl_handles.pop(hwnd, None)
            _u32.PostQuitMessage(0)
            return 0
        return _u32.DefWindowProcW(hwnd, msg, wparam, lparam)

    proc = WNDPROC(wndproc)
    wc = _WNDCLASSW()
    wc.lpfnWndProc = ctypes.cast(proc, ctypes.c_void_p)
    wc.hInstance = _k32.GetModuleHandleW(None)
    wc.lpszClassName = "SignPilotToastPopupClass"
    wc.hbrBackground = bg_brush
    _u32.RegisterClassW(ctypes.byref(wc))

    scr_w = _u32.GetSystemMetrics(0)
    scr_h = _u32.GetSystemMetrics(1)
    x = max(0, scr_w - W - 20)
    y = max(0, scr_h - H - 68 - slot * (H + 10))

    hwnd = _u32.CreateWindowExW(WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, wc.lpszClassName, "SignPilot 提醒",
                                WS_POPUP, x, y, W, H, None, None, wc.hInstance, None)
    if not hwnd:
        with _lock:
            _active_count = max(0, _active_count - 1)
        return

    lbl_t = _u32.CreateWindowExW(0, "Static", str(title)[:80], WS_CHILD | WS_VISIBLE | SS_LEFTNOWORDWRAP,
                                 20, 12, W - 32, 26, hwnd, None, wc.hInstance, None)
    lbl_b = _u32.CreateWindowExW(0, "Static", str(body).replace("\n", "  ")[:220], WS_CHILD | WS_VISIBLE | SS_LEFT,
                                 20, 44, W - 32, 72, hwnd, None, wc.hInstance, None)
    lbl_handles[hwnd] = {"t": lbl_t, "b": lbl_b}
    for lbl, fnt in ((lbl_t, font_title), (lbl_b, font_body)):
        if lbl:
            _u32.SendMessageW(lbl, 0x0030, fnt, 1)  # WM_SETFONT

    _u32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE：显示但不抢焦点
    _u32.SetWindowPos(hwnd, wintypes.HWND(-1).value, x, y, W, H, 0x0040)  # HWND_TOPMOST | SWP_SHOWWINDOW
    _u32.UpdateWindow(hwnd)
    _u32.SetTimer(hwnd, 1, duration_ms, None)
    _u32.SetTimer(hwnd, 2, 1000, None)

    msg = (ctypes.c_byte * 48)()
    while _u32.GetMessageW(msg, None, 0, 0) > 0:
        _u32.TranslateMessage(msg)
        _u32.DispatchMessageW(msg)
    for g in (font_title, font_body, bg_brush, bar_brush):
        try:
            _g32.DeleteObject(g)
        except Exception:
            pass
