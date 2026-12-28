"""P0/P1/P2 增强测试：试用演示、安全演示、价值换算、到期提醒、云端自动同步、诊断包、加密 KAT、模糊、契约回放。"""
import json
import os
import random
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import FakeApprover, RuntimeCase, http_post  # noqa: E402

from signpilot.app.sync_service import pull_cloud_ledger  # noqa: E402
from signpilot.core.errors import VaultError  # noqa: E402
from signpilot.core.manifest import validate_manifest  # noqa: E402
from signpilot.infra import crypto  # noqa: E402
from signpilot.app.import_service import build_manifest_from_curl, parse_curl  # noqa: E402
from signpilot.infra.demo_platform import DEMO_CREDITS, DEMO_READ_CREDITS, DemoPlatform  # noqa: E402
from signpilot.interfaces import cli  # noqa: E402
from signpilot.interfaces.demo import DEMO_ID, READER_ID, build_demo_manifest  # noqa: E402
from signpilot.interfaces.http_api import ApiServer  # noqa: E402
from signpilot.runtime import Runtime  # noqa: E402
from signpilot import yamlutil  # noqa: E402


class TestLiveDemoAndSecurity(RuntimeCase):
    def test_live_demo_and_security_demo(self):
        srv = ApiServer(self.rt)
        srv.start()
        auth = {"X-SignPilot-Token": srv.token}
        try:
            base = f"http://127.0.0.1:{srv.port}"
            code, body = http_post(base + "/api/demo/run", {}, auth)
            data = json.loads(body)
            self.assertEqual(code, 200, body)
            self.assertTrue(data["ok"])
            self.assertTrue(data.get("isolated"))
            self.assertEqual(len(data["steps"]), 5)
            self.assertIn("通过", data["summary"])
            self.assertIn("不计入真实账本", data["summary"])
            # 演示数据完全隔离：真实账本/真实平台列表/真实自愈统计不被模拟数据污染
            rep = self.rt.ledger.report(30)
            self.assertEqual(rep["today_real"], 0)
            self.assertEqual(rep["chain"]["count"], 0)
            self.assertEqual(rep["heal"]["applied"], 0)
            self.assertNotIn(DEMO_ID, [s["id"] for s in self.rt.state_services()])
            # 隔离的演示目录中有完整演示数据与自愈记录
            demo_home = data.get("demo_home") or os.path.join(self.tmp, "demo-sandbox")
            drt = Runtime(demo_home)
            drep = drt.ledger.report(30)
            self.assertEqual(drep["today_real"], DEMO_CREDITS + DEMO_READ_CREDITS)
            self.assertTrue(drep["chain"]["ok"])
            self.assertGreaterEqual(drep["heal"]["applied"], 1)
            self.assertEqual(drep["heal"]["apply_rate"], 100.0)
            self.assertIsNone(drep["heal"]["success_rate"])

            code, body = http_post(base + "/api/security/demo", {}, auth)
            sec = json.loads(body)
            self.assertEqual(code, 200)
            self.assertTrue(sec["ok"], sec)
            self.assertGreaterEqual(len(sec["checks"]), 6)
            for c in sec["checks"]:
                self.assertTrue(c["blocked"], c)
        finally:
            srv.stop()
        self.assertIsNone(getattr(self.rt, "_demo_platform", None))


