"""SignPilot 桌面与后台主入口。

形态：
1. 桌面模式（默认）：打开隔离 Edge --app 窗口 + 右下角系统托盘。开启定时后关闭窗口退到托盘继续跑，不弹窗打扰。
2. 后台模式（--background）：不弹窗口，只起本地服务、托盘图标与定时器；双击桌面图标可随时唤醒主窗口。
"""
import argparse
import ctypes
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes

from signpilot import APP_TITLE, VERSION, DATA_DIR, ensure_dirs
from signpilot.config import load_config
from signpilot.notify import send_notification
from signpilot.registry import Registry
from signpilot.runner import Runner
from signpilot.scheduler import DailyScheduler
from signpilot.server import ApiServer
from signpilot.storage import Storage
from signpilot.tray import TrayIcon
from signpilot.vault import Vault

MUTEX_NAME = "SignPilot_SingleInstance_v1"
EDGE_PROFILE = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "SignPilot", "edge-profile")
NO_WINDOW = 0x08000000
SESSION_FILE = os.path.join(DATA_DIR, "runtime_session.json")


def _is_app_window_title(title: str) -> bool:
    return "SignPilot" in title and not title.strip().endswith("Microsoft Edge")


def _enum_app_windows() -> list:
    if os.name != "nt":
        return []
    user32 = ctypes.windll.user32
    hwnds = []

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
                    hwnds.append(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    return hwnds


def _enum_app_window_pids() -> list:
    user32 = ctypes.windll.user32
    pids = []
    for h in _enum_app_windows():
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value and pid.value not in pids:
            pids.append(pid.value)
    return pids


def _kill_tree_pid(pid: int):
    subprocess.run(["taskkill.exe", "/T", "/F", "/PID", str(pid)],
                   capture_output=True, timeout=15, creationflags=NO_WINDOW)


def _kill_orphan_app_windows():
    for pid in _enum_app_window_pids():
        try:
            _kill_tree_pid(pid)
        except Exception:
            pass


class KillJob:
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
        info.BasicLimitInformation.LimitFlags = 0x00002000
        if k.SetInformationJobObject(h, 9, ctypes.byref(info), ctypes.sizeof(info)):
            self.handle = h
        else:
            k.CloseHandle(h)

    def assign(self, proc):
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


def _focus_window(hwnd) -> bool:
    user32 = ctypes.windll.user32
    if hwnd:
        user32.ShowWindow(hwnd, 9)
        user32.SetForegroundWindow(hwnd)
        return True
    return False


def _focus_existing_window() -> bool:
    hwnds = _enum_app_windows()
    return _focus_window(hwnds[0]) if hwnds else False


def _find_edge() -> str:
    pf = os.environ.get("PROGRAMFILES(x86)", r"C:\Program Files (x86)")
    pf2 = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    for p in (os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
              os.path.join(pf2, "Microsoft", "Edge", "Application", "msedge.exe"),
              os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Edge", "Application", "msedge.exe")):
        if p and os.path.isfile(p):
            return p
    return ""


def _wake_running_instance(timeout_sec: float = 8.0) -> bool:
    """已有实例常驻后台时，通过 runtime_session.json 携带令牌通知它弹出主窗口。"""
    opener = __import__("urllib.request", fromlist=["build_opener"]).build_opener(
        __import__("urllib.request", fromlist=["ProxyHandler"]).ProxyHandler({}))
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            if os.path.isfile(SESSION_FILE):
                with open(SESSION_FILE, encoding="utf-8") as fh:
                    info = json.load(fh)
                port, token = info.get("port"), info.get("token")
                if port and token:
                    req = __import__("urllib.request", fromlist=["Request"]).Request(
                        f"http://127.0.0.1:{port}/api/open_window", data=b"{}",
                        headers={"Content-Type": "application/json", "X-SignPilot-Token": token,
                                 "Host": f"127.0.0.1:{port}"}, method="POST")
                    with opener.open(req, timeout=4) as r:
                        if r.status == 200:
                            return True
        except Exception:
            pass
        time.sleep(0.4)
    return False


def main():
    parser = argparse.ArgumentParser(description=APP_TITLE)
    parser.add_argument("--autorun", action="store_true", help="启动后立即领取（不弹窗时用后台模式跑）")
    parser.add_argument("--background", action="store_true", help="后台静默模式：不自动打开窗口，驻留右下角托盘与定时器")
    parser.add_argument("--no-browser", action="store_true", help="不打开浏览器窗口（调试用）")
    parser.add_argument("--debug-port", type=int, default=0, help="Edge 远程调试端口（自动化测试用）")
    args = parser.parse_args()

    ensure_dirs()
    kernel32 = ctypes.windll.kernel32 if os.name == "nt" else None
    mutex = None
    if kernel32 is not None:
        mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
        if ctypes.GetLastError() == 183:  # 已有实例
            if args.background:
                return 0
            if _wake_running_instance(timeout_sec=8.0) or _focus_existing_window():
                if mutex:
                    kernel32.CloseHandle(mutex)
                return 0
            return 0

    vault = Vault()
    storage = Storage()
    reg = Registry()
    reg.scan()

    job = KillJob()
    exit_state = {"exit": False, "quit_called": False, "ever_had_window": False, "bg_notified": False}
    state_lock = __import__("threading").Lock()

    tray_box = {"tray": None}

    def notify_fn(results):
        return send_notification(load_config(), vault, results, force=False, tray_obj=tray_box["tray"])

    runner = Runner(reg, vault, storage, load_config, notify_fn=notify_fn)

    from signpilot.edge_win import launch_edge_app, app_window_open, focus_app_page, cleanup_profile_browser
    win_info = {"cdp_port": 0, "url": ""}

    def _app_log(msg):
        try:
            with open(os.path.join(DATA_DIR, "app.log"), "a", encoding="utf-8") as fh:
                import datetime as _dt
                fh.write(f"{_dt.datetime.now().strftime('%H:%M:%S')} {msg}\n")
        except Exception:
            pass

    def open_main_window():
        try:
            _app_log(f"open_main_window enter cdp={win_info['cdp_port']} url={win_info['url']}")
            if app_window_open(win_info["cdp_port"], win_info["url"]):
                focus_app_page(win_info["cdp_port"], win_info["url"])
                return
            edge = _find_edge()
            _app_log(f"edge path={edge}")
            if not edge:
                import webbrowser
                webbrowser.open(win_info["url"])
                return
            ep, port = launch_edge_app(edge, EDGE_PROFILE, win_info["url"], debug_port=args.debug_port, app_mode=True)
            _app_log(f"launch_edge_app returned pid={getattr(ep, 'pid', None)} port={port} poll={ep.poll() if ep else None}")
            job.assign(ep)
            win_info["cdp_port"] = port
        except Exception as _e:
            import traceback
            _app_log("open_main_window EXC: " + traceback.format_exc())
            raise

    def quit_all():
        with state_lock:
            if exit_state["quit_called"]:
                return
            exit_state["quit_called"] = True
        try:
            if os.path.isfile(SESSION_FILE):
                os.remove(SESSION_FILE)
        except Exception:
            pass
        job.terminate()
        cleanup_profile_browser(EDGE_PROFILE, timeout=3.0)
        try:
            if tray_box["tray"]:
                tray_box["tray"].stop()
        except Exception:
            pass
        try:
            srv.stop()
        except Exception:
            pass
        exit_state["exit"] = True

    def run_scheduled(reason: str):
        runner._log(f"开始执行定时任务：{reason}")
        runner.run_async(ids=None, mode="claim", auto_exit=False)

    def test_notify_fn(results):
        return send_notification(load_config(), vault, results, force=True, tray_obj=None)

    srv = ApiServer(reg, vault, storage, runner, notify_test_fn=test_notify_fn,
                    on_shutdown=quit_all, on_open_window=open_main_window)
    srv.start()
    win_info["url"] = f"http://127.0.0.1:{srv.port}/"

    # 写会话文件供双击图标唤醒
    try:
        with open(SESSION_FILE, "w", encoding="utf-8") as fh:
            json.dump({"port": srv.port, "token": srv.token, "pid": os.getpid()}, fh)
    except Exception:
        pass

    scheduler = DailyScheduler(load_config, run_scheduled,
                               state_file=os.path.join(DATA_DIR, "schedule_fired.json"))
    scheduler.start()

    # 右下角系统托盘（桌面与后台模式都有，方便随时打开或彻底退出）
    tray = TrayIcon("SignPilot · 积分领航（右键菜单 / 双击打开）",
                    on_claim=lambda: run_scheduled("托盘手动触发"),
                    on_open=open_main_window, on_exit=quit_all,
                    icon_path=sys.executable if os.path.isfile(sys.executable) else "")
    tray_box["tray"] = tray
    tray.start()

    if not args.no_browser and not args.background:
        open_main_window()

    if args.autorun:
        time.sleep(1.2)
        runner.run_async(mode="claim", auto_exit=not args.background)

    started_at = time.time()
    try:
        while not exit_state["exit"]:
            time.sleep(0.5)
            has_win = _window_open_bool(win_info["cdp_port"], win_info["url"])
            if has_win:
                exit_state["ever_had_window"] = True
                exit_state["bg_notified"] = False
            elif (exit_state["ever_had_window"] and time.time() - started_at > 5
                    and not runner.active):
                # 窗口被用户点 X 关掉了
                time.sleep(1.2)
                if exit_state["exit"] or runner.active or _window_open_bool(win_info["cdp_port"], win_info["url"]):
                    continue
                cfg_now = load_config()
                if cfg_now.get("schedule_enabled") or args.background:
                    # 有定时任务或后台模式：缩到托盘继续工作，不退出
                    exit_state["ever_had_window"] = False  # 重置等待下次开窗
                    if not exit_state["bg_notified"] and tray_box["tray"]:
                        tray_box["tray"].notify_balloon("SignPilot 已在后台继续待命",
                                                        "定时签到仍会照常运行，不会弹窗打扰。右键托盘图标可打开界面或退出。")
                        exit_state["bg_notified"] = True
                else:
                    quit_all()
                    break
    except KeyboardInterrupt:
        pass
    finally:
        quit_all()
        scheduler.stop()
        if mutex and kernel32:
            kernel32.ReleaseMutex(mutex)
            kernel32.CloseHandle(mutex)
    return 0


def _window_open_bool(port: int = 0, app_url: str = "") -> bool:
    from signpilot.edge_win import app_window_open
    return app_window_open(port, app_url)


if __name__ == "__main__":
    raise SystemExit(main())
