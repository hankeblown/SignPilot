"""离线核心测试：YAML round-trip、DPAPI 保险箱与脱敏、声明式引擎（本地 mock HTTP）、cURL 导入零泄露。"""
import http.server
import json
import os
import shutil
import tempfile
import threading
import time
import unittest

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TMP_HOME = tempfile.mkdtemp(prefix="sp_test_home_")
os.environ["SIGNPILOT_HOME"] = TMP_HOME

from signpilot import yamlutil  # noqa: E402
from signpilot.vault import Vault, redact  # noqa: E402
from signpilot.engine import YamlRecipe, Context, render, dig, http_request  # noqa: E402
from signpilot.curl_import import build_recipe_from_curl, parse_curl, check_secret_leak  # noqa: E402
from signpilot.models import ALREADY, CLAIMED, DONE, FAILED, READY  # noqa: E402

MOCK_SECRET_COOKIE = "session=SuperSecretCookie99887766"
MOCK_BEARER = "Bearer sk-test1234567890abcdefghij"


class MockHandler(http.server.BaseHTTPRequestHandler):
    state = {"signed": False, "verify_fail": False, "seen_headers": []}

    def log_message(self, *args):
        pass

    def _json(self, code, obj):
        raw = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        MockHandler.state["seen_headers"].append(dict(self.headers))
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n).decode("utf-8") if n else "{}"
        # 检查 Authorization 插值是否注入真实 vault 值
        auth_ok = self.headers.get("Authorization") == MOCK_BEARER
        ck_ok = MOCK_SECRET_COOKIE in (self.headers.get("Cookie") or "")

        if self.path == "/api/sign":
            if not (auth_ok and ck_ok):
                return self._json(401, {"code": 401, "msg": "bad credential " + (self.headers.get("Authorization") or "")})
            if MockHandler.state["signed"]:
                return self._json(200, {"code": 10001, "msg": "今天已经签过到了", "data": {"amount": 88}})
            MockHandler.state["signed"] = True
            return self._json(200, {"code": 0, "msg": "签到成功", "data": {"amount": 88}})
        if self.path == "/api/echo":
            return self._json(200, {"code": 0, "msg": "ok", "echo": raw})
        self._json(404, {"msg": "not found"})

    def do_GET(self):
        if self.path == "/api/status":
            if MockHandler.state["verify_fail"]:
                return self._json(200, {"checked_in": False})
            if MockHandler.state["signed"]:
                return self._json(200, {"checked_in": True, "amount": 88})
            return self._json(200, {"checked_in": False, "amount": 88})
        self._json(200, {"hello": "world"})


class BaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
        cls.port = cls.httpd.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        shutil.rmtree(TMP_HOME, ignore_errors=True)

    def setUp(self):
        MockHandler.state["signed"] = False
        MockHandler.state["verify_fail"] = False
        MockHandler.state["seen_headers"] = []
        self.vdir = tempfile.mkdtemp(prefix="sp_v_")
        self.vault = Vault(os.path.join(self.vdir, "vault.bin"))


class TestYamlAndVault(BaseTest):
    def test_01_yaml_roundtrip_complex(self):
        obj = {
            "id": "t1", "version": "1.0", "enabled": True, "points_value": None,
            "str_num": "007", "colon": "a: b", "hash": "color #ff0000", "url": "https://x.com/a?b=1&c=2",
            "desc": "中文描述：含冒号与 # 号",
            "nested": {"list_of_dict": [{"method": "POST", "url": "https://a.b/c", "headers": {"Cookie": "{{vault.a.b}}"}},
                                         {"method": "GET", "tags": ["x", "y", "已签到"]}],
                       "empty_list": [], "empty_dict": {}, "bools": [True, False], "nums": [1, 2.5, -3]},
        }
        dumped = yamlutil.dump_yaml(obj)
        self.assertEqual(yamlutil.parse_text(dumped), obj)
        # 强制走内置解析器再测一次
        self.assertEqual(yamlutil.parse_text(dumped), obj)

    def test_02_vault_encrypt_env_and_redact(self):
        self.vault.set("my.cookie", MOCK_SECRET_COOKIE)
        self.vault.set("my.token", "sk-test1234567890abcdefghij")
        with open(self.vault.path, "rb") as fh:
            raw = fh.read()
        self.assertNotIn(MOCK_SECRET_COOKIE.encode(), raw)
        self.assertEqual(self.vault.get("my.cookie"), MOCK_SECRET_COOKIE)
        self.assertEqual(self.vault.status(), {"my.cookie": True, "my.token": True})

        # 环境变量优先（GitHub Actions 注入方式）
        os.environ["SIGNPILOT_SECRET_MY_COOKIE"] = "from-env-value"
        try:
            self.assertEqual(self.vault.get("my.cookie"), "from-env-value")
        finally:
            del os.environ["SIGNPILOT_SECRET_MY_COOKIE"]

        s = redact(f"failed: Cookie {MOCK_SECRET_COOKIE} Authorization {MOCK_BEARER}", self.vault)
        self.assertNotIn("SuperSecretCookie99887766", s)
        self.assertNotIn("sk-test1234567890abcdefghij", s)
        self.assertIn("***", s)


