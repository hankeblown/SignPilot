"""v1 能力回归与新特性测试：调度器、自启、内置适配器、URL 检测、导出、通知渠道、新 API。"""
import datetime
import json
import os
import sys
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import RuntimeCase, http_get, http_post  # noqa: E402

from signpilot import yamlutil  # noqa: E402
from signpilot.app.export_service import export_bundle, prepare_cloud_bundle  # noqa: E402
from signpilot.builtin.adapters import BuiltinCapability, TaskResult  # noqa: E402
from signpilot.core.manifest import validate_manifest  # noqa: E402
from signpilot.infra.demo_platform import DemoPlatform  # noqa: E402
from signpilot.infra.notify import Notifier, infer_type  # noqa: E402
from signpilot.infra.url_detect import detect_signin, save_detected  # noqa: E402
from signpilot.interfaces import autostart  # noqa: E402
from signpilot.interfaces.demo import DEMO_ID  # noqa: E402
from signpilot.interfaces.http_api import ApiServer  # noqa: E402
from signpilot.interfaces.scheduler import DailyScheduler, next_run_info, parse_times  # noqa: E402


class FakeSite:
    """带 JS bundle 与签到接口的本地站点，用于 URL 自动检测。"""

    def __init__(self):
        self.checked = False
        self.paths = []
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
        site = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _send(self, code, body, ctype):
                data = body.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                site.paths.append(self.path)
                if self.path == "/":
                    html = ('<html><head><title>Demo Site - 积分</title></head><body>'
                            '<script src="/app.js"></script></body></html>')
                    return self._send(200, html, "text/html; charset=utf-8")
                if self.path == "/app.js":
                    return self._send(200, 'const api = "/api/sign"; fetch(api);', "application/javascript")
                if self.path == "/api/sign":
                    if "sid=abc" not in (self.headers.get("Cookie") or ""):
                        return self._send(401, json.dumps({"code": 401, "msg": "未登录"}), "application/json")
                    return self._send(200, json.dumps({"code": 0, "msg": "签到成功", "data": {"amount": 12}}), "application/json")
                return self._send(404, json.dumps({"code": 404}), "application/json")

        return H


class TestScheduler(unittest.TestCase):
    def test_parse_times_and_next_run(self):
        cfg = {"schedule_enabled": True, "schedule_times": "20:00，08:30, 8:30, bad, 25:00"}
        self.assertEqual(parse_times(cfg), ["08:30", "20:00"])
        now = datetime.datetime(2026, 12, 28, 9, 0, 0)
        info = next_run_info(cfg, now=now)
        self.assertTrue(info["enabled"])
        self.assertIn("20:00", info["next_text"])
        self.assertFalse(next_run_info({"schedule_enabled": False}, now=now)["enabled"])

    def test_check_once_immediate_and_catchup(self):
        fired = []
        state = {"schedule_enabled": True, "schedule_times": "08:30, 20:00", "schedule_catchup": True}
        s = DailyScheduler(lambda: state, lambda reason: fired.append(reason))
        # 刚好 08:30 触发一次
        slots = s.check_once(now=datetime.datetime(2026, 12, 28, 8, 30))
        self.assertEqual(slots, ["08:30"])
        self.assertEqual(len(fired), 1)
        # 同一分钟再次检查不重复触发
        self.assertEqual(s.check_once(now=datetime.datetime(2026, 12, 28, 8, 31)), [])
        # 20:05 时 20:00 刚过 5 分钟内 → 触发
        s.check_once(now=datetime.datetime(2026, 12, 28, 20, 5))
        self.assertEqual(len(fired), 2)
        # 错过很久 → 只补最近一个槽位
        fired.clear()
        s2 = DailyScheduler(lambda: state, lambda reason: fired.append(reason))
        slots = s2.check_once(now=datetime.datetime(2026, 12, 29, 15, 0))
        self.assertEqual(len(slots), 1)
        self.assertIn("补跑", fired[0])
        self.assertEqual(s2.check_once(now=datetime.datetime(2026, 12, 29, 15, 5)), [])


class TestAutostart(unittest.TestCase):
    def test_command_and_safe_check(self):
        cmd = autostart._build_command()
        self.assertIn("--background", cmd)
        self.assertIsInstance(autostart.is_enabled(), bool)
        if os.name != "nt":
            with self.assertRaises(OSError):
                autostart.set_enabled(True)


