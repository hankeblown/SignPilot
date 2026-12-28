"""通知推送：策略过滤（总是/仅失败/仅新领/关闭）+ Windows Toast/气泡 + Bark/Server酱/企微/飞书/Webhook。"""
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
    """通过 WinRT Toast 发送系统通知（使用系统已注册的 PowerShell AppID，避免未注册 AppID 被静默丢弃）。"""
    if os.name != "nt":
        return False
    short_body = body.replace("\n", "  |  ")[:240]
    ps = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null;"
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime] | Out-Null;"
        "$xml=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        "$x=$xml.GetElementsByTagName('text');"
        "$x.Item(0).AppendChild($xml.CreateTextNode($args[0]))|Out-Null;"
        "$x.Item(1).AppendChild($xml.CreateTextNode($args[1]))|Out-Null;"
        "$toast=[Windows.UI.Notifications.ToastNotification]::new($xml);"
        "$appid='{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe';"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appid).Show($toast)"
    )
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-STA", "-Command", ps, title[:80], short_body],
                           timeout=15, capture_output=True, creationflags=0x08000000)
        return r.returncode == 0
    except Exception:
        return False


def send_desktop_popup_now(title: str, body: str, ok: bool = True) -> bool:
    """立即弹出自绘置顶提醒窗口（主通道），并后台异步发一条系统 Toast 进通知中心。"""
    shown = False
    try:
        from .toast_win import show_desktop_popup
        shown = bool(show_desktop_popup(title, body, duration_ms=10000, ok=ok))
    except Exception:
        shown = False
    # 系统通知异步补充（不阻塞界面返回），若自绘窗口不可用则同步兜底
    if os.name == "nt":
        import threading
        threading.Thread(target=send_toast, args=(title, body), daemon=True).start()
        return True
    return shown or send_toast(title, body)


def format_summary(results: list) -> tuple:
    ok = sum(1 for r in results if r.get("status") in OK_STATUSES)
    fail = sum(1 for r in results if r.get("status") == "FAILED")
    skipped = sum(1 for r in results if r.get("status") == "SKIPPED")
    new_amt = sum(int(r.get("amount") or 0) for r in results if r.get("status") == "CLAIMED" and r.get("amount"))
    if fail:
        title = f"⚠️ 签到有 {fail} 个没成功（另 {ok} 个正常）"
    elif new_amt:
        title = f"✅ 签到完成，新领 +{new_amt} 积分（共 {ok} 个正常）"
    else:
        title = f"签到汇报：{ok} 个正常"
    if skipped:
        title += f"，{skipped} 个跳过"
    lines = []
    for r in results:
        mark = {"CLAIMED": "✅", "ALREADY": "☑️", "DONE": "✅", "READY": "🟡", "FAILED": "❌", "SKIPPED": "⏭️"}.get(r.get("status"), "▫️")
        amt = ("（+%s）" % r["amount"]) if r.get("amount") and r.get("status") in ("CLAIMED", "ALREADY") else ""
        lines.append(f"{mark} {r.get('name', r.get('recipe_id'))}：{r.get('message')}{amt}")
    body = "\n".join(lines) or "本次无执行任务"
    return title, body, new_amt


def should_notify(cfg: dict, results: list, mode_override: str = "") -> bool:
    """按通知策略决定是否发汇总通知。测试推送直接绕过此函数。"""
    mode = (os.environ.get("NOTIFY_MODE") or mode_override or (cfg or {}).get("notify_mode") or "").strip().lower()
    if not mode:
        # 兼容旧配置：notify_on_run=False 时仅失败提醒，True 时总是提醒
        mode = "always" if (cfg or {}).get("notify_on_run") else "on_fail"
    if mode in ("off", "none", "false", "0"):
        return False
    if mode == "on_fail":
        return any(r.get("status") == "FAILED" for r in results)
    if mode == "on_new":
        return any(r.get("status") == "CLAIMED" for r in results)
    return True  # always


def _infer_type_from_url(url: str, default: str) -> str:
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


def send_notification(cfg: dict, vault, results: list, force: bool = False, tray_obj=None) -> dict:
    """发送汇总通知；force=True 用于用户点「发条测试消息」。"""
    cfg = cfg or {}
    if not force and not should_notify(cfg, results):
        return {"ok": True, "skipped": True, "message": "按通知策略本次不打扰"}

    title, body, _ = format_summary(results)
    webhook = (vault.get("notify.webhook") if vault else "") or cfg.get("notify_webhook", "")
    barks = vault.get("notify.bark") if vault else ""
    ntype = os.environ.get("NOTIFY_TYPE") or cfg.get("notify_type", "custom")
    if ntype == "custom":
        ntype = _infer_type_from_url(webhook or barks, "custom")

    desktop_on = cfg.get("desktop_toast", True)
    webhook_on = cfg.get("webhook_enabled", True)
    sent = {}

    if ntype == "desktop" or desktop_on:
        has_fail = any(r.get("status") == "FAILED" for r in results)
        sent["desktop"] = send_desktop_popup_now(title, body, ok=not has_fail)
        if ntype == "desktop":
            return {"ok": True, "detail": sent, "message": "桌面提醒窗口已弹出"}

    if not webhook_on:
        return {"ok": True, "detail": sent, "message": "仅桌面通知已按策略处理"}

    if not webhook and not barks:
        return {"ok": bool(sent.get("desktop")), "detail": sent, "message": "未填手机推送地址（只发了桌面通知）" if sent.get("desktop") else "未填推送地址"}

    try:
        if ntype == "bark":
            base = (webhook or barks).rstrip("/")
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
        remote_keys = [k for k in sent.keys() if k != "desktop"]
        ok_remote = all(sent[k] for k in remote_keys) if remote_keys else False
        return {"ok": ok_remote, "detail": sent,
                "message": "推送成功" if ok_remote else "手机/群推送失败，请检查地址（桌面通知已尝试发送）"}
    except Exception as exc:
        return {"ok": False, "detail": sent, "message": "推送出错：" + str(exc)[:160]}
