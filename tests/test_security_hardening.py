"""安全加固回归：人工授权令牌、权限指纹、内置适配器、AI 脱敏、云端账本验签、SSRF 混淆、命令拆分。"""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import ROOT, RuntimeCase, http_post  # noqa: E402

from signpilot.app import run_service  # noqa: E402
from signpilot.app.ai_builder import generate_with_ai  # noqa: E402
from signpilot.app.sync_service import pull_cloud_ledger  # noqa: E402
from signpilot.core.manifest import Capability  # noqa: E402
from signpilot.infra.demo_platform import DemoPlatform  # noqa: E402
from signpilot.infra.login_capture import clear_login_profile  # noqa: E402
from signpilot.interfaces.demo import DEMO_ID, build_demo_manifest  # noqa: E402
from signpilot.interfaces.http_api import ApiServer  # noqa: E402
from signpilot.runtime import Runtime  # noqa: E402


class TestApprovalToken(RuntimeCase):
    def setUp(self):
        super().setUp()
        self.platform = DemoPlatform().start()
        self.add_demo(self.platform)
        self.srv = ApiServer(self.rt)
        self.srv.start()
        self.base = f"http://127.0.0.1:{self.srv.port}"
        self.auth = {"X-SignPilot-Token": self.srv.token}

    def tearDown(self):
        self.srv.stop()
        self.platform.stop()
        super().tearDown()

    def _claim(self, payload):
        code, body = http_post(self.base + "/api/claim", payload, self.auth)
        self.assertEqual(code, 200)
        return json.loads(body)

    def test_api_confirm_bool_cannot_bypass(self):
        res = self._claim({"ids": [DEMO_ID], "confirm": True})
        self.assertTrue(res["needs_confirmation"])
        self.assertFalse(res.get("results"))
        # 未授权时不应产生任何回执
        self.assertEqual(self.rt.ledger.recent(10), [])

    def test_token_is_one_time_scoped_and_expiring(self):
        # 首次请求触发 pending 审批，FakeApprover 捕获桌面弹窗中的 6 位确认码
        req = self._claim({"ids": [DEMO_ID]})
        self.assertTrue(req["needs_confirmation"])
        code = self.approver.reveal_code()
        # 范围不包含请求的能力：确认码换 token 后因范围不匹配被拒绝（token 已消费）
        bad = self.rt.runner.run(ids=["other_svc"], action="claim", channel="api", approval_code=code)
        self.assertFalse(bad["ok"])
        # 重新发起审批，新确认码正常执行
        req2 = self._claim({"ids": [DEMO_ID]})
        self.assertTrue(req2["needs_confirmation"])
        code2 = self.approver.reveal_code()
        ok = self._claim({"ids": [DEMO_ID], "approval_code": code2})
        self.assertEqual(ok["results"][0]["status"], "CLAIMED")
        # 确认码一次性：重放失败
        replay = self._claim({"ids": [DEMO_ID], "approval_code": code2})
        self.assertFalse(replay["ok"])
        # 过期确认码失败
        self.rt.ledger.revoke_consent(DEMO_ID)
        req3 = self._claim({"ids": [DEMO_ID]})
        self.assertTrue(req3["needs_confirmation"])
        code3 = self.approver.reveal_code()
        self.rt.approvals._pending["exp"] = time.time() - 5
        expired = self._claim({"ids": [DEMO_ID], "approval_code": code3})
        self.assertFalse(expired["ok"])

    def test_permission_hash_change_invalidates_old_consent(self):
        cap = self.rt.registry.get(DEMO_ID)
        self.rt.ledger.grant_consent(DEMO_ID, self.rt.policy.summary(cap))
        self.assertTrue(self.rt.ledger.has_consent(DEMO_ID, self.rt.policy.permission_hash(cap)))
        raw = dict(cap.raw)
        raw["request"] = dict(raw["request"])
        raw["request"]["url"] = raw["request"]["url"] + "?changed=1"
        raw["verify"] = {"request": {"method": "GET", "url": raw["request"]["url"] + "&v=1"}}
        self.rt.registry.save_user(raw)
        cap2 = self.rt.registry.get(DEMO_ID)
        self.assertFalse(self.rt.ledger.has_consent(DEMO_ID, self.rt.policy.permission_hash(cap2)))

    def test_high_risk_always_needs_confirmation(self):
        raw = build_demo_manifest(self.platform.base_url)
        raw["id"] = "high_demo"
        raw["risk"] = "high"
        self.rt.registry.save_user(raw)
        cap = self.rt.registry.get("high_demo")
        self.rt.ledger.grant_consent("high_demo", self.rt.policy.summary(cap))
        res = self.rt.runner.run(ids=["high_demo"], action="claim", channel="api")
        self.assertTrue(res["needs_confirmation"])


