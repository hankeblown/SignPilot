"""Windows 开机自启（注册表 HKCU Run）与启动命令解析。"""
import os
import sys

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "SignPilot"


def _project_root() -> str:
    # signpilot/interfaces/autostart.py -> signpilot-v2 根目录
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _build_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --background'
    root = _project_root()
    entry = os.path.join(root, "scripts", "exe_entry.py")
    py_dir = os.path.dirname(os.path.abspath(sys.executable))
    pythonw = os.path.join(py_dir, "pythonw.exe")
    exe = pythonw if os.path.isfile(pythonw) else sys.executable
    return f'"{exe}" "{entry}" --background'


def is_enabled() -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            val, _ = winreg.QueryValueEx(k, VALUE_NAME)
            return bool(val)
    except Exception:
        return False


def set_enabled(enabled: bool) -> bool:
    if os.name != "nt":
        raise OSError("开机自启仅支持 Windows")
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if enabled:
            winreg.SetValueEx(k, VALUE_NAME, 0, winreg.REG_SZ, _build_command())
        else:
            try:
                winreg.DeleteValue(k, VALUE_NAME)
            except OSError:
                pass
    return is_enabled()
