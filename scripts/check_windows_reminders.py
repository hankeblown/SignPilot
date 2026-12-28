"""Manual Windows smoke test. Shows one test reminder using an isolated local profile."""
import ctypes
import datetime as dt
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from signpilot.infra.notify import windows_toasts_disabled  # noqa: E402
from signpilot.interfaces import tray  # noqa: E402
from signpilot.interfaces.demo import DEMO_TOKEN, build_demo_manifest  # noqa: E402
from signpilot.interfaces.scheduler import DailyScheduler, RefreshReminders  # noqa: E402
from signpilot.runtime import Runtime  # noqa: E402

NIN_BALLOONSHOW = 0x0402


def check(condition, message):
    if not condition:
        raise RuntimeError(message)
    print("OK", message, flush=True)


def exercise(home, icon):
    rt = Runtime(home)
    rt.registry.include_builtins = False
    rt.registry.dirs = [rt.capabilities_dir]
    rt.http.request = mock.Mock(side_effect=AssertionError("No platform requests allowed"))
    rt.runner.run = mock.Mock(side_effect=AssertionError("No claims allowed"))
    now = dt.datetime.now().replace(second=0, microsecond=0)
    refresh = now.astimezone(dt.timezone.utc).strftime("%H:%M")
    recipe = build_demo_manifest("http://127.0.0.1:1")
    recipe.update(name="【测试】本机模拟平台", utc_offset="+00:00", refresh_at=refresh)
    rt.registry.save_user(recipe)
    rt.vault.set("demo_station.token", DEMO_TOKEN)
    sent = []

    def send(title, body):
        sent.append(icon.notify_refresh(title, body))
        return sent[-1]

    def tick(seconds):
        scheduler = DailyScheduler(rt.settings.load, rt.runner.run, reminders=RefreshReminders(rt, send))
        scheduler.check_once(now + dt.timedelta(seconds=seconds))

    tick(0)
    check(not sent, "默认关闭")
    end = now + dt.timedelta(minutes=1)
    rt.settings.update({"refresh_reminders": True, "refresh_quiet_hours": f"{now:%H:%M}-{end:%H:%M}"})
    tick(0)
    tick(60)
    check(not sent, "免打扰期间跳过，结束后不补发")

    # Remove only this process's test icon, then replay the shell broadcast to this window alone.
    rt.settings.update({"refresh_quiet_hours": ""})
    icon._remove_icon(ctypes.windll.shell32)
    tick(75)
    check(sent == [False], "图标缺失时 Windows 拒收")
    restored = threading.Event()
    add_icon = icon._add_icon

    def restore(shell):
        if add_icon(shell):
            restored.set()

    with mock.patch.object(icon, "_add_icon", restore):
        message = tray._user32.RegisterWindowMessageW("TaskbarCreated")
        if message:
            tray._user32.PostMessageW(icon.hwnd, message, 0, 0)
        check(restored.wait(3), "测试图标随任务栏重建恢复")
    tick(90)
    check(sent == [False], "失败后 15 秒不重试")
    tick(105)
    tick(120)
    tick(255)
    check(sent == [False, True], "失败后 30 秒重试获 Windows 接受，后续检查无重复")
    check(not rt.runner.run.called and not rt.http.request.called and not rt.ledger.recent(),
          "没有调用运行器、请求平台或写入领取回执")


def main():
    if os.name != "nt":
        print("请在 Windows 桌面运行。")
        return 2

    # Observe the real notification-area callback without modifying desktop settings.
    shown = threading.Event()
    wndproc = tray.WNDPROC

    def observe(handler):
        def dispatch(hwnd, msg, wp, lp):
            if msg == tray.WM_TRAY and lp & 0xFFFF == NIN_BALLOONSHOW:
                shown.set()
            return handler(hwnd, msg, wp, lp)
        return wndproc(dispatch)

    def noop():
        pass

    icon = tray.TrayIcon("SignPilot · 刷新提醒测试", noop, noop, noop, sys.executable)
    with tempfile.TemporaryDirectory(prefix="sp-reminder-") as home, mock.patch.object(tray, "WNDPROC", observe):
        icon.start()
        try:
            check(icon._ready.wait(5), "测试托盘已启动")
            exercise(home, icon)
            if not shown.wait(8):
                print("Windows 已接受通知，未观察到显示回调。请检查系统通知设置。")
                return 2
            print("OK Windows 返回 NIN_BALLOONSHOW 回调。是否看见横幅需单独确认。", flush=True)
            if windows_toasts_disabled():
                print("提示：Windows 通知总开关可能已关闭，应用不会更改它。", flush=True)
            # Allow the test notification to be read before the icon goes away.
            time.sleep(5)
        finally:
            icon.stop()
            icon._thread.join(3)
            check(not icon._thread.is_alive(), "测试托盘已退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
