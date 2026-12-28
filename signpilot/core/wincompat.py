"""跨平台 ctypes Windows 兼容层：在 Linux/macOS 上导入 Windows 相关模块不会因 wintypes/WINFUNCTYPE 缺失而失败。"""
import ctypes
import os

if os.name == "nt":
    from ctypes import wintypes  # type: ignore
    WINFUNCTYPE = ctypes.WINFUNCTYPE  # type: ignore
else:
    class _Point(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    class _Msg(ctypes.Structure):
        _fields_ = [
            ("hwnd", ctypes.c_void_p),
            ("message", ctypes.c_uint),
            ("wParam", ctypes.c_size_t),
            ("lParam", ctypes.c_ssize_t),
            ("time", ctypes.c_ulong),
            ("pt", _Point),
        ]

    class _WinTypes:
        DWORD = ctypes.c_ulong
        WORD = ctypes.c_ushort
        UINT = ctypes.c_uint
        WPARAM = ctypes.c_size_t
        LPARAM = ctypes.c_ssize_t
        LRESULT = ctypes.c_ssize_t
        BOOL = ctypes.c_int
        ATOM = ctypes.c_ushort
        WCHAR = ctypes.c_wchar
        HWND = ctypes.c_void_p
        HMENU = ctypes.c_void_p
        HINSTANCE = ctypes.c_void_p
        HICON = ctypes.c_void_p
        HANDLE = ctypes.c_void_p
        HBRUSH = ctypes.c_void_p
        HDC = ctypes.c_void_p
        HFONT = ctypes.c_void_p
        HGDIOBJ = ctypes.c_void_p
        LPCWSTR = ctypes.c_wchar_p
        LPVOID = ctypes.c_void_p
        POINT = _Point
        MSG = _Msg

    wintypes = _WinTypes()  # type: ignore
    WINFUNCTYPE = ctypes.CFUNCTYPE  # type: ignore
