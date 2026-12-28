"""运行服务测试：授权确认、断言分类、二次核验、幂等、策略拒绝、异常释放。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import RuntimeCase  # noqa: E402

from signpilot.infra.demo_platform import DEMO_CREDITS, DemoPlatform  # noqa: E402
from signpilot.interfaces.demo import DEMO_ID  # noqa: E402


class TestRunner(RuntimeCase):
    def setUp(self):
        super().setUp()
        self.platform = DemoPlatform().start()

    def tearDown(self):
        self.platform.stop()
        super().tearDown()

    def _results_by_id(self, res):
        return {r["service_id"]: r for r in res.get("results") or []}

    def test_01_first_run_needs_confirmation(self):
        self.add_demo(self.platform)
        res = self.rt.runner.run(ids=[DEMO_ID], action="claim")
        self.assertFalse(res["ok"])
        self.assertTrue(res["needs_confirmation"])
        self.assertEqual(res["needs_confirmation"][0]["service"], DEMO_ID)
        self.assertEqual(res["needs_confirmation"][0]["hosts"], ["127.0.0.1"])
        # 未确认前不得发请求
        self.assertEqual(self.platform.state.snapshot()["calls"], [])
        self.assertFalse(self.platform.state.checked_in)

    def test_02_confirm_claim_verify_and_ledger(self):
        self.add_demo(self.platform)
        res = self.rt.runner.run(ids=[DEMO_ID], action="claim", confirm=True)
        self.assertTrue(res["ok"])
        item = self._results_by_id(res)[DEMO_ID]
        self.assertEqual(item["status"], "CLAIMED")
        self.assertTrue(item["verified"])
        self.assertEqual(item["amount_real"], DEMO_CREDITS)
        self.assertEqual(item["amount_estimated"], 0)
        self.assertTrue(self.rt.ledger.has_consent(DEMO_ID))
        rep = self.rt.ledger.report(30)
        self.assertEqual(rep["today_real"], DEMO_CREDITS)
        self.assertEqual(rep["chain"]["ok"], True)
        # 第二次：幂等命中且不重复计收益
        res2 = self.rt.runner.run(ids=[DEMO_ID], action="claim", confirm=True)
        item2 = self._results_by_id(res2)[DEMO_ID]
        self.assertEqual(item2["status"], "ALREADY")
        self.assertEqual(item2["amount_real"], 0)
        rows = self.rt.ledger.recent(10)
        self.assertEqual(rows[0]["status"], "DUPLICATE")
        self.assertEqual(self.rt.ledger.report(30)["today_real"], DEMO_CREDITS)

    def test_03_status_query_does_not_write_ledger(self):
        self.add_demo(self.platform)
        res = self.rt.runner.run(ids=[DEMO_ID], action="status")
        item = self._results_by_id(res)[DEMO_ID]
        self.assertEqual(item["status"], "READY")
        self.assertEqual(self.rt.ledger.recent(10), [])
        self.assertFalse(self.platform.state.checked_in)

    def test_04_dry_run_returns_plan_without_side_effects(self):
        self.add_demo(self.platform)
        res = self.rt.runner.run(ids=[DEMO_ID], action="claim", dry_run=True)
        self.assertTrue(res["dry_run"])
        self.assertEqual(res["plan"][0]["service"], DEMO_ID)
        self.assertEqual(self.platform.state.snapshot()["calls"], [])
        self.assertEqual(self.rt.ledger.recent(10), [])

    def test_05_missing_secret_skipped(self):
        self.add_demo(self.platform)
        self.rt.vault.delete("demo_station.token")
        res = self.rt.runner.run(ids=[DEMO_ID], action="claim", confirm=True)
        item = self._results_by_id(res)[DEMO_ID]
        self.assertEqual(item["status"], "SKIPPED")
        self.assertIn("缺少密钥", item["message"])
        self.assertEqual(self.rt.ledger.recent(10), [])
        self.assertEqual(self.platform.state.snapshot()["calls"], [])

    def test_06_auth_expired(self):
        self.add_demo(self.platform)
        self.rt.vault.set("demo_station.token", "wrong-token")
        res = self.rt.runner.run(ids=[DEMO_ID], action="claim", confirm=True)
        item = self._results_by_id(res)[DEMO_ID]
        self.assertEqual(item["status"], "FAILED")
        self.assertEqual(item["error_code"], "AUTH_EXPIRED")

    def test_07_assertion_failure(self):
        manifest_override = {"assert": {"success": {"field": "code", "equals": 999, "strict": True}}}
        self.add_demo(self.platform, **manifest_override)
        res = self.rt.runner.run(ids=[DEMO_ID], action="claim", confirm=True)
        item = self._results_by_id(res)[DEMO_ID]
        self.assertEqual(item["status"], "FAILED")
        self.assertEqual(item["error_code"], "ASSERTION_FAILED")

    def test_08_no_assertion_never_claimed(self):
        manifest = self.add_demo(self.platform)
        raw = dict(manifest.raw)
        raw["assert"] = {}
        self.rt.registry.save_user(raw)
        res = self.rt.runner.run(ids=[DEMO_ID], action="claim", confirm=True)
        item = self._results_by_id(res)[DEMO_ID]
        self.assertEqual(item["status"], "UNVERIFIED")
        self.assertEqual(item["error_code"], "NO_ASSERTION")
        self.assertEqual(item["amount_real"], 0)

    def test_09_verify_failure_marks_failed(self):
        manifest = self.add_demo(self.platform)
        raw = dict(manifest.raw)
        raw["verify"] = {
            "request": raw["verify"]["request"],
            "expect": {"field": "checked_in", "equals": False, "strict": True},
        }
        self.rt.registry.save_user(raw)
        res = self.rt.runner.run(ids=[DEMO_ID], action="claim", confirm=True)
        item = self._results_by_id(res)[DEMO_ID]
        self.assertEqual(item["status"], "FAILED")
        self.assertEqual(item["error_code"], "VERIFY_FAILED")
        self.assertEqual(item["amount_real"], 0)

    def test_10_no_verify_amount_is_estimated(self):
        manifest = self.add_demo(self.platform)
        raw = dict(manifest.raw)
        raw.pop("verify", None)
        self.rt.registry.save_user(raw)
        res = self.rt.runner.run(ids=[DEMO_ID], action="claim", confirm=True)
        item = self._results_by_id(res)[DEMO_ID]
        self.assertEqual(item["status"], "CLAIMED")
        self.assertFalse(item["verified"])
        self.assertEqual(item["amount_real"], 0)
        self.assertEqual(item["amount_estimated"], DEMO_CREDITS)
        self.assertEqual(self.rt.ledger.report(30)["today_real"], 0)

    def test_11_command_requires_opt_in_and_cloud_denied(self):
        raw = {
            "schema": "signpilot.capability/v1", "id": "local_cmd", "name": "本地命令",
            "runtime": "command", "trust": "local", "risk": "low", "enabled": True,
            "permissions": {}, "command": f'"{sys.executable}" -c "print(123)"',
        }
        self.rt.registry.save_user(raw)
        res = self.rt.runner.run(ids=["local_cmd"], action="claim", confirm=True)
        item = self._results_by_id(res)["local_cmd"]
        self.assertEqual(item["status"], "FAILED")
        self.assertEqual(item["error_code"], "POLICY_DENIED")
        self.rt.settings.update({"allow_local_code": True})
        res2 = self.rt.runner.run(ids=["local_cmd"], action="claim", confirm=True)
        item2 = self._results_by_id(res2)["local_cmd"]
        self.assertEqual(item2["status"], "DONE")
        # 云端执行器永远拒绝代码能力
        res3 = self.rt.runner.run(ids=["local_cmd"], action="claim", confirm=True, runner="cloud")
        item3 = self._results_by_id(res3)["local_cmd"]
        self.assertEqual(item3["status"], "FAILED")
        self.assertEqual(item3["error_code"], "POLICY_DENIED")

    def test_12_consent_revoked_asks_again(self):
        self.add_demo(self.platform)
        self.rt.runner.run(ids=[DEMO_ID], action="claim", confirm=True)
        self.rt.ledger.revoke_consent(DEMO_ID)
        res = self.rt.runner.run(ids=[DEMO_ID], action="claim")
        self.assertTrue(res["needs_confirmation"])

    def test_13_active_flag_released_on_exception(self):
        self.add_demo(self.platform)
        orig = self.rt.registry.list

        def boom():
            raise RuntimeError("boom")

        self.rt.registry.list = boom
        try:
            with self.assertRaises(RuntimeError):
                self.rt.runner.run(ids=[DEMO_ID], action="claim", confirm=True)
        finally:
            self.rt.registry.list = orig
        self.assertFalse(self.rt.runner.active)
        # 释放后可再次运行
        res = self.rt.runner.run(ids=[DEMO_ID], action="claim", confirm=True)
        self.assertTrue(res["ok"])

    def test_14_ledger_failure_redacts_secret_in_detail(self):
        manifest = self.add_demo(self.platform)
        # 让服务端回显请求头（模拟错误回显 token），确认 detail 已脱敏
        raw = dict(manifest.raw)
        raw["request"] = {
            "method": "GET", "url": self.platform.base_url + "/api/status",
            "headers": {"Authorization": "Bearer {{vault.demo_station.token}}"},
        }
        raw["assert"] = {"success": {"field": "code", "equals": 12345}}
        self.rt.registry.save_user(raw)
        res = self.rt.runner.run(ids=[DEMO_ID], action="claim", confirm=True)
        item = self._results_by_id(res)[DEMO_ID]
        self.assertEqual(item["status"], "FAILED")
        self.assertNotIn("demo-secret-token", item["detail"])
        self.assertNotIn("demo-secret-token", item["message"])


if __name__ == "__main__":
    unittest.main()
