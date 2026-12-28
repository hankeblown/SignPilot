"""纯 ctypes Windows 系统托盘图标（无第三方依赖）：支持左键双击打开主界面，右键菜单（立即领取/打开界面/退出）。"""
import ctypes
import os
import threading

from ..core.wincompat import WINFUNCTYPE, wintypes

WM_APP = 0x8000
WM_TRAY = WM_APP + 42
WM_RBUTTONUP = 0x0205
WM_LBUTTONUP = 0x0201
WM_LBUTTONDBLCLK = 0x0203
WM_COMMAND = 0x0111
WM_DESTROY = 0x0002
WM_NULL = 0x0000

NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
NIF_INFO, NIF_REALTIME = 0x10, 0x40
NIIF_RESPECT_QUIET_TIME = 0x80
MF_STRING, MF_SEPARATOR = 0x0000, 0x0800
TPM_RIGHTBUTTON, TPM_BOTTOMALIGN, TPM_LEFTALIGN = 0x0002, 0x0020, 0x0000

ID_CLAIM, ID_OPEN, ID_EXIT = 1001, 1002, 1003

_user32 = None


def _setup_prototypes():
    """显式声明 Win32 64 位参数与返回类型，避免默认 32 位 c_int 截断导致指针溢出。"""
    global _user32
    if os.name != "nt":
        return
    # toast_win defines its own WNDCLASSW. Keep its ctypes signatures separate.
    _user32 = ctypes.WinDLL("user32")
    LRESULT = ctypes.c_ssize_t
    _user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.DefWindowProcW.restype = LRESULT
    _user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.PostMessageW.restype = wintypes.BOOL
    _user32.PostQuitMessage.argtypes = [ctypes.c_int]
    _user32.PostQuitMessage.restype = None
    _user32.DestroyWindow.argtypes = [wintypes.HWND]
    _user32.DestroyWindow.restype = wintypes.BOOL
    _user32.DestroyMenu.argtypes = [wintypes.HMENU]
    _user32.DestroyMenu.restype = wintypes.BOOL
    _user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                       wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p]
    _user32.CreateWindowExW.restype = wintypes.HWND
    _user32.GetMessageW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.UINT]
    _user32.GetMessageW.restype = ctypes.c_int
    _user32.TranslateMessage.argtypes = [ctypes.c_void_p]
    _user32.TranslateMessage.restype = wintypes.BOOL
    _user32.DispatchMessageW.argtypes = [ctypes.c_void_p]
    _user32.DispatchMessageW.restype = LRESULT
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.SetForegroundWindow.restype = wintypes.BOOL
    _user32.GetCursorPos.argtypes = [ctypes.c_void_p]
    _user32.GetCursorPos.restype = wintypes.BOOL
    _user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    _user32.RegisterWindowMessageW.restype = wintypes.UINT
    _user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    _user32.LoadIconW.restype = wintypes.HICON
    _user32.RegisterClassW.argtypes = [ctypes.c_void_p]
    _user32.RegisterClassW.restype = wintypes.ATOM
    _user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    _user32.UnregisterClassW.restype = wintypes.BOOL
    _user32.DestroyIcon.argtypes = [wintypes.HICON]
    _user32.DestroyIcon.restype = wintypes.BOOL


_setup_prototypes()


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HANDLE),
        ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT), ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD), ("guidItem", _GUID), ("hBalloonIcon", wintypes.HANDLE),
    ]


WNDPROC = WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


def _balloon_text(text, limit):
    # Windows counts UTF-16 units. A single emoji may occupy two WCHARs.
    return text[:limit].encode("utf-16-le")[:limit * 2].decode("utf-16-le", "ignore")


