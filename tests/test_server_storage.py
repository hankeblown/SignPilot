"""离线测试：统计去重/Streak/热力图 + 本地 API 鉴权防 CSRF、防密钥外泄。"""
import datetime
import http.client
import json
import os
import tempfile
import time
import unittest

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TMP_HOME = tempfile.mkdtemp(prefix="sp_test_srv_")
os.environ["SIGNPILOT_HOME"] = TMP_HOME

from signpilot.models import TaskResult, CLAIMED, ALREADY, FAILED  # noqa: E402
from signpilot.storage import Storage  # noqa: E402
from signpilot.vault import Vault  # noqa: E402
from signpilot.server import ApiServer  # noqa: E402


class FakeRunner:
    def __init__(self):
        self.active = False
        self.mode = "claim"
        self.events = __import__("queue").Queue()
        self.recent = {}
        self.live_log = []
        self._lock_log = type("L", (), {"__enter__": lambda s: s, "__exit__": lambda s, *a: None})()

    def run_async(self, ids=None, mode="claim", auto_exit=False):
        return {"ok": True}


class FakeRegistry:
    def __init__(self, vault):
        self.vault = vault
        from signpilot.engine import YamlRecipe
        self.r = YamlRecipe({"id": "demo", "name": "Demo", "category": "积分",
                             "vault_schema": [{"key": "demo.cookie", "label": "Cookie", "required": True}],
                             "request": {"method": "GET", "url": "http://127.0.0.1:1/x"}}, "demo")

    def all(self):
        return [self.r]

    def get(self, rid):
        return self.r if rid == "demo" else None

    def save_custom_yaml(self, text):
        from signpilot.yamlutil import load_yaml
        s = load_yaml(text)
        self.r = __import__("signpilot.engine", fromlist=["YamlRecipe"]).YamlRecipe(s, s["id"])
        return self.r.recipe_id

    def delete_custom(self, rid):
        return False

    def export_bundle(self, ids=None):
        return {"recipes": [self.r.spec]}


class TestStorage(unittest.TestCase):
    def setUp(self):
        self.p = os.path.join(tempfile.mkdtemp(prefix="sp_db_"), "h.db")
        self.st = Storage(self.p)

    def test_01_dedup_amount_and_stats(self):
        today = datetime.date.today().isoformat()
        for amt in (150, 150, 150):
            self.st.record("trae", "Trae", "积分", "claim", TaskResult(ALREADY, "已签", amount=amt))
        self.st.record("qoder", "Qoder", "积分", "claim", TaskResult(CLAIMED, "领到", amount=100))
        self.st.record("cmd", "工具", "工具", "claim", TaskResult(CLAIMED, "ok", amount=9999))  # 工具不计入积分收益
        # 昨天 + 前天 → streak 2（今天有记录则连续 3 天）
        for offset in (1, 2):
            d = (datetime.date.today() - datetime.timedelta(days=offset)).isoformat()
            with self.st._conn() as c:
                c.execute("INSERT INTO runs(ts,date,recipe_id,name,category,mode,status,amount) VALUES(?,?,?,?,?,?,?,?)",
                          (d + " 09:00:00", d, "trae", "Trae", "积分", "claim", "CLAIMED", 150))
        s = self.st.get_stats(minutes_per_platform=2.0)
        self.assertEqual(s["today_amount"], 250)  # 150+100，绝不重复累加 ALREADY
        self.assertEqual(s["total_amount"], 250 + 150 * 2)
        self.assertEqual(s["today_count"], 2)
        self.assertEqual(s["streak_days"], 3)
        # 今天 2 个平台，昨天/前天各 1 个平台 → (2+1+1)*2.0 = 8.0 分钟
        self.assertEqual(s["minutes_saved"], 8.0)

        hm = self.st.heatmap(2)
        self.assertEqual(len(hm), 14)
        self.assertEqual(hm[-1]["count"], 2)


class TestServerSecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vdir = tempfile.mkdtemp(prefix="sp_srv_v_")
        cls.vault = Vault(os.path.join(cls.vdir, "vault.bin"))
        cls.storage = Storage(os.path.join(cls.vdir, "h.db"))
        cls.runner = FakeRunner()
        cls.srv = ApiServer(FakeRegistry(cls.vault), cls.vault, cls.storage, cls.runner)
        cls.port = cls.srv.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls.vault.set("demo.cookie", "dummy-cleanup")  # 确保 teardown 可写
        import shutil
        shutil.rmtree(cls.vdir, ignore_errors=True)

    def _req(self, method, path, body=None, token="VALID", host="127.0.0.1", origin=None, extra=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {}
        if token is not None:
            headers["X-SignPilot-Token"] = self.srv.token if token == "VALID" else token
        if host:
            headers["Host"] = host
        if origin:
            headers["Origin"] = origin
        if extra:
            headers.update(extra)
        payload = json.dumps(body).encode() if body is not None else None
        if payload:
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=payload, headers=headers)
        r = conn.getresponse()
        data = r.read()
        hd = dict(r.getheaders())
        conn.close()
        return r.status, data, hd

    def test_01_auth_required(self):
        self.assertEqual(self._req("GET", "/api/state", token=None)[0], 403)
        self.assertEqual(self._req("GET", "/api/state", token="wrong")[0], 403)
        self.assertEqual(self._req("POST", "/api/config", {"auto_exit": False}, token=None)[0], 403)
        self.assertEqual(self._req("GET", "/api/state")[0], 200)

    def test_02_host_origin_csrf_dns_rebinding(self):
        self.assertEqual(self._req("GET", "/api/state", host="evil.example.com")[0], 403)
        self.assertEqual(self._req("POST", "/api/run", {}, origin="https://evil.com")[0], 403)
        st, _, hd = self._req("OPTIONS", "/api/run")
        self.assertEqual(st, 405)
        self.assertFalse(any(k.lower() == "access-control-allow-origin" for k in hd))

    def test_03_index_injects_token_and_no_secret_leak(self):
        st, body, _ = self._req("GET", "/", token=None)
        self.assertEqual(st, 200)
        self.assertIn(self.srv.token.encode(), body)
        self.assertIn("Content-Security-Policy", {k.title(): v for k, v in self._req("GET", "/")[2].items()} or {})

        secret = "ULTRA_SECRET_COOKIE_VALUE_123456"
        self.vault.set("demo.cookie", secret)
        st, body, _ = self._req("GET", "/api/state")
        self.assertEqual(st, 200)
        self.assertNotIn(secret.encode(), body)

    def test_04_curl_import_preview_does_not_write_vault_until_save(self):
        before = dict(self.vault.status())
        curl = "curl 'https://demo.example.com/sign' -H 'Cookie: secret_cookie_value_98765'"
        st, b, _ = self._req("POST", "/api/import/curl", {"curl": curl, "name": "测试预览", "save": False})
        j = json.loads(b)
        self.assertTrue(j["ok"])
        self.assertNotIn("secret_cookie_value_98765", j["yaml"])
        self.assertEqual(dict(self.vault.status()), before)  # 预览阶段不落盘

        st, b, _ = self._req("POST", "/api/import/curl", {"curl": curl, "name": "测试保存", "save": True})
        j2 = json.loads(b)
        self.assertTrue(j2["ok"] and j2["saved"])
        self.assertTrue(any(self.vault.get(k) == "secret_cookie_value_98765" for k in j2["secret_keys"]))

        # 明文 YAML 直接保存应被拦截
        st, b, _ = self._req("POST", "/api/recipe/save", {
            "yaml": "id: leak\nname: leak\nrequest:\n  url: https://a.com\n  headers:\n    Cookie: plainvalue12345678\n"})
        self.assertFalse(json.loads(b)["ok"])


