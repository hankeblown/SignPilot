"""找回功能测试：本机 AI 工具扫描、云端 SECRETS_JSON 注入、my_recipes 扫描、daily.yml。"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import ROOT, FakeApprover, RuntimeCase, http_post  # noqa: E402

from signpilot import yamlutil  # noqa: E402
from signpilot.infra.agent_scan import scan_installed_agents  # noqa: E402
from signpilot.infra.demo_platform import DEMO_CREDITS, DemoPlatform  # noqa: E402
from signpilot.interfaces import cli  # noqa: E402
from signpilot.interfaces.demo import DEMO_ID  # noqa: E402
from signpilot.interfaces.http_api import ApiServer  # noqa: E402


class TestAgentScan(RuntimeCase):
    def test_scan_fake_installed_dirs_and_extensions(self):
        base = tempfile.mkdtemp(prefix="sp_agents_")
        os.makedirs(os.path.join(base, "WorkBuddy"))
        os.makedirs(os.path.join(base, "Trae CN"))
        res = scan_installed_agents(extra_roots=[base], reg_names=[], ext_names=["saoudrizwan.claude-dev-3.0.0"], isolated=True)
        keys = {a["key"] for a in res["installed"]}
        self.assertIn("workbuddy", keys)
        self.assertIn("trae_cn", keys)
        self.assertIn("saoudrizwan.claude-dev", keys)
        self.assertTrue(any(x["key"] == "qoder_cn" for x in res["missing_builtin"]))
        self.assertIn("共识别到", res["summary"])

    def test_api_scan_and_check(self):
        platform = DemoPlatform().start()
        srv = ApiServer(self.rt)
        srv.start()
        auth = {"X-SignPilot-Token": srv.token}
        try:
            self.add_demo(platform)
            fake = {"installed": [{"key": "demo", "name": "Demo", "support": "native", "recipe_id": DEMO_ID, "note": "x"}],
                    "missing_builtin": [], "summary": "共识别到 1 个本机 AI 工具/扩展"}
            with mock.patch("signpilot.infra.agent_scan.scan_installed_agents", return_value=fake):
                code, body = http_post(f"http://127.0.0.1:{srv.port}/api/agents/scan", {}, auth)
            data = json.loads(body)
            self.assertEqual(code, 200)
            self.assertTrue(data["ok"])
            self.assertEqual(data["installed"][0]["recipe_id"], DEMO_ID)
            # 只读状态查询：返回 READY，且不写账本
            code, body = http_post(f"http://127.0.0.1:{srv.port}/api/agents/check", {"ids": [DEMO_ID]}, auth)
            data = json.loads(body)
            self.assertEqual(code, 200)
            self.assertEqual(data["results"][DEMO_ID]["status"], "READY")
            self.assertEqual(self.rt.ledger.recent(10), [])
        finally:
            srv.stop()
            platform.stop()

    def test_cloud_bundle_roundtrip_via_my_recipes(self):
        # 模拟云端：把导出的 my_recipes 放进一个目录，用 --recipe-dir 加载并读取环境变量密钥
        platform = DemoPlatform().start()
        try:
            self.add_demo(platform)
            from signpilot.app.export_service import prepare_cloud_bundle
            res = prepare_cloud_bundle(self.rt)
            import zipfile
            out_dir = tempfile.mkdtemp(prefix="sp_cloud_")
            with zipfile.ZipFile(res["zip_path"]) as zf:
                zf.extractall(out_dir)
            recipes_dir = os.path.join(out_dir, "my_recipes")
            self.assertTrue(os.path.isfile(os.path.join(recipes_dir, DEMO_ID + ".yaml")))
            # 用新 home + 额外配方目录 + 环境变量密钥加载
            cloud_home = tempfile.mkdtemp(prefix="sp_cloud_home_")
            os.environ["SIGNPILOT_SECRET_DEMO_STATION_TOKEN"] = "demo-secret-token"
            try:
                from signpilot.runtime import Runtime
                appr2 = FakeApprover()
                rt2 = Runtime(cloud_home, extra_dirs=[recipes_dir], approver=appr2)
                cap = rt2.registry.get(DEMO_ID)
                self.assertIsNotNone(cap)
                self.assertEqual(rt2.vault.get("demo_station.token"), "demo-secret-token")
                out = self.approve_and_run(rt=rt2, approver=appr2, ids=[DEMO_ID], action="claim")
                self.assertEqual(out["results"][0]["status"], "CLAIMED")
                self.assertEqual(out["results"][0]["amount_real"], DEMO_CREDITS)
            finally:
                os.environ.pop("SIGNPILOT_SECRET_DEMO_STATION_TOKEN", None)
        finally:
            platform.stop()


class TestCloudCli(unittest.TestCase):
    def test_secrets_json_injection(self):
        os.environ["SECRETS_JSON"] = json.dumps({"MY_COOKIE": "cookie-value-123", "SIGNPILOT_SECRET_AI_KEY": "sk-abc"})
        os.environ.pop("SIGNPILOT_SECRET_MY_COOKIE", None)
        os.environ.pop("SIGNPILOT_SECRET_AI_KEY", None)
        try:
            cli._inject_secrets_from_json()
            self.assertEqual(os.environ.get("SIGNPILOT_SECRET_MY_COOKIE"), "cookie-value-123")
            self.assertEqual(os.environ.get("SIGNPILOT_SECRET_AI_KEY"), "sk-abc")
        finally:
            os.environ.pop("SECRETS_JSON", None)
            os.environ.pop("SIGNPILOT_SECRET_MY_COOKIE", None)
            os.environ.pop("SIGNPILOT_SECRET_AI_KEY", None)

    def test_daily_workflow_exists_and_injects_secrets(self):
        p = os.path.join(ROOT, ".github", "workflows", "daily.yml")
        self.assertTrue(os.path.isfile(p))
        with open(p, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("SECRETS_JSON", text)
        self.assertIn("run --cloud --json", text)
        self.assertIn("issues", text)


if __name__ == "__main__":
    unittest.main()
