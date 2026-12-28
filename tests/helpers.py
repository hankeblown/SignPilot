"""测试公共夹具：临时数据目录、演示平台与通用测试 HTTP 服务。"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http_get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with _OPENER.open(req, timeout=10) as r:
            return r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code, exc.read().decode("utf-8", "replace")


def http_post(url, payload, headers=None):
    data = json.dumps(payload).encode("utf-8")
    hdrs = {"Content-Type": "application/json"}
    hdrs.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST")
    try:
        with _OPENER.open(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code, exc.read().decode("utf-8", "replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from signpilot.infra.demo_platform import DEMO_TOKEN, DemoPlatform  # noqa: E402
from signpilot.interfaces.demo import DEMO_ID, build_demo_manifest  # noqa: E402
from signpilot.runtime import Runtime  # noqa: E402


class FakeApprover:
    """测试用人类审批替身：只能通过 Runtime(..., approver=...) 依赖注入，不暴露任何生产测试后门。"""

    def __init__(self):
        self._code = None
        self.calls = []

    def __call__(self, info, code):
        self.calls.append(info)
        self._code = str(code)
        return True

    def reveal_code(self):
        if self._code is None:
            raise AssertionError("尚未请求人工授权，没有确认码")
        return self._code

    def reset(self):
        self._code = None


class RuntimeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sp_test_")
        self.approver = FakeApprover()
        self.rt = Runtime(self.tmp, approver=self.approver)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def approve_and_run(self, rt=None, approver=None, **kwargs):
        """模拟人类读码：首次 needs_confirmation 后用 FakeApprover 捕获的确认码重试。"""
        rt = rt or self.rt
        approver = approver or getattr(rt.approvals, "prompter", None) or self.approver
        res = rt.runner.run(**kwargs)
        if (res.get("needs_confirmation") and kwargs.get("channel") != "cloud"
                and hasattr(approver, "reveal_code")):
            res = rt.runner.run(approval_code=approver.reveal_code(), **kwargs)
        return res

    def add_demo(self, platform: DemoPlatform, **overrides):
        manifest = build_demo_manifest(platform.base_url)
        manifest.update(overrides)
        self.rt.registry.save_user(manifest)
        self.rt.vault.set("demo_station.token", DEMO_TOKEN)
        return self.rt.registry.get(DEMO_ID)


class MockHttpServer:
    """可控的本地 HTTP 服务，用于测试 charset / 重试 / 重定向 / 超时。"""

    def __init__(self):
        self.counters = {"retry": 0, "calls": []}
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._server.daemon_threads = True
        self.host, self.port = self._server.server_address[0], self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    @property
    def base(self) -> str:
        return f"http://{self.host}:{self.port}"

    def stop(self):
        try:
            self._server.shutdown()
            self._server.server_close()
        except Exception:
            pass

    def _handler(self):
        srv = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):
                pass

            def _raw(self, code, body: bytes, ctype: str, extra=None):
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(body)))
                    for k, v in (extra or {}).items():
                        self.send_header(k, v)
                    self.end_headers()
                    self.wfile.write(body)
                except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                    pass

            def do_GET(self):
                srv.counters["calls"].append(self.path)
                if self.path == "/gbk":
                    return self._raw(200, "签到成功，今日已领取".encode("gbk"), "text/plain; charset=gbk")
                if self.path == "/retry":
                    srv.counters["retry"] += 1
                    if srv.counters["retry"] == 1:
                        return self._raw(503, b'{"msg":"busy"}', "application/json")
                    return self._raw(200, b'{"ok":true}', "application/json")
                if self.path == "/redirect":
                    return self._raw(302, b"", "text/plain", {"Location": "http://example.com/steal"})
                if self.path == "/slow":
                    time.sleep(1.2)
                    return self._raw(200, b"slow", "text/plain")
                if self.path == "/json":
                    return self._raw(200, json.dumps({"code": 0, "msg": "ok"}).encode(), "application/json; charset=utf-8")
                if self.path == "/echo":
                    payload = {"path": self.path, "cookie": self.headers.get("Cookie", ""), "auth": self.headers.get("Authorization", "")}
                    return self._raw(200, json.dumps(payload).encode(), "application/json")
                return self._raw(404, b'{"code":404}', "application/json")

        return Handler