class TestValueHealthExpiry(RuntimeCase):
    def test_value_conversion_payback_and_health(self):
        platform = DemoPlatform().start()
        try:
            self.add_demo(platform)
            self.rt.settings.update({"points_per_yuan": 100, "monthly_cost": 50})
            res = self.approve_and_run(ids=[DEMO_ID], action="claim")
            self.assertEqual(res["results"][0]["status"], "CLAIMED")
            rep = self.rt.ledger.report(30)
            self.assertEqual(rep["today_value_yuan"], round(DEMO_CREDITS / 100, 2))
            self.assertEqual(rep["period_value_yuan"], round(DEMO_CREDITS / 100, 2))
            self.assertEqual(rep["payback_rate"], round(100.0 * (DEMO_CREDITS / 100) / 50, 1))
            by = {b["service_id"]: b for b in rep["by_service"]}
            self.assertEqual(by[DEMO_ID]["success_rate"], 100.0)
        finally:
            platform.stop()

    def test_expiry_days_left_in_state_services(self):
        import datetime
        cap = {
            "schema": "signpilot.capability/v1", "id": "expiring_demo", "name": "快到期权益",
            "description": "test", "category": "积分", "trust": "local", "version": "1.0.0",
            "runtime": "http", "risk": "low", "enabled": True,
            "expires_at": (datetime.date.today() + datetime.timedelta(days=5)).isoformat(),
            "redeem_note": "到期前记得兑换",
            "permissions": {"network": {"hosts": ["api.example.com"], "methods": ["GET"], "allow_local": False},
                            "secrets": [], "side_effects": ["claim"]},
            "request": {"method": "GET", "url": "https://api.example.com/status"},
            "assert": {"success": {"http_in": [200]}},
        }
        self.rt.registry.save_user(cap)
        svc = {s["id"]: s for s in self.rt.state_services()}["expiring_demo"]
        self.assertEqual(svc["days_left"], 5)
        self.assertEqual(svc["redeem_note"], "到期前记得兑换")


class LedgerServer:
    def __init__(self, payload):
        self.payload = payload
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def stop(self):
        try:
            self._server.shutdown()
            self._server.server_close()
        except Exception:
            pass

    def _handler(self):
        srv = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                body = json.dumps(srv.payload, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        return H


class TestCloudPull(RuntimeCase):
    def test_pull_cloud_ledger_idempotent(self):
        payload = {"runs": [
            {"ts": "2026-12-27 08:10:00", "service_id": "demo_station", "service_name": "Demo 积分站",
             "action": "claim", "status": "CLAIMED", "amount_real": 20, "verified": True, "message": "ok"},
        ]}
        srv = LedgerServer(payload)
        try:
            url = f"http://127.0.0.1:{srv.port}/cloud-ledger/latest.json"
            self.rt.settings.update({"cloud_ledger_url": url})
            r1 = pull_cloud_ledger(self.rt, allow_local=True)
            self.assertTrue(r1["ok"], r1)
            self.assertEqual(r1["inserted"], 1)
            r2 = pull_cloud_ledger(self.rt, allow_local=True)
            self.assertEqual(r2["inserted"], 0)
            self.assertEqual(r2["skipped"], 1)
            self.assertTrue(self.rt.ledger.verify_chain()["ok"])
        finally:
            srv.stop()

    def test_api_pull_requires_url(self):
        srv = ApiServer(self.rt)
        srv.start()
        auth = {"X-SignPilot-Token": srv.token}
        try:
            code, body = http_post(f"http://127.0.0.1:{srv.port}/api/ledger/pull", {}, auth)
            self.assertEqual(code, 400)
            self.assertFalse(json.loads(body)["ok"])
        finally:
            srv.stop()


class TestDoctorBundle(RuntimeCase):
    def test_doctor_bundle_redacted(self):
        secret = "super-secret-value-xyz-123456"
        self.rt.vault.set("demo_station.token", secret)
        self.rt.ledger.audit("user", "test.secret", "x", "ok", f"detail {secret}")
        out = os.path.join(tempfile.mkdtemp(prefix="sp_bundle_"), "diag.zip")
        rc = cli.main(["--home", self.rt.home, "doctor", "--bundle", "--out", out])
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.isfile(out))
        with zipfile.ZipFile(out) as zf:
            names = zf.namelist()
            self.assertIn("diagnostics.json", names)
            self.assertIn("README.txt", names)
            text = zf.read("diagnostics.json").decode("utf-8")
        self.assertNotIn(secret, text)
        info = json.loads(text)
        self.assertIn("demo_station.token", info["vault_status"])
        self.assertEqual(info["vault_status"]["demo_station.token"], True)


