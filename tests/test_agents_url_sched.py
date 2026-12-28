"""离线测试：本机 Agent 扫描、浏览器 Cookie 读取（仅目标域）、URL 自动检测（排除 SPA 假 200）、通知策略、多时间点调度。"""
import base64
import datetime
import hashlib
import http.server
import json
import os
import secrets
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("SIGNPILOT_HOME", tempfile.mkdtemp(prefix="sp_t3_home_"))

from signpilot import crypto
from signpilot.crypto import _expand_key, _encrypt_block, _gf128_mul
from signpilot.vault import Vault
from signpilot.crypto import dpapi_protect
from signpilot.agent_scan import scan_installed_agents
from signpilot.url_detector import detect_signin_from_url, save_detected_session, _domain_match
from signpilot.notify import should_notify, format_summary
from signpilot.scheduler import DailyScheduler, parse_times, next_run_info


def aes_gcm_encrypt(key: bytes, nonce: bytes, plain: bytes, aad: bytes = b"") -> bytes:
    """测试辅助：AES-GCM 加密（与 crypto.aes_gcm_decrypt 对称）。"""
    rks = _expand_key(key)
    j0 = nonce + b"\x00\x00\x00\x01"
    high = int.from_bytes(j0, "big") & ~0xFFFFFFFF
    low = (int.from_bytes(j0[-4:], "big") + 1) & 0xFFFFFFFF
    out = bytearray()
    for off in range(0, len(plain), 16):
        ctr = (high | low).to_bytes(16, "big")
        ks = _encrypt_block(ctr, rks)
        chunk = plain[off:off + 16]
        out.extend(a ^ b for a, b in zip(chunk, ks))
        low = (low + 1) & 0xFFFFFFFF
    ct = bytes(out)
    h = int.from_bytes(_encrypt_block(b"\x00" * 16, rks), "big")
    y = 0
    for off in range(0, len(aad), 16):
        y = _gf128_mul(y ^ int.from_bytes(aad[off:off + 16].ljust(16, b"\x00"), "big"), h)
    for off in range(0, len(ct), 16):
        y = _gf128_mul(y ^ int.from_bytes(ct[off:off + 16].ljust(16, b"\x00"), "big"), h)
    lens = (len(aad) * 8) << 64 | (len(ct) * 8)
    y = _gf128_mul(y ^ lens, h)
    tag = bytes(a ^ b for a, b in zip(y.to_bytes(16, "big"), _encrypt_block(j0, rks)))
    return ct + tag


def make_fake_chrome_profile(root: str, cookies: list) -> str:
    """构造一个带 DPAPI 加密 Local State 和 v10 Cookie 的临时浏览器目录，返回 Cookies 路径。"""
    udata = os.path.join(root, "User Data")
    prof = os.path.join(udata, "Default")
    os.makedirs(os.path.join(prof, "Network"), exist_ok=True)
    aes_key = secrets.token_bytes(32)
    protected = dpapi_protect(aes_key) if os.name == "nt" else aes_key
    prefix = b"DPAPI" if os.name == "nt" else b"PLAIN"
    # 非 Windows 测试直接 monkeypatch 不适用此处，Windows 用真 DPAPI
    ls = {"os_crypt": {"encrypted_key": base64.b64encode(prefix + protected).decode()}}
    with open(os.path.join(udata, "Local State"), "w") as fh:
        json.dump(ls, fh)

    dbp = os.path.join(prof, "Network", "Cookies")
    conn = sqlite3.connect(dbp)
    conn.execute("CREATE TABLE cookies(host_key TEXT, name TEXT, value TEXT, encrypted_value BLOB)")
    for host, name, val in cookies:
        if val is None:
            val = ""
        # 全部用 v10 加密验证 AES-GCM 解密链路
        nonce = secrets.token_bytes(12)
        enc = b"v10" + nonce + aes_gcm_encrypt(aes_key, nonce, val.encode())
        conn.execute("INSERT INTO cookies VALUES(?,?,?,?)", (host, name, "", enc))
    conn.commit()
    conn.close()
    return dbp


