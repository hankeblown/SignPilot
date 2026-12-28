"""通知：策略过滤 + 桌面弹窗/托盘气泡 + Bark / Server酱 / 企微 / 飞书 / 自定义 Webhook。"""
import os
import urllib.parse

from ..core.models import OK_STATUSES
from .http_client import HttpClient

MODE_OFF = "off"
MODE_ON_FAIL = "on_fail"
MODE_ON_NEW = "on_new"
MODE_ALWAYS = "always"
VALID_MODES = (MODE_OFF, MODE_ON_FAIL, MODE_ON_NEW, MODE_ALWAYS)


def windows_toasts_disabled() -> bool:
    """Best-effort hint only. The shell can accept a balloon without displaying a banner."""
    if os.name != "nt":
        return False
    import winreg
    try:
        path = r"Software\Microsoft\Windows\CurrentVersion\PushNotifications"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_QUERY_VALUE) as key:
            value, kind = winreg.QueryValueEx(key, "ToastEnabled")
        return kind == winreg.REG_DWORD and value == 0
    except OSError:
        return False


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


def infer_type(url: str, default: str = "custom") -> str:
    u = (url or "").lower()
    if "qyapi.weixin.qq.com" in u:
        return "wecom"
    if "open.feishu.cn" in u or "open.larksuite.com" in u:
        return "feishu"
    if "api.day.app" in u:
        return "bark"
    if "sctapi.ftqq.com" in u:
        return "serverchan"
    return default


def send_desktop_popup(title: str, body: str, ok: bool = True) -> bool:
    """Windows 右下角置顶提醒弹窗（纯 ctypes，无第三方依赖）。"""
    if os.name != "nt":
        return False
    try:
        from .toast_win import show_desktop_popup
        return bool(show_desktop_popup(title, body, duration_ms=9000, ok=ok))
    except Exception:
        return False


class Notifier:
    def __init__(self, settings, vault, http: HttpClient = None):
        self.settings = settings
        self.vault = vault
        self.http = http or HttpClient()
        # 桌面壳可注入自定义提醒（例如托盘气泡）；默认 None（CLI/测试不弹窗）
        self.desktop_fn = None

    def _webhook(self) -> str:
        try:
            hook = self.vault.get("notify.webhook", "")
        except Exception:
            hook = ""
        return str(hook or self.settings.get("webhook_url") or os.environ.get("SIGNPILOT_WEBHOOK") or "").strip()

    def _send_webhook(self, hook: str, ntype: str, title: str, body: str) -> bool:
        if ntype == "bark":
            base = hook.rstrip("/")
            u = f"{base}/{urllib.parse.quote(title)}/{urllib.parse.quote(body)}?group=SignPilot"
            r = self.http.request("GET", u, timeout=12)
            return 200 <= r.status < 300
        if ntype == "serverchan":
            u = hook if hook.startswith("http") else f"https://sctapi.ftqq.com/{hook}.send"
            data = urllib.parse.urlencode({"title": title, "desp": body}).encode("utf-8")
            r = self.http.request("POST", u, headers={"Content-Type": "application/x-www-form-urlencoded"}, body=data, timeout=12)
            return 200 <= r.status < 300
        if ntype == "wecom":
            r = self.http.request("POST", hook, json_body={"msgtype": "text", "text": {"content": title + "\n" + body}}, timeout=12)
            return r.status == 200 and '"errcode":0' in r.text.replace(" ", "")
        if ntype == "feishu":
            r = self.http.request("POST", hook, json_body={"msg_type": "text", "content": {"text": title + "\n" + body}}, timeout=12)
            return r.status == 200 and ('"code":0' in r.text.replace(" ", "") or '"StatusCode":0' in r.text.replace(" ", ""))
        r = self.http.request("POST", hook, json_body={"title": title, "text": title + "\n" + body, "content": body}, timeout=12)
        return 200 <= r.status < 300

    def notify(self, results: list, force: bool = False) -> dict:
        mode = os.environ.get("NOTIFY_MODE") or str(self.settings.get("notify_mode") or MODE_ON_FAIL)
        if not force and not should_notify(mode, results):
            return {"sent": False, "reason": "按通知策略本次不打扰", "mode": mode}
        title, body = format_summary(results)
        has_fail = any(r.get("status") == "FAILED" for r in results)
        sent = {}
        # 桌面提醒（仅桌面壳/显式注入时）
        if self.desktop_fn is not None and self.settings.get("desktop_toast", True):
            try:
                sent["desktop"] = bool(self.desktop_fn(title, body, not has_fail))
            except Exception:
                sent["desktop"] = False

        hook = self._webhook()
        ntype = str(self.settings.get("notify_type") or "custom").strip().lower()
        if ntype == "custom":
            ntype = infer_type(hook, "custom")
        error = ""
        if hook:
            try:
                ok_send = self._send_webhook(hook, ntype, title, body)
                sent[ntype] = ok_send
                if not ok_send:
                    error = f"{ntype} 推送失败：请检查 Webhook / Key 是否正确或是否被限流"
            except Exception as exc:
                sent[ntype] = False
                error = str(exc)[:120]
        remote_ok = any(v for k, v in sent.items() if k != "desktop")
        desktop_ok = bool(sent.get("desktop"))
        return {
            "sent": bool(remote_ok or desktop_ok or not hook),
            "webhook": bool(remote_ok),
            "desktop": desktop_ok,
            "error": error,
            "title": title,
            "body": body,
            "mode": mode,
            "channel": ntype,
        }