class TestCryptoKAT(unittest.TestCase):
    def test_encrypt_blob_known_answer_and_tamper(self):
        import hashlib
        import hmac as _hmac
        fixed_nonce = bytes(range(16))
        passphrase = "kat-passphrase"
        plain = b"hello signpilot kat"
        with mock.patch.object(crypto.secrets, "token_bytes", return_value=fixed_nonce):
            blob = crypto.encrypt_blob(plain, passphrase)
        obj = json.loads(blob.decode("utf-8"))
        # 独立计算期望值（PBKDF2 + HMAC-SHA256 keystream + Encrypt-then-MAC）
        enc_key = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), fixed_nonce, 120_000, dklen=32)
        mac_key = _hmac.new(enc_key, b"mac", hashlib.sha256).digest()
        stream = b"".join(
            _hmac.new(enc_key, fixed_nonce + i.to_bytes(4, "big"), hashlib.sha256).digest() for i in range(1)
        )[:len(plain)]
        cipher = bytes(a ^ b for a, b in zip(plain, stream))
        mac = _hmac.new(mac_key, fixed_nonce + cipher, hashlib.sha256).hexdigest()
        self.assertEqual(obj["scheme"], "hmac-sha256")
        self.assertEqual(obj["nonce"], fixed_nonce.hex())
        self.assertEqual(obj["data"], cipher.hex())
        self.assertEqual(obj["mac"], mac)
        self.assertEqual(crypto.decrypt_blob(blob, passphrase), plain)
        # 错误口令 / 篡改密文 / 篡改 MAC 都必须拒绝
        with self.assertRaises(VaultError):
            crypto.decrypt_blob(blob, "wrong-passphrase")
        tampered = bytearray(bytes.fromhex(obj["data"]))
        tampered[0] ^= 0x01
        bad = dict(obj, data=bytes(tampered).hex())
        with self.assertRaises(VaultError):
            crypto.decrypt_blob(json.dumps(bad).encode("utf-8"), passphrase)
        bad_mac = dict(obj, mac="0" * 64)
        with self.assertRaises(VaultError):
            crypto.decrypt_blob(json.dumps(bad_mac).encode("utf-8"), passphrase)

    def test_roundtrip_edge_sizes(self):
        for plain in (b"", "中文密钥🔐".encode("utf-8"), os.urandom(4096)):
            blob = crypto.encrypt_blob(plain, "p")
            self.assertEqual(crypto.decrypt_blob(blob, "p"), plain)


class TestFuzzRobustness(unittest.TestCase):
    def test_curl_yaml_manifest_fuzz(self):
        rng = random.Random(20261228)
        alphabet = "curl -H 'Cookie: a=b' \\\n\r\t\"{}[]:=&?%^~`;|<>$()!#@*.0123456789abcdef\u4e2d"
        for _ in range(80):
            s = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 160)))
            parse_curl(s)  # 不应抛异常
            try:
                built = build_manifest_from_curl(s)
                self.assertIn("manifest", built)
            except ValueError:
                pass
            try:
                yamlutil.load_yaml(s)
            except Exception:
                pass
        for _ in range(80):
            raw = {rng.choice(["id", "name", "runtime", "permissions", "request", "assert"]): rng.choice([None, 1, "x", [], {}, {"a": 1}])}
            self.assertIsInstance(validate_manifest(raw), list)


class ReplayServer:
    """录制回放契约测试服务器：按录制好的响应返回，验证 manifest 断言与核验链路。"""

    def __init__(self, routes: dict):
        self.routes = routes
        self.calls = []
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    @property
    def base(self):
        return f"http://127.0.0.1:{self.port}"

    def stop(self):
        try:
            self._server.shutdown()
            self._server.server_close()
        except Exception:
            pass

    def _handler(self):
        srv = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _send(self, code, body):
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                srv.calls.append(("GET", self.path))
                code, body = srv.routes.get(("GET", self.path), (404, {"code": 404}))
                self._send(code, body)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                if n:
                    self.rfile.read(n)
                srv.calls.append(("POST", self.path))
                code, body = srv.routes.get(("POST", self.path), (404, {"code": 404}))
                self._send(code, body)

        return H


