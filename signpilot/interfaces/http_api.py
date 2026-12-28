"""本地 Web 控制台 API：随机会话令牌 + Host/Origin 校验 + 无 CORS。"""
import json
import os
import secrets
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .. import __version__
from ..core.errors import PolicyError
from ..infra.vault import redact

WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")


class ApiServer:
    def __init__(self, runtime, port: int = 0):
        self.runtime = runtime
        self.token = secrets.token_urlsafe(32)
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
        return {
            "ok": True,
            "version": __version__,
            "active": rt.runner.active,
            "services": rt.state_services(),
            "stats": rep,
            "heatmap": rep["heatmap"],
            "daily": rep["daily"],
            "logs": rt.runner.logs_list()[-120:],
            "audits": rt.ledger.audits(30),
            "consents": rt.ledger.list_consents(),
            "settings": rt.settings.load(),
            "registry_errors": rt.registry.errors(),
            "vault_status": rt.vault.status(),
        }

    def _make_handler(self):
        srv = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):
                pass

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
                    if not secrets.compare_digest(tok, srv.token):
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
                    self.end_headers()
                    self.wfile.write(body)
                except Exception:
                    pass

            def _body(self) -> dict:
                n = int(self.headers.get("Content-Length") or 0)
                if n > 1_000_000:
                    raise ValueError("请求体过大")
                raw = self.rfile.read(n) if n else b"{}"
                data = json.loads(raw.decode("utf-8") or "{}")
                return data if isinstance(data, dict) else {}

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
                    return self._index()
                if path == "/style.css":
                    return self._static("style.css", "text/css; charset=utf-8")
                if path == "/app.js":
                    return self._static("app.js", "application/javascript; charset=utf-8")
                if path == "/favicon.ico":
                    self.send_response(204)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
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
                return self._json(404, {"ok": False, "message": "Not Found"})

            def do_POST(self):
                if not self._sec_ok():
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
                if path == "/api/claim":
                    ids = body.get("ids") or None
                    res = rt.runner.run(ids=ids, action="claim",
                                        dry_run=bool(body.get("dry_run", False)),
                                        confirm=bool(body.get("confirm", False)))
                    return self._json(200, res)
                if path == "/api/status":
                    ids = body.get("ids") or None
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
                    raw = dict(cap.raw)
                    raw["enabled"] = bool(body.get("enabled", True))
                    rt.registry.save_user(raw)
                    rt.ledger.audit("user", "capability.toggle", cid, "ok", f"enabled={raw['enabled']}")
                    return self._json(200, {"ok": True})
                if path == "/api/vault/set":
                    key = str(body.get("key") or "").strip()
                    value = str(body.get("value") or "")
                    if not key or not value:
                        return self._json(400, {"ok": False, "message": "key 与 value 均不能为空"})
                    rt.vault.set(key, value)
                    rt.ledger.audit("user", "vault.set", key, "ok", "已更新密钥（不记录值）")
                    return self._json(200, {"ok": True})
                if path == "/api/consent/revoke":
                    cid = str(body.get("id") or "")
                    removed = rt.ledger.revoke_consent(cid)
                    rt.ledger.audit("user", "consent.revoke", cid, "ok" if removed else "noop", "")
                    return self._json(200, {"ok": True, "revoked": removed})
                if path == "/api/config":
                    updated = rt.settings.update(body)
                    rt.ledger.audit("user", "config.update", "", "ok", json.dumps({k: body[k] for k in body if k in updated}, ensure_ascii=False))
                    return self._json(200, {"ok": True, "settings": updated})
                return self._json(404, {"ok": False, "message": "未知接口"})

            # ---------- 静态资源 ----------
            def _index(self):
                p = os.path.join(WEB_DIR, "index.html")
                with open(p, encoding="utf-8") as fh:
                    html = fh.read()
                inject = (
                    f'<script>window.__SP_TOKEN__={json.dumps(srv.token)};'
                    f'window.__SP_VERSION__={json.dumps(__version__)};</script>'
                )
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