class FakeRegistryForUrl:
    def __init__(self):
        self.saved = {}

    def save_custom_yaml(self, text):
        from signpilot.yamlutil import load_yaml, dump_yaml
        spec = load_yaml(text)
        self.saved[spec["id"]] = spec
        return spec["id"]


class MockSite(http.server.BaseHTTPRequestHandler):
    signed = False
    ck_value = "S1d3_SecretCookie_778899"

    def log_message(self, *a):
        pass

    def _send(self, code, ctype, body: str):
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _ok_cookie(self) -> bool:
        return self.ck_value in (self.headers.get("Cookie") or "")

    def do_GET(self):
        html = """<!DOCTYPE html><html><head><title>极客乐园 - 每日福利</title></head>
        <body><h1>欢迎来到极客乐园</h1><script src="/static/bundle.js"></script></body></html>"""
        if self.path == "/" or self.path.startswith("/index"):
            return self._send(200, "text/html; charset=utf-8", html)
        if self.path == "/static/bundle.js":
            js = 'const API = { checkin: "/api/ug/checkin_task/daily", ver: "/api/sys/version" }; fetch(API.checkin);'
            return self._send(200, "application/javascript", js)
        if self.path == "/api/sys/version":
            return self._send(200, "application/json", '{"version":"1.2.3"}')
        if self.path == "/api/ug/checkin_task/daily":
            if not self._ok_cookie():
                return self._send(401, "application/json", '{"code":401,"msg":"未登录"}')
            if MockSite.signed:
                return self._send(200, "application/json", '{"code":0,"msg":"今日已签到","checked_in":true,"score":66}')
            return self._send(200, "application/json", '{"code":0,"msg":"今天还没签到，快来签到领积分","checked_in":false,"score":66}')
        # SPA 陷阱：未知 API 一律返回 200 HTML 首页！
        return self._send(200, "text/html; charset=utf-8", html)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n:
            self.rfile.read(n)
        if self.path == "/api/ug/checkin_task/daily":
            if not self._ok_cookie():
                return self._send(401, "application/json", '{"code":401,"msg":"未登录"}')
            if MockSite.signed:
                return self._send(200, "application/json", '{"code":1001,"msg":"今天已经签到过了","data":{"score":66}}')
            MockSite.signed = True
            return self._send(200, "application/json", '{"code":0,"msg":"签到成功，积分+66","data":{"score":66}}')
        return self._send(404, "application/json", '{"code":404,"msg":"not found"}')


class TestAgentScan(unittest.TestCase):
    def test_01_scan_fake_dirs_regs_exts(self):
        root = tempfile.mkdtemp(prefix="sp_ag_")
        try:
            for d in ("WorkBuddy", "Trae CN"):
                os.makedirs(os.path.join(root, "Programs", d), exist_ok=True)
            res = scan_installed_agents(extra_roots=[os.path.join(root, "Programs")],
                                        reg_names=["Cursor Setup", "Random App"],
                                        ext_names=["saoudrizwan.claude-dev-3.29.0", "ms-python.python-2025"], isolated=True)
            names = {x["name"]: x for x in res["installed"]}
            self.assertIn("WorkBuddy", names)
            self.assertEqual(names["WorkBuddy"]["support"], "native")
            self.assertIn("Cursor", names)
            self.assertEqual(names["Cursor"]["support"], "none")
            self.assertTrue(any("Cline" in n for n in names))
            # 未安装但内置支持的 Qoder CN 应出现在 missing_builtin
            self.assertTrue(any(x["recipe_id"] == "qoder_cn" for x in res["missing_builtin"]))
        finally:
            shutil.rmtree(root, ignore_errors=True)


