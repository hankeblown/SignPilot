"""原生确认码展示对话框（仅展示 6 位确认码，不签发任何令牌）。

安全约束：
- 仅 Windows 且存在桌面会话时调用 MessageBoxW；无 GUI（SIGNPILOT_TEST_NO_GUI=1 / 非 Windows / 异常）返回 False。
- 对话框默认按钮为“否”，无论用户点击“是”还是“否”，返回值都不参与授权决策；
  唯一授权路径是人类读出 6 位确认码后由调用方通过 approval_code 输入。
"""
import os

MB_YESNO = 0x4
MB_ICONWARNING = 0x30
MB_DEFBUTTON2 = 0x100
MB_TOPMOST = 0x40000


def format_prompt(info: dict, code: str) -> str:
    info = info if isinstance(info, dict) else {}
    lines = ["SignPilot 请求人工授权", "请把下面 6 位确认码告诉 AI 或输入到终端：", ""]
    summary = info.get("summary") or []
    if summary:
        for s in summary:
            if not isinstance(s, dict):
                continue
            lines.append(f"能力：{s.get('name') or s.get('service')}（{s.get('service')}）")
            lines.append(f"风险：{s.get('risk')}")
            lines.append(f"主机：{', '.join(str(x) for x in (s.get('hosts') or []))}")
            lines.append(f"方法：{', '.join(str(x) for x in (s.get('methods') or []))}")
            lines.append(f"密钥：{', '.join(str(x) for x in (s.get('secrets') or [])) or '无'}")
            for u in (s.get("urls") or []):
                if isinstance(u, dict):
                    lines.append(f"目标：{u.get('method')} {u.get('url')}")
            lines.append("")
    else:
        lines.append("能力：" + ", ".join(str(x) for x in (info.get("services") or [])))
        lines.append("")
    lines.append(f"有效期：{info.get('expires_in') or info.get('ttl') or 60} 秒")
    lines.append(f"确认码：{code}")
    lines.append("")
    lines.append("注意：点击“是/否”都不会授权；只有人类读出确认码并输入后才可能执行。")
    return "\n".join(lines)


def show_approval_code(info: dict, code: str) -> bool:
    """在桌面弹窗展示能力信息与 6 位确认码；返回是否成功展示（不返回任何授权结果）。"""
    if os.environ.get("SIGNPILOT_TEST_NO_GUI") == "1":
        return False
    if os.name != "nt":
        return False
    try:
        import ctypes
        text = format_prompt(info, code)
        ctypes.windll.user32.MessageBoxW(
            None, text, "SignPilot 人工授权确认",
            MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2 | MB_TOPMOST,
        )
        return True
    except Exception:
        return False
