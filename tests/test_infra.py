"""基础设施测试：保险箱、HTTP 客户端、账本、通知。"""
import io
import os
import sys
import time
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import MockHttpServer, RuntimeCase  # noqa: E402

from signpilot.core.errors import HttpError, VaultError, VaultPermissionError  # noqa: E402
from signpilot.core.models import CLAIMED, ALREADY, FAILED, Result  # noqa: E402
from signpilot.infra.http_client import HttpClient  # noqa: E402
from signpilot.infra.notify import Notifier, should_notify  # noqa: E402
from signpilot.infra.vault import redact  # noqa: E402


class FakeCap:
    def __init__(self, cid, secrets):
        self.id = cid
        self.secrets = secrets


class TestVault(RuntimeCase):
    def test_roundtrip_and_no_plaintext_on_disk(self):
        v = self.rt.vault
        v.set("my.cookie", "SuperSecretCookie99887766")
        v.set("my.token", "sk-test1234567890abcdefghij")
        self.assertEqual(v.get("my.cookie"), "SuperSecretCookie99887766")
        with open(v.path, "rb") as fh:
            raw = fh.read()
        self.assertNotIn(b"SuperSecretCookie99887766", raw)
        self.assertNotIn(b"sk-test1234567890abcdefghij", raw)
        self.assertEqual(v.status()["my.cookie"], True)
        self.assertTrue(v.delete("my.token"))
        self.assertFalse(v.delete("my.token"))
        self.assertFalse(v.has("my.token"))

    def test_env_override_and_redaction(self):
        v = self.rt.vault
        v.set("my.cookie", "file-secret-value")
        os.environ["SIGNPILOT_SECRET_MY_COOKIE"] = "env-secret-value"
        os.environ["SIGNPILOT_SECRET_OTHER_KEY"] = "another-env-secret"
        try:
            self.assertEqual(v.get("my.cookie"), "env-secret-value")
            self.assertTrue(v.has("my.cookie"))
            s = redact("cookie=env-secret-value other=another-env-secret file=file-secret-value Bearer abcdefghijklmnop", v)
            self.assertNotIn("env-secret-value", s)
            self.assertNotIn("another-env-secret", s)
            self.assertNotIn("file-secret-value", s)
            self.assertNotIn("abcdefghijklmnop", s)
            self.assertIn("***", s)
        finally:
            os.environ.pop("SIGNPILOT_SECRET_MY_COOKIE", None)
            os.environ.pop("SIGNPILOT_SECRET_OTHER_KEY", None)

    def test_get_for_acl(self):
        v = self.rt.vault
        v.set("demo.token", "tok-123")
        cap = FakeCap("demo", ["demo.token"])
        self.assertEqual(v.get_for(cap, "demo.token"), "tok-123")
        with self.assertRaises(VaultPermissionError):
            v.get_for(cap, "other.token")
        with self.assertRaises(VaultPermissionError):
            v.get_for(FakeCap("demo", []), "demo.token")

    def test_tamper_detection(self):
        v = self.rt.vault
        v.set("a.b", "value-123456")
        with open(v.path, "rb") as fh:
            raw = bytearray(fh.read())
        # 翻转最后一段的一个字节（破坏密文/MAC/DPAPI 数据）
        idx = len(raw) - 10
        raw[idx] = raw[idx] ^ 0x01 if raw[idx] != 0x7D else raw[idx] ^ 0x02
        with open(v.path, "wb") as fh:
            fh.write(bytes(raw))
        future = time.time() + 5
        os.utime(v.path, (future, future))
        with self.assertRaises(VaultError):
            v.get("a.b")


class TestHttpClient(unittest.TestCase):
    def setUp(self):
        self.srv = MockHttpServer()
        self.http = HttpClient()

    def tearDown(self):
        self.srv.stop()

    def test_gbk_charset(self):
        r = self.http.request("GET", self.srv.base + "/gbk", timeout=5, allow_local=True)
        self.assertEqual(r.status, 200)
        self.assertIn("签到成功", r.text)
        self.assertIn("今日已领取", r.text)

    def test_json_parse(self):
        r = self.http.request("GET", self.srv.base + "/json", timeout=5, allow_local=True)
        self.assertEqual(r.status, 200)
        self.assertEqual(r.data["code"], 0)

    def test_retry_on_503(self):
        r = self.http.request("GET", self.srv.base + "/retry", timeout=5, retries=1, backoff=0.01, allow_local=True)
        self.assertEqual(r.status, 200)
        self.assertEqual(self.srv.counters["retry"], 2)

    def test_no_redirect_follow(self):
        r = self.http.request("GET", self.srv.base + "/redirect", timeout=5, allow_local=True)
        self.assertEqual(r.status, 302)
        self.assertEqual(r.header("Location"), "http://example.com/steal")
        self.assertNotIn("/steal", self.srv.counters["calls"])

    def test_timeout_raises(self):
        with self.assertRaises(HttpError):
            self.http.request("GET", self.srv.base + "/slow", timeout=0.25, retries=0, allow_local=True)

    def test_404_returned_not_raised(self):
        r = self.http.request("GET", self.srv.base + "/missing", timeout=5, allow_local=True)
        self.assertEqual(r.status, 404)
        self.assertEqual(r.data["code"], 404)

    def test_releases_error_response_before_return_and_broken_stream_before_retry(self):
        class BrokenStream(io.BytesIO):
            def read(self, size):
                raise TimeoutError("interrupted")

        url = self.srv.base + "/missing"
        broken = BrokenStream()
        stream = io.BytesIO(b'{"code":404}')
        error = urllib.error.HTTPError(url, 404, "missing", {}, stream)
        with mock.patch.object(self.http, "_build_opener") as factory:
            factory.return_value.open.side_effect = [broken, error]
            response = self.http.request("GET", url, allow_local=True, retries=1, backoff=0)
        self.assertEqual(response.data, {"code": 404})
        self.assertTrue(stream.closed)
        self.assertTrue(broken.closed)