@unittest.skipIf(os.name != "nt", "Windows DPAPI + 浏览器 Cookie 解密仅在 Windows 测试")
class TestBrowserCookieAndUrlDetect(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="sp_bck_")
        cls.db = make_fake_chrome_profile(cls.tmp, [
            (".127.0.0.1", "sid", "S1d3_SecretCookie_778899"),
            ("other-site.com", "secret_other", "MUST_NOT_BE_READ_12345"),
        ])
        os.environ["SIGNPILOT_COOKIE_DB"] = cls.db

        cls.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockSite)
        cls.port = cls.httpd.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        os.environ.pop("SIGNPILOT_COOKIE_DB", None)
        cls.httpd.shutdown()
        cls.httpd.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        MockSite.signed = False

    def test_01_domain_match_strict(self):
        self.assertTrue(_domain_match(".example.com", "api.example.com"))
        self.assertFalse(_domain_match("badexample.com", "example.com"))
        self.assertFalse(_domain_match("example.com.evil.org", "example.com"))

    def test_02_cookie_extract_only_target_domain(self):
        from signpilot.url_detector import extract_browser_cookies
        info = extract_browser_cookies(self.base)
        self.assertEqual(info["count"], 1)
        self.assertIn("sid=S1d3_SecretCookie_778899", info["cookie"])
        self.assertNotIn("MUST_NOT_BE_READ_12345", info["cookie"])

    def test_03_url_auto_detect_excludes_spa_and_generates_working_recipe(self):
        rep = detect_signin_from_url(self.base, try_claim=True)
        self.assertTrue(rep["ok"], rep)
        self.assertTrue(rep["cookie_found"])
        self.assertEqual(rep["site_name"], "极客乐园")
        paths = [o["path"] for o in rep["options"]]
        self.assertIn("/api/ug/checkin_task/daily", paths)
        # SPA 陷阱路径绝不能被误判成签到接口
        for p in paths:
            self.assertNotIn(p, ("/api/sign", "/api/checkin"))
        # API 响应里绝不泄露 Cookie 明文
        self.assertNotIn(MockSite.ck_value, json.dumps(rep, ensure_ascii=False))

        # 保存会话：Cookie 进保险箱，YAML 零明文
        vdir = tempfile.mkdtemp(prefix="sp_vurl_")
        vault = Vault(os.path.join(vdir, "vault.bin"))
        reg = FakeRegistryForUrl()
        best = rep["options"][0]
        rid = save_detected_session(reg, vault, rep["session_token"], best["spec_id"], best["yaml"])
        self.assertTrue(vault.has("127.cookie") or any(vault.get(k) == MockSite.ck_value for k in vault.status()))
        spec = reg.saved[rid]
        self.assertNotIn(MockSite.ck_value, json.dumps(spec))

        # 用保存下来的引擎实际执行一次领取：因为自动检测已试领过，这里可能命中 ALREADY 或重置后再测
        from signpilot.engine import YamlRecipe, Context
        MockSite.signed = False
        r = YamlRecipe(spec, rid)
        res = r.run(Context(vault=vault, timeout=8))
        self.assertEqual(res.status, "CLAIMED")
        self.assertEqual(res.message, "签到成功，积分+66")
        shutil.rmtree(vdir, ignore_errors=True)

    def test_04_expired_session_rejected(self):
        vdir = tempfile.mkdtemp(prefix="sp_vurl2_")
        vault = Vault(os.path.join(vdir, "vault.bin"))
        reg = FakeRegistryForUrl()
        with self.assertRaises(ValueError):
            save_detected_session(reg, vault, "bad-token", "x", "id: x\nrequest: {url: 'http://a'}\n")
        shutil.rmtree(vdir, ignore_errors=True)