class TestNotifyAndSecretsInject(unittest.TestCase):
    def test_01_notify_url_inference_and_post(self):
        from signpilot.notify import _infer_type_from_url, format_summary
        self.assertEqual(_infer_type_from_url("https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=x", "custom"), "wecom")
        self.assertEqual(_infer_type_from_url("https://open.feishu.cn/open-apis/bot/v2/hook/x", "custom"), "feishu")
        self.assertEqual(_infer_type_from_url("https://api.day.app/abc", "custom"), "bark")
        self.assertEqual(_infer_type_from_url("https://sctapi.ftqq.com/xxx.send", "custom"), "serverchan")
        self.assertEqual(_infer_type_from_url("https://my.server/hook", "custom"), "custom")
        t, b, _ = format_summary([TaskResult(CLAIMED, "成功", amount=50).to_dict()])
        self.assertIn("1 个正常", t)

    def test_02_cli_secrets_json_injection(self):
        import subprocess, sys
        code = "import os; print(os.environ.get('SIGNPILOT_SECRET_MYSITE_COOKIE',''))"
        env = dict(os.environ, SECRETS_JSON=json.dumps({"MYSITE_COOKIE": "abc123cookie"}))
        out = subprocess.check_output([sys.executable, "-c",
                                       "import sys; sys.path.insert(0, %r); import cli, os; print(os.environ['SIGNPILOT_SECRET_MYSITE_COOKIE'])" % os.path.dirname(os.path.dirname(os.path.abspath(__file__)))],
                                      env=env, text=True, cwd=tempfile.mkdtemp()).strip()
        self.assertEqual(out, "abc123cookie")


class TestCloudPrepareAndSkip(unittest.TestCase):
    def test_01_cloud_prepare_zip_has_no_secrets(self):
        import zipfile
        secret_val = "SECRET_FOR_ZIP_TEST_112233"
        vdir = tempfile.mkdtemp(prefix="sp_cp_")
        v = Vault(os.path.join(vdir, "vault.bin"))
        v.set("demo.cookie", secret_val)
        st = Storage(os.path.join(vdir, "h.db"))
        runner = FakeRunner()
        srv = ApiServer(FakeRegistry(v), v, st, runner)
        port = srv.start()
        try:
            import http.client
            # 临时把桌面指向可写位置不影响，接口默认写 ~/Desktop 或 exports，这里直接调用看返回并清理 zip
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            body = b"{}"
            conn.request("POST", "/api/cloud/prepare", body=body,
                         headers={"Content-Type": "application/json", "X-SignPilot-Token": srv.token,
                                  "Host": "127.0.0.1"})
            resp = conn.getresponse()
            data = json.loads(resp.read())
            conn.close()
            self.assertTrue(data["ok"])
            self.assertTrue(os.path.isfile(data["zip_path"]))
            # 读取 zip 校验无明文密钥，且含 my_recipes/*.yaml 与操作步骤
            with zipfile.ZipFile(data["zip_path"]) as zf:
                names = zf.namelist()
                self.assertIn("操作步骤.txt", names)
                self.assertTrue(any(n.startswith("my_recipes/") and n.endswith(".yaml") for n in names))
                for n in names:
                    self.assertNotIn(secret_val.encode(), zf.read(n))
            os.remove(data["zip_path"])
        finally:
            srv.stop()
            import shutil
            shutil.rmtree(vdir, ignore_errors=True)

    def test_02_runner_skips_missing_vault_keys_without_failing(self):
        import queue
        from signpilot.runner import Runner
        vdir = tempfile.mkdtemp(prefix="sp_sk_")
        v = Vault(os.path.join(vdir, "vault.bin"))
        st = Storage(os.path.join(vdir, "h.db"))
        reg = FakeRegistry(v)  # demo 配方声明了必填 demo.cookie 但 vault 为空

        class R(Runner):
            pass
        runner = R(reg, v, st, lambda: {"recipe_enabled": {"demo": True}})
        runner.run_async(ids=["demo"], mode="claim")
        for _ in range(50):
            if not runner.active and runner.recent.get("demo"):
                break
            time.sleep(0.1)
        self.assertEqual(runner.recent["demo"]["status"], "SKIPPED")
        self.assertFalse(runner.active)
        # SKIPPED 不写入历史账本，不产生脏统计
        self.assertEqual(st.get_stats()["total_runs"], 0)
        import shutil
        shutil.rmtree(vdir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
