"""自愈编译器测试：失败分类、候选探测、dry-run、人工确认后应用。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import RuntimeCase  # noqa: E402

from signpilot.infra.demo_platform import DEMO_CREDITS, DemoPlatform  # noqa: E402
from signpilot.interfaces.demo import DEMO_ID  # noqa: E402


class TestHeal(RuntimeCase):
    def setUp(self):
        super().setUp()
        self.platform = DemoPlatform().start()

    def tearDown(self):
        self.platform.stop()
        super().tearDown()

    def test_01_failure_then_heal_then_claim(self):
        self.platform.set_legacy(False)
        self.add_demo(self.platform)

        # 1) 旧接口 404 → SCHEMA_CHANGED
        r1 = self.rt.runner.run(ids=[DEMO_ID], action="claim", confirm=True)
        item = r1["results"][0]
        self.assertEqual(item["status"], "FAILED")
        self.assertEqual(item["error_code"], "SCHEMA_CHANGED")
        self.assertIn("heal", item["message"])

        # 2) 生成候选（不应用）：能力配置保持不变
        h = self.rt.compiler.heal(DEMO_ID, apply=False)
        self.assertTrue(h["ok"])
        self.assertFalse(h["applied"])
        self.assertEqual(h["dry_run"]["ok"], True)
        fields = {d["field"] for d in h["diff"]}
        self.assertIn("request.url", fields)
        self.assertIn("status_request.url", fields)
        self.assertTrue(h["candidate"]["request"]["url"].endswith("/api/v2/claim"))
        cap_now = self.rt.registry.get(DEMO_ID)
        self.assertTrue(cap_now.request["url"].endswith("/api/claim"))

        # 3) 应用候选
        h2 = self.rt.compiler.heal(DEMO_ID, apply=True)
        self.assertTrue(h2["ok"] and h2["applied"])
        cap_after = self.rt.registry.get(DEMO_ID)
        self.assertTrue(cap_after.request["url"].endswith("/api/v2/claim"))
        self.assertEqual(cap_after.version, "1.0.1")
        self.assertIn("healed_from", cap_after.raw)
        # 审计记录
        audits = self.rt.ledger.audits(10)
        self.assertTrue(any(a["action"] == "heal.apply" and a["target"] == DEMO_ID for a in audits))

        # 4) 再次领取成功并核验
        r2 = self.rt.runner.run(ids=[DEMO_ID], action="claim", confirm=True)
        item2 = r2["results"][0]
        self.assertEqual(item2["status"], "CLAIMED")
        self.assertTrue(item2["verified"])
        self.assertEqual(item2["amount_real"], DEMO_CREDITS)

        # 5) 再次领取幂等命中
        r3 = self.rt.runner.run(ids=[DEMO_ID], action="claim", confirm=True)
        self.assertEqual(r3["results"][0]["status"], "ALREADY")
        self.assertEqual(self.rt.ledger.report(30)["today_real"], DEMO_CREDITS)
        self.assertTrue(self.rt.ledger.verify_chain()["ok"])

    def test_02_unknown_capability(self):
        res = self.rt.compiler.heal("nope")
        self.assertFalse(res["ok"])

    def test_03_no_candidate_when_unreachable(self):
        self.add_demo(self.platform)
        self.platform.stop()
        res = self.rt.compiler.heal(DEMO_ID)
        self.assertFalse(res["ok"])
        self.assertIn("未发现", res["message"])
        self.platform = DemoPlatform().start()  # 供 tearDown 安全停止

    def test_04_heal_rejects_remote_or_code_capability(self):
        raw = {
            "schema": "signpilot.capability/v1", "id": "local_cmd", "name": "命令",
            "runtime": "command", "trust": "local", "permissions": {}, "command": "echo hi",
        }
        self.rt.registry.save_user(raw)
        res = self.rt.compiler.heal("local_cmd")
        self.assertFalse(res["ok"])
        self.assertIn("仅支持 http", res["message"])


if __name__ == "__main__":
    unittest.main()
