"""本地演示平台：模拟一个带签到接口的积分站点，支持 v1 → v2 升级场景用于自愈演示。

仅在 127.0.0.1 上监听，用于 `signpilot demo` 与端到端测试。
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DEMO_TOKEN = "demo-secret-token"
DEMO_CREDITS = 20
DEMO_READ_CREDITS = 5


class DemoState:
    def __init__(self):
        self.lock = threading.Lock()
        self.checked_in = False
        self.read_claimed = False
        self.legacy_enabled = True
        self.calls = []

    def reset(self, legacy: bool = True):
        with self.lock:
            self.checked_in = False
            self.read_claimed = False
            self.legacy_enabled = legacy
            self.calls = []

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "checked_in": self.checked_in,
                "read_claimed": self.read_claimed,
                "legacy_enabled": self.legacy_enabled,
                "calls": list(self.calls),
            }


class DemoPlatform:
    def __init__(self, host: str = "127.0.0.1", port: int = 0):
        self.state = DemoState()
        self._server = ThreadingHTTPServer((host, port), self._handler())
        self._server.daemon_threads = True
        self.host, self.port = self._server.server_address[0], self._server.server_address[1]
        self._thread = None

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def start(self):
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        try:
            self._server.shutdown()
            self._server.server_close()
        except Exception:
            pass

    def set_legacy(self, enabled: bool):
        with self.state.lock:
            self.state.legacy_enabled = enabled

    def reset_checkin(self):
        with self.state.lock:
            self.state.checked_in = False

    def _handler(self):
        state = self.state

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):
                pass

            def _send(self, code: int, obj: dict):
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _authorized(self) -> bool:
                return self.headers.get("Authorization") == f"Bearer {DEMO_TOKEN}"

            def _record(self, method: str):
                with state.lock:
                    state.calls.append({"method": method, "path": self.path})

            def do_GET(self):
                self._record("GET")
                if self.path in ("/api/status", "/api/v2/status"):
                    if not self._authorized():
                        return self._send(401, {"code": 401, "msg": "未登录或登录态已过期"})
                    with state.lock:
                        checked = state.checked_in
                    return self._send(200, {
                        "code": 0,
                        "checked_in": checked,
                        "msg": "今日已签到" if checked else "今日未签到",
                        "data": {"credits": DEMO_CREDITS, "checked_in": checked,
                                 "remaining": DEMO_CREDITS if checked else 0, "limit": 100},
                    })
                if self.path == "/api/admin/state":
                    return self._send(200, state.snapshot())
                if self.path == "/api/read/status":
                    if not self._authorized():
                        return self._send(401, {"code": 401, "msg": "未登录或登录态已过期"})
                    with state.lock:
                        claimed = state.read_claimed
                    return self._send(200, {
                        "code": 0,
                        "checked_in": claimed,
                        "msg": "今日已领取阅读奖励" if claimed else "今日可领取阅读奖励",
                        "data": {"credits": DEMO_READ_CREDITS},
                    })
                return self._send(404, {"code": 404, "msg": "Not Found"})

            def do_POST(self):
                self._record("POST")
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(min(length, 65536))

                if self.path == "/api/admin/reset":
                    state.reset(legacy=True)
                    return self._send(200, {"ok": True})
                if self.path == "/api/admin/legacy-off":
                    state.set_legacy(False)
                    return self._send(200, {"ok": True, "legacy_enabled": False})
                if self.path == "/api/admin/legacy-on":
                    state.set_legacy(True)
                    return self._send(200, {"ok": True, "legacy_enabled": True})

                if self.path == "/api/claim":
                    if not self._authorized():
                        return self._send(401, {"code": 401, "msg": "未登录或登录态已过期"})
                    with state.lock:
                        if not state.legacy_enabled:
                            return self._send(404, {"code": 404, "msg": "接口已升级，请更新能力配置"})
                    return self._claim()
                if self.path == "/api/v2/claim":
                    if not self._authorized():
                        return self._send(401, {"code": 401, "msg": "未登录或登录态已过期"})
                    return self._claim()
                if self.path == "/api/read/claim":
                    if not self._authorized():
                        return self._send(401, {"code": 401, "msg": "未登录或登录态已过期"})
                    with state.lock:
                        if state.read_claimed:
                            return self._send(200, {"code": 1001, "msg": "今日已签到", "data": {"credits": 0}})
                        state.read_claimed = True
                    return self._send(200, {
                        "code": 0,
                        "msg": f"阅读奖励 +{DEMO_READ_CREDITS} 积分",
                        "data": {"credits": DEMO_READ_CREDITS},
                    })
                return self._send(404, {"code": 404, "msg": "Not Found"})

            def _claim(self):
                with state.lock:
                    if state.checked_in:
                        return self._send(200, {"code": 1001, "msg": "今日已签到", "data": {"credits": 0}})
                    state.checked_in = True
                return self._send(200, {
                    "code": 0,
                    "msg": f"签到成功 +{DEMO_CREDITS} 积分",
                    "data": {"credits": DEMO_CREDITS},
                })

        return Handler
