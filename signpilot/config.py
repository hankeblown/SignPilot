"""用户配置读写（仅保存非敏感参数；敏感项一律走 vault）。"""
import json
import os
import threading

from . import CONFIG_PATH, DEFAULT_CONFIG

_lock = threading.RLock()
_EDITABLE_KEYS = set(DEFAULT_CONFIG.keys()) | {"recipe_config", "notify_webhook", "desktop_toast"}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    try:
        if os.path.isfile(CONFIG_PATH):
            saved = json.load(open(CONFIG_PATH, encoding="utf-8"))
            if isinstance(saved, dict):
                cfg.update({k: v for k, v in saved.items() if k in _EDITABLE_KEYS})
    except Exception:
        pass
    return cfg


def save_config(updates: dict) -> dict:
    with _lock:
        cfg = load_config()
        for k, v in (updates or {}).items():
            if k in _EDITABLE_KEYS:
                cfg[k] = v
        os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_PATH)
        return cfg
