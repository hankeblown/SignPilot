"""SignPilot 桌面入口：隔离的 Edge --app 容器（不弹个人浏览器/扩展同步）+ 本地加密 API 服务。

进程清理采用 Windows Job Object（KILL_ON_JOB_CLOSE）+ 精确窗口根 PID taskkill，
不依赖 PowerShell，也绝不触碰用户个人浏览器进程树。
"""
import argparse
import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes

from signpilot import APP_TITLE, VERSION, ensure_dirs
from signpilot.config import load_config
from signpilot.notify import send_notification
from signpilot.registry import Registry
from signpilot.runner import Runner
from signpilot.scheduler import DailyScheduler
from signpilot.server import ApiServer
from signpilot.storage import Storage
from signpilot.vault import Vault

MUTEX_NAME = "SignPilot_SingleInstance_v1"
EDGE_PROFILE = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "SignPilot", "edge-profile")
NO_WINDOW = 0x08000000


def _is_app_window_title(title: str) -> bool:
    # --app 窗口标题为页面 <title>；个人浏览器窗口总是以 "- Microsoft Edge" 结尾
    return "SignPilot" in title and not title.strip().endswith("Microsoft Edge")


def _enum_app_window_pids() -> list:
    if os.name != "nt":
        return []
    user32 = ctypes.windll.user32
    pids = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                cls = ctypes.create_unicode_buffer(64)
                user32.GetClassNameW(hwnd, cls, 64)
                if _is_app_window_title(buf.value) and cls.value.startswith("Chrome_WidgetWin"):
                    pid = wintypes.DWORD()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    if pid.value and pid.value not in pids:
                        pids.append(pid.value)
        return True

    user32.EnumWindows(cb, 0)
    return pids


def _kill_tree_pid(pid: int):
    subprocess.run(["taskkill.exe", "/T", "/F", "/PID", str(pid)],
                   capture_output=True, timeout=15, creationflags=NO_WINDOW)


def _kill_orphan_app_windows():
    """兜底清理残留的 SignPilot 独立窗口进程树（不影响标题以 Microsoft Edge 结尾的个人浏览器）。"""
    for pid in _enum_app_window_pids():
        try:
            _kill_tree_pid(pid)
        except Exception:
            pass


class KillJob:
    """把启动的 Edge 挂入 Windows Job：应用退出时整个进程树一起终止，杜绝孤儿窗口。"""

    def __init__(self):
        self.handle = None
        if os.name != "nt":
            return
        k = ctypes.windll.kernel32
        h = k.CreateJobObjectW(None, None)
        if not h:
            return

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [("ReadOperationCount", ctypes.c_uint64), ("WriteOperationCount", ctypes.c_uint64),
                        ("OtherOperationCount", ctypes.c_uint64), ("ReadTransferCount", ctypes.c_uint64),
                        ("WriteTransferCount", ctypes.c_uint64), ("OtherTransferCount", ctypes.c_uint64)]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION), ("IoInfo", IO_COUNTERS),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = 0x00002000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = k.SetInformationJobObject(h, 9, ctypes.byref(info), ctypes.sizeof(info))  # JobObjectExtendedLimitInformation=9
        if ok:
            self.handle = h
        else:
            k.CloseHandle(h)

    def assign(self, proc: subprocess.Popen):
        if self.handle and proc is not None:
            try:
                ctypes.windll.kernel32.AssignProcessToJobObject(self.handle, int(proc._handle))
            except Exception:
                pass

    def terminate(self):
        if self.handle:
            try:
                ctypes.windll.kernel32.TerminateJobObject(self.handle, 0)
                ctypes.windll.kernel32.CloseHandle(self.handle)
            except Exception:
                pass
            self.handle = None


def _focus_existing_window() -> bool:
    if os.name != "nt":
        return False
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def enum_cb(hwnd, lparam):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n > 0:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if _is_app_window_title(buf.value):
                    found.append(hwnd)
        return True

    user32.EnumWindows(enum_cb, 0)
    if found:
        h = found[0]
        user32.ShowWindow(h, 9)  # SW_RESTORE
        user32.SetForegroundWindow(h)
        return True
    return False


