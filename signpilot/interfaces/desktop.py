"""桌面壳：单实例互斥 + 系统托盘 + 独立 Edge 窗口 + 后台定时 + 开机自启。

业务全部在本地服务与领域引擎里；这里只负责窗口与进程生命周期。
"""
import ctypes
import json
import os
import sys
import threading
import time

from ..core.models import OK_STATUSES
from ..infra import edge_win
from ..infra.native_dialog import desktop_prompter
from ..infra.notify import send_desktop_popup
from .http_api import ApiServer
from .scheduler import DailyScheduler, RefreshReminders
from .tray import TrayIcon

MUTEX_NAME = "SignPilot_SingleInstance_v2"
SESSION_NAME = "session.json"


def should_auto_exit(cfg: dict, res: dict) -> bool:
    """「领完自动退出」判定：开启开关、没有待确认项、所有结果都是正常状态。"""
    if not cfg or not cfg.get("auto_exit"):
        return False
    if not isinstance(res, dict) or res.get("needs_confirmation"):
        return False
    items = res.get("results") or []
    if not items:
        return False
    return all(i.get("status") in OK_STATUSES for i in items)


def hide_console_window():
    """双击 exe（无参数）时隐藏自带的控制台窗口，只保留 Edge 独立窗口与托盘。"""
    if os.name != "nt":
        return
    try:
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)  # SW_HIDE
    except Exception:
        pass


def _lock_path(runtime) -> str:
    return os.path.join(runtime.home, "desktop.lock")


def _wake_flag_path(runtime) -> str:
    return os.path.join(runtime.home, "wake.flag")


def _acquire_mutex(runtime=None):
    """单实例锁：Windows 用命名互斥量；其他平台用锁文件（O_CREAT|O_EXCL）。"""
    if os.name != "nt":
        if runtime is None:
            return True
        path = _lock_path(runtime)
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(fd, str(os.getpid()).encode("utf-8"))
            finally:
                os.close(fd)
            return path
        except FileExistsError:
            return None
        except Exception:
            return True
    try:
        k32 = ctypes.windll.kernel32
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        k32.CreateMutexW.restype = ctypes.c_void_p
        handle = k32.CreateMutexW(None, False, MUTEX_NAME)
        if handle and ctypes.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            return None
        return handle or True
    except Exception:
        return True


def _release_lock(runtime, handle):
    if os.name != "nt" and isinstance(handle, str):
        try:
            os.remove(handle)
        except Exception:
            pass


def _session_path(runtime) -> str:
    return os.path.join(runtime.home, SESSION_NAME)


def wake_existing(runtime, timeout: float = 6.0) -> bool:
    """通知已运行的实例弹出主窗口：只写 wake.flag 文件信号，不通过 HTTP/令牌。"""
    try:
        with open(_wake_flag_path(runtime), "w", encoding="utf-8") as fh:
            fh.write(str(time.time()))
        return True
    except Exception:
        return False


