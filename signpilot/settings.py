"""用户设置：JSON 持久化，仅保存非敏感参数（敏感值一律走 Vault）。"""
import json
import os
import re
import threading

DEFAULTS = {
    "concurrency": 4,
    "timeout_sec": 15,
    "minutes_per_platform": 1.5,
    "notify_mode": "on_fail",       # off | on_fail | on_new | always
    "notify_type": "custom",        # custom | bark | serverchan | wecom | feishu | desktop
    "desktop_toast": True,          # 桌面弹窗/托盘气泡（仅在桌面壳中启用）
    "webhook_url": "",
    "allow_local_code": False,      # 是否允许 command/python 本地能力
    "theme": "light",
    "schedule_enabled": False,
    "refresh_reminders": False,     # 仅桌面端本地通知，不查询、不领取
    "refresh_quiet_hours": "",      # 电脑本地时间 HH:MM-HH:MM，空值表示不设免打扰
    "schedule_time": "09:05",
    "schedule_times": "",           # 多个时间点，如 "08:30, 10:05, 20:00"
    "schedule_catchup": True,       # 错过时间后补跑最近一次
    "auto_exit": False,
    "auto_update": False,
    "exit_delay_ms": 3000,
    "ai_base_url": "https://api.openai.com/v1",
    "ai_model": "",
    "points_per_yuan": 100,
    "monthly_cost": 0,
    "cloud_ledger_url": "",
    "ai_allow_local": False,           # 允许 AI 接口使用本地/内网地址（如本机 Ollama）
    "timezone_offset": "+08:00",       # 账本自然日/{{date}} 默认 UTC 偏移（能力可用 utc_offset 覆盖）
    "disabled_builtins": [],        # 被用户停用的内置适配器 id 列表
}


def valid_refresh_quiet_hours(value) -> bool:
    if value == "":
        return True
    hhmm = r"(?:[01][0-9]|2[0-3]):[0-5][0-9]"
    return (isinstance(value, str) and re.fullmatch(f"{hhmm}-{hhmm}", value) is not None
            and value[:5] != value[6:])


class Settings:
    def __init__(self, path: str):
        self.path = str(path)
        self._lock = threading.RLock()
        self._cache = None
        self._cache_mtime = None

    def _mtime(self):
        try:
            return os.path.getmtime(self.path)
        except Exception:
            return None

    def load(self) -> dict:
        mtime = self._mtime()
        if self._cache is not None and mtime == self._cache_mtime:
            return dict(self._cache)
        data = dict(DEFAULTS)
        try:
            if os.path.isfile(self.path):
                with open(self.path, encoding="utf-8") as fh:
                    saved = json.load(fh)
                if isinstance(saved, dict):
                    for k in DEFAULTS:
                        if k in saved:
                            data[k] = saved[k]
        except Exception:
            pass
        self._cache = data
        self._cache_mtime = mtime
        return dict(data)

    def get(self, key: str, default=None):
        return self.load().get(key, default)

    def update(self, mapping: dict) -> dict:
        with self._lock:
            data = self.load()
            for k, v in (mapping or {}).items():
                if k in DEFAULTS:
                    data[k] = v
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
            self._cache = data
            self._cache_mtime = self._mtime()
            return data