class TestEngine(BaseTest):
    def _ctx(self):
        self.vault.set("s.cookie", MOCK_SECRET_COOKIE)
        self.vault.set("s.bearer", MOCK_BEARER)
        return Context(config={"channel": "web"}, vault=self.vault, timeout=10)

    def test_03_render_and_dig(self):
        ctx = self._ctx()
        self.assertEqual(render("{{vault.s.cookie}}", ctx), MOCK_SECRET_COOKIE)
        self.assertEqual(render("pre-{{config.channel}}-{{env.PATH_NONEXIST_XYZ}}", ctx), "pre-web-")
        self.assertEqual(dig({"a": [{"b": {"c": 7}}]}, "a.0.b.c"), 7)
        self.assertIsNone(dig({"a": []}, "a.0.b"))

    def test_04_http_claim_idempotent_and_amount(self):
        spec = {
            "id": "s", "name": "Mock站", "category": "积分",
            "request": {"method": "POST", "url": self.base + "/api/sign",
                        "headers": {"Cookie": "{{vault.s.cookie}}", "Authorization": "{{vault.s.bearer}}"},
                        "json": {"channel": "{{config.channel}}"}},
            "already_text": ["已经签过"],
            "expect_json": {"field": "code", "equals": 0},
            "message_field": "msg", "amount_field": "data.amount",
        }
        r = YamlRecipe(spec, "s")
        ctx = self._ctx()
        res1 = r.run(ctx)
        self.assertEqual(res1.status, CLAIMED)
        self.assertEqual(res1.amount, 88)
        self.assertEqual(res1.message, "签到成功")

        res2 = r.run(ctx)
        self.assertEqual(res2.status, ALREADY)
        self.assertEqual(res2.amount, 88)
        self.assertTrue(res2.verified)

    def test_05_verify_failure_marks_failed_and_redacts(self):
        spec = {
            "id": "s", "name": "Mock站", "category": "积分",
            "request": {"method": "POST", "url": self.base + "/api/sign",
                        "headers": {"Cookie": "{{vault.s.cookie}}", "Authorization": "{{vault.s.bearer}}"}},
            "already_text": ["已经签过"], "expect_json": {"field": "code", "equals": 0},
            "verify": {"request": {"method": "GET", "url": self.base + "/api/status"},
                       "expect_json": {"field": "checked_in", "equals": True}},
        }
        MockHandler.state["verify_fail"] = True
        res = YamlRecipe(spec, "s").run(self._ctx())
        self.assertEqual(res.status, FAILED)
        self.assertIn("二次核验", res.message)

        # 401 响应回显了 token，必须被脱敏
        self.vault.set("s.bearer", "Bearer wrongtoken")
        bad = YamlRecipe({"id": "s", "category": "积分",
                          "request": {"method": "POST", "url": self.base + "/api/sign",
                                      "headers": {"Cookie": "{{vault.s.cookie}}"}}}, "s").run(self._ctx())
        self.assertEqual(bad.status, FAILED)
        self.assertNotIn("SuperSecretCookie99887766", bad.detail + bad.message)

    def test_06_status_request_and_command(self):
        spec = {
            "id": "s", "name": "Mock站", "category": "积分",
            "request": {"method": "POST", "url": self.base + "/api/sign"},
            "status_request": {"method": "GET", "url": self.base + "/api/status"},
            "claimed_json": {"field": "checked_in", "equals": True},
        }
        r = YamlRecipe(spec, "s")
        res = r.status(Context(timeout=10))
        self.assertEqual(res.status, READY)  # 未领取 → READY，且不产生 POST
        self.assertEqual(len(MockHandler.state["seen_headers"]), 0)

        cmd = YamlRecipe({"id": "c", "name": "命令", "category": "工具", "kind": "command",
                          "command": 'python -c "print(123)"'}, "c")
        self.assertEqual(cmd.run(Context()).status, DONE)


class TestCurlImport(BaseTest):
    def test_07_curl_parse_variants(self):
        p1 = parse_curl("curl 'https://a.com/x' -H 'Cookie: a=1' --data-raw '{\"k\":1}'")
        self.assertEqual(p1["method"], "POST")
        self.assertEqual(p1["headers"]["Cookie"], "a=1")
        self.assertEqual(p1["body"], {"k": 1})
        p2 = parse_curl("curl.exe -X GET \"https://b.com/api\" -H \"Authorization: Bearer zzz\"")
        self.assertEqual(p2["method"], "GET")
        self.assertEqual(p2["headers"]["Authorization"], "Bearer zzz")

    def test_08_full_import_to_vault_and_execution(self):
        curl = (f"curl '{self.base}/api/sign' -H 'Cookie: {MOCK_SECRET_COOKIE}' "
                f"-H 'Authorization: {MOCK_BEARER}' -H 'Content-Type: application/json' "
                "-H 'Origin: http://localhost' --data-raw '{\"token\":\"1234567890abcdef\"}'")
        out = build_recipe_from_curl(curl, name="端到端测试")
        for secret in (MOCK_SECRET_COOKIE, "sk-test1234567890abcdefghij", "1234567890abcdef"):
            self.assertNotIn(secret, out["yaml"])
        self.assertEqual(check_secret_leak(out["spec"]), [])

        # 模拟入库保存
        self.vault.set_many(out["secrets"])
        r = YamlRecipe(out["spec"], out["recipe_id"])
        ctx = Context(vault=self.vault, timeout=10)
        res = r.run(ctx)
        self.assertEqual(res.status, CLAIMED)
        self.assertEqual(res.amount, 88)
        # 再跑一次命中幂等（由 mock 返回“今天已经签过到了”触发）
        res2 = r.run(ctx)
        self.assertEqual(res2.status, ALREADY)

    def test_09_leak_linter(self):
        bad = {"id": "bad", "request": {"headers": {"Cookie": "session=plainsecret123456"}}}
        self.assertTrue(check_secret_leak(bad))
        jwt_bad = {"request": {"headers": {"X-Custom": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abcdefgh12345678.abcdefghijkl"}}}
        self.assertTrue(check_secret_leak(jwt_bad))
        ok = {"request": {"headers": {"Cookie": "{{vault.a.cookie}}"}}}
        self.assertEqual(check_secret_leak(ok), [])


if __name__ == "__main__":
    unittest.main()
