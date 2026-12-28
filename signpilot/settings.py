"""用户设置：JSON 持久化，仅保存非敏感参数（敏感值一律走 Vault）。"""
import json
import os
import threading

DEFAULTS = {
    "concurrency": 4,
    "timeout_sec": 15,
    "minutes_per_platform": 1.5,
    "notify_mode": "on_fail",       # off | on_fail | on_new | always
    "allow_local_code": False,      # 是否允许 command/python 本地能力
    "webhook_url": "",
    "theme": "light",
}


class Settings:
    def __init__(self, path: str):
        self.path = str(path)
        self._lock = threading.RLock()

    def load(self) -> dict:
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
        return data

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
            return data
