"""Edge 专用 profile 窗口管理：通过 DevToolsActivePort 精准连接、关闭残留实例、新开页面与聚焦。

不依赖窗口标题，不读取其他进程命令行，绝不使用 taskkill /IM 影响用户个人浏览器。
"""
import json
import os
import socket
import subprocess
import time
import urllib.parse
import urllib.request

from .cdp_client import CdpSession, http_json

_NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _port_file(profile_dir: str) -> str:
    return os.path.join(profile_dir, "sp_last_cdp_port.txt")


def _free_port() -> int:
    sk = socket.socket()
    sk.bind(("127.0.0.1", 0))
    p = sk.getsockname()[1]
    sk.close()
    return p


def read_cdp_port(profile_dir: str) -> int:
    # 优先读我们自己记录的端口文件，其次 Chromium 的 DevToolsActivePort
    for p in (_port_file(profile_dir), os.path.join(profile_dir, "DevToolsActivePort")):
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8") as fh:
                    v = int(fh.readline().strip())
                    if v:
                        return v
            except Exception:
                pass
    return 0


def close_edge_on_port(port: int) -> bool:
    """通过官方 CDP Browser.close 关闭指定调试端口对应的浏览器实例。"""
    if not port:
        return False
    try:
        ver = http_json(port, "/json/version")
        ws_url = ver.get("webSocketDebuggerUrl")
        if ws_url:
            s = CdpSession(ws_url, timeout=4)
            try:
                s.call("Browser.close")
            finally:
                s.close()
            return True
    except Exception:
        return False
    return False


def cleanup_profile_browser(profile_dir: str, timeout: float = 6.0):
    """若专用 profile 上还有上次残留的浏览器实例，优先用 CDP Browser.close 干净关闭。"""
    port = read_cdp_port(profile_dir)
    if not port:
        return
    # 确认该端口活着再关
    try:
        http_json(port, "/json/version")
    except Exception:
        # 陈旧文件，直接删除避免新实例读到旧端口
        try:
            os.remove(os.path.join(profile_dir, "DevToolsActivePort"))
        except Exception:
            pass
        return
    close_edge_on_port(port)
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            http_json(port, "/json/version")
            time.sleep(0.25)
        except Exception:
            break
    try:
        for dp in (os.path.join(profile_dir, "DevToolsActivePort"), _port_file(profile_dir)):
            if os.path.isfile(dp):
                os.remove(dp)
    except Exception:
        pass


def launch_edge_app(edge_exe: str, profile_dir: str, app_url: str, debug_port: int = 0,
                    app_mode: bool = True, extra_args=None) -> tuple:
    """启动（或复用）专用 profile Edge 并确保 app_url 页面存在，返回 (proc_or_none, cdp_port)。"""
    os.makedirs(profile_dir, exist_ok=True)
    if app_mode:
        cleanup_profile_browser(profile_dir)

    port = debug_port if debug_port else _free_port()
    port_arg = f"--remote-debugging-port={port}"
    flags = [
        edge_exe, f"--app={app_url}" if app_mode else app_url,
        f"--user-data-dir={profile_dir}",
        "--window-size=1120,800" if app_mode else "--window-size=980,760",
        "--no-first-run", "--no-default-browser-check",
        "--disable-extensions", "--disable-sync", "--disable-restore-session-state",
        "--disable-background-networking", "--disable-component-update",
        "--disable-features=Translate,msEdgeSync,EdgeSessionRestore",
        port_arg,
    ]
    if extra_args:
        flags.extend(extra_args)
    # 记录端口供下次启动清理残留专用浏览器实例
    try:
        with open(_port_file(profile_dir), "w") as fh:
            fh.write(str(port))
    except Exception:
        pass

    proc = subprocess.Popen(flags, creationflags=0x08000000)
    cdp_port = 0
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            http_json(port, "/json/version")
            cdp_port = port
            break
        except Exception:
            time.sleep(0.2)

    if cdp_port and app_mode:
        # 确保目标页面真实存在且是我们要的 URL（防止复用旧实例时停留在旧错误页）
        _ensure_page(cdp_port, app_url)
    return proc, cdp_port


def _list_pages(cdp_port: int) -> list:
    try:
        tabs = http_json(cdp_port, "/json/list")
        return [t for t in tabs if t.get("type") == "page"] if isinstance(tabs, list) else []
    except Exception:
        return []


def _ensure_page(cdp_port: int, app_url: str):
    for _ in range(30):
        pages = _list_pages(cdp_port)
        if any((t.get("url") or "").startswith(app_url) for t in pages):
            return
        time.sleep(0.25)
    # 30 次里没自动出现则显式 /json/new（PUT）打开新页面
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{cdp_port}/json/new?{urllib.parse.quote(app_url, safe='')}", method="PUT")
        _NO_PROXY.open(req, timeout=4).read()
    except Exception:
        pass


def app_window_open(cdp_port: int, app_url: str) -> bool:
    """判断当前专用 profile 的浏览器里是否开着本应用的页面（用 URL 判定，绝不受错误页标题干扰）。"""
    if not cdp_port:
        return False
    return any((t.get("url") or "").startswith(app_url) for t in _list_pages(cdp_port))


def focus_app_page(cdp_port: int, app_url: str) -> bool:
    for t in _list_pages(cdp_port):
        if (t.get("url") or "").startswith(app_url):
            try:
                s = CdpSession(t["webSocketDebuggerUrl"], timeout=4)
                s.call("Page.enable")
                s.call("Page.bringToFront")
                s.close()
                # 尽量恢复最小化窗口
                return True
            except Exception:
                return False
    return False