class TestBuiltinAdapters(RuntimeCase):
    def test_builtin_registry_and_policy(self):
        caps = {c.id: c for c in self.rt.registry.list()}
        for cid in ("workbuddy", "trae_cn", "qoder_cn"):
            self.assertIn(cid, caps)
            self.assertEqual(caps[cid].runtime, "python")
            self.assertEqual(caps[cid].trust, "builtin")
            self.assertEqual(caps[cid].enabled, os.name == "nt" and cid != "workbuddy")
        cap = caps["trae_cn"]
        self.assertEqual(self.rt.policy.check_capability(cap, "local")[0], os.name == "nt")
        self.assertFalse(self.rt.policy.check_capability(cap, "cloud")[0])
        # 内置适配器风险等级硬编码：WorkBuddy high（已禁用）、Trae/Qoder medium
        self.assertEqual(caps["workbuddy"].risk, "high")
        self.assertEqual(caps["trae_cn"].risk, "medium")
        self.assertEqual(caps["qoder_cn"].risk, "medium")
        caps["trae_cn"].raw["risk"] = "low"
        self.assertEqual(caps["trae_cn"].risk, "medium")
        # 中/高风险即使已有 consent 也每次都需要本次人工确认
        self.assertTrue(self.rt.policy.needs_confirmation(cap, False))
        self.assertTrue(self.rt.policy.needs_confirmation(cap, True))

    def test_result_conversion(self):
        class A:
            recipe_id = "fake_a"
            name = "Fake"
            enabled = True

            def run(self, ctx):
                return TaskResult("CLAIMED", "ok", amount=30, verified=False)

            def status(self, ctx):
                return TaskResult("ALREADY", "已签", amount=30, verified=True)

        c = BuiltinCapability(A())
        r = c.run(None)
        self.assertEqual(r.status, "CLAIMED")
        self.assertEqual(r.amount_real, 0)
        self.assertEqual(r.amount_estimated, 30)
        st = c.status(None)
        self.assertEqual(st.status, "ALREADY")
        self.assertEqual(st.amount_real, 0)

    def test_runner_executes_builtin_and_verifies(self):
        class Adapter:
            recipe_id = "fake_builtin"
            name = "Fake Builtin"
            description = "test"
            enabled = True
            config_schema = []
            points_value = 30

            def run(self, ctx):
                return TaskResult("CLAIMED", "签到成功", amount=30, verified=False)

            def verify(self, ctx, result):
                return TaskResult("CLAIMED", "已确认", amount=30, verified=True)

        with mock.patch.object(self.rt.registry, "list", lambda: [BuiltinCapability(Adapter())]):
            res = self.approve_and_run(ids=["fake_builtin"], action="claim")
        self.assertTrue(res["ok"])
        item = res["results"][0]
        self.assertEqual(item["status"], "CLAIMED")
        self.assertTrue(item["verified"])
        self.assertEqual(item["amount_real"], 30)
        self.assertEqual(self.rt.ledger.report(30)["today_real"], 30)

    def test_runner_builtin_missing_login_is_friendly_failure(self):
        class Adapter:
            recipe_id = "fake_missing"
            name = "Missing Login"
            description = "test"
            enabled = True
            config_schema = []
            points_value = None

            def run(self, ctx):
                from signpilot.builtin.adapters import AdapterAuthError
                raise AdapterAuthError("未找到 Trae CN 登录态，请先打开并登录")

        with mock.patch.object(self.rt.registry, "list", lambda: [BuiltinCapability(Adapter())]):
            res = self.approve_and_run(ids=["fake_missing"], action="claim")
        item = res["results"][0]
        self.assertEqual(item["status"], "FAILED")
        self.assertEqual(item["error_code"], "AUTH_EXPIRED")
        self.assertIn("登录态", item["message"])


