"""SignPilot —— AI 时代的多平台签到与积分自动驾驶（纯标准库）。"""
import os
import sys

APP_NAME = "SignPilot"
APP_TITLE = "SignPilot · 积分领航"
VERSION = "1.0.0"

FROZEN = getattr(sys, "frozen", False)
PKG_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_ROOT = os.path.dirname(PKG_DIR)
BUNDLE_DIR = getattr(sys, "_MEIPASS", SRC_ROOT)

WORK_DIR = os.environ.get("SIGNPILOT_HOME") or (
    os.path.dirname(os.path.abspath(sys.executable)) if FROZEN else SRC_ROOT
)
DATA_DIR = os.path.join(WORK_DIR, "data")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
DB_PATH = os.path.join(DATA_DIR, "history.db")
VAULT_PATH = os.path.join(DATA_DIR, "vault.bin")
CUSTOM_RECIPES_DIR = os.path.join(WORK_DIR, "custom_recipes")
BUNDLED_RECIPES_DIR = os.path.join(BUNDLE_DIR, "recipes")
WEB_DIR = os.path.join(BUNDLE_DIR, "signpilot", "web")

DEFAULT_CONFIG = {
    "auto_exit": True,
    "exit_delay_ms": 3000,
    "concurrency": 3,
    "timeout_sec": 60,
    "retry": 1,
    "theme": "light",
    "schedule_enabled": False,
    "schedule_time": "09:05",
    "minutes_per_platform": 1.5,
    "notify_on_run": True,
    "notify_mode": "always",
    "notify_type": "custom",
    "ai_base_url": "",
    "ai_model": "",
    "disabled": [],
    "recipe_enabled": {},
    "hide_tip": False,
    "schedule_times": "",
    "schedule_catchup": True,
    "webhook_enabled": True,
}


def ensure_dirs():
    for d in (DATA_DIR, CUSTOM_RECIPES_DIR):
        os.makedirs(d, exist_ok=True)
