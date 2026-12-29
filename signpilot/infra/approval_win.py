"""Modeless Windows approval prompt. Only the owning desktop process knows the digits."""
import ctypes
from ctypes import wintypes as wt
import os
import struct

from .native_dialog import prompt_position

TITLE = "SignPilot · 领取验证码"
CODE_ID, NOTE_ID, SCOPE_ID = 102, 103, 104
WM_CLOSE, WM_COMMAND, WM_SETFONT = 0x0010, 0x0111, 0x0030
IDOK, IDCANCEL = 1, 2


class MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("monitor", wt.RECT), ("work", wt.RECT), ("flags", wt.DWORD)]


def _template():
    """Standard DLGTEMPLATE in dialog units, with no user data or verification code."""
    def label(value):
        return (value + "\0").encode("utf-16-le")

    # System class ordinals. The read-only field scrolls even for long lists of scopes.
    button, edit, static = 0x80, 0x81, 0x82
    items = [
        (static, 101, 8, 10, 204, 14, 0x201, "请在 SignPilot 中输入验证码"),
        (static, CODE_ID, 8, 23, 204, 29, 0x201, ""),
        (static, NOTE_ID, 8, 53, 204, 14, 0x201, ""),
        (edit, SCOPE_ID, 12, 73, 196, 44, 0x00210844, ""),  # multiline, read-only, vertical scroll
        (button, IDCANCEL, 70, 125, 80, 19, 0x10000, "关闭提示"),
    ]
    # WS_POPUP | WS_CAPTION | WS_SYSMENU | DS_SETFONT | DS_MODALFRAME.
    # Create as a topmost window from the start, independent of foreground activation.
    data = bytearray(struct.pack("<LLHhhhhHH", 0x80C800C0, 0x40008, len(items), 0, 0, 220, 154, 0, 0))
    data += label(TITLE) + struct.pack("<H", 9) + label("Microsoft YaHei UI")
    for kind, cid, x, y, width, height, style, text in items:
        data += bytes((-len(data)) % 4)  # Each DLGITEMTEMPLATE begins at a DWORD boundary.
        data += struct.pack("<LLhhhhHHH", 0x50000000 | style, 0, x, y, width, height, cid, 0xFFFF, kind)
        data += label(text) + b"\0\0"
    return bytes(data)