class TestUrlDetect(RuntimeCase):
    def setUp(self):
        super().setUp()
        self.site = FakeSite()

    def tearDown(self):
        self.site.stop()
        super().tearDown()

    def test_detect_generate_and_save(self):
        rep = detect_signin(self.rt, self.site.base + "/", name_hint="示例站", cookie_override="sid=abc")
        self.assertTrue(rep["ok"])
        self.assertTrue(rep["options"])
        opt = rep["options"][0]
        self.assertEqual(opt["path"], "/api/sign")
        self.assertNotIn("sid=abc", opt["yaml"])
        manifest = yamlutil.load_yaml(opt["yaml"])
        self.assertEqual(validate_manifest(manifest), [])
        self.assertEqual(manifest["permissions"]["network"]["hosts"], ["127.0.0.1"])
        self.assertTrue(manifest["permissions"]["network"]["allow_local"])
        self.assertEqual(manifest["trust"], "local")
        self.assertTrue(manifest["needs_review"])
        # 写操作路径不再发送 GET 探测，因此只给弱断言并提示用户补充业务码断言
        self.assertEqual(manifest["assert"]["success"]["http_in"], [200])
        self.assertTrue(any("业务码" in w for w in opt["warnings"]))
        self.assertEqual(opt["method"], "POST")
        # 写操作路径不应被 GET 探测（不替用户扫描/触发签到动作）
        self.assertNotIn("/api/sign", self.site.paths)
        self.assertLessEqual(len(rep["options"]), 10)

        rid = save_detected(self.rt, rep["session_token"], opt["spec_id"], opt["yaml"], custom_name="我的示例站")
        cap = self.rt.registry.get(rid)
        self.assertIsNotNone(cap)
        self.assertEqual(cap.name, "我的示例站")
        self.assertTrue(self.rt.vault.has(cap.secrets[0]))
        self.assertEqual(self.rt.vault.get(cap.secrets[0]), "sid=abc")
        # 保存后同一 session_token 不能重复使用
        with self.assertRaises(ValueError):
            save_detected(self.rt, rep["session_token"], opt["spec_id"], opt["yaml"])

    def test_save_expired_session_rejected(self):
        with self.assertRaises(ValueError):
            save_detected(self.rt, "nope", "x", "id: x\n")


class TestExportAndNotify(RuntimeCase):
    def test_cloud_bundle_and_export(self):
        platform = DemoPlatform().start()
        try:
            self.add_demo(platform)
            res = prepare_cloud_bundle(self.rt)
            self.assertTrue(res["ok"])
            self.assertTrue(os.path.isfile(res["zip_path"]))
            self.assertEqual(res["recipe_count"], 1)
            names = [s["github_name"] for s in res["secrets"]]
            self.assertIn("DEMO_STATION_TOKEN", names)
            with zipfile.ZipFile(res["zip_path"]) as zf:
                files = zf.namelist()
                self.assertIn("操作步骤.txt", files)
                self.assertIn("my_recipes/demo_station.yaml", files)
                text = zf.read("my_recipes/demo_station.yaml").decode("utf-8")
                self.assertNotIn("demo-secret-token", text)
            exp = export_bundle(self.rt)
            self.assertTrue(exp["ok"])
            self.assertEqual(exp["count"], 1)
            with open(exp["path"], encoding="utf-8") as fh:
                data = json.load(fh)
            self.assertEqual(data["capabilities"][0]["id"], DEMO_ID)
        finally:
            platform.stop()

    def test_notify_type_inference_and_desktop_hook(self):
        self.assertEqual(infer_type("https://api.day.app/xxx"), "bark")
        self.assertEqual(infer_type("https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=1"), "wecom")
        self.assertEqual(infer_type("https://open.feishu.cn/open-apis/bot/v2/hook/x"), "feishu")
        self.assertEqual(infer_type("https://sctapi.ftqq.com/KEY.send"), "serverchan")
        self.assertEqual(infer_type("https://example.com/hook"), "custom")

        self.rt.settings.update({"notify_mode": "always", "desktop_toast": True})
        n = Notifier(self.rt.settings, self.rt.vault)
        calls = []
        n.desktop_fn = lambda title, body, ok: calls.append((title, body, ok)) or True
        res = n.notify([{"name": "A", "status": "CLAIMED", "amount_real": 10, "message": "ok"}])
        self.assertTrue(res["sent"])
        self.assertTrue(res["desktop"])
        self.assertEqual(len(calls), 1)


