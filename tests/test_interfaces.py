"""接口层测试：MCP 协议、本地 HTTP API 安全校验、CLI 冒烟。"""
import http.client
import io
import json
import os
import subprocess
import sys
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import ROOT, RuntimeCase  # noqa: E402

from signpilot import __version__  # noqa: E402
from signpilot.infra.demo_platform import DEMO_CREDITS, DEMO_READ_CREDITS, DemoPlatform  # noqa: E402
from signpilot.interfaces import mcp_server  # noqa: E402
from signpilot.interfaces.demo import DEMO_ID, build_demo_manifest  # noqa: E402
from signpilot.interfaces.http_api import ApiServer  # noqa: E402
from signpilot.runtime import Runtime  # noqa: E402

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http_get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with _OPENER.open(req, timeout=10) as r:
            return r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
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
        return exc.code, exc.read().decode("utf-8", "replace")


class TestMcp(RuntimeCase):
    def setUp(self):
        super().setUp()
        self.platform = DemoPlatform().start()

    def tearDown(self):
        self.platform.stop()
        super().tearDown()

    def test_01_dispatch_handshake_and_tools(self):
        init = mcp_server.dispatch(self.rt, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(init["result"]["serverInfo"]["name"], "signpilot")
        self.assertEqual(init["result"]["serverInfo"]["version"], __version__)
        self.assertIn("tools", init["result"]["capabilities"])
        self.assertIsNone(mcp_server.dispatch(self.rt, {"jsonrpc": "2.0", "method": "notifications/initialized"}))
        tools = mcp_server.dispatch(self.rt, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [t["name"] for t in tools["result"]["tools"]]
        self.assertEqual(names, ["list_services", "check_status", "claim", "vault_status", "explain_failure", "report"])
        err = mcp_server.dispatch(self.rt, {"jsonrpc": "2.0", "id": 3, "method": "nope"})
        self.assertEqual(err["error"]["code"], -32601)

    def test_02_tool_calls(self):
        self.add_demo(self.platform)
        res = mcp_server.dispatch(self.rt, {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "list_services", "arguments": {}},
        })
        data = json.loads(res["result"]["content"][0]["text"])
        self.assertTrue(data["ok"])
        self.assertEqual(data["services"][0]["id"], DEMO_ID)
        self.assertEqual(data["services"][0]["missing_secrets"], [])

        # 首次 claim 需要确认
        res = mcp_server.dispatch(self.rt, {
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "claim", "arguments": {"service_ids": [DEMO_ID]}},
        })
        data = json.loads(res["result"]["content"][0]["text"])
        self.assertTrue(data["needs_confirmation"])
        self.assertIn("next_step", data)

        # AI 自己传 confirm=true 不能绕过授权
        res = mcp_server.dispatch(self.rt, {
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "claim", "arguments": {"service_ids": [DEMO_ID], "confirm": True}},
        })
        data = json.loads(res["result"]["content"][0]["text"])
        self.assertTrue(data["needs_confirmation"])
        self.assertFalse(data.get("results"))

        # 人类从桌面弹窗读出 6 位确认码后带 approval_code 才能执行
        code = self.approver.reveal_code()
        self.assertRegex(code, r"^\d{6}$")
        res = mcp_server.dispatch(self.rt, {
            "jsonrpc": "2.0", "id": 4, "method": "tools/call",
            "params": {"name": "claim", "arguments": {"service_ids": [DEMO_ID], "approval_code": code}},
        })
        data = json.loads(res["result"]["content"][0]["text"])
        self.assertEqual(data["results"][0]["status"], "CLAIMED")
        self.assertEqual(data["results"][0]["amount_real"], DEMO_CREDITS)

        # 确认码一次性：重放失败
        res = mcp_server.dispatch(self.rt, {
            "jsonrpc": "2.0", "id": 9, "method": "tools/call",
            "params": {"name": "claim", "arguments": {"service_ids": [DEMO_ID], "approval_code": code}},
        })
        data = json.loads(res["result"]["content"][0]["text"])
        self.assertFalse(data["ok"])

        # vault_status 只返回布尔
        res = mcp_server.dispatch(self.rt, {
            "jsonrpc": "2.0", "id": 4, "method": "tools/call",
            "params": {"name": "vault_status", "arguments": {}},
        })
        data = json.loads(res["result"]["content"][0]["text"])
        self.assertIs(data["vault"]["demo_station.token"], True)
        self.assertNotIn("demo-secret-token", json.dumps(data))

        # report
        res = mcp_server.dispatch(self.rt, {
            "jsonrpc": "2.0", "id": 5, "method": "tools/call",
            "params": {"name": "report", "arguments": {"days": 7}},
        })
        data = json.loads(res["result"]["content"][0]["text"])
        self.assertEqual(data["today_real"], DEMO_CREDITS)
        self.assertTrue(data["chain"]["ok"])

        # explain_failure
        rows = self.rt.ledger.recent(5)
        res = mcp_server.dispatch(self.rt, {
            "jsonrpc": "2.0", "id": 6, "method": "tools/call",
            "params": {"name": "explain_failure", "arguments": {"run_id": rows[0]["id"]}},
        })
        data = json.loads(res["result"]["content"][0]["text"])
        self.assertTrue(data["ok"])
        self.assertEqual(data["status"], "CLAIMED")

    def test_03_stdio_subprocess(self):
        self.add_demo(self.platform)
        # 预先由人类通道授权（同 home 账本持久化），子进程 MCP 才能直接执行
        cap = self.rt.registry.get(DEMO_ID)
        self.rt.ledger.grant_consent(DEMO_ID, self.rt.policy.summary(cap))
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "claim", "arguments": {"service_ids": [DEMO_ID]}}},
        ]
        proc = subprocess.run(
            [sys.executable, "-m", "signpilot", "--home", self.tmp, "mcp"],
            input="\n".join(json.dumps(m) for m in msgs) + "\n",
            capture_output=True, text=True, timeout=40, cwd=ROOT,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = [json.loads(x) for x in proc.stdout.strip().splitlines() if x.strip()]
        self.assertEqual(len(lines), 3)  # 通知没有响应
        self.assertEqual(lines[0]["id"], 1)
        self.assertEqual(lines[1]["result"]["tools"][0]["name"], "list_services")
        payload = json.loads(lines[2]["result"]["content"][0]["text"])
        self.assertEqual(payload["results"][0]["status"], "CLAIMED")

    def test_04_standalone_serve_attaches_native_prompt_and_completes_code_flow(self):
        # 模拟独立 MCP 进程：Runtime 未注入 FakeApprover，serve() 必须自动挂上原生确认码弹窗
        rt = Runtime(os.path.join(self.tmp, "mcp_standalone"))
        rt.registry.save_user(build_demo_manifest(self.platform.base_url))
        rt.vault.set("demo_station.token", "demo-secret-token")
        captured = {}

        def fake_show(info, code):
            captured["code"] = code
            captured["info"] = info
            return True

        with mock.patch("signpilot.infra.native_dialog.show_approval_code", side_effect=fake_show):
            out1 = io.StringIO()
            req1 = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": "claim", "arguments": {"service_ids": [DEMO_ID]}}}
            mcp_server.serve(rt, stdin=io.StringIO(json.dumps(req1) + "\n"), stdout=out1)
            resp1 = json.loads(out1.getvalue().strip())
            data1 = json.loads(resp1["result"]["content"][0]["text"])
            self.assertTrue(data1["needs_confirmation"])
            self.assertTrue(data1["prompt_shown"])
            self.assertIn("桌面弹窗已显示", data1["next_step"])
            self.assertRegex(captured.get("code") or "", r"^\d{6}$")

            # 同一长驻 MCP 进程内，人类把确认码告知 AI 后带 approval_code 重试即可完成
            out2 = io.StringIO()
            req2 = {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {"name": "claim",
                               "arguments": {"service_ids": [DEMO_ID], "approval_code": captured["code"]}}}
            mcp_server.serve(rt, stdin=io.StringIO(json.dumps(req2) + "\n"), stdout=out2)
            resp2 = json.loads(out2.getvalue().strip())
            data2 = json.loads(resp2["result"]["content"][0]["text"])
            self.assertEqual(data2["results"][0]["status"], "CLAIMED")
            self.assertEqual(data2["results"][0]["amount_real"], DEMO_CREDITS)

    def test_05_no_gui_next_step_does_not_claim_popup_was_shown(self):
        rt = Runtime(os.path.join(self.tmp, "mcp_nogui"))
        rt.registry.save_user(build_demo_manifest(self.platform.base_url))
        rt.vault.set("demo_station.token", "demo-secret-token")
        with mock.patch.dict(os.environ, {"SIGNPILOT_TEST_NO_GUI": "1"}):
            out = io.StringIO()
            req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "claim", "arguments": {"service_ids": [DEMO_ID]}}}
            mcp_server.serve(rt, stdin=io.StringIO(json.dumps(req) + "\n"), stdout=out)
            resp = json.loads(out.getvalue().strip())
            data = json.loads(resp["result"]["content"][0]["text"])
            self.assertTrue(data["needs_confirmation"])
            self.assertFalse(data["prompt_shown"])
            self.assertIn("无法显示图形确认窗口", data["next_step"])
            self.assertNotIn("已弹出桌面确认窗口", data["next_step"])