class WindowsDisplay:
    def __init__(self):
        self.hwnd = self.owner = None
        self.user = u = ctypes.WinDLL("user32")
        self.gdi = g = ctypes.WinDLL("gdi32")
        self.dlg_proc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        u.CreateDialogIndirectParamW.argtypes = [wt.HINSTANCE, ctypes.c_void_p, wt.HWND, self.dlg_proc, wt.LPARAM]
        u.CreateDialogIndirectParamW.restype = wt.HWND
        u.DestroyWindow.argtypes = [wt.HWND]
        u.PostQuitMessage.argtypes = [ctypes.c_int]
        u.PostQuitMessage.restype = None
        u.IsWindow.argtypes = [wt.HWND]
        u.IsWindowVisible.argtypes = [wt.HWND]
        u.IsIconic.argtypes = [wt.HWND]
        u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
        u.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
        u.GetForegroundWindow.restype = wt.HWND
        u.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
        u.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
        u.MonitorFromWindow.restype = wt.HANDLE
        u.GetMonitorInfoW.argtypes = [wt.HANDLE, ctypes.POINTER(MonitorInfo)]
        u.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, wt.UINT]
        u.WindowFromPoint.argtypes = [wt.POINT]
        u.WindowFromPoint.restype = wt.HWND
        u.GetAncestor.argtypes = [wt.HWND, wt.UINT]
        u.GetAncestor.restype = wt.HWND
        u.IsDialogMessageW.argtypes = [wt.HWND, ctypes.POINTER(wt.MSG)]
        u.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
        u.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
        u.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
        u.DispatchMessageW.restype = ctypes.c_ssize_t
        u.GetDlgItem.argtypes = [wt.HWND, ctypes.c_int]
        u.GetDlgItem.restype = wt.HWND
        u.SetDlgItemTextW.argtypes = [wt.HWND, ctypes.c_int, wt.LPCWSTR]
        u.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        u.SendMessageW.restype = ctypes.c_ssize_t
        u.PostMessageW.argtypes = u.SendMessageW.argtypes
        g.CreateFontW.argtypes = [ctypes.c_int] * 5 + [wt.DWORD] * 8 + [wt.LPCWSTR]
        g.CreateFontW.restype = wt.HFONT
        g.DeleteObject.argtypes = [wt.HGDIOBJ]
        self.foreground = u.GetForegroundWindow()
        self.monitor = u.MonitorFromWindow(self.foreground, 1)  # DEFAULTTOPRIMARY

    def bind_owner(self, app_pid):
        """Only the dedicated app-mode browser may own this non-modal dialog."""
        if not app_pid:
            return
        u = self.user

        def matches(hwnd):
            pid = wt.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value != app_pid or not u.IsWindowVisible(hwnd) or u.IsIconic(hwnd):
                return False
            name = ctypes.create_unicode_buffer(48)
            u.GetClassNameW(hwnd, name, len(name))
            return name.value == "Chrome_WidgetWin_1"

        if self.foreground and matches(self.foreground):
            self.owner = self.foreground
            return

        @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        def visit(hwnd, _):
            if matches(hwnd):
                self.owner = hwnd
                return False
            return True

        u.EnumWindows(visit, 0)
        if self.owner:
            self.monitor = u.MonitorFromWindow(self.owner, 1)

    def show(self, code, details, ttl):
        u = self.user

        @self.dlg_proc
        def proc(hwnd, msg, wp, lp):
            if msg == WM_CLOSE or (msg == WM_COMMAND and (wp & 0xFFFF) in (IDOK, IDCANCEL)):
                u.DestroyWindow(hwnd)
                return 1
            if msg == 0x0002:  # WM_DESTROY also fires when the browser owner closes.
                u.PostQuitMessage(0)
            return 0

        data = ctypes.create_string_buffer(_template())
        handle = u.CreateDialogIndirectParamW(None, data, self.owner, proc, 0)
        if not handle:
            return False
        font = None
        try:
            code_label = u.GetDlgItem(handle, CODE_ID)
            rect = wt.RECT()
            if not code_label or not u.GetWindowRect(code_label, ctypes.byref(rect)):
                return False
            size = max(18, (rect.bottom - rect.top) * 2 // 3)
            font = self.gdi.CreateFontW(-size, 0, 0, 0, 600, 0, 0, 0, 1, 0, 0, 5, 0, "Consolas")
            if font:
                u.SendMessageW(code_label, WM_SETFONT, font, 1)
            values = ((CODE_ID, code[:3] + " " + code[3:]), (NOTE_ID, f"{int(ttl)} 秒内有效，请勿转发"),
                      (SCOPE_ID, details.replace("\n", "\r\n")))
            for cid, value in values:
                if not u.SetDlgItemTextW(handle, cid, value):
                    return False
            info = MonitorInfo()
            info.size = ctypes.sizeof(info)
            if not u.GetMonitorInfoW(self.monitor, ctypes.byref(info)) or not u.GetWindowRect(handle, ctypes.byref(rect)):
                return False
            area = info.work
            x, y = prompt_position((area.left, area.top, area.right, area.bottom),
                                   rect.right - rect.left, rect.bottom - rect.top)
            # HWND_TOPMOST, SWP_SHOWWINDOW | SWP_NOACTIVATE | SWP_NOSIZE.
            if not u.SetWindowPos(handle, -1, x, y, 0, 0, 0x0051):
                return False
            self.hwnd = handle
            msg = wt.MSG()
            while u.IsWindow(handle) and u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if not u.IsDialogMessageW(handle, ctypes.byref(msg)):
                    u.TranslateMessage(ctypes.byref(msg))
                    u.DispatchMessageW(ctypes.byref(msg))
            return True
        finally:
            self.hwnd = None
            if u.IsWindow(handle):
                u.DestroyWindow(handle)
            if font:
                self.gdi.DeleteObject(font)

    def _find(self, thread_id):
        hwnd = self.hwnd
        pid = wt.DWORD()
        if (hwnd and self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)) == thread_id
                and pid.value == os.getpid()):
            return hwnd

    def visible(self, thread_id):
        hwnd = self._find(thread_id)
        if not hwnd or not self.user.IsWindowVisible(hwnd) or self.user.IsIconic(hwnd):
            return False
        # Check the actual digits' position without reading their text or taking a screenshot.
        rect = wt.RECT()
        label = self.user.GetDlgItem(hwnd, CODE_ID)
        if not label or not self.user.GetWindowRect(label, ctypes.byref(rect)):
            return False
        point = wt.POINT((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2)
        top = self.user.WindowFromPoint(point)
        return bool(top and self.user.GetAncestor(top, 2) == hwnd)  # GA_ROOT

    def close(self, thread_id):
        hwnd = self._find(thread_id)
        if hwnd:
            self.user.PostMessageW(hwnd, WM_CLOSE, 0, 0)