class TestNotifyPolicyAndScheduler(unittest.TestCase):
    def test_01_notify_modes(self):
        ok_res = [{"status": "ALREADY"}, {"status": "CLAIMED"}]
        already_only = [{"status": "ALREADY"}]
        fail_res = [{"status": "CLAIMED"}, {"status": "FAILED"}]
        os.environ.pop("NOTIFY_MODE", None)
        self.assertTrue(should_notify({"notify_mode": "always"}, already_only))
        self.assertFalse(should_notify({"notify_mode": "on_fail"}, already_only))
        self.assertTrue(should_notify({"notify_mode": "on_fail"}, fail_res))
        self.assertTrue(should_notify({"notify_mode": "on_new"}, ok_res))
        self.assertFalse(should_notify({"notify_mode": "on_new"}, already_only))
        self.assertFalse(should_notify({"notify_mode": "off"}, fail_res))
        # 环境变量覆盖（GitHub Actions 云端）
        os.environ["NOTIFY_MODE"] = "off"
        self.assertFalse(should_notify({"notify_mode": "always"}, fail_res))
        os.environ.pop("NOTIFY_MODE", None)

    def test_02_multi_time_parse_and_dedup_and_catchup(self):
        self.assertEqual(parse_times({"schedule_times": "20:00, 08:30，12:00, 8:30"}), ["08:30", "12:00", "20:00"])
        tmp = tempfile.mkdtemp(prefix="sp_sch_")
        state_file = os.path.join(tmp, "fired.json")
        fired_calls = []
        cfg = {"schedule_enabled": True, "schedule_times": "08:30,12:00,20:00", "schedule_catchup": True}
        sch = DailyScheduler(lambda: cfg, lambda reason: fired_calls.append(reason), state_file=state_file)

        # 1) 准点 08:30 触发一次，同分钟再查不重复
        t1 = datetime.datetime(2026, 12, 28, 8, 30, 5)
        self.assertEqual(sch.check_once(now=t1), ["08:30"])
        self.assertEqual(sch.check_once(now=datetime.datetime(2026, 12, 28, 8, 32)), [])
        self.assertEqual(len(fired_calls), 1)

        # 2) 重启进程后（新实例共享持久化文件）同时间仍不重复触发
        sch2 = DailyScheduler(lambda: cfg, lambda reason: fired_calls.append(reason), state_file=state_file)
        self.assertEqual(sch2.check_once(now=datetime.datetime(2026, 12, 28, 8, 31)), [])
        self.assertEqual(len(fired_calls), 1)

        # 3) 15:00 才开机（错过了 12:00）：只补最近一个槽位，不把 08:30/12:00 连跑两遍
        self.assertEqual(sch2.check_once(now=datetime.datetime(2026, 12, 28, 15, 0)) , ["12:00"])
        self.assertEqual(len(fired_calls), 2)
        self.assertEqual(sch2.check_once(now=datetime.datetime(2026, 12, 28, 15, 1)), [])
        self.assertEqual(len(fired_calls), 2)

        # next_run 显示 20:00
        info = next_run_info(cfg, now=datetime.datetime(2026, 12, 28, 15, 1))
        self.assertIn("20:00", info["next_text"])
        shutil.rmtree(tmp, ignore_errors=True)

    @unittest.skipIf(os.name != "nt", "开机自启注册表仅 Windows")
    def test_03_autostart_registry_safe(self):
        from signpilot import autostart
        old_name = autostart.VALUE_NAME
        autostart.VALUE_NAME = "SignPilotUnitTestKey"
        try:
            self.assertFalse(autostart.is_enabled())
            autostart.set_enabled(True)
            self.assertTrue(autostart.is_enabled())
            autostart.set_enabled(False)
            self.assertFalse(autostart.is_enabled())
        finally:
            autostart.set_enabled(False)
            autostart.VALUE_NAME = old_name


class TestCrossPlatformCloud(unittest.TestCase):
    def test_01_local_adapters_disabled_on_non_windows(self):
        from unittest import mock
        import signpilot.builtin_local as bl
        with mock.patch.object(bl.os, "name", "posix"):
            adapters = bl.builtin_adapters()
            self.assertEqual(len(adapters), 3)
            self.assertTrue(all(a.enabled is False for a in adapters), "Linux cloud must default-disable Windows-only local adapters")
        with mock.patch.object(bl.os, "name", "nt"):
            adapters = bl.builtin_adapters()
            self.assertTrue(all(a.enabled is True for a in adapters))

if __name__ == "__main__":
    unittest.main()
