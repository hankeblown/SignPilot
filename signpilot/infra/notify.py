"""通知：按策略决定是否打扰，支持控制台与自定义 Webhook。"""
import json
import os

from ..core.models import OK_STATUSES
from .http_client import HttpClient

MODE_OFF = "off"
MODE_ON_FAIL = "on_fail"
MODE_ON_NEW = "on_new"
MODE_ALWAYS = "always"
VALID_MODES = (MODE_OFF, MODE_ON_FAIL, MODE_ON_NEW, MODE_ALWAYS)


def should_notify(mode: str, results: list) -> bool:
    mode = (mode or MODE_ON_FAIL).strip().lower()
    if mode in ("none", "false", "0"):
        mode = MODE_OFF
    if mode == MODE_OFF:
        return False
    if mode == MODE_ON_FAIL:
        return any(r.get("status") == "FAILED" for r in results)
    if mode == MODE_ON_NEW:
        return any(r.get("status") == "CLAIMED" for r in results)
    return True


def format_summary(results: list) -> tuple:
    ok = sum(1 for r in results if r.get("status") in OK_STATUSES)
    fail = sum(1 for r in results if r.get("status") == "FAILED")
    real = sum(int(r.get("amount_real") or 0) for r in results if r.get("status") == "CLAIMED")
    if fail:
        title = f"SignPilot：{fail} 个任务失败（{ok} 个正常）"
    elif real:
        title = f"SignPilot：新捕获 +{real}（{ok} 个正常）"
    else:
        title = f"SignPilot：{ok} 个任务正常"
    lines = []
    for r in results:
        name = r.get("name") or r.get("service_id") or "?"
        msg = r.get("message") or r.get("status")
        amt = f"（真实 +{r['amount_real']}）" if r.get("amount_real") else ""
        lines.append(f"- {name}：{r.get('status')} · {msg}{amt}")
    return title, "\n".join(lines) or "本轮没有任务"


class Notifier:
    def __init__(self, settings, vault, http: HttpClient = None):
        self.settings = settings
        self.vault = vault
        self.http = http or HttpClient()

    def _webhook(self) -> str:
        return str(self.settings.get("webhook_url") or os.environ.get("SIGNPILOT_WEBHOOK") or "").strip()

    def notify(self, results: list, force: bool = False) -> dict:
        mode = str(self.settings.get("notify_mode") or MODE_ON_FAIL)
        if not force and not should_notify(mode, results):
            return {"sent": False, "reason": "按通知策略本次不打扰", "mode": mode}
        title, body = format_summary(results)
        hook = self._webhook()
        sent_webhook = False
        error = ""
        if hook:
            try:
                resp = self.http.request(
                    "POST", hook,
                    json_body={"title": title, "text": title + "\n" + body, "content": body},
                    timeout=10, retries=1,
                )
                sent_webhook = 200 <= resp.status < 300
            except Exception as exc:
                error = str(exc)[:120]
        return {
            "sent": sent_webhook or not hook,
            "webhook": sent_webhook,
            "error": error,
            "title": title,
            "body": body,
            "mode": mode,
        }