class TestHttpApi(RuntimeCase):
    def setUp(self):
        super().setUp()
        self.platform = DemoPlatform().start()
        self.srv = ApiServer(self.rt)
        self.srv.start()
        self.base = f"http://127.0.0.1:{self.srv.port}"
        self.auth = {"X-SignPilot-Token": self.srv.token}

    def tearDown(self):
        self.srv.stop()
        self.platform.stop()
        super().tearDown()

    def test_01_security_checks(self):
        code, _ = http_get(self.base + "/api/state")
        self.assertEqual(code, 403)
        code, _ = http_get(self.base + "/api/state", headers={"X-SignPilot-Token": "wrong"})
        self.assertEqual(code, 403)
        code, _ = http_get(self.base + "/api/state", headers={**self.auth, "Host": "evil.com"})
        self.assertEqual(code, 403)
        code, _ = http_get(self.base + "/api/state", headers={**self.auth, "Origin": "http://evil.com"})
        self.assertEqual(code, 403)
        code, body = http_get(self.base + "/api/state", headers=self.auth)
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["ok"])

    def _raw_get(self, path, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=10)
        try:
            conn.request("GET", path, headers=headers or {})
            resp = conn.getresponse()
            body = resp.read().decode("utf-8", "replace")
            return resp.status, dict(resp.getheaders()), body
        finally:
            conn.close()

    def test_02_index_and_static(self):
        code, html = http_get(self.base + "/")
        self.assertEqual(code, 200)
        self.assertNotIn("window.__SP_TOKEN__", html)
        self.assertNotIn(self.srv.token, html)
        self.assertIn("SignPilot", html)
        code, js = http_get(self.base + "/app.js")
        self.assertEqual(code, 200)
        self.assertIn('credentials: "same-origin"', js)
        self.assertIn('api("/api/state")', js)
        self.assertNotIn("X-SignPilot-Token", js)
        self.assertNotIn("__SP_TOKEN__", js)
        code, css = http_get(self.base + "/style.css")
        self.assertEqual(code, 200)
        self.assertIn("--brand", css)

    def test_browser_icon_includes_small_and_large_windows_sizes(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=10)
        self.addCleanup(conn.close)
        conn.request("GET", "/favicon.ico", headers=self.auth)
        response = conn.getresponse()
        self.assertEqual(response.status, 200)
        self.assertIn(response.getheader("Content-Type"), ("image/x-icon", "image/vnd.microsoft.icon"))
        data = response.read()
        self.assertEqual(data[:4], b"\x00\x00\x01\x00")
        count = int.from_bytes(data[4:6], "little")
        sizes = set()
        for index in range(count):
            entry = data[6 + index * 16:22 + index * 16]
            self.assertEqual(entry[0], entry[1])
            sizes.add(entry[0] or 256)
            size = int.from_bytes(entry[8:12], "little")
            offset = int.from_bytes(entry[12:16], "little")
            self.assertGreater(size, 0)
            self.assertLessEqual(offset + size, len(data))
        self.assertTrue({16, 32, 48, 256}.issubset(sizes))

    def test_02b_bootstrap_token_sets_httponly_cookie(self):
        # 错误 token 拒绝
        code, _h, _b = self._raw_get("/?token=wrong")
        self.assertEqual(code, 403)
        # 正确 token：302 到 / 并设置 HttpOnly SameSite=Strict Cookie
        code, headers, body = self._raw_get("/?token=" + self.srv.token)
        self.assertEqual(code, 302)
        self.assertEqual(headers.get("Location"), "/")
        set_cookie = headers.get("Set-Cookie") or ""
        self.assertIn("sp_session=", set_cookie)
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=Strict", set_cookie)
        self.assertNotIn(self.srv.token, set_cookie)
        cookie = set_cookie.split(";", 1)[0]
        # 无 Cookie/无 header 时 API 仍拒绝
        code, _ = http_get(self.base + "/api/state")
        self.assertEqual(code, 403)
        # 带 Cookie 可访问 API
        code, body = http_get(self.base + "/api/state", headers={"Cookie": cookie})
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["ok"])
        # 重定向后的页面不含令牌
        code, html = http_get(self.base + "/", headers={"Cookie": cookie})
        self.assertEqual(code, 200)
        self.assertNotIn(self.srv.token, html)
        self.assertNotIn("__SP_TOKEN__", html)

    def _claim(self, ids, code=None):
        payload = {"ids": ids}
        if code:
            payload["approval_code"] = code
        code_, body = http_post(self.base + "/api/claim", payload, self.auth)
        self.assertEqual(code_, 200)
        return json.loads(body)

    def test_03_claim_confirm_flow(self):
        self.add_demo(self.platform)
        res = self._claim([DEMO_ID])
        self.assertTrue(res["needs_confirmation"])
        self.assertIn("approval_id", res)
        self.assertLessEqual(res["expires_in"], 60)
        # confirm=true 布尔值不再被 API 接受
        code_, body = http_post(self.base + "/api/claim", {"ids": [DEMO_ID], "confirm": True}, self.auth)
        self.assertEqual(code_, 200)
        res = json.loads(body)
        self.assertTrue(res["needs_confirmation"])
        self.assertFalse(res.get("results"))
        code = self.approver.reveal_code()
        res = self._claim([DEMO_ID], code)
        self.assertEqual(res["results"][0]["status"], "CLAIMED")
        # 一次性确认码不能重放
        res2 = self._claim([DEMO_ID], code)
        self.assertFalse(res2["ok"])
        code_, body = http_get(self.base + "/api/state", headers=self.auth)
        st = json.loads(body)
        self.assertEqual(st["stats"]["today_real"], DEMO_CREDITS)
        self.assertEqual(st["services"][0]["last_status"], "CLAIMED")
        code_, body = http_get(self.base + "/api/ledger?limit=10", headers=self.auth)
        self.assertEqual(len(json.loads(body)["rows"]), 1)
        code_, body = http_get(self.base + "/api/report?days=7", headers=self.auth)
        self.assertEqual(json.loads(body)["today_real"], DEMO_CREDITS)

    def test_04_heal_endpoint(self):
        self.platform.set_legacy(False)
        self.add_demo(self.platform)
        res = self._claim([DEMO_ID])
        self.assertTrue(res["needs_confirmation"])
        res = self._claim([DEMO_ID], self.approver.reveal_code())
        self.assertEqual(res["results"][0]["error_code"], "SCHEMA_CHANGED")
        code, body = http_post(self.base + "/api/heal", {"id": DEMO_ID, "apply": False}, self.auth)
        h = json.loads(body)
        self.assertTrue(h["ok"])
        self.assertFalse(h["applied"])
        code, body = http_post(self.base + "/api/heal", {"id": DEMO_ID, "apply": True}, self.auth)
        self.assertTrue(json.loads(body)["applied"])
        # 自愈改了 URL → 权限指纹变化 → 旧授权失效，必须重新人工确认
        res = self._claim([DEMO_ID])
        self.assertTrue(res["needs_confirmation"])
        res = self._claim([DEMO_ID], self.approver.reveal_code())
        self.assertEqual(res["results"][0]["status"], "CLAIMED")

    def test_05_toggle_revoke_vault_config(self):
        self.add_demo(self.platform)
        code, body = http_post(self.base + "/api/service/toggle", {"id": DEMO_ID, "enabled": False}, self.auth)
        self.assertTrue(json.loads(body)["ok"])
        self.assertFalse(self.rt.registry.get(DEMO_ID).enabled)
        http_post(self.base + "/api/service/toggle", {"id": DEMO_ID, "enabled": True}, self.auth)
        self.assertTrue(self.rt.registry.get(DEMO_ID).enabled)

        self.rt.ledger.grant_consent(DEMO_ID, {})
        code, body = http_post(self.base + "/api/consent/revoke", {"id": DEMO_ID}, self.auth)
        self.assertTrue(json.loads(body)["revoked"])
        self.assertFalse(self.rt.ledger.has_consent(DEMO_ID))

        code, body = http_post(self.base + "/api/vault/set", {"key": "demo_station.token", "value": "new-token"}, self.auth)
        self.assertTrue(json.loads(body)["ok"])
        self.assertEqual(self.rt.vault.get("demo_station.token"), "new-token")

        code, body = http_post(self.base + "/api/config", {"notify_mode": "always", "concurrency": 2}, self.auth)
        self.assertEqual(json.loads(body)["settings"]["notify_mode"], "always")
        self.assertEqual(self.rt.settings.get("concurrency"), 2)

    def test_06_unknown_endpoint_and_bad_body(self):
        code, _ = http_get(self.base + "/api/nope", headers=self.auth)
        self.assertEqual(code, 404)
        code, body = http_post(self.base + "/api/vault/set", {"key": "", "value": ""}, self.auth)
        self.assertEqual(code, 400)