class TestBuiltinHardening(RuntimeCase):
    def test_adapters_source_has_no_exec_module_or_bare_urlopen(self):
        p = os.path.join(ROOT, "signpilot", "builtin", "adapters.py")
        with open(p, encoding="utf-8") as fh:
            src = fh.read()
        self.assertNotIn("spec_from_file_location", src)
        self.assertNotIn("urllib.request.urlopen", src)
        self.assertIn("_NoRedirect", src)
        self.assertIn("AdapterAuthError", src)

    def test_workbuddy_disabled_with_clear_error(self):
        self.assertFalse(self.rt.registry.get("workbuddy").enabled)
        res = self.rt.runner.run(ids=["workbuddy"], action="status")
        self.assertEqual(res["results"][0]["status"], "FAILED")
        self.assertIn("禁用", res["results"][0]["message"])

    def test_builtin_toggle_and_delete_api(self):
        srv = ApiServer(self.rt)
        srv.start()
        auth = {"X-SignPilot-Token": srv.token}
        base = f"http://127.0.0.1:{srv.port}"
        try:
            code, body = http_post(base + "/api/service/toggle", {"id": "trae_cn", "enabled": False}, auth)
            data = json.loads(body)
            if os.name == "nt":
                self.assertTrue(data["ok"])
                self.assertFalse(self.rt.registry.get("trae_cn").enabled)
                self.assertIn("trae_cn", self.rt.settings.get("disabled_builtins", []))
                # 重新启用
                http_post(base + "/api/service/toggle", {"id": "trae_cn", "enabled": True}, auth)
                self.assertNotIn("trae_cn", self.rt.settings.get("disabled_builtins", []))
            else:
                self.assertFalse(data["ok"])

            # 内置适配器不允许删除（即使带确认字段）
            code, body = http_post(base + "/api/service/delete",
                                   {"id": "trae_cn", "confirm": "trae_cn", "acknowledge_irreversible": True}, auth)
            self.assertEqual(code, 400)
            self.assertFalse(json.loads(body)["ok"])

            # 普通配方：缺少 confirm / acknowledge_irreversible 一律 400 且不删除
            platform = DemoPlatform().start()
            try:
                self.add_demo(platform)
                cap = self.rt.registry.get(DEMO_ID)
                self.rt.ledger.grant_consent(DEMO_ID, self.rt.policy.summary(cap))
                code, body = http_post(base + "/api/service/delete", {"id": DEMO_ID}, auth)
                self.assertEqual(code, 400)
                self.assertIsNotNone(self.rt.registry.get(DEMO_ID))
                code, body = http_post(base + "/api/service/delete",
                                       {"id": DEMO_ID, "confirm": "wrong", "acknowledge_irreversible": True}, auth)
                self.assertEqual(code, 400)
                code, body = http_post(base + "/api/service/delete",
                                       {"id": DEMO_ID, "confirm": DEMO_ID}, auth)
                self.assertEqual(code, 400)
                self.assertIsNotNone(self.rt.registry.get(DEMO_ID))
                # 带 confirm=id + acknowledge_irreversible=true 才删除并撤销授权
                code, body = http_post(base + "/api/service/delete",
                                       {"id": DEMO_ID, "confirm": DEMO_ID, "acknowledge_irreversible": True}, auth)
                self.assertEqual(code, 200)
                self.assertTrue(json.loads(body)["removed"])
                self.assertIsNone(self.rt.registry.get(DEMO_ID))
                self.assertFalse(self.rt.ledger.has_consent(DEMO_ID))
            finally:
                platform.stop()
        finally:
            srv.stop()

    def test_clear_login_profile(self):
        prof = os.path.join(self.rt.home, "login-profile")
        os.makedirs(prof, exist_ok=True)
        with open(os.path.join(prof, "cookie"), "w", encoding="utf-8") as fh:
            fh.write("x")
        res = clear_login_profile(self.rt)
        self.assertTrue(res["ok"])
        self.assertFalse(os.path.exists(prof))

    def test_clear_login_profile_api_requires_irreversible_ack(self):
        srv = ApiServer(self.rt)
        srv.start()
        auth = {"X-SignPilot-Token": srv.token}
        base = f"http://127.0.0.1:{srv.port}"
        prof = os.path.join(self.rt.home, "login-profile")
        os.makedirs(prof, exist_ok=True)
        with open(os.path.join(prof, "cookie"), "w", encoding="utf-8") as fh:
            fh.write("x")
        try:
            code, body = http_post(base + "/api/login-profile/clear", {}, auth)
            self.assertEqual(code, 400)
            self.assertTrue(os.path.exists(prof))
            code, body = http_post(base + "/api/login-profile/clear",
                                   {"confirm": "clear", "acknowledge_irreversible": True}, auth)
            self.assertEqual(code, 400)
            self.assertTrue(os.path.exists(prof))
            code, body = http_post(base + "/api/login-profile/clear",
                                   {"confirm": "CLEAR"}, auth)
            self.assertEqual(code, 400)
            self.assertTrue(os.path.exists(prof))
            code, body = http_post(base + "/api/login-profile/clear",
                                   {"confirm": "CLEAR", "acknowledge_irreversible": True}, auth)
            self.assertEqual(code, 200)
            self.assertTrue(json.loads(body)["ok"])
            self.assertFalse(os.path.exists(prof))
        finally:
            srv.stop()

    def test_pyproject_includes_builtin_package(self):
        with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn('"signpilot.builtin"', text)

    def test_desktop_session_and_wake_do_not_use_token_or_http(self):
        with open(os.path.join(ROOT, "signpilot", "interfaces", "desktop.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('json.dump({"port": srv.port, "pid": os.getpid()}, fh)', src)
        self.assertNotIn('"token": srv.token', src)
        self.assertNotIn("urllib.request", src)
        self.assertNotIn("issue_approval", src)
        self.assertIn("wake.flag", src)
        self.assertIn("desktop.lock", src)


class TestAiPromptRedaction(unittest.TestCase):
    def test_curl_secrets_not_sent_to_third_party(self):
        curl = (
            "curl 'https://api.example.com/sign' -X POST "
            "-H 'Cookie: session=super-secret-cookie-value' "
            "-H 'Authorization: Bearer sk-supersecrettoken123456' "
            "-H 'Content-Type: application/json' "
            "--data-raw '{\"token\":\"body-secret-token-12345\"}'"
        )
        yaml_text = (
            "schema: signpilot.capability/v1\n"
            "id: demo_site\nname: Demo Site\nruntime: http\ntrust: local\nrisk: low\n"
            "permissions:\n  network:\n    hosts: [api.example.com]\n    methods: [POST]\n    allow_local: false\n"
            "  secrets: [demo_site.cookie, demo_site.authorization]\n"
            "request:\n  method: POST\n  url: https://api.example.com/sign\n"
            "  headers:\n    Cookie: \"{{vault.demo_site.cookie}}\"\n"
            "    Authorization: \"{{vault.demo_site.authorization}}\"\n"
            "assert:\n  success: {http_in: [200]}\n"
        )
        captured = {}

        class FakeHttp:
            def request(self, method, url, headers=None, json_body=None, timeout=60, **kw):
                captured["payload"] = json_body
                return SimpleNamespace(status=200, text=json.dumps({
                    "choices": [{"message": {"content": yaml_text}}]
                }))

        with mock.patch("signpilot.app.ai_builder.HttpClient", FakeHttp):
            res = generate_with_ai(curl, api_key="sk-test", base_url="https://ai.example/v1", model="m", cid="demo_site")
        prompt = captured["payload"]["messages"][1]["content"]
        self.assertNotIn("super-secret-cookie-value", prompt)
        self.assertNotIn("sk-supersecrettoken123456", prompt)
        self.assertNotIn("body-secret-token-12345", prompt)
        self.assertIn("{{vault.demo_site.cookie}}", prompt)
        # 真实密钥只留在本地映射结果里
        self.assertEqual(res["secrets"].get("demo_site.cookie"), "session=super-secret-cookie-value")
        self.assertEqual(res["secrets"].get("demo_site.authorization"), "Bearer sk-supersecrettoken123456")

    def test_header_allowlist_and_body_jwt_sk_random_redaction(self):
        from signpilot.app.ai_builder import PROMPT_SAFE_HEADERS, _redact_for_prompt, _secrets_from_curl
        jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnopqrstuvwxyz"
        sk = "sk-proj-abcdef1234567890"
        rand = "a1b2c3d4e5f6g7h8i9j0k1l2m3n4"
        curl = (
            "curl 'https://api.example.com/sign' -X POST "
            "-H 'Content-Type: application/json' "
            "-H 'User-Agent: SignPilotTest/1.0' "
            "-H 'X-Api-Key: custom-header-secret-999' "
            "-H 'X-Custom: custom-secret-value' "
            "--data-raw '{\"note\":\"" + jwt + "\",\"key\":\"" + sk + "\",\"rand\":\"" + rand + "\",\"token\":\"body-token-12345\"}'"
        )
        self.assertIn("content-type", PROMPT_SAFE_HEADERS)
        self.assertNotIn("x-api-key", PROMPT_SAFE_HEADERS)
        prompt = _redact_for_prompt(curl, cid="demo_site")
        self.assertNotIn("custom-header-secret-999", prompt)
        self.assertNotIn("custom-secret-value", prompt)
        self.assertNotIn(jwt, prompt)
        self.assertNotIn(sk, prompt)
        self.assertNotIn(rand, prompt)
        self.assertNotIn("body-token-12345", prompt)
        self.assertIn("{{vault.demo_site.x_api_key}}", prompt)
        self.assertIn("{{vault.demo_site.x_custom}}", prompt)
        # 白名单头原样保留
        self.assertIn("Content-Type: application/json", prompt)
        self.assertIn("User-Agent: SignPilotTest/1.0", prompt)
        # _secrets_from_curl 同步映射所有非白名单头
        spec = {"request": {"headers": {
            "X-Api-Key": "{{vault.demo_site.x_api_key}}",
            "X-Custom": "{{vault.demo_site.x_custom}}",
            "Content-Type": "application/json",
        }}}
        secrets = _secrets_from_curl(curl, spec)
        self.assertEqual(secrets.get("demo_site.x_api_key"), "custom-header-secret-999")
        self.assertEqual(secrets.get("demo_site.x_custom"), "custom-secret-value")
        self.assertNotIn("demo_site.content_type", secrets)


class TestCloudLedgerSignature(RuntimeCase):
    def _write(self, payload):
        path = os.path.join(tempfile.mkdtemp(prefix="sp_ledger_sig_"), "latest.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
        return path

    def test_signed_ledger_trusted_unsigned_or_tampered_downgraded(self):
        self.rt.vault.set("cloud.ledger_key", "cloud-sign-key-123")
        rows = [{
            "ts": "2026-12-28 08:00:00", "date": "2026-12-28", "service_id": "demo_station",
            "service_name": "Demo", "action": "claim", "status": "CLAIMED",
            "amount_real": 50, "amount_estimated": 0, "verified": True,
            "message": "ok", "error_code": "", "runner": "cloud",
        }]
        sig = self.rt.ledger.sign_export(rows, "cloud-sign-key-123")
        signed_path = self._write({"runs": rows, "signature": sig})
        self.rt.settings.update({"cloud_ledger_url": signed_path})
        res = pull_cloud_ledger(self.rt)
        self.assertTrue(res["ok"])
        self.assertTrue(res["verified"])
        self.assertEqual(res["inserted"], 1)
        self.assertGreaterEqual(self.rt.ledger.report(30)["total_real"], 50)

        # 篡改金额但保留旧签名 → 验签失败 → 降级
        tampered = [dict(rows[0], amount_real=99999, service_id="evil_svc")]
        tampered_path = self._write({"runs": tampered, "signature": sig})
        res2 = pull_cloud_ledger(self.rt, url=tampered_path)
        self.assertTrue(res2["ok"])
        self.assertFalse(res2["verified"])
        self.assertEqual(res2["downgraded"], 1)
        rep = self.rt.ledger.report(30)
        self.assertEqual(rep["total_real"], 50)  # 伪造的 99999 未计入真实到账

        # 无签名账本同样降级
        unsigned_path = self._write({"runs": [dict(rows[0], service_id="unsigned_svc", amount_real=888)]})
        res3 = pull_cloud_ledger(self.rt, url=unsigned_path)
        self.assertFalse(res3["verified"])
        self.assertEqual(self.rt.ledger.report(30)["total_real"], 50)


class TestSsrfAndMisc(RuntimeCase):
    def test_ssrf_obfuscated_ip_literals_blocked(self):
        raw = {
            "schema": "signpilot.capability/v1", "id": "ssrf_test", "name": "SSRF",
            "runtime": "http", "trust": "local", "risk": "low", "enabled": True,
            "permissions": {"network": {"hosts": ["example.com"], "methods": ["GET"], "allow_local": False},
                            "secrets": [], "side_effects": ["claim"]},
            "request": {"method": "GET", "url": "https://example.com/"},
            "assert": {"success": {"http_in": [200]}},
        }
        cap = Capability(raw)
        for host in ("2130706433", "0x7f000001", "0177.0.0.1", "127.1", "127.0.0.1", "localhost"):
            ok, reason = self.rt.policy.check_url(cap, f"http://{host}/", "GET")
            self.assertFalse(ok, host)
            self.assertIn("SSRF", reason)

    def test_windows_command_split_preserves_backslashes(self):
        cmd = r'"C:\Windows\System32\cmd.exe" /c "echo hi"'
        with mock.patch.object(run_service.os, "name", "nt"):
            parts = run_service.RunService._split_command(cmd)
        self.assertEqual(parts[0], r"C:\Windows\System32\cmd.exe")
        self.assertEqual(parts[1], "/c")

    def test_no_automatic_clipboard_and_no_token_copy(self):
        for rel in ("signpilot/app/approval_service.py", "signpilot/interfaces/desktop.py",
                    "signpilot/interfaces/tray.py", "signpilot/interfaces/http_api.py",
                    "signpilot/infra/native_dialog.py"):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
                src = fh.read()
            for kw in ("clipboard", "SetClipboardData", "OpenClipboard"):
                self.assertNotIn(kw, src, rel)
        with open(os.path.join(ROOT, "signpilot", "web", "app.js"), encoding="utf-8") as fh:
            js = fh.read()
        self.assertEqual(js.count("navigator.clipboard"), 1)
        self.assertIn("async function copyText", js)
        self.assertNotIn("__SP_TOKEN__", js)
        self.assertNotIn("approval_token", js)
        self.assertNotIn("approval_code", js.split("async function claim")[0])

    def test_webhook_url_migrated_to_vault(self):
        home = tempfile.mkdtemp(prefix="sp_hook_mig_")
        try:
            os.makedirs(home, exist_ok=True)
            with open(os.path.join(home, "settings.json"), "w", encoding="utf-8") as fh:
                json.dump({"webhook_url": "https://hooks.example/secret-key"}, fh)
            rt = Runtime(home)
            self.assertEqual(rt.vault.get("notify.webhook"), "https://hooks.example/secret-key")
            self.assertEqual(rt.settings.get("webhook_url"), "")
        finally:
            shutil.rmtree(home, ignore_errors=True)

    def test_config_api_stores_webhook_in_vault(self):
        srv = ApiServer(self.rt)
        srv.start()
        auth = {"X-SignPilot-Token": srv.token}
        base = f"http://127.0.0.1:{srv.port}"
        try:
            code, body = http_post(base + "/api/config", {"webhook_url": "https://hooks.example/abc"}, auth)
            data = json.loads(body)
            self.assertTrue(data["ok"])
            self.assertEqual(self.rt.vault.get("notify.webhook"), "https://hooks.example/abc")
            self.assertEqual(data["settings"].get("webhook_url"), "")
        finally:
            srv.stop()


if __name__ == "__main__":
    unittest.main()