class TestLedger(RuntimeCase):
    def _cap(self, cid="svc", name="服务"):
        return type("Cap", (), {"id": cid, "name": name})()

    def test_record_and_verify_chain(self):
        cap = self._cap()
        rid = self.rt.ledger.record(cap, Result(CLAIMED, "成功", amount_real=20, verified=True))
        self.assertTrue(rid)
        v = self.rt.ledger.verify_chain()
        self.assertTrue(v["ok"])
        self.assertEqual(v["count"], 1)
        # 篡改金额后哈希链应断裂
        with self.rt.storage.connect() as conn:
            conn.execute("UPDATE runs SET amount_real=999 WHERE id=?", (rid,))
        v2 = self.rt.ledger.verify_chain()
        self.assertFalse(v2["ok"])
        self.assertEqual(v2["broken_at"], rid)

    def test_idempotency_duplicate_not_counted(self):
        cap = self._cap()
        self.rt.ledger.record(cap, Result(CLAIMED, "成功", amount_real=20, verified=True))
        self.rt.ledger.record(cap, Result(ALREADY, "今日已领", verified=True))
        rows = self.rt.ledger.recent(10)
        self.assertEqual(rows[0]["status"], "DUPLICATE")
        self.assertEqual(rows[0]["amount_real"], 0)
        rep = self.rt.ledger.report(30)
        self.assertEqual(rep["total_real"], 20)
        self.assertEqual(rep["today_real"], 20)

    def test_report_real_vs_estimated(self):
        c1, c2 = self._cap("a", "A"), self._cap("b", "B")
        self.rt.ledger.record(c1, Result(CLAIMED, "ok", amount_real=20, verified=True))
        self.rt.ledger.record(c2, Result(CLAIMED, "ok", amount_estimated=50, verified=True))
        self.rt.ledger.record(self._cap("c", "C"), Result(FAILED, "bad", error_code="AUTH_EXPIRED"))
        self.rt.ledger.record(self._cap("d", "D"), Result("SKIPPED", "skip"))
        rep = self.rt.ledger.report(30)
        self.assertEqual(rep["total_real"], 20)
        self.assertEqual(rep["total_estimated"], 50)
        self.assertEqual(rep["success_count"], 2)
        self.assertEqual(rep["failure_count"], 1)
        self.assertEqual(rep["success_rate"], round(100 * 2 / 3, 1))
        self.assertEqual(rep["streak_days"], 1)
        self.assertTrue(rep["chain"]["ok"])
        # 账本中不应出现 SKIPPED 记录
        self.assertFalse(any(r["status"] == "SKIPPED" for r in self.rt.ledger.recent(20)))

    def test_consent_and_audit(self):
        self.assertFalse(self.rt.ledger.has_consent("svc"))
        self.rt.ledger.grant_consent("svc", {"hosts": ["a.com"]})
        self.assertTrue(self.rt.ledger.has_consent("svc"))
        self.assertEqual(self.rt.ledger.list_consents()[0]["scopes"]["hosts"], ["a.com"])
        self.assertTrue(self.rt.ledger.revoke_consent("svc"))
        self.assertFalse(self.rt.ledger.has_consent("svc"))
        self.rt.ledger.audit("user", "test.action", "svc", "ok", "detail")
        self.assertEqual(self.rt.ledger.audits(5)[0]["action"], "test.action")


class TestNotify(RuntimeCase):
    def test_should_notify_modes(self):
        ok = [{"status": CLAIMED, "amount_real": 20}]
        fail = [{"status": FAILED}]
        already = [{"status": ALREADY}]
        self.assertFalse(should_notify("off", ok))
        self.assertFalse(should_notify("on_fail", ok))
        self.assertTrue(should_notify("on_fail", fail))
        self.assertTrue(should_notify("on_new", ok))
        self.assertFalse(should_notify("on_new", already))
        self.assertTrue(should_notify("always", already))

    def test_notifier_console_only(self):
        self.rt.settings.update({"notify_mode": "always"})
        n = Notifier(self.rt.settings, self.rt.vault)
        res = n.notify([{"name": "A", "status": CLAIMED, "amount_real": 20, "message": "ok"}])
        self.assertTrue(res["sent"])
        self.assertIn("+20", res["title"])
        # 策略不打扰时不发送
        self.rt.settings.update({"notify_mode": "on_fail"})
        res2 = n.notify([{"name": "A", "status": CLAIMED, "amount_real": 20, "message": "ok"}])
        self.assertFalse(res2["sent"])


if __name__ == "__main__":
    unittest.main()
