"""每日定时调度：按 HH:MM 每日触发一次自动领取（桌面常驻模式）。"""
import datetime
import threading
import time


class DailyScheduler(threading.Thread):
    def __init__(self, get_config, run_callback):
        super().__init__(daemon=True)
        self.get_config = get_config
        self.run_callback = run_callback
        self._stop = threading.Event()
        self._last_fired_date = ""

    def stop(self):
        self._stop.set()

    def run(self):
        while not self._stop.wait(20):
            try:
                cfg = self.get_config()
                if not cfg.get("schedule_enabled"):
                    continue
                target = str(cfg.get("schedule_time") or "09:05")[:5]
                now = datetime.datetime.now()
                hhmm = now.strftime("%H:%M")
                today = now.strftime("%Y-%m-%d")
                if hhmm == target and self._last_fired_date != today:
                    self._last_fired_date = today
                    self.run_callback()
            except Exception:
                pass
