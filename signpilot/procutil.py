"""纯 ctypes 按可执行文件名与命令行关键字精确查找/结束进程（不启动任何外部进程）。"""
import ctypes
import os
from ctypes import wintypes

k32 = ctypes.windll.kernel32 if os.name == "nt" else None
if k32 is not None:
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    k32.Process32FirstW.restype = wintypes.BOOL
    k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    k32.Process32NextW.restype = wintypes.BOOL
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.TerminateProcess.restype = wintypes.BOOL
    k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                     ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    k32.ReadProcessMemory.restype = wintypes.BOOL
    ntdll = ctypes.windll.ntdll
    ntdll.NtQueryInformationProcess.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                                wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)]
    ntdll.NtQueryInformationProcess.restype = ctypes.c_long


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260)]


def find_processes_by_cmdline(exe_name: str, keyword: str) -> list:
    """返回 [(pid, cmdline)]：仅匹配指定可执行文件名（如 msedge.exe）且命令行包含 keyword 的进程。"""
    if os.name != "nt" or k32 is None:
        return []
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                     ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    k32.ReadProcessMemory.restype = wintypes.BOOL

    snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == ctypes.c_void_p(-1).value:
        return []
    out = []
    exe_low = exe_name.lower()
    kw_low = (keyword or "").lower()
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            if (pe.szExeFile or "").lower() == exe_low:
                pid = pe.th32ProcessID
                cmd = _read_cmdline(pid)
                if cmd and kw_low in cmd.lower():
                    out.append((pid, cmd))
            pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            ok = k32.Process32NextW(snap, ctypes.byref(pe))
    finally:
        k32.CloseHandle(snap)
    return out


def _rpm(h, addr: int, size: int) -> bytes:
    buf = (ctypes.c_ubyte * size)()
    read = ctypes.c_size_t(0)
    ok = k32.ReadProcessMemory(h, ctypes.c_void_p(addr), buf, size, ctypes.byref(read))
    if not ok or read.value == 0:
        return b""
    return bytes(buf[:read.value])


def _read_cmdline(pid: int) -> str:
    # PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ
    h = k32.OpenProcess(0x1000 | 0x0010, False, pid)
    if not h:
        return ""
    try:
        ntdll = ctypes.windll.ntdll
        # PROCESS_BASIC_INFORMATION 48 字节（x64），PebBaseAddress 在偏移 8
        pbi = (ctypes.c_ubyte * 64)()
        ret_len = wintypes.ULONG(0)
        st = ntdll.NtQueryInformationProcess(h, 0, pbi, len(pbi), ctypes.byref(ret_len))
        if st != 0:
            return ""
        peb = int.from_bytes(bytes(pbi[8:16]), "little")
        if not peb:
            return ""
        # x64 PEB.ProcessParameters 偏移 0x20
        pp_raw = _rpm(h, peb + 0x20, 8)
        if len(pp_raw) < 8:
            return ""
        pp = int.from_bytes(pp_raw, "little")
        # RTL_USER_PROCESS_PARAMETERS.CommandLine 偏移 0x70（UNICODE_STRING: Length u16, Max u16, pad u32, Buffer ptr）
        cl_raw = _rpm(h, pp + 0x70, 16)
        if len(cl_raw) < 16:
            return ""
        length = int.from_bytes(cl_raw[0:2], "little")
        buf_ptr = int.from_bytes(cl_raw[8:16], "little")
        if not length or length > 32768 or not buf_ptr:
            return ""
        raw = _rpm(h, buf_ptr, length)
        return raw.decode("utf-16-le", "ignore")
    except Exception:
        return ""
    finally:
        k32.CloseHandle(h)


def kill_matching_processes(exe_name: str, keyword: str) -> list:
    """结束匹配进程（调用方负责精确传入本应用专用 profile 路径，绝不模糊匹配）。"""
    procs = find_processes_by_cmdline(exe_name, keyword)
    k = None
    if procs and os.name == "nt":
        k = ctypes.windll.kernel32
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.OpenProcess.restype = wintypes.HANDLE
        k.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
    pids = []
    for pid, _ in procs:
        try:
            h = k.OpenProcess(0x0001, False, pid)  # PROCESS_TERMINATE
            if h:
                k.TerminateProcess(h, 1)
                k.CloseHandle(h)
                pids.append(pid)
        except Exception:
            pass
    return pids