def _find_edge() -> str:
    """优先系统 Edge，其次 Chrome（--app 独立窗口与 CDP 两者都支持）。"""
    pf = os.environ.get("PROGRAMFILES(x86)", r"C:\Program Files (x86)")
    pf2 = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(pf2, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(local, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(pf2, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(local, "Google", "Chrome", "Application", "chrome.exe"),
    ]
    for p in candidates:
        if p and os.path.isfile(p):
            return p
    return ""


def _cloud_ledger_loop(runtime, stop_event, interval_sec: float = 6 * 3600):
    """桌面壳后台：按配置定时拉取云端账本（GitHub Raw 或本地路径）并幂等合并。"""
    if stop_event.wait(5.0):
        return
    while not stop_event.is_set():
        try:
            cfg = runtime.settings.load()
            url = str(cfg.get("cloud_ledger_url") or "").strip()
            if url:
                from ..app.sync_service import pull_cloud_ledger
                res = pull_cloud_ledger(runtime, url)
                if res.get("ok"):
                    if res.get("inserted"):
                        runtime.runner.log(f"云端账本同步：新增 {res['inserted']} 条，跳过 {res['skipped']} 条")
                else:
                    runtime.runner.log(f"云端账本同步失败：{res.get('message', '')}", "warn")
        except Exception as exc:
            runtime.runner.log(f"云端账本同步失败：{str(exc)[:120]}", "warn")
        waited = 0.0
        while waited < interval_sec and not stop_event.is_set():
            if stop_event.wait(min(5.0, interval_sec - waited)):
                return
            waited += 5.0


class MainWindow:
    """Only one app-mode launch may be in flight, including tray / second-EXE wakes."""

    def __init__(self, profile):
        self.profile = profile
        self._lock = threading.Lock()
        self._proc = None
        self._port = 0
        self._starting_until = 0.0
        self._closed = False

    def browser_pid(self, url):
        proc = self._proc
        if not self._closed and proc is not None:
            browser_pid = edge_win.app_browser_pid(self._port, url)
            if browser_pid:
                return browser_pid
            if proc.poll() is None:
                return proc.pid
            return edge_win.app_browser_pid(self._port, url)

    def open(self, url):
        with self._lock:
            if self._closed:
                return
            if time.monotonic() < self._starting_until and (self._proc is None or self._proc.poll() is None):
                return
            if edge_win.app_window_open(self._port, url):
                edge_win.focus_app_page(self._port, url)
                return
            edge = _find_edge()
            if not edge:
                import webbrowser
                webbrowser.open(url)
            else:
                self._proc, self._port = edge_win.launch_edge_app(edge, self.profile, url)
            self._starting_until = time.monotonic() + 2.0

    def close(self):
        with self._lock:
            self._closed = True
            if not self._proc:
                return
            try:
                edge_win.cleanup_profile_browser(self.profile, timeout=3.0)
            except Exception:
                pass
            if self._proc.poll() is None:
                try:
                    self._proc.terminate()
                except OSError:
                    pass


def run_desktop(runtime, background: bool = False, open_window: bool = True,
                autorun: bool = False, port: int = 0) -> int:
    mutex = _acquire_mutex(runtime)
    if not mutex:
        if not background:
            wake_existing(runtime)
        return 0

    if not runtime.demo:
        from ..infra.workbuddy_win import desktop_client
        runtime.registry.workbuddy_client = desktop_client()
        runtime.registry.scan()

    state = {"tray": None, "scheduler": None, "srv": None,
             "sync_stop": threading.Event()}

    window = MainWindow(os.path.join(runtime.home, "edge-profile"))
    runtime.approvals.prompter = desktop_prompter(
        runtime.approvals, state["sync_stop"], lambda: window.browser_pid(srv.url))

    def open_main_window():
        if not state["sync_stop"].is_set() and state["srv"]:
            window.open(state["srv"].url)

    def run_claim(reason: str = "手动触发", human: bool = False):
        runtime.runner.log(f"开始领取：{reason}")
        # 无论手动还是定时，都不存在程序化签发：未获授权时由 ApprovalService 弹出原生确认码弹窗
        res = runtime.runner.run(pending_only=True, action="claim", channel="desktop")
        if isinstance(res, dict) and res.get("needs_confirmation"):
            names = "、".join(s["name"] for s in res["needs_confirmation"])
            if state["tray"]:
                try:
                    state["tray"].notify_balloon("SignPilot 请求授权", f"{names} 需要人工确认，请打开控制台继续。")
                except Exception:
                    pass
        try:
            cfg = runtime.settings.load()
            if should_auto_exit(cfg, res):
                delay = max(500, int(cfg.get("exit_delay_ms", 3000))) / 1000.0
                runtime.runner.log(f"全部完成，{delay:.1f} 秒后自动退出")

                def _auto_exit():
                    if not state["sync_stop"].wait(delay):
                        request_exit()

                threading.Thread(target=_auto_exit, daemon=True).start()
        except Exception:
            pass
        return res

    def on_claim():
        threading.Thread(target=lambda: run_claim("托盘/手动触发", human=True), daemon=True).start()

    def request_exit():
        # Tray and HTTP callbacks run on daemon threads. Only the main thread
        # owns teardown, so it cannot exit while a callback is closing Edge.
        state["sync_stop"].set()

    def close_desktop():
        request_exit()
        try:
            if os.path.isfile(_session_path(runtime)):
                os.remove(_session_path(runtime))
        except Exception:
            pass
        for key in ("scheduler", "tray", "srv"):
            obj = state.get(key)
            if obj is not None:
                try:
                    obj.stop()
                except Exception:
                    pass
        window.close()

    from ..infra.client_login import desktop_launcher
    from ..infra.update_win import desktop_updater
    updater = None if runtime.demo else desktop_updater(runtime, request_exit)
    srv = ApiServer(runtime, port=port, on_open_window=open_main_window, on_shutdown=request_exit,
                    on_open_client=None if runtime.demo else desktop_launcher(), updater=updater)
    srv.start()
    state["srv"] = srv
    try:
        # session.json 只保存端口与 pid，绝不写入令牌
        with open(_session_path(runtime), "w", encoding="utf-8") as fh:
            json.dump({"port": srv.port, "pid": os.getpid()}, fh)
    except Exception:
        pass

    def desktop_notify(title, body, ok=True):
        sent = False
        if state["tray"] is not None:
            try:
                sent = bool(state["tray"].notify_balloon(title, body))
            except Exception:
                sent = False
        if not sent:
            try:
                sent = send_desktop_popup(title, body, ok=ok)
            except Exception:
                sent = False
        return sent

    runtime.notifier.desktop_fn = desktop_notify

    tray = TrayIcon(
        "SignPilot · 积分领航（双击打开 / 右键菜单）",
        on_claim=on_claim, on_open=open_main_window, on_exit=request_exit,
        icon_path=sys.executable,
    )
    state["tray"] = tray
    tray.start()

    def scheduled_callback(reason: str):
        runtime.runner.log(f"定时任务触发：{reason}")
        threading.Thread(target=lambda: run_claim(reason), daemon=True).start()

    scheduler = DailyScheduler(
        runtime.settings.load, scheduled_callback,
        state_file=os.path.join(runtime.home, "schedule_fired.json"),
        reminders=RefreshReminders(runtime, tray.notify_refresh),
    )
    state["scheduler"] = scheduler
    scheduler.start()

    threading.Thread(target=_cloud_ledger_loop, args=(runtime, state["sync_stop"]), daemon=True,
                     name="SignPilotCloudLedger").start()

    if open_window and not background:
        try:
            open_main_window()
        except Exception as exc:
            runtime.runner.log(f"打开主窗口失败：{exc}", "warn")
    if autorun:
        time.sleep(1.0)
        on_claim()

    update_tick = 0
    try:
        while not state["sync_stop"].is_set():
            if updater and time.monotonic() >= update_tick:
                update_tick = time.monotonic() + 5
                try:
                    updater.tick()
                except Exception:
                    runtime.runner.log("暂时无法检查更新，请稍后重试", "warn")
            if os.path.isfile(_wake_flag_path(runtime)):
                try:
                    os.remove(_wake_flag_path(runtime))
                except Exception:
                    pass
                try:
                    open_main_window()
                except Exception:
                    pass
            state["sync_stop"].wait(0.25)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            if updater:
                try:
                    updater.close()
                except Exception:
                    runtime.runner.log("更新未完成，已保留旧版本", "warn")
            close_desktop()
        finally:
            _release_lock(runtime, mutex)
    return 0