def _window_open() -> bool:
    return bool(_enum_app_window_pids())


def _find_edge() -> str:
    pf = os.environ.get("PROGRAMFILES(x86)", r"C:\Program Files (x86)")
    pf2 = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    for p in (os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
              os.path.join(pf2, "Microsoft", "Edge", "Application", "msedge.exe"),
              os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Edge", "Application", "msedge.exe")):
        if p and os.path.isfile(p):
            return p
    return ""


def main():
    parser = argparse.ArgumentParser(description=APP_TITLE)
    parser.add_argument("--autorun", action="store_true", help="启动后立即领取，完成后自动倒计时退出")
    parser.add_argument("--no-browser", action="store_true", help="仅启动本地服务与定时器，不打开窗口（调试用）")
    parser.add_argument("--debug-port", type=int, default=0, help="Edge 远程调试端口（自动化测试用）")
    args = parser.parse_args()

    ensure_dirs()
    kernel32 = ctypes.windll.kernel32 if os.name == "nt" else None
    mutex = None
    if kernel32 is not None:
        mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
        if ctypes.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            for _ in range(20):
                if _focus_existing_window():
                    return 0
                time.sleep(0.25)
            # 旧实例窗口卡住时不再强行多开，直接退出避免重复服务
            return 0

    vault = Vault()
    storage = Storage()
    reg = Registry()
    reg.scan()

    job = KillJob()
    exit_state = {"exit": False}

    def notify_fn(results):
        return send_notification(load_config(), vault, results)

    runner = Runner(reg, vault, storage, load_config, notify_fn=notify_fn)

    def shutdown_all():
        job.terminate()
        _kill_orphan_app_windows()

    def on_shutdown():
        time.sleep(0.25)
        shutdown_all()
        try:
            srv.stop()
        finally:
            exit_state["exit"] = True

    srv = ApiServer(reg, vault, storage, runner, notify_test_fn=notify_fn, on_shutdown=on_shutdown)
    port = srv.start()

    scheduler = DailyScheduler(load_config, lambda: runner.run_async(mode="claim"))
    scheduler.start()

    if not args.no_browser:
        # 清理上次异常退出残留的孤儿 SignPilot 窗口（避免旧 profile 占用导致调试参数/参数更新失效）
        _kill_orphan_app_windows()
        time.sleep(0.3)
        edge = _find_edge()
        if not edge:
            import webbrowser
            webbrowser.open(f"http://127.0.0.1:{port}/")
        else:
            os.makedirs(EDGE_PROFILE, exist_ok=True)
            url = f"http://127.0.0.1:{port}/"
            flags = [
                edge, f"--app={url}", f"--user-data-dir={EDGE_PROFILE}",
                "--window-size=1120,800", "--no-first-run", "--no-default-browser-check",
                "--disable-extensions", "--disable-sync", "--disable-restore-session-state",
                "--disable-background-networking", "--disable-component-update",
                "--disable-features=Translate,msEdgeSync,EdgeSessionRestore",
            ]
            if args.debug_port:
                flags.append(f"--remote-debugging-port={args.debug_port}")
            edge_proc = subprocess.Popen(flags, creationflags=NO_WINDOW)
            job.assign(edge_proc)

    if args.autorun:
        time.sleep(1.2)
        runner.run_async(mode="claim", auto_exit=True)

    started_at = time.time()
    try:
        while not exit_state["exit"]:
            time.sleep(0.5)
            # 窗口被用户直接点 X 关掉且空闲时，回收后台服务，不残留进程
            if (not args.no_browser and time.time() - started_at > 12
                    and not runner.active and not _window_open()):
                time.sleep(1.5)
                if not runner.active and not _window_open():
                    exit_state["exit"] = True
    except KeyboardInterrupt:
        pass
    finally:
        exit_state["exit"] = True
        shutdown_all()
        scheduler.stop()
        srv.stop()
        if mutex and kernel32:
            kernel32.ReleaseMutex(mutex)
            kernel32.CloseHandle(mutex)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
