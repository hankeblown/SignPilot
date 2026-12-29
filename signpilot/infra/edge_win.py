"""Edge 专用 profile 窗口管理：通过 DevToolsActivePort 精准连接、关闭残留实例、启动与聚焦独立窗口。

不依赖窗口标题，不读取其他进程命令行，绝不使用 taskkill /IM 影响用户个人浏览器。
"""
import os
import socket
import subprocess
import time
import urllib.parse

from .cdp_client import CdpSession, http_json

# Windows may wait more than two seconds to refuse a closed loopback port.
# Only the local discovery probes use this limit. CDP commands keep their own timeouts.
_PROBE_TIMEOUT = 0.25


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
    markers = (os.path.join(profile_dir, "DevToolsActivePort"), _port_file(profile_dir))
    try:
        http_json(port, "/json/version", timeout=_PROBE_TIMEOUT)
    except Exception:
        pass
    else:
        close_edge_on_port(port)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                http_json(port, "/json/version", timeout=_PROBE_TIMEOUT)
                time.sleep(0.15)
            except Exception:
                break
    for marker in markers:
        try:
            os.remove(marker)
        except OSError:
            pass


def launch_edge_app(edge_exe: str, profile_dir: str, app_url: str, debug_port: int = 0,
                    app_mode: bool = True, extra_args=None) -> tuple:
    """仅通过启动参数导航一次，返回进程与指定的调试端口。"""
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
    # 浏览器异步启动。入口会通过 302 清除一次性令牌，禁止另开普通网页补偿。
    return proc, port


def _list_pages(cdp_port: int) -> list:
    try:
        tabs = http_json(cdp_port, "/json/list", timeout=_PROBE_TIMEOUT)
        return [t for t in tabs if t.get("type") == "page"] if isinstance(tabs, list) else []
    except Exception:
        return []


def _is_app_page(url: str, app_url: str) -> bool:
    """只认可启动地址和同一服务换取 Cookie 后的根页面。"""
    if not url or not app_url:
        return False
    try:
        actual = urllib.parse.urlsplit(url)
        entry = urllib.parse.urlsplit(app_url)
    except ValueError:
        return False
    return (actual.scheme == entry.scheme == "http" and actual.netloc == entry.netloc
            and actual.path == entry.path == "/" and actual.query in ("", entry.query))


def app_window_open(cdp_port: int, app_url: str) -> bool:
    """判断当前专用 profile 的浏览器里是否开着本应用的页面（用 URL 判定，绝不受错误页标题干扰）。"""
    if not cdp_port:
        return False
    return any(_is_app_page(t.get("url"), app_url) for t in _list_pages(cdp_port))


def app_browser_pid(cdp_port: int, app_url: str):
    """Identify this app's actual browser after Edge hands off from its launcher."""
    if not app_window_open(cdp_port, app_url):
        return None
    try:
        version = http_json(cdp_port, "/json/version", timeout=_PROBE_TIMEOUT)
        ws = version.get("webSocketDebuggerUrl", "")
        if not ws.startswith(f"ws://127.0.0.1:{cdp_port}/devtools/browser/"):
            return None
        session = CdpSession(ws, timeout=_PROBE_TIMEOUT)
        try:
            processes = session.call("SystemInfo.getProcessInfo").get("processInfo", [])
            for process in processes:
                if process.get("type") == "browser" and int(process["id"]) > 0:
                    return int(process["id"])
        finally:
            session.close()
    except Exception:
        # An unowned prompt is still available when the browser is closing.
        return None


def focus_app_page(cdp_port: int, app_url: str) -> bool:
    for t in _list_pages(cdp_port):
        if _is_app_page(t.get("url"), app_url):
            try:
                s = CdpSession(t["webSocketDebuggerUrl"], timeout=4)
                try:
                    s.call("Page.bringToFront")
                    return True
                finally:
                    s.close()
            except Exception:
                return False
    return False