class TrayIcon:
    def __init__(self, tooltip: str, on_claim, on_open, on_exit, icon_path: str = ""):
        self.tooltip = tooltip
        self.on_claim = on_claim
        self.on_open = on_open
        self.on_exit = on_exit
        self.icon_path = icon_path
        self.hwnd = None
        self.hicon = None
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._wndproc = None  # 保持引用防 GC
        self._thread = None

    def start(self):
        if ctypes is None:
            return
        try:
            import sys
            if sys.platform != "win32":
                return
        except Exception:
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="SignPilotTray")
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self.hwnd and _user32:
            _user32.PostMessageW(self.hwnd, 0x0010, 0, 0)  # WM_CLOSE

    def notify_refresh(self, title: str, text: str) -> bool:
        """Use only the native notification channel. Never force a topmost popup."""
        return self.notify_balloon(title, text, refresh=True)

    def notify_balloon(self, title: str, text: str, *, refresh=False):
        """通过托盘气泡发通知（系统原生右下角气泡，无需窗口）。"""
        if not self.hwnd or self._stop.is_set():
            return False
        try:
            shell32 = ctypes.windll.shell32
            info = NOTIFYICONDATAW()
            info.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            info.hWnd = self.hwnd
            info.uID = 1
            info.uFlags = NIF_INFO
            if refresh:
                info.uFlags |= NIF_REALTIME
                info.dwInfoFlags = NIIF_RESPECT_QUIET_TIME
            info.hIcon = self.hicon
            info.szInfo = _balloon_text(text, 250)
            info.szInfoTitle = _balloon_text(title, 60)
            return bool(shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(info)))
        except Exception:
            return False

    def _run(self):
        shell32 = ctypes.windll.shell32
        k32 = ctypes.WinDLL("kernel32")
        k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        k32.GetModuleHandleW.restype = wintypes.HINSTANCE
        taskbar_created = _user32.RegisterWindowMessageW("TaskbarCreated")

        def handle_msg(hwnd, msg, wparam, lparam):
            if taskbar_created and msg == taskbar_created:
                if self.hwnd and self.hicon and not self._stop.is_set():
                    self._add_icon(shell32)
                return 0
            if msg == WM_TRAY:
                ev = lparam & 0xFFFF
                if ev in (WM_RBUTTONUP, WM_LBUTTONUP):
                    # 左键单击/右键单击都弹菜单，避免用户不知道怎么操作
                    self._show_menu(hwnd, shell32)
                elif ev == WM_LBUTTONDBLCLK:
                    threading.Thread(target=self.on_open, daemon=True).start()
            elif msg == WM_COMMAND:
                cid = wparam & 0xFFFF
                if cid == ID_CLAIM:
                    threading.Thread(target=self.on_claim, daemon=True).start()
                elif cid == ID_OPEN:
                    threading.Thread(target=self.on_open, daemon=True).start()
                elif cid == ID_EXIT:
                    self.stop()
                    threading.Thread(target=self.on_exit, daemon=True).start()
            elif msg == WM_DESTROY:
                self._remove_icon(shell32)
                self.hwnd = None
                _user32.PostQuitMessage(0)
                return 0
            return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc = WNDPROC(handle_msg)

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", ctypes.c_void_p), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HANDLE),
                        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HANDLE),
                        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]

        wc = WNDCLASSW()
        wc.lpfnWndProc = ctypes.cast(self._wndproc, ctypes.c_void_p)
        wc.hInstance = k32.GetModuleHandleW(None)
        wc.lpszClassName = "SignPilotTrayWindowClass"
        if not _user32.RegisterClassW(ctypes.byref(wc)):
            return
        hwnd = _user32.CreateWindowExW(0, wc.lpszClassName, "SignPilotTray", 0, 0, 0, 0, 0,
                                      None, None, wc.hInstance, None)
        if not hwnd:
            _user32.UnregisterClassW(wc.lpszClassName, wc.hInstance)
            return
        self.hwnd = hwnd

        # 图标：优先程序自带图标，否则用系统默认应用图标
        hicon = None
        extracted = []
        try:
            if self.icon_path and os.path.isfile(self.icon_path):
                large = wintypes.HICON()
                small = wintypes.HICON()
                shell32.ExtractIconExW.argtypes = [wintypes.LPCWSTR, ctypes.c_int,
                                                   ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.HICON), wintypes.UINT]
                shell32.ExtractIconExW.restype = wintypes.UINT
                cnt = shell32.ExtractIconExW(self.icon_path, 0, ctypes.byref(large), ctypes.byref(small), 1)
                if cnt > 0:
                    extracted = [icon for icon in (large, small) if icon]
                    hicon = small or large
        except Exception:
            hicon = None
        if not hicon:
            hicon = _user32.LoadIconW(None, ctypes.c_void_p(32512))
        self.hicon = hicon
        try:
            self._add_icon(shell32)
            self._ready.set()
            msg = wintypes.MSG()
            while not self._stop.is_set():
                r = _user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if r <= 0:
                    break
                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if self.hwnd:
                _user32.DestroyWindow(self.hwnd)
            _user32.UnregisterClassW(wc.lpszClassName, wc.hInstance)
            for icon in extracted:
                _user32.DestroyIcon(icon)
            self.hicon = None
            self._ready.clear()

    def _add_icon(self, shell32):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = self.hicon
        nid.szTip = _balloon_text(self.tooltip, 127)
        return bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))

    def _remove_icon(self, shell32):
        if self.hwnd:
            try:
                nid = NOTIFYICONDATAW()
                nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
                nid.hWnd = self.hwnd
                nid.uID = 1
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            except Exception:
                pass

    def _show_menu(self, hwnd, shell32):
        menu = _user32.CreatePopupMenu()
        _user32.AppendMenuW(menu, MF_STRING, ID_CLAIM, "立即领一次积分")
        _user32.AppendMenuW(menu, MF_STRING, ID_OPEN, "打开主界面")
        _user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        _user32.AppendMenuW(menu, MF_STRING, ID_EXIT, "彻底退出 SignPilot")
        pt = wintypes.POINT()
        _user32.GetCursorPos(ctypes.byref(pt))
        _user32.SetForegroundWindow(hwnd)
        _user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_BOTTOMALIGN | TPM_LEFTALIGN, pt.x, pt.y, 0, hwnd, None)
        _user32.PostMessageW(hwnd, WM_NULL, 0, 0)
        _user32.DestroyMenu(menu)
