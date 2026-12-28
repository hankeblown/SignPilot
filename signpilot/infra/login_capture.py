"""登录小窗口：弹出带 CDP 接口的独立 Edge，用户登录后自动抓取该站 Cookie 并检测签到接口。

- 独立 profile（<home>/login-profile），不碰个人浏览器；
- 通过官方 DevTools 协议 Storage.getCookies 读取（含 HttpOnly），不读 Cookie 文件；
- 检测完成后自动关闭小窗口。
"""
import os
import secrets as _sec
import socket
import subprocess
import threading
import time
import urllib.parse

from . import edge_win
from .cdp_client import CdpSession, find_page_ws, http_json
from .url_detect import detect_signin, domain_match, normalize_url

NO_WINDOW = 0x08000000
_TASKS = {}
_LOCK = threading.RLock()


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _find_edge() -> str:
    """优先 Edge，其次 Chrome（登录小窗口与 CDP 抓取两者都兼容）。"""
    pf = os.environ.get("PROGRAMFILES(x86)", r"C:\Program Files (x86)")
    pf2 = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    local = os.environ.get("LOCALAPPDATA", "")
    for p in (os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
              os.path.join(pf2, "Microsoft", "Edge", "Application", "msedge.exe"),
              os.path.join(local, "Microsoft", "Edge", "Application", "msedge.exe"),
              os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
              os.path.join(pf2, "Google", "Chrome", "Application", "chrome.exe"),
              os.path.join(local, "Google", "Chrome", "Application", "chrome.exe")):
        if p and os.path.isfile(p):
            return p
    return ""


def _filter_cookies(all_cookies: list, target_host: str) -> str:
    by_name = {}
    for c in all_cookies:
        dom = (c.get("domain") or "").lower()
        if domain_match(dom, target_host) or target_host.endswith("." + dom.lstrip(".")):
            name, val = c.get("name"), c.get("value")
            if name and val is not None:
                by_name[name] = str(val)
    return "; ".join(f"{k}={v}" for k, v in by_name.items())


def _close_browser(port: int, proc=None):
    try:
        edge_win.close_edge_on_port(port)
        time.sleep(0.4)
    except Exception:
        pass
    if proc is not None and proc.poll() is None:
        try:
            proc.kill()
        except Exception:
            pass


def start_auto_login(runtime, raw_url: str, name_hint: str = "", max_wait: int = 180) -> str:
    url = normalize_url(raw_url)
    with _LOCK:
        for tid, t in list(_TASKS.items()):
            if t["status"] == "running":
                if t["url"] == url:
                    return tid
                t["cancel"].set()
        tid = _sec.token_urlsafe(10)
        _TASKS[tid] = {
            "status": "running", "stage": "opening", "url": url, "name": name_hint,
            "message": "正在打开登录小窗口…", "result": None, "cancel": threading.Event(),
            "runtime": runtime, "max_wait": max_wait,
        }
        if len(_TASKS) > 20:
            for old in list(_TASKS.keys())[:-10]:
                if _TASKS[old]["status"] != "running":
                    _TASKS.pop(old, None)
    threading.Thread(target=_worker, args=(tid,), daemon=True).start()
    return tid


def get_task(tid: str) -> dict:
    with _LOCK:
        t = _TASKS.get(tid)
        if not t:
            return {"status": "error", "message": "任务不存在或已结束"}
        return {k: v for k, v in t.items() if k not in ("cancel", "runtime")}


def cancel_task(tid: str):
    with _LOCK:
        t = _TASKS.get(tid)
        if not t:
            return
        t["cancel"].set()
        if t["status"] == "running":
            t.update({"status": "cancelled", "message": "已取消登录小窗口"})