class TestContractReplay(RuntimeCase):
    def test_recorded_claim_and_verify(self):
        routes = {
            ("POST", "/api/claim"): (200, {"code": 0, "msg": "签到成功 +20 积分", "data": {"credits": 20}}),
            ("GET", "/api/status"): (200, {"code": 0, "checked_in": True, "data": {"credits": 20}}),
        }
        replay = ReplayServer(routes)
        try:
            self.rt.registry.save_user(build_demo_manifest(replay.base))
            self.rt.vault.set("demo_station.token", "demo-secret-token")
            res = self.approve_and_run(ids=[DEMO_ID], action="claim")
            item = res["results"][0]
            self.assertEqual(item["status"], "CLAIMED")
            self.assertTrue(item["verified"])
            self.assertEqual(item["amount_real"], 20)
            self.assertEqual(self.rt.ledger.report(30)["today_real"], 20)
            self.assertTrue(any(p == "/api/status" for _m, p in replay.calls))
        finally:
            replay.stop()

    def test_recorded_already_response(self):
        routes = {
            ("POST", "/api/claim"): (200, {"code": 1001, "msg": "今日已签到", "data": {}}),
            ("GET", "/api/status"): (200, {"code": 0, "checked_in": True, "data": {}}),
        }
        replay = ReplayServer(routes)
        home2 = tempfile.mkdtemp(prefix="sp_replay_home_")
        appr2 = FakeApprover()
        rt2 = Runtime(home2, approver=appr2)
        try:
            rt2.registry.save_user(build_demo_manifest(replay.base))
            rt2.vault.set("demo_station.token", "demo-secret-token")
            res = self.approve_and_run(rt=rt2, approver=appr2, ids=[DEMO_ID], action="claim")
            item = res["results"][0]
            self.assertEqual(item["status"], "ALREADY")
            self.assertEqual(item["amount_real"], 0)
        finally:
            replay.stop()


class TestYamlBuiltin(unittest.TestCase):
    def test_builtin_parser_flow_collections_and_example(self):
        from signpilot import yamlutil
        raw = yamlutil.parse_text("""schema: signpilot.capability/v1
id: flow_demo
name: Flow Demo
runtime: http
permissions:
  network:
    hosts: [api.example.com]
    methods: [GET, POST]
  secrets: [flow_demo.cookie]
request:
  method: POST
  url: https://api.example.com/sign
  headers:
    Cookie: "{{vault.flow_demo.cookie}}"
assert:
  success: { http_in: [200], field: code, equals: 0, strict: true }
  already: { field: code, equals: 40001 }
  already_text: [已签到, already]
""")
        self.assertEqual(raw["permissions"]["network"]["hosts"], ["api.example.com"])
        self.assertEqual(raw["permissions"]["network"]["methods"], ["GET", "POST"])
        self.assertEqual(raw["assert"]["success"]["http_in"], [200])
        self.assertEqual(raw["assert"]["success"]["equals"], 0)
        self.assertIs(raw["assert"]["success"]["strict"], True)
        self.assertEqual(raw["assert"]["already"]["equals"], 40001)
        self.assertEqual(raw["assert"]["already_text"], ["已签到", "already"])
        self.assertEqual(validate_manifest(raw), [])

        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        ex = os.path.join(root, "examples", "capabilities", "example_http.yaml")
        with open(ex, encoding="utf-8") as fh:
            raw2 = yamlutil.parse_text(fh.read())
        self.assertEqual(validate_manifest(raw2), [])
        self.assertEqual(raw2["permissions"]["network"]["hosts"], ["api.example.com"])

        manifest = {k: raw[k] for k in ("schema", "id", "name", "runtime", "permissions", "request", "assert")}
        rt = yamlutil.parse_text(yamlutil.dump_yaml(manifest))
        self.assertEqual(rt["permissions"]["network"]["methods"], ["GET", "POST"])
        self.assertEqual(rt["assert"]["success"]["field"], "code")

        flow = yamlutil.parse_text('a: {b: [1, 2], c: "x,y", d: true, e: {f: [x, y]}}\n')
        self.assertEqual(flow["a"]["b"], [1, 2])
        self.assertEqual(flow["a"]["c"], "x,y")
        self.assertIs(flow["a"]["d"], True)
        self.assertEqual(flow["a"]["e"]["f"], ["x", "y"])


class TestWinCompat(unittest.TestCase):
    def test_windows_compat_layer_importable(self):
        from signpilot.core.wincompat import WINFUNCTYPE, wintypes
        self.assertTrue(hasattr(wintypes, "DWORD"))
        self.assertTrue(hasattr(wintypes, "HWND"))
        self.assertTrue(callable(WINFUNCTYPE))
        import signpilot.builtin.crypto  # noqa: F401
        import signpilot.infra.crypto  # noqa: F401
        import signpilot.infra.toast_win  # noqa: F401
        import signpilot.interfaces.desktop  # noqa: F401
        import signpilot.interfaces.tray  # noqa: F401


if __name__ == "__main__":
    unittest.main()
