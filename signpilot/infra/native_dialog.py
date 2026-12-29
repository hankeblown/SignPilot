"""验证码仅交给桌面原生窗口。关闭窗口、重新显示或超时都不会授予权限。"""
import ctypes
import os
import threading
import time


def permission_text(info: dict) -> str:
    info = info if isinstance(info, dict) else {}
    sections = []
    risks = {"low": "低风险", "medium": "中风险", "high": "高风险"}
    for s in info.get("summary") or []:
        if not isinstance(s, dict):
            continue
        service = str(s.get("service") or "")
        name = str(s.get("name") or service)
        risk = str(s.get("risk") or "")
        label = name if service == name else f"{name}（{service}）"
        lines = [f"{label}  {risks.get(risk, risk)}".rstrip()]
        for key, desc in (("side_effects", "操作"), ("hosts", "主机"), ("methods", "方法"), ("secrets", "密钥")):
            if s.get(key):
                values = ["领取积分" if key == "side_effects" and x == "claim" else str(x) for x in s[key]]
                lines.append(f"{desc}：{', '.join(values)}")
        for u in s.get("urls") or []:
            if isinstance(u, dict):
                lines.append(f"目标：{u.get('method')} {u.get('url')}")
        sections.append("\n".join(lines))
    return "\n\n".join(sections) or "平台：" + "、".join(str(x) for x in (info.get("services") or []))


def format_prompt(info: dict, code: str) -> str:
    """The synchronous terminal/MCP prompt has no associated web input window."""
    ttl = info.get("expires_in") or info.get("ttl") or 60
    return (f"本次验证码    {code}\n有效期 {ttl} 秒。请核对权限，切勿转发。\n"
            "点击“确定”仅关闭此提示，不会执行领取。\n\n" + permission_text(info))


def prompt_position(area, width, height):
    """Keep the web input clear on wide displays, and the code in view on smaller ones."""
    left, top, right, bottom = area
    x = left + max(0, right - left - width - 16)
    y = top + max(0, (bottom - top - height) // 2)
    if right - left < 2 * (width + 16) + 560:
        y = top + max(0, min(16, bottom - top - height))
    return x, y


def _desktop_display():
    if os.name == "nt" and os.environ.get("SIGNPILOT_TEST_NO_GUI") != "1":
        from .approval_win import WindowsDisplay
        return WindowsDisplay()


def desktop_prompter(approvals, stop=None, owner_pid=None):
    """Use a separate UI thread so the dashboard stays interactive throughout."""
    def prompt(info, code):
        display = _desktop_display()
        if display is None:
            return False
        if owner_pid:
            display.bind_owner(owner_pid())
        approval_id = info["approval_id"]
        done = threading.Event()
        shown = threading.Event()

        def show():
            try:
                display.show(code, permission_text(info), info.get("expires_in") or 60)
            except Exception:
                # A prompt failure is reported to the UI. Never log the code.
                pass
            finally:
                approvals.prompt_closed(approval_id)
                done.set()

        worker = threading.Thread(target=show, name="SignPilotApproval", daemon=True)
        worker.start()

        def watch():
            while not done.is_set():
                if (stop and stop.is_set()) or not approvals.is_pending(approval_id) or not shown.is_set():
                    display.close(worker.native_id)
                if done.wait(0.1):
                    break

        deadline = time.monotonic() + 3.0
        try:
            while not done.wait(0.025) and time.monotonic() < deadline:
                if (stop and stop.is_set()) or not approvals.is_pending(approval_id):
                    break
                if display.visible(worker.native_id):
                    shown.set()
                    break
        finally:
            if not done.is_set():
                threading.Thread(target=watch, name="SignPilotApprovalExpiry", daemon=True).start()
        return shown.is_set() and approvals.is_pending(approval_id)

    return prompt


def show_approval_code(info: dict, code: str) -> bool:
    """Interactive terminal/MCP calls wait for dismissal before reading user input."""
    if os.name != "nt" or os.environ.get("SIGNPILOT_TEST_NO_GUI") == "1":
        return False
    try:
        user = ctypes.WinDLL("user32")
        user.MessageBoxW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
        return bool(user.MessageBoxW(None, format_prompt(info, code), "SignPilot 人工授权确认", 0x40030))
    except Exception:
        return False