def _worker(tid: str):
    with _LOCK:
        t = _TASKS[tid]
        runtime = t["runtime"]
        cancel = t["cancel"]
        url = t["url"]
        name_hint = t["name"]
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    prof = os.path.join(runtime.home, "login-profile")
    os.makedirs(prof, exist_ok=True)
    edge = _find_edge()
    if not edge:
        t.update({"status": "error", "message": "未找到 Microsoft Edge 浏览器，请改用 cURL 导入方式。"})
        return
    try:
        edge_win.cleanup_profile_browser(prof, timeout=3.0)
    except Exception:
        pass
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
    ready = False
    for _ in range(75):
        try:
            http_json(port, "/json/version")
            ready = True
            break
        except Exception:
            time.sleep(0.2)
    if not ready:
        _close_browser(port, proc)
        t.update({"status": "error", "message": "登录小窗口初始化超时，请重试或使用 cURL 导入。"})
        return
    t.update({"stage": "waiting_login",
              "message": "已弹出登录小窗口！请在里面登录你的网站（扫码或账号密码均可），登录成功后会自动检测。"})
    deadline = time.time() + int(t.get("max_wait", 180))
    last_rep = None
    last_cookie = None
    last_detect_at = 0.0
    MIN_DETECT_INTERVAL = 25.0  # 两次检测之间至少间隔 25 秒，且只在 Cookie 变化时触发
    try:
        while time.time() < deadline and not cancel.is_set():
            time.sleep(1.5)
            if proc.poll() is not None:
                if last_rep and last_rep.get("options"):
                    break
                t.update({"status": "cancelled", "message": "你关闭了登录小窗口，本次检测已取消。"})
                return
            try:
                ws_url = find_page_ws(port)
                if not ws_url:
                    continue
                s = CdpSession(ws_url, timeout=10)
                try:
                    res = s.call("Storage.getCookies")
                    all_ck = res.get("cookies") or []
                    cookie_str = _filter_cookies(all_ck, host)
                finally:
                    s.close()
                if not cookie_str:
                    continue
                # 只有 Cookie 发生变化且满足最小间隔时才调用检测，避免每 2 秒轰炸目标站
                if cookie_str == last_cookie:
                    continue
                if last_detect_at and (time.time() - last_detect_at) < MIN_DETECT_INTERVAL:
                    last_cookie = cookie_str
                    t["message"] = "登录信息已变化，等待页面稳定后检测…"
                    continue
                last_cookie = cookie_str
                last_detect_at = time.time()
                t["message"] = f"已检测到 {cookie_str.count('=')} 个该站 Cookie，正在自动验证并寻找签到接口…"
                rep = detect_signin(runtime, url, name_hint=name_hint, cookie_override=cookie_str,
                                    browser_label="内置登录小窗口")
                last_rep = rep
                if rep.get("options"):
                    best = rep["options"][0]
                    sample = (best.get("sample") or "")[:80]
                    if "401" in sample and "未登录" in sample:
                        continue
                    t.update({"status": "done", "stage": "done", "result": rep,
                              "message": f"已自动抓取登录信息，找到 {len(rep['options'])} 个疑似签到接口。"})
                    return
            except Exception as exc:
                t["message"] = f"正在等待页面稳定并检测登录状态…（{str(exc)[:30]}）"
                continue
        if cancel.is_set():
            return
        if last_rep and last_rep.get("options"):
            t.update({"status": "done", "result": last_rep, "message": last_rep.get("message", "检测完成")})
        else:
            t.update({"status": "error", "message": "等待超时，未能确认登录成功或找到签到接口；可改用 cURL 导入。"})
    finally:
        _close_browser(port, proc)


def clear_login_profile(runtime) -> dict:
    """清理登录小窗口的持久化 profile（含所有历史站点登录态）。"""
    import shutil
    prof = os.path.join(runtime.home, "login-profile")
    if not os.path.isdir(prof):
        return {"ok": True, "removed": False, "message": "登录小窗口数据目录不存在"}
    try:
        edge_win.cleanup_profile_browser(prof, timeout=2.0)
    except Exception:
        pass
    shutil.rmtree(prof, ignore_errors=True)
    return {"ok": True, "removed": not os.path.isdir(prof), "message": "已清理登录小窗口保存的所有站点登录态"}