class TestCli(RuntimeCase):
    def test_01_cli_demo_and_report(self):
        proc = subprocess.run(
            [sys.executable, "-m", "signpilot", "--home", self.tmp, "demo", "--no-serve"],
            capture_output=True, text=True, timeout=60, cwd=ROOT,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("账本哈希链：通过", proc.stdout)
        self.assertIn("CLAIMED", proc.stdout)
        self.assertIn("ALREADY", proc.stdout)
        # 演示数据写入隔离目录：真实账本与真实平台列表不被污染
        rep = subprocess.run(
            [sys.executable, "-m", "signpilot", "--home", self.tmp, "report", "--json"],
            capture_output=True, text=True, timeout=30, cwd=ROOT,
        )
        self.assertEqual(rep.returncode, 0, rep.stderr)
        data = json.loads(rep.stdout)
        self.assertEqual(data["total_real"], 0)
        self.assertEqual(data["chain"]["count"], 0)
        demo_home = os.path.join(self.tmp, "demo")
        self.assertTrue(os.path.isdir(demo_home))
        rep2 = subprocess.run(
            [sys.executable, "-m", "signpilot", "--home", demo_home, "report", "--json"],
            capture_output=True, text=True, timeout=30, cwd=ROOT,
        )
        self.assertEqual(rep2.returncode, 0, rep2.stderr)
        data2 = json.loads(rep2.stdout)
        self.assertEqual(data2["total_real"], DEMO_CREDITS + DEMO_READ_CREDITS)
        self.assertTrue(data2["chain"]["ok"])
        # capability list / ledger verify（演示隔离目录）
        lst = subprocess.run(
            [sys.executable, "-m", "signpilot", "--home", demo_home, "capability", "list"],
            capture_output=True, text=True, timeout=30, cwd=ROOT,
        )
        self.assertIn("demo_station", lst.stdout)
        ver = subprocess.run(
            [sys.executable, "-m", "signpilot", "--home", demo_home, "ledger", "--verify"],
            capture_output=True, text=True, timeout=30, cwd=ROOT,
        )
        self.assertEqual(ver.returncode, 0)
        self.assertTrue(json.loads(ver.stdout)["ok"])


if __name__ == "__main__":
    unittest.main()
