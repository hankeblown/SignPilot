"""AI 配方助手、领完自动退出、云端账本回传测试。"""
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import RuntimeCase, http_post  # noqa: E402

from signpilot.app.ai_builder import generate_with_ai  # noqa: E402
from signpilot.interfaces import cli  # noqa: E402
from signpilot.interfaces.desktop import should_auto_exit  # noqa: E402
from signpilot.interfaces.http_api import ApiServer  # noqa: E402

GOOD_YAML = """schema: signpilot.capability/v1
id: mysite
name: MySite
description: ai generated
category: 积分
trust: local
version: "1.0.0"
runtime: http
risk: low
enabled: true
needs_review: true
permissions:
  network:
    hosts: [api.example.com]
    methods: [POST, GET]
    allow_local: false
  secrets: [mysite.cookie]
  side_effects: [claim]
request:
  method: POST
  url: https://api.example.com/sign
  headers:
    Cookie: "{{vault.mysite.cookie}}"
  json: {}
assert:
  success: {http_in: [200], field: code, equals: 0, strict: true}
  already_text: [已签到, already]
message_field: msg
"""

CURL = "curl 'https://api.example.com/sign' -H 'Cookie: session=abc12345' -X POST"


class FakeAI:
    def __init__(self, content: str):
        self.content = content
        self.requests = []
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    @property
    def base(self):
        return f"http://127.0.0.1:{self.port}/v1"

    def stop(self):
        try:
            self._server.shutdown()
            self._server.server_close()
        except Exception:
            pass

    def _handler(self):
        ai = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b"{}"
                try:
                    ai.requests.append(json.loads(raw.decode("utf-8")))
                except Exception:
                    ai.requests.append({})
                if not self.path.endswith("/chat/completions"):
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                body = json.dumps({"choices": [{"message": {"content": ai.content}}]}, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        return H


class TestAIBuilder(RuntimeCase):
    def test_generate_with_ai_and_secrets(self):
        ai = FakeAI(GOOD_YAML)
        try:
            res = generate_with_ai(CURL, "sk-test", ai.base, "fake-model", name="我的站", cid="mysite", allow_local=True)
            self.assertEqual(res["source"], "ai")
            self.assertEqual(res["manifest"]["runtime"], "http")
            self.assertEqual(res["manifest"]["permissions"]["network"]["hosts"], ["api.example.com"])
            self.assertEqual(res["secrets"].get("mysite.cookie"), "session=abc12345")
            self.assertNotIn("session=abc12345", res["yaml"])
            self.assertTrue(ai.requests)
            self.assertEqual(ai.requests[0]["model"], "fake-model")
        finally:
            ai.stop()

    def test_ai_plaintext_secret_rejected(self):
        bad = GOOD_YAML.replace('"{{vault.mysite.cookie}}"', '"session=plain-secret"')
        ai = FakeAI(bad)
        try:
            with self.assertRaises(ValueError) as ctx:
                generate_with_ai(CURL, "sk-test", ai.base, "fake-model", allow_local=True)
            self.assertIn("明文", str(ctx.exception))
        finally:
            ai.stop()

    def test_ai_runtime_forced_http(self):
        sneaky = GOOD_YAML.replace("runtime: http", "runtime: command")
        ai = FakeAI(sneaky)
        try:
            res = generate_with_ai(CURL, "sk-test", ai.base, "fake-model", allow_local=True)
            self.assertEqual(res["manifest"]["runtime"], "http")
        finally:
            ai.stop()

    def test_local_fallback_and_missing_config(self):
        res = generate_with_ai(CURL, "", "", "", name="本地站")
        self.assertEqual(res["source"], "local-rules")
        self.assertEqual(res["manifest"]["runtime"], "http")
        self.assertTrue(res["secrets"])
        with self.assertRaises(ValueError):
            generate_with_ai("帮我生成一个签到配方", "", "", "")

    def test_api_preview_and_apply(self):
        ai = FakeAI(GOOD_YAML)
        self.rt.vault.set("ai.key", "sk-test")
        self.rt.settings.update({"ai_base_url": ai.base, "ai_model": "fake-model", "ai_allow_local": True})
        srv = ApiServer(self.rt)
        srv.start()
        auth = {"X-SignPilot-Token": srv.token}
        try:
            base = f"http://127.0.0.1:{srv.port}"
            code, body = http_post(base + "/api/ai/build", {"input": CURL, "id": "mysite", "name": "我的站"}, auth)
            data = json.loads(body)
            self.assertEqual(code, 200)
            self.assertTrue(data["ok"])
            self.assertTrue(data["token"])
            self.assertIn("api.example.com", data["yaml"])
            self.assertEqual(data["secrets_count"], 1)
            code, body = http_post(base + "/api/ai/build", {"apply": True, "token": data["token"]}, auth)
            saved = json.loads(body)
            self.assertEqual(code, 200)
            self.assertEqual(saved["recipe_id"], "mysite")
            self.assertIsNotNone(self.rt.registry.get("mysite"))
            self.assertEqual(self.rt.vault.get("mysite.cookie"), "session=abc12345")
            # token 一次性
            code, body = http_post(base + "/api/ai/build", {"apply": True, "token": data["token"]}, auth)
            self.assertEqual(code, 400)
        finally:
            srv.stop()
            ai.stop()


class TestAutoExit(unittest.TestCase):
    def test_should_auto_exit(self):
        cfg_on = {"auto_exit": True}
        self.assertTrue(should_auto_exit(cfg_on, {"results": [{"status": "CLAIMED"}, {"status": "ALREADY"}]}))
        self.assertFalse(should_auto_exit({"auto_exit": False}, {"results": [{"status": "CLAIMED"}]}))
        self.assertFalse(should_auto_exit(cfg_on, {"results": [{"status": "CLAIMED"}, {"status": "FAILED"}]}))
        self.assertFalse(should_auto_exit(cfg_on, {"results": [], "needs_confirmation": []}))
        self.assertFalse(should_auto_exit(cfg_on, {"results": [{"status": "CLAIMED"}], "needs_confirmation": [{"name": "x"}]}))


class TestCloudLedger(RuntimeCase):
    def test_import_cloud_rows_idempotent_and_chain(self):
        rows = [
            {"ts": "2026-12-27 08:10:00", "service_id": "demo_station", "service_name": "Demo 积分站",
             "action": "claim", "status": "CLAIMED", "amount_real": 20, "amount_estimated": 0,
             "verified": True, "message": "签到成功 +20 积分", "error_code": "", "runner": "cloud"},
            {"ts": "2026-12-27 08:10:01", "service_id": "other", "service_name": "Other",
             "action": "claim", "status": "FAILED", "amount_real": 0, "amount_estimated": 0,
             "verified": False, "message": "HTTP 500", "error_code": "SERVER", "runner": "cloud"},
            {"ts": "bad-ts", "service_id": "other", "service_name": "Other", "action": "claim",
             "status": "ALREADY", "amount_real": 0, "amount_estimated": 5, "verified": True, "message": "已签"},
        ]
        res = self.rt.ledger.import_cloud_rows(rows)
        self.assertEqual(res["inserted"], 3)
        self.assertFalse(res["trusted"])
        self.assertEqual(res["downgraded"], 2)
        res2 = self.rt.ledger.import_cloud_rows(rows)
        self.assertEqual(res2["inserted"], 0)
        self.assertEqual(res2["skipped"], 3)
        self.assertTrue(self.rt.ledger.verify_chain()["ok"])
        # 未验签导入：真实到账必须为 0（只保留估算值）
        rep = self.rt.ledger.report(30)
        self.assertEqual(rep["total_real"], 0)
        recent = self.rt.ledger.recent(10)
        self.assertTrue(any(r["runner"] == "cloud-unverified" for r in recent))
        # 显式 trusted=True 才计入真实到账
        res3 = self.rt.ledger.import_cloud_rows([
            {"ts": "2026-12-27 09:00:00", "service_id": "trusted_svc", "service_name": "Trusted",
             "action": "claim", "status": "CLAIMED", "amount_real": 30, "amount_estimated": 0,
             "verified": True, "message": "ok", "runner": "cloud"}
        ], trusted=True)
        self.assertEqual(res3["inserted"], 1)
        self.assertGreaterEqual(self.rt.ledger.report(30)["total_real"], 30)

    def test_cli_ledger_out_and_import_ledger(self):
        home1 = tempfile.mkdtemp(prefix="sp_cli_home1_")
        out = os.path.join(home1, "ledger-export.json")
        res = {"results": [
            {"service_id": "demo_station", "name": "Demo 积分站", "status": "CLAIMED",
             "amount_real": 20, "amount_estimated": 0, "verified": True, "message": "ok"},
        ]}
        written = cli._write_ledger_export(out, res)
        self.assertTrue(os.path.isfile(written))
        with open(written, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(len(data["runs"]), 1)
        self.assertEqual(data["runs"][0]["runner"], "cloud")

        home2 = tempfile.mkdtemp(prefix="sp_cli_home2_")
        rc = cli.main(["--home", home2, "import-ledger", written, "--json"])
        self.assertEqual(rc, 0)
        rc2 = cli.main(["--home", home2, "import-ledger", written, "--json"])
        self.assertEqual(rc2, 0)

    def test_api_import_cloud_ledger(self):
        srv = ApiServer(self.rt)
        srv.start()
        auth = {"X-SignPilot-Token": srv.token}
        try:
            path = os.path.join(tempfile.mkdtemp(prefix="sp_api_ledger_"), "latest.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"runs": [
                    {"ts": "2026-12-27 08:10:00", "service_id": "demo_station", "service_name": "Demo",
                     "status": "CLAIMED", "amount_real": 20, "verified": True, "message": "ok"},
                ]}, fh, ensure_ascii=False)
            code, body = http_post(f"http://127.0.0.1:{srv.port}/api/ledger/import", {"path": path}, auth)
            data = json.loads(body)
            self.assertEqual(code, 200)
            self.assertEqual(data["inserted"], 1)
            code, body = http_post(f"http://127.0.0.1:{srv.port}/api/ledger/import", {"path": path}, auth)
            self.assertEqual(json.loads(body)["skipped"], 1)
        finally:
            srv.stop()


if __name__ == "__main__":
    unittest.main()