class TestNewApi(RuntimeCase):
    def setUp(self):
        super().setUp()
        self.site = FakeSite()
        self.platform = DemoPlatform().start()
        self.called = {"open": 0}
        self.srv = ApiServer(self.rt, on_open_window=lambda: self.called.__setitem__("open", self.called["open"] + 1))
        self.srv.start()
        self.base = f"http://127.0.0.1:{self.srv.port}"
        self.auth = {"X-SignPilot-Token": self.srv.token}

    def tearDown(self):
        self.srv.stop()
        self.platform.stop()
        self.site.stop()
        super().tearDown()

    def test_state_has_schedule_and_autostart(self):
        code, body = http_get(self.base + "/api/state", headers=self.auth)
        st = json.loads(body)
        self.assertEqual(code, 200)
        self.assertIn("schedule_next", st)
        self.assertIn("autostart", st)
        self.assertIn("schedule_enabled", st["settings"])

    def test_url_detect_and_save_via_api(self):
        code, body = http_post(self.base + "/api/url/detect", {"url": self.site.base + "/", "name": "API站"}, self.auth)
        self.assertEqual(code, 200)
        rep = json.loads(body)
        # 没有浏览器 Cookie 时也可能拿到候选接口（因为 GET /api/sign 返回 401 JSON）
        self.assertTrue(rep.get("ok"))
        # 用 cookie 直接走保存：注入 pending 会话
        from signpilot.infra import url_detect as ud
        rep2 = ud.detect_signin(self.rt, self.site.base + "/", name_hint="API站", cookie_override="sid=abc")
        opt = rep2["options"][0]
        code, body = http_post(self.base + "/api/url/save", {
            "session_token": rep2["session_token"], "spec_id": opt["spec_id"],
            "yaml": opt["yaml"], "name": "API站",
        }, self.auth)
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["ok"])
        self.assertIsNotNone(self.rt.registry.get(opt["spec_id"]))

    def test_import_curl_via_api(self):
        curl = ("curl 'https://api.example.com/sign' -H 'Cookie: session=supersecretcookie123' "
                "-H 'Content-Type: application/json' --data-raw '{\"x\":1}'")
        code, body = http_post(self.base + "/api/import/curl", {"curl": curl, "id": "api_import", "name": "导入站"}, self.auth)
        self.assertEqual(code, 200)
        res = json.loads(body)
        self.assertTrue(res["ok"])
        self.assertEqual(res["recipe_id"], "api_import")
        self.assertTrue(self.rt.vault.has("api_import.cookie"))
        self.assertEqual(self.rt.vault.get("api_import.cookie"), "session=supersecretcookie123")
        self.assertTrue(any("弱断言" in x for x in res["lint"]))

    def test_cloud_export_and_window_and_autostart(self):
        self.add_demo(self.platform)
        code, body = http_post(self.base + "/api/cloud/prepare", {}, self.auth)
        self.assertTrue(json.loads(body)["ok"])
        self.assertTrue(os.path.isfile(json.loads(body)["zip_path"]))
        code, body = http_post(self.base + "/api/export", {}, self.auth)
        self.assertTrue(json.loads(body)["ok"])

        code, body = http_post(self.base + "/api/window/open", {}, self.auth)
        self.assertEqual(code, 200)
        time.sleep(0.2)
        self.assertEqual(self.called["open"], 1)

        with mock.patch("signpilot.interfaces.autostart.set_enabled", return_value=True) as m:
            code, body = http_post(self.base + "/api/autostart", {"enabled": True}, self.auth)
            self.assertEqual(code, 200)
            self.assertTrue(json.loads(body)["enabled"])
            m.assert_called_once_with(True)

    def test_config_accepts_schedule_keys(self):
        code, body = http_post(self.base + "/api/config", {
            "schedule_enabled": True, "schedule_times": "08:30, 20:00",
            "schedule_catchup": False, "notify_mode": "always", "notify_type": "bark",
        }, self.auth)
        cfg = json.loads(body)["settings"]
        self.assertTrue(cfg["schedule_enabled"])
        self.assertEqual(cfg["schedule_times"], "08:30, 20:00")
        self.assertFalse(cfg["schedule_catchup"])
        self.assertEqual(cfg["notify_type"], "bark")

    def test_window_open_without_callback(self):
        srv2 = ApiServer(self.rt)
        srv2.start()
        try:
            base2 = f"http://127.0.0.1:{srv2.port}"
            code, body = http_post(base2 + "/api/window/open", {}, {"X-SignPilot-Token": srv2.token})
            self.assertEqual(code, 400)
        finally:
            srv2.stop()


if __name__ == "__main__":
    unittest.main()
