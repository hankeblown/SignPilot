"""本地 Web 控制台 API：随机会话令牌 + Host/Origin 校验 + 无 CORS。"""
import json
import os
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .. import __version__
from ..core.errors import PolicyError
from ..infra.notify import windows_toasts_disabled
from ..infra.vault import redact
from ..settings import valid_refresh_quiet_hours

WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")

_AI_PENDING = {}
_AI_LOCK = threading.Lock()


class ApiServer:
    def __init__(self, runtime, port: int = 0, on_open_window=None, on_shutdown=None, on_open_client=None,
                 updater=None):
        self.runtime = runtime
        self.updater = None if runtime.demo else updater
        self.on_open_window = on_open_window
        self.on_shutdown = on_shutdown
        self.on_open_client = on_open_client
        self.token = secrets.token_urlsafe(32)
        self.sessions = {}
        self._sessions_lock = threading.Lock()
        self.httpd = None
        self.port = 0
        self._port_req = port
        self._thread = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/?token={self.token}"

    def start(self) -> int:
        handler = self._make_handler()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self._port_req), handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._thread.start()
        return self.port

    def stop(self):
        if self.httpd:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass

    def state_payload(self) -> dict:
        rt = self.runtime
        rep = rt.ledger.report(days=30)
        from .scheduler import next_run_info
        from . import autostart
        from ..infra.client_login import CLIENTS
        try:
            auto_on = not rt.demo and autostart.is_enabled()
        except Exception:
            auto_on = False
        cfg = rt.settings.load()
        desktop = not rt.demo and rt.notifier.desktop_fn is not None
        return {
            "ok": True,
            "version": __version__,
            "active": rt.runner.active,
            "demo": rt.demo,
            "desktop": desktop,
            "updater": self.updater.state() if self.updater else None,
            "login_clients": list(CLIENTS) if self.on_open_client and not rt.demo else [],
            "windows_toasts_disabled": desktop and windows_toasts_disabled(),
            "pending_approval": rt.approvals.pending_summary(),
            "services": rt.state_services(),
            "stats": rep,
            "heatmap": rep["heatmap"],
            "daily": rep["daily"],
            "logs": rt.runner.logs_list()[-120:],
            "audits": rt.ledger.audits(30),
            "consents": rt.ledger.list_consents(),
            "settings": cfg,
            "schedule_next": next_run_info(cfg),
            "autostart": auto_on,
            "registry_errors": rt.registry.errors(),
            "vault_status": rt.vault.status(),
            "home": rt.home,
        }

    def _make_handler(self):
        srv = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):
                pass

            def _cookie_session_ok(self) -> bool:
                raw = self.headers.get("Cookie") or ""
                now = time.time()
                for part in raw.split(";"):
                    if "=" not in part:
                        continue
                    k, v = part.strip().split("=", 1)
                    if k != "sp_session" or not v:
                        continue
                    with srv._sessions_lock:
                        exp = srv.sessions.get(v)
                        if exp and exp > now:
                            return True
                        if exp:
                            srv.sessions.pop(v, None)
                return False

            def _sec_ok(self) -> bool:
                host = (self.headers.get("Host") or "").split(":")[0].lower()
                if host not in ("127.0.0.1", "localhost"):
                    return False
                origin = self.headers.get("Origin")
                if origin:
                    oh = (urllib.parse.urlparse(origin).hostname or "").lower()
                    if oh not in ("127.0.0.1", "localhost"):
                        return False
                if self.path.startswith("/api/"):
                    tok = self.headers.get("X-SignPilot-Token") or ""
                    header_ok = bool(tok) and secrets.compare_digest(tok, srv.token)
                    if not header_ok and not self._cookie_session_ok():
                        return False
                return True

            def _json(self, code: int, obj: dict):
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("X-Frame-Options", "DENY")
                    if code == 403:
                        self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(body)
                except Exception:
                    pass

            def _body(self) -> dict:
                n = int(self.headers.get("Content-Length") or 0)
                if not 0 <= n <= 1_000_000:
                    raise ValueError("请求体长度无效")
                raw = self.rfile.read(n) if n else b"{}"
                data = json.loads(raw.decode("utf-8") or "{}")
                if not isinstance(data, dict):
                    raise ValueError("请求体必须是 JSON 对象")
                return data

            def do_OPTIONS(self):
                self.send_response(405)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self):
                if not self._sec_ok():
                    return self._json(403, {"ok": False, "message": "拒绝访问：令牌或来源校验失败"})
                u = urllib.parse.urlparse(self.path)
                path = u.path
                if path in ("/", "/index.html"):
                    qs = urllib.parse.parse_qs(u.query)
                    tok = (qs.get("token") or [""])[0]
                    if tok:
                        if not secrets.compare_digest(tok, srv.token):
                            return self._json(403, {"ok": False, "message": "拒绝访问：令牌校验失败"})
                        sid = secrets.token_urlsafe(32)
                        now = time.time()
                        with srv._sessions_lock:
                            for k in [k for k, v in srv.sessions.items() if v < now]:
                                srv.sessions.pop(k, None)
                            srv.sessions[sid] = now + 12 * 3600
                        self.send_response(302)
                        self.send_header("Location", "/")
                        self.send_header("Set-Cookie", f"sp_session={sid}; HttpOnly; SameSite=Strict; Path=/; Max-Age=43200")
                        self.send_header("Cache-Control", "no-store")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    return self._index()
                if path == "/style.css":
                    return self._static("style.css", "text/css; charset=utf-8")
                if path in ("/app.js", "/dashboard.js"):
                    return self._static(path[1:], "application/javascript; charset=utf-8")
                if path == "/favicon.ico":
                    return self._static("favicon.ico", "image/vnd.microsoft.icon")
                if path == "/api/state":
                    return self._json(200, srv.state_payload())
                if path == "/api/ledger":
                    qs = urllib.parse.parse_qs(u.query)
                    limit = int((qs.get("limit") or ["80"])[0])
                    return self._json(200, {"ok": True, "rows": srv.runtime.ledger.recent(limit)})
                if path == "/api/report":
                    qs = urllib.parse.parse_qs(u.query)
                    days = int((qs.get("days") or ["30"])[0])
                    return self._json(200, {"ok": True, **srv.runtime.ledger.report(days=days)})
                if path == "/api/audits":
                    return self._json(200, {"ok": True, "rows": srv.runtime.ledger.audits(80)})
                if path == "/api/health":
                    return self._json(200, {"ok": True, "version": __version__})
                if path == "/api/url/auto_status":
                    from ..infra.login_capture import get_task
                    qs = urllib.parse.parse_qs(u.query)
                    tid = (qs.get("task_id") or [""])[0]
                    return self._json(200, {"ok": True, "task": get_task(tid)})
                if path == "/api/capability/yaml":
                    from .. import yamlutil
                    qs = urllib.parse.parse_qs(u.query)
                    cid = (qs.get("id") or [""])[0]
                    cap = srv.runtime.registry.get(cid)
                    raw = getattr(cap, "raw", None) if cap is not None else None
                    if not isinstance(raw, dict) or "request" not in raw:
                        return self._json(404, {"ok": False, "message": "该能力不是 YAML 配方"})
                    return self._json(200, {"ok": True, "yaml": yamlutil.dump_yaml(raw)})
                return self._json(404, {"ok": False, "message": "Not Found"})

            def do_POST(self):
                if not self._sec_ok():
                    # Do not leave an expired console request's body on an
                    # HTTP/1.1 connection. On Windows closing a socket with
                    # unread input can also discard the response. Never parse
                    # rejected data or wait indefinitely for a missing body.
                    self.close_connection = True
                    try:
                        length = int(self.headers.get("Content-Length") or 0)
                        if 0 < length <= 16384:
                            self.connection.settimeout(0.5)
                            self.rfile.read(length)
                    except (ValueError, OSError):
                        pass
                    return self._json(403, {"ok": False, "message": "拒绝访问：令牌或来源校验失败"})
                path = urllib.parse.urlparse(self.path).path
                try:
                    body = self._body()
                except Exception as exc:
                    return self._json(400, {"ok": False, "message": f"请求体解析失败：{exc}"})
                try:
                    return self._post(path, body)
                except PolicyError as exc:
                    return self._json(200, {"ok": False, "message": str(exc)})
                except Exception as exc:
                    return self._json(500, {"ok": False, "message": redact(str(exc), srv.runtime.vault)[:300]})

            def _post(self, path, body):
                rt = srv.runtime
                if path == "/api/ledger/search":
                    # Read-only. Keep free-text searches out of URLs and access logs.
                    try:
                        if not isinstance(body, dict):
                            raise ValueError
                        history = rt.ledger.history(body.get("query", ""), body.get("result", ""),
                                                    body.get("date", ""), body.get("page", 1))
                    except ValueError:
                        return self._json(400, {"ok": False, "message": "请检查搜索内容、日期和页码"})
                    return self._json(200, {"ok": True, **history})
                if path == "/api/stability":
                    if not isinstance(body, dict) or set(body) - {"days"}:
                        return self._json(400, {"ok": False, "message": "只接受统计天数"})
                    try:
                        report = rt.runner.stability.report(body.get("days", 7))
                    except ValueError as exc:
                        return self._json(400, {"ok": False, "message": str(exc)})
                    return self._json(200, {"ok": True, **report})
                if path == "/api/updates/check":
                    from ..app.updates import check_for_updates
                    return self._json(200, check_for_updates(__version__))
                if path in ("/api/updates/prepare", "/api/updates/restart"):
                    if not isinstance(body, dict) or body:
                        return self._json(400, {"ok": False, "message": "更新操作不接受外部参数"})
                    if srv.updater is None or rt.demo:
                        return self._json(409, {"ok": False, "message": "请从已签名的 Windows 桌面程序更新"})
                    answer = srv.updater.prepare() if path.endswith("/prepare") else srv.updater.restart()
                    return self._json(200 if answer["ok"] else 409, answer)
                if path == "/api/client/open":
                    from ..infra.client_login import CLIENTS
                    if (not srv.on_open_client or rt.demo or not isinstance(body, dict)
                            or set(body) != {"id"} or body["id"] not in CLIENTS):
                        return self._json(400, {"ok": False, "message": "请在 Windows 桌面版中选择内置平台"})
                    cap = rt.registry.get(body["id"])
                    if not cap or cap.source_path != "builtin":
                        return self._json(400, {"ok": False, "message": "只能打开内置平台的官方客户端"})
                    result = srv.on_open_client(cap.id)
                    message = {
                        "opened": f"请在 {cap.name} 客户端完成登录",
                        "missing": f"未找到 {cap.name}，请先安装官方客户端",
                        "blocked": f"无法验证 {cap.name} 的安装文件，请手动打开官方客户端",
                    }.get(result, f"未能打开 {cap.name}，请从开始菜单打开")
                    return self._json(200, {"ok": result == "opened", "message": message})
                if path == "/api/approval/redisplay":
                    if srv.on_shutdown is None or rt.demo:
                        return self._json(400, {"ok": False, "message": "请在 SignPilot 桌面版重新获取验证码"})
                    if set(body) != {"approval_id"}:
                        return self._json(400, {"ok": False, "message": "请使用当前授权请求"})
                    answer = rt.approvals.redisplay(body["approval_id"])
                    return self._json(200, answer)
                if path == "/api/claim":
                    ids = body.get("ids")
                    # API 通道不接受 confirm 布尔值；人类确认只能通过桌面弹窗的 6 位确认码（approval_code）
                    res = rt.runner.run(ids=ids, action="claim",
                                        dry_run=bool(body.get("dry_run", False)),
                                        pending_only=body.get("pending_only") is True,
                                        channel="api",
                                        approval_id=str(body.get("approval_id") or ""),
                                        approval_token=str(body.get("approval_token") or ""),
                                        approval_code=str(body.get("approval_code") or ""))
                    return self._json(200, res)
                if path == "/api/status":
                    ids = body.get("ids")
                    if body.get("show_client") is True:
                        cap = rt.registry.get("workbuddy")
                        if (ids != ["workbuddy"] or not getattr(cap, "desktop_only", False)
                                or not cap.enabled or rt.demo):
                            return self._json(400, {"ok": False, "message": "只能切换到已启用的 WorkBuddy 客户端"})
                        # Opening a tray window can require both a signed launcher
                        # and a fresh UI Automation reader. Normal refresh stays at 6s.
                        item = rt.runner.query_status_one(cap.id, timeout=9.0, show_client=True)
                        return self._json(200, {"ok": True, "action": "status", "results": [
                            {"service_id": cap.id, "name": cap.name, **item.to_dict()}]})
                    res = rt.runner.run(ids=ids, action="status")
                    return self._json(200, res)
                if path == "/api/heal":
                    cid = str(body.get("id") or "")
                    res = rt.compiler.heal(cid, apply=bool(body.get("apply", False)))
                    return self._json(200, res)
                if path == "/api/service/toggle":
                    cid = str(body.get("id") or "")
                    cap = rt.registry.get(cid)
                    if cap is None:
                        return self._json(404, {"ok": False, "message": f"能力不存在：{cid}"})
                    enabled = bool(body.get("enabled", True))
                    if getattr(cap, "source_path", "") == "builtin":
                        # 内置适配器不能走 save_user（python/builtin 不满足 YAML 校验），改存 settings.disabled_builtins
                        if cap.unavailable_reason:
                            return self._json(400, {"ok": False, "message": cap.unavailable_reason})
                        disabled = [str(x) for x in (rt.settings.get("disabled_builtins", []) or [])]
                        if enabled:
                            disabled = [x for x in disabled if x != cid]
                        elif cid not in disabled:
                            disabled.append(cid)
                        rt.settings.update({"disabled_builtins": disabled})
                        rt.runner.board.forget(cid)
                        rt.registry.scan()
                        rt.ledger.audit("user", "capability.toggle", cid, "ok", f"enabled={enabled}")
                        return self._json(200, {"ok": True})
                    raw = dict(cap.raw)
                    raw["enabled"] = enabled
                    rt.registry.save_user(raw)
                    rt.runner.board.forget(cid)
                    rt.ledger.audit("user", "capability.toggle", cid, "ok", f"enabled={enabled}")
                    return self._json(200, {"ok": True})
                if path == "/api/service/delete":
                    cid = str(body.get("id") or "")
                    # 不可逆操作：必须输入确认词（能力 id）并显式勾选确认
                    if str(body.get("confirm") or "") != cid or body.get("acknowledge_irreversible") is not True:
                        return self._json(400, {"ok": False, "message": "删除平台是不可逆操作：请传入 confirm=能力 id 且 acknowledge_irreversible=true"})
                    cap = rt.registry.get(cid)
                    if cap is None:
                        return self._json(404, {"ok": False, "message": f"能力不存在：{cid}"})
                    if getattr(cap, "source_path", "") == "builtin":
                        return self._json(400, {"ok": False, "message": "内置平台不能删除，可在平台详情中关闭参与领取"})
                    removed = rt.registry.remove_user(cid)
                    if removed:
                        rt.runner.board.forget(cid)
                        rt.ledger.revoke_consent(cid)
                        rt.ledger.audit("user", "capability.delete", cid, "ok", "")
                    return self._json(200, {"ok": True, "removed": removed})
                if path == "/api/login-profile/clear":
                    # 不可逆操作：必须输入确认词 CLEAR 并显式勾选确认
                    if str(body.get("confirm") or "") != "CLEAR" or body.get("acknowledge_irreversible") is not True:
                        return self._json(400, {"ok": False, "message": "清理登录态是不可逆操作：请传入 confirm=CLEAR 且 acknowledge_irreversible=true"})
                    from ..infra.login_capture import clear_login_profile
                    res = clear_login_profile(rt)
                    rt.ledger.audit("user", "login_profile.clear", "", "ok", res.get("message", ""))
                    return self._json(200, res)
                if path == "/api/vault/set":
                    key = str(body.get("key") or "").strip()
                    value = str(body.get("value") or "")
                    if not key or not value:
                        return self._json(400, {"ok": False, "message": "key 与 value 均不能为空"})
                    rt.save_service_secrets({key: value})
                    rt.ledger.audit("user", "vault.set", key, "ok", "已更新密钥（不记录值）")
                    return self._json(200, {"ok": True})
                if path == "/api/consent/revoke":
                    cid = str(body.get("id") or "")
                    removed = rt.ledger.revoke_consent(cid)
                    rt.ledger.audit("user", "consent.revoke", cid, "ok" if removed else "noop", "")
                    return self._json(200, {"ok": True, "revoked": removed})
                if path == "/api/config":
                    patch = dict(body or {})
                    if "auto_update" in patch and type(patch["auto_update"]) is not bool:
                        return self._json(400, {"ok": False, "message": "自动更新必须是开关值"})
                    if patch.get("auto_update") and (not srv.updater or
                            srv.updater.state().get("signature") in ("checking", "invalid")):
                        return self._json(409, {"ok": False, "message": "只能在 Windows 桌面程序中开启自动更新"})
                    if "refresh_reminders" in patch and type(patch["refresh_reminders"]) is not bool:
                        return self._json(400, {"ok": False, "message": "刷新提醒必须是开关值"})
                    if "refresh_quiet_hours" in patch and not valid_refresh_quiet_hours(patch["refresh_quiet_hours"]):
                        return self._json(400, {"ok": False, "message": "免打扰时段应为 HH:MM-HH:MM，开始和结束时间需不同"})
                    hook = patch.pop("webhook_url", None)
                    if hook is not None:
                        hook_s = str(hook).strip()
                        if hook_s:
                            rt.vault.set("notify.webhook", hook_s)
                        else:
                            try:
                                rt.vault.delete("notify.webhook")
                            except Exception:
                                pass
                    updated = rt.settings.update(patch)
                    updated["webhook_url"] = ""
                    rt.ledger.audit("user", "config.update", "", "ok",
                                    json.dumps({k: patch[k] for k in patch if k in updated and k != "webhook_url"}, ensure_ascii=False))
                    return self._json(200, {"ok": True, "settings": updated})
                if path == "/api/autostart":
                    if rt.demo:
                        return self._json(400, {"ok": False, "message": "演示环境不能修改系统开机自启"})
                    from . import autostart
                    try:
                        st = autostart.set_enabled(bool(body.get("enabled", False)))
                    except Exception as exc:
                        return self._json(500, {"ok": False, "message": str(exc)[:160]})
                    rt.ledger.audit("user", "autostart", "", "ok", f"enabled={st}")
                    return self._json(200, {"ok": True, "enabled": st})
                if path == "/api/url/detect":
                    from ..infra.url_detect import detect_signin
                    try:
                        rep = detect_signin(rt, str(body.get("url") or ""), name_hint=str(body.get("name") or ""))
                    except ValueError as exc:
                        return self._json(400, {"ok": False, "message": str(exc)})
                    return self._json(200, rep)
                if path == "/api/url/auto_login":
                    from ..infra.login_capture import start_auto_login
                    try:
                        tid = start_auto_login(rt, str(body.get("url") or ""), name_hint=str(body.get("name") or ""))
                    except ValueError as exc:
                        return self._json(400, {"ok": False, "message": str(exc)})
                    return self._json(200, {"ok": True, "task_id": tid})
                if path == "/api/url/cancel":
                    from ..infra.login_capture import cancel_task
                    cancel_task(str(body.get("task_id") or ""))
                    return self._json(200, {"ok": True})
                if path == "/api/url/save":
                    from ..infra.url_detect import save_detected
                    try:
                        rid = save_detected(rt, str(body.get("session_token") or ""),
                                            str(body.get("spec_id") or ""), str(body.get("yaml") or ""),
                                            str(body.get("name") or ""))
                    except ValueError as exc:
                        return self._json(400, {"ok": False, "message": str(exc)})
                    return self._json(200, {"ok": True, "recipe_id": rid})
                if path == "/api/demo/run":
                    from .demo import run_live_demo
                    try:
                        res = run_live_demo(rt)
                    except Exception as exc:
                        return self._json(500, {"ok": False, "message": f"演示失败：{str(exc)[:160]}"})
                    # 演示数据完全写入隔离目录，不写入真实账本/审计
                    return self._json(200, res)
                if path == "/api/security/demo":
                    from ..app.security_demo import run_security_demo
                    return self._json(200, run_security_demo(rt))
                if path == "/api/ledger/pull":
                    from ..app.sync_service import pull_cloud_ledger
                    res = pull_cloud_ledger(rt, str(body.get("url") or ""))
                    return self._json(200 if res.get("ok") else 400, res)
                if path == "/api/ai/build":
                    from ..app.ai_builder import generate_with_ai
                    apply = bool(body.get("apply"))
                    if apply:
                        token = str(body.get("token") or "")
                        with _AI_LOCK:
                            sess = _AI_PENDING.pop(token, None)
                        if not sess or sess["exp"] < time.time():
                            return self._json(400, {"ok": False, "message": "AI 结果已过期（超过 10 分钟），请重新生成"})
                        manifest, secrets_map = sess["manifest"], sess["secrets"]
                        if secrets_map:
                            rt.save_service_secrets(secrets_map)
                        saved = rt.registry.save_user(manifest)
                        rt.ledger.audit("user", "capability.ai_build", saved.id, "ok", sess.get("source", "ai"))
                        return self._json(200, {
                            "ok": True, "recipe_id": saved.id, "warnings": ["已保存；首次领取需授权确认"],
                            "lint": rt.registry.lint(saved),
                        })
                    cfg = rt.settings.load()
                    try:
                        api_key = rt.vault.get("ai.key", "")
                    except Exception:
                        api_key = ""
                    api_key = api_key or os.environ.get("OPENAI_API_KEY", "") or os.environ.get("SIGNPILOT_SECRET_AI_KEY", "")
                    base_url = str(body.get("base_url") or cfg.get("ai_base_url") or "https://api.openai.com/v1")
                    model = str(body.get("model") or cfg.get("ai_model") or "")
                    try:
                        res = generate_with_ai(
                            str(body.get("input") or body.get("curl") or ""),
                            api_key=api_key, base_url=base_url, model=model,
                            name=str(body.get("name") or ""), cid=str(body.get("id") or ""),
                            allow_local=bool(cfg.get("ai_allow_local", False)),
                        )
                    except ValueError as exc:
                        return self._json(400, {"ok": False, "message": str(exc)})
                    manifest = res["manifest"]
                    secrets_map = res.get("secrets") or {}
                    token = secrets.token_urlsafe(12)
                    with _AI_LOCK:
                        now_ts = time.time()
                        for k in [k for k, v in _AI_PENDING.items() if v["exp"] < now_ts]:
                            _AI_PENDING.pop(k, None)
                        if len(_AI_PENDING) > 20:
                            _AI_PENDING.clear()
                        _AI_PENDING[token] = {
                            "manifest": manifest, "secrets": secrets_map,
                            "exp": now_ts + 600, "source": res.get("source", "ai"),
                        }
                    return self._json(200, {
                        "ok": True, "token": token, "recipe_id": manifest["id"],
                        "name": manifest.get("name"), "yaml": res["yaml"],
                        "warnings": res.get("warnings", []), "source": res.get("source", "ai"),
                        "secrets_count": len(secrets_map),
                    })
                if path == "/api/ledger/import":
                    rows = body.get("rows")
                    if rows is None:
                        p = str(body.get("path") or "").strip()
                        if not p:
                            return self._json(400, {"ok": False, "message": "请提供云端账本 JSON 文件路径或 rows"})
                        try:
                            if os.path.getsize(p) > 5 * 1024 * 1024:
                                return self._json(400, {"ok": False, "message": "文件过大（上限 5MB）"})
                            with open(p, encoding="utf-8") as fh:
                                data = json.load(fh)
                        except Exception as exc:
                            return self._json(400, {"ok": False, "message": f"读取失败：{str(exc)[:120]}"})
                        rows = data.get("runs") if isinstance(data, dict) else data
                    if not isinstance(rows, list):
                        return self._json(400, {"ok": False, "message": "云端账本格式不正确"})
                    res = rt.ledger.import_cloud_rows(rows)
                    rt.ledger.audit("user", "ledger.import_cloud", str(body.get("path") or "api")[:120], "ok",
                                    f"inserted={res['inserted']} skipped={res['skipped']}")
                    return self._json(200, res)
                if path == "/api/import/curl":
                    from ..app.import_service import build_manifest_from_curl
                    try:
                        built = build_manifest_from_curl(
                            str(body.get("curl") or ""), cid=str(body.get("id") or ""),
                            name=str(body.get("name") or ""), category=str(body.get("category") or "积分"),
                        )
                    except ValueError as exc:
                        return self._json(400, {"ok": False, "message": str(exc)})
                    rt.save_service_secrets(built["secrets"])
                    saved = rt.registry.save_user(built["manifest"])
                    rt.ledger.audit("user", "capability.import_curl", saved.id, "ok", f"{len(built['secrets'])} secrets")
                    return self._json(200, {
                        "ok": True, "recipe_id": saved.id, "warnings": built["warnings"],
                        "lint": rt.registry.lint(saved),
                    })
                if path == "/api/agents/scan":
                    from ..infra.agent_scan import scan_installed_agents
                    res = scan_installed_agents()
                    wb = rt.registry.get("workbuddy")
                    if getattr(wb, "desktop_only", False):
                        for item in res["installed"]:
                            if item.get("recipe_id") == "workbuddy":
                                item.update(support="native", note=wb.description)
                    return self._json(200, {"ok": True, **res})
                if path == "/api/agents/check":
                    ids = list(dict.fromkeys(str(x).strip() for x in (body.get("ids") or []) if str(x).strip()))
                    if not ids:
                        return self._json(200, {"ok": True, "results": {}})
                    # 只读状态查询：每个适配器独立线程 + 超时（部分客户端探测较慢，不能阻塞界面）
                    out = {}
                    try:
                        timeout = max(1.0, min(6.0, float(body.get("timeout") or 6.0)))
                    except (TypeError, ValueError):
                        return self._json(400, {"ok": False, "message": "查询时限无效"})

                    def _one(rid):
                        cap = rt.registry.get(rid)
                        if cap is None:
                            out[rid] = {"service_id": rid, "status": "FAILED", "message": "未找到该能力"}
                            return
                        try:
                            res = rt.runner.query_status_one(rid, timeout=timeout)
                            out[rid] = {"service_id": rid, "name": cap.name, **res.to_dict()}
                        except Exception as exc:
                            out[rid] = {"service_id": rid, "status": "FAILED", "message": str(exc)[:120]}

                    threads = []
                    for rid in ids:
                        t = threading.Thread(target=_one, args=(rid,), daemon=True)
                        t.start()
                        threads.append((rid, t))
                    deadline = time.monotonic() + timeout
                    for rid, t in threads:
                        t.join(max(0.0, deadline - time.monotonic()))
                    results = out.copy()
                    for rid, _t in threads:
                        if rid not in results:
                            results[rid] = {
                                "service_id": rid, "status": "FAILED", "error_code": "TIMEOUT",
                                "message": "查询超时（客户端响应较慢），可稍后重试或直接领取",
                            }
                    return self._json(200, {"ok": True, "results": results})
                if path == "/api/cloud/prepare":
                    from ..app.export_service import prepare_cloud_bundle
                    return self._json(200, prepare_cloud_bundle(rt))
                if path == "/api/export":
                    from ..app.export_service import export_bundle
                    ids = body.get("ids") or None
                    return self._json(200, export_bundle(rt, ids=ids))
                if path == "/api/window/open":
                    if srv.on_open_window is None:
                        return self._json(400, {"ok": False, "message": "当前不是桌面壳模式，无法打开窗口"})
                    threading.Thread(target=srv.on_open_window, daemon=True).start()
                    return self._json(200, {"ok": True})
                if path == "/api/shutdown":
                    if srv.on_shutdown is None:
                        return self._json(400, {"ok": False, "message": "当前模式不支持退出"})
                    self._json(200, {"ok": True})
                    threading.Thread(target=srv.on_shutdown, daemon=True).start()
                    return
                return self._json(404, {"ok": False, "message": "未知接口"})

            # ---------- 静态资源 ----------
            def _index(self):
                p = os.path.join(WEB_DIR, "index.html")
                with open(p, encoding="utf-8") as fh:
                    html = fh.read()
                # 页面源码绝不包含任何令牌：会话通过 HttpOnly Cookie 建立
                inject = f'<script>window.__SP_VERSION__={json.dumps(__version__)};</script>'
                html = html.replace("</head>", inject + "</head>", 1)
                data = html.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'",
                )
                self.end_headers()
                self.wfile.write(data)

            def _static(self, fn: str, ctype: str):
                p = os.path.normpath(os.path.join(WEB_DIR, fn))
                if not p.startswith(os.path.normpath(WEB_DIR) + os.sep) or not os.path.isfile(p):
                    return self._json(404, {"ok": False})
                with open(p, "rb") as fh:
                    data = fh.read()
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(data)

        return Handler
