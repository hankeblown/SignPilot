"""通知推送：Windows 桌面 Toast + Bark / Server酱 / 企业微信 / 飞书 / 自定义 Webhook（纯标准库）。"""
import json
import os
import subprocess
import urllib.parse
import urllib.request

from .models import OK_STATUSES


def _post_json(url: str, payload: dict, headers: dict = None, timeout: int = 15):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    h = {"Content-Type": "application/json; charset=utf-8"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=data, headers=h, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read(65536).decode("utf-8", "replace")


def send_toast(title: str, body: str):
    """Windows 无第三方依赖 Toast（通过 PowerShell WinRT API）。"""
    if os.name != "nt":
        return False
    ps = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null;"
        "$t=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        "$x=$t.GetElementsByTagName('text');$x.Item(0).AppendChild($t.CreateTextNode($args[0]))|Out-Null;"
        "$x.Item(1).AppendChild($t.CreateTextNode($args[1]))|Out-Null;"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('SignPilot').Show([Windows.UI.Notifications.ToastNotification]::new($t))"
    )
    try:
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps, title[:80], body[:200]],
                       timeout=12, capture_output=True, creationflags=0x08000000)
        return True
    except Exception:
        return False


def format_summary(results: list) -> tuple:
    ok = sum(1 for r in results if r.get("status") in OK_STATUSES)
    fail = sum(1 for r in results if r.get("status") == "FAILED")
    total_amt = sum(int(r.get("amount") or 0) for r in results if r.get("status") in ("CLAIMED",))
    title = "SignPilot 签到完成：%d 成功%s" % (ok, (" / %d 失败" % fail) if fail else "")
    lines = []
    for r in results:
        mark = {"CLAIMED": "✅", "ALREADY": "☑️", "DONE": "✅", "READY": "🟡", "FAILED": "❌"}.get(r.get("status"), "▫️")
        amt = ("（+%s）" % r["amount"]) if r.get("amount") and r.get("status") in ("CLAIMED", "ALREADY") else ""
        lines.append(f"{mark} {r.get('name', r.get('recipe_id'))}：{r.get('message')}{amt}")
    body = "\n".join(lines) or "本次无执行任务"
    return title, body, total_amt


def _infer_type_from_url(url: str, default: str) -> str:
    u = (url or "").lower()
    if "qyapi.weixin.qq.com" in u:
        return "wecom"
    if "open.feishu.cn" in u or "open.larksuite.com" in u:
        return "feishu"
    if "api.day.app" in u or (u.endswith("day.app") and u.count("/") >= 3):
        return "bark"
    if "sctapi.ftqq.com" in u:
        return "serverchan"
    return default


def send_notification(cfg: dict, vault, results: list, force: bool = False) -> dict:
    cfg = cfg or {}
    # 推送 Webhook 优先从 vault / 环境变量读取（不落 config 明文）
    webhook = (vault.get("notify.webhook") if vault else "") or cfg.get("notify_webhook", "")
    barks = vault.get("notify.bark") if vault else ""
    ntype = os.environ.get("NOTIFY_TYPE") or cfg.get("notify_type", "custom")
    if ntype == "custom":
        ntype = _infer_type_from_url(webhook or barks, "custom")

    title, body, _ = format_summary(results)
    sent = {}
    # 云端 Linux（无桌面环境）自动跳过 Toast
    if ntype in ("desktop", "all") or (cfg.get("desktop_toast", True) and os.name == "nt"):
        sent["desktop"] = send_toast(title, body)

    if ntype == "desktop":
        return {"ok": bool(sent.get("desktop", True)), "detail": sent}

    if not webhook and not barks:
        return {"ok": False, "detail": sent, "message": "未配置推送 Webhook 或 Bark 地址（vault key: notify.webhook）"}

    try:
        if ntype == "bark":
            base = (barks or webhook).rstrip("/")
            u = f"{base}/{urllib.parse.quote(title)}/{urllib.parse.quote(body)}?group=SignPilot"
            with urllib.request.urlopen(u, timeout=15) as r:
                sent["bark"] = r.status == 200
        elif ntype == "serverchan":
            key = (webhook or "").strip()
            u = key if key.startswith("http") else f"https://sctapi.ftqq.com/{key}.send"
            data = urllib.parse.urlencode({"title": title, "desp": body}).encode("utf-8")
            with urllib.request.urlopen(urllib.request.Request(u, data=data), timeout=15) as r:
                sent["serverchan"] = r.status == 200
        elif ntype == "wecom":
            code, raw = _post_json(webhook, {"msgtype": "text", "text": {"content": title + "\n" + body}})
            sent["wecom"] = code == 200 and '"errcode":0' in raw.replace(" ", "")
        elif ntype == "feishu":
            code, raw = _post_json(webhook, {"msg_type": "text", "content": {"text": title + "\n" + body}})
            sent["feishu"] = code == 200 and ('"code":0' in raw.replace(" ", "") or '"StatusCode":0' in raw.replace(" ", ""))
        else:
            code, raw = _post_json(webhook, {"title": title, "text": title + "\n" + body, "content": body})
            sent["custom"] = 200 <= code < 300
        return {"ok": bool(sent) and all(sent.values()), "detail": sent}
    except Exception as exc:
        return {"ok": False, "detail": sent, "message": str(exc)[:200]}
