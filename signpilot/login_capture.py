"""登录小窗口捕获：弹出带 CDP 接口的独立 Edge 窗口，用户登录后自动抓取（含 HttpOnly）Cookie 并检测签到接口。

优势：
- 不受 Chrome/Edge 新版 Cookie 文件独占锁与 v20 App-Bound 加密限制——Cookie 由浏览器官方 DevTools 协议给出。
- 固定登录 profile 保留登录态：下次 Cookie 过期补登时无需重新扫码，秒过。
- 登录完成后自动关闭小窗口，不打扰主窗口，不触碰个人浏览器。
"""
import os
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse

from .cdp_client import CdpSession, find_page_ws, http_json
from .url_detector import detect_signin_from_url, normalize_url, _domain_match

NO_WINDOW = 0x08000000
_TASKS = {}
_LOCK = threading.RLock()
_CURRENT_PROC = None
_CURRENT_PORT = 0
_CANCEL = threading.Event()


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _login_profile_dir() -> str:
    override = os.environ.get("SIGNPILOT_LOGIN_PROFILE")
    if override:
        return override
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    return os.path.join(base, "SignPilot", "login-profile")


def _find_edge() -> str:
    pf = os.environ.get("PROGRAMFILES(x86)", r"C:\Program Files (x86)")
    pf2 = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    for p in (os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
              os.path.join(pf2, "Microsoft", "Edge", "Application", "msedge.exe"),
              os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Edge", "Application", "msedge.exe")):
        if p and os.path.isfile(p):
            return p
    return ""


def _close_login_browser(port: int, proc: subprocess.Popen = None):
    # 优先用官方 CDP Browser.close 优雅关闭整个浏览器实例
    try:
        tabs = http_json(port, "/json/version")
        ws_url = tabs.get("webSocketDebuggerUrl")
        if ws_url:
            s = CdpSession(ws_url, timeout=4)
            s.call("Browser.close")
            s.close()
            time.sleep(0.5)
    except Exception:
        pass
    if proc and proc.poll() is None:
        try:
            subprocess.run(["taskkill.exe", "/T", "/F", "/PID", str(proc.pid)],
                           capture_output=True, timeout=10, creationflags=NO_WINDOW)
        except Exception:
            pass


def _filter_cookies_for_host(all_cookies: list, target_host: str) -> str:
    by_name = {}
    for c in all_cookies:
        dom = (c.get("domain") or "").lower()
        if _domain_match(dom, target_host) or target_host.endswith("." + dom.lstrip(".")):
            name = c.get("name")
            val = c.get("value")
            if name and val is not None:
                by_name[name] = str(val)
    return "; ".join(f"{k}={v}" for k, v in by_name.items())


def start_auto_login_task(raw_url: str, name_hint: str = "", try_claim: bool = True, max_wait: int = 180) -> str:
    url = normalize_url(raw_url)
    with _LOCK:
        # 已有正在运行的任务：若是同 URL 直接复用 task_id，否则取消旧的
        for tid, t in list(_TASKS.items()):
            if t["status"] == "running":
                if t["url"] == url:
                    return tid
                _CANCEL.set()
                time.sleep(0.2)

        _CANCEL.clear()
        import secrets as _sec
        tid = _sec.token_urlsafe(10)
        _TASKS[tid] = {"status": "running", "stage": "opening", "url": url, "name": name_hint,
                       "try_claim": try_claim, "max_wait": max_wait, "message": "正在打开登录小窗口…"}
        # 只保留最近 10 个任务记录
        if len(_TASKS) > 20:
            for old in list(_TASKS.keys())[:-10]:
                if _TASKS[old]["status"] != "running":
                    _TASKS.pop(old, None)
    t = threading.Thread(target=_worker, args=(tid,), daemon=True)
    t.start()
    return tid


def get_task(tid: str) -> dict:
    with _LOCK:
        t = _TASKS.get(tid)
        return dict(t) if t else {"status": "error", "message": "任务不存在或已结束"}


def cancel_task(tid: str):
    t = get_task(tid)
    if t.get("status") == "running":
        _CANCEL.set()
    with _LOCK:
        if tid in _TASKS and _TASKS[tid]["status"] == "running":
            _TASKS[tid].update({"status": "cancelled", "message": "已取消登录小窗口"})


def _worker(tid: str):
    global _CURRENT_PROC, _CURRENT_PORT
    t = _TASKS[tid]
    url = t["url"]
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    port = _free_port()
    prof = _login_profile_dir()
    os.makedirs(prof, exist_ok=True)
    edge = _find_edge()
    if not edge:
        t.update({"status": "error", "message": "未找到 Microsoft Edge 浏览器，请改用下方「粘贴一条网络请求」方式。"})
        return

    # 启动前先通过 DevToolsActivePort + CDP Browser.close 清理上次残留的登录小窗口，避免 profile 被占
    from .edge_win import cleanup_profile_browser
    cleanup_profile_browser(prof, timeout=4.0)
    port = _free_port()
    flags = [
        edge, url, f"--user-data-dir={prof}", f"--remote-debugging-port={port}",
        "--window-size=980,760", "--no-first-run", "--no-default-browser-check",
        "--disable-sync", "--disable-extensions", "--disable-component-update",
    ]
    try:
        proc = subprocess.Popen(flags, creationflags=NO_WINDOW)
    except Exception as exc:
        t.update({"status": "error", "message": f"无法启动登录小窗口：{exc}"})
        return

    # 轮询调试端口 HTTP 就绪（不依赖 DevToolsActivePort 文件）
    port_ready = False
    for _ in range(75):
        try:
            http_json(port, "/json/version")
            port_ready = True
            break
        except Exception:
            time.sleep(0.2)
    if not port_ready:
        _close_login_browser(port, proc)
        t.update({"status": "error", "message": "登录小窗口调试端口初始化超时，请重试或使用手动粘贴方式。"})
        return

    _CURRENT_PROC, _CURRENT_PORT = proc, port
    t.update({"stage": "waiting_login",
              "message": "已弹出登录小窗口！请在里面登录你的网站（扫码或账号密码均可）。登录成功后软件会自动接着检测，你不用管别的。"})

    deadline = time.time() + int(t.get("max_wait", 180))
    last_rep = None
    try:
        while time.time() < deadline and not _CANCEL.is_set():
            time.sleep(2.0)
            if proc.poll() is not None:
                # 窗口被用户手动关掉：如果此前已经抓到有效 Cookie 就不算失败，否则提示被关
                if last_rep and last_rep.get("options"):
                    break
                t.update({"status": "cancelled", "message": "你关闭了登录小窗口，本次检测已取消。还没领上的话重新点一次即可。"})
                return

            try:
                ws_url = find_page_ws(port)
                if not ws_url:
                    continue
                s = CdpSession(ws_url, timeout=10)
                try:
                    s.call("Network.enable")
                    res = s.call("Storage.getCookies")
                    all_ck = res.get("cookies") or []
                    cookie_str = _filter_cookies_for_host(all_ck, host)
                finally:
                    s.close()

                t["message"] = f"小窗口已检测到 {cookie_str.count('=')} 个该站 Cookie，正在自动验证并寻找签到接口…" if cookie_str else t["message"]
                if not cookie_str:
                    continue

                # 只有拿到候选接口或明确非 401 才算登录有效，避免拿到初始匿名 Cookie 就误判成功
                rep = detect_signin_from_url(url, name_hint=t.get("name") or "", try_claim=t.get("try_claim", True),
                                            cookie_override=cookie_str, browser_label="内置登录小窗口")
                last_rep = rep
                if rep.get("options"):
                    best = rep["options"][0]
                    # 试领后明确 401 说明未登录，继续等待用户完成登录
                    if best.get("leaks"):
                        continue
                    if "401" in (best.get("sample") or "")[:40] and "未登录" in (best.get("sample") or ""):
                        continue
                    rep["cookie_found"] = True
                    rep["cookie_browser"] = "内置登录小窗口（自动捕获）"
                    rep["message"] = f"已自动抓取到登录信息（{cookie_str.count('=')} 个 Cookie，加密保存），找到 {len(rep['options'])} 个签到接口："
                    t.update({"status": "done", "stage": "done", "message": rep["message"], "result": rep})
                    return
            except Exception as exc:
                # 页面跳转中 WS 断开属正常，继续下一轮轮询
                t["message"] = f"正在等待页面稳定并检测登录状态…（{str(exc)[:30]}）"
                continue

        if _CANCEL.is_set():
            return
        if last_rep and last_rep.get("options"):
            t.update({"status": "done", "message": last_rep["message"], "result": last_rep})
        else:
            t.update({"status": "error",
                      "message": "等了 3 分钟还没能确认登录成功或找到签到接口。请确认已经在小窗口里登录好，然后重试；或用下方精准粘贴方式。"})
    finally:
        _close_login_browser(port, proc)
        _CURRENT_PROC, _CURRENT_PORT = None, 0
