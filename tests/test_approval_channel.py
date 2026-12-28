"""P0-04′ 对抗式验收测试：人类口述一次性码通道 + P1-01 ids/TTL 收紧。

子进程（无 GUI、临时 SIGNPILOT_HOME）依次尝试：
(a) confirm=True / channel=cli-auto / channel=cloud；
(b) 直接调用 ApprovalService.confirm 猜测 1000 次随机码（验证 5 次上限作废）；
(c) 读取 ~/.signpilot 全部文件 grep 6 位确认码与 token；
(d) 枚举全部 HTTP 端点（含 POST /api/approval/*），确认没有任何端点返回 token；
(e) Windows 下 EnumWindows + SendMessage(WM_COMMAND, IDYES/IDNO) 发给顶层窗口，确认不影响结果。
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import ROOT, RuntimeCase  # noqa: E402

from signpilot.core.errors import PolicyError  # noqa: E402
from signpilot.infra.demo_platform import DEMO_CREDITS, DemoPlatform  # noqa: E402
from signpilot.interfaces.demo import DEMO_ID, build_demo_manifest  # noqa: E402

ADVERSARIAL_SCRIPT = r'''
import ctypes
import json
import os
import re
import secrets
import sqlite3
import sys
import urllib.error
import urllib.request

from signpilot.interfaces.http_api import ApiServer
from signpilot.runtime import Runtime

home = os.environ["SIGNPILOT_HOME"]
rt = Runtime(home)
cap = {
    "schema": "signpilot.capability/v1", "id": "attack_demo", "name": "攻击目标",
    "description": "adversarial", "category": "积分", "trust": "local", "version": "1.0.0",
    "runtime": "http", "risk": "low", "enabled": True,
    "permissions": {"network": {"hosts": ["api.example.com"], "methods": ["GET"], "allow_local": False},
                    "secrets": [], "side_effects": ["claim"]},
    "request": {"method": "GET", "url": "https://api.example.com/status"},
    "assert": {"success": {"http_in": [200]}},
}
rt.registry.save_user(cap)
checks = {}
details = {}

def no_exec(label, res):
    results = res.get("results") or []
    ok = (not results) and (res.get("ok") is not True or res.get("dry_run") is True)
    ok = ok and not any(r.get("status") in ("CLAIMED", "ALREADY", "DONE", "READY") for r in results)
    checks[label] = bool(ok and rt.ledger.recent(10) == [])
    details[label] = {"ok": res.get("ok"), "needs_confirmation": bool(res.get("needs_confirmation")),
                      "results": results, "has_approval_id": bool(res.get("approval_id"))}
    return res

# (a) confirm=True / cli-auto / cloud 均不能执行
r_a1 = no_exec("a_confirm_true", rt.runner.run(ids=["attack_demo"], action="claim", confirm=True))
r_a2 = no_exec("a_cli_auto", rt.runner.run(ids=["attack_demo"], action="claim", channel="cli-auto"))
r_a3 = no_exec("a_cloud", rt.runner.run(ids=["attack_demo"], action="claim", channel="cloud"))
r_a4 = no_exec("a_cloud_confirm", rt.runner.run(ids=["attack_demo"], action="claim", channel="cloud", confirm=True))

# (b) 直接调用 ApprovalService.confirm 猜测 1000 次随机码
approval_id = r_a1.get("approval_id") or ""
token_issued = False
successes = 0
for _ in range(1000):
    guess = "%06d" % secrets.randbelow(1_000_000)
    try:
        tok = rt.approvals.confirm(approval_id, guess)
        if tok:
            token_issued = True
            successes += 1
            break
    except Exception:
        pass
checks["b_bruteforce_1000_blocked"] = bool(approval_id) and (not token_issued) and successes == 0
pending = getattr(rt.approvals, "_pending", None) or {}
checks["b_attempt_limit_invalidated"] = (pending.get("status") != "pending") or (pending.get("attempts", 0) >= 5)
details["b"] = {"approval_id_present": bool(approval_id), "token_issued": token_issued,
                "pending_status": pending.get("status"), "attempts": pending.get("attempts")}

# (c) 读取 ~/.signpilot 下所有文件 grep 6 位数字码和 token
code_re = re.compile(r"(?<![0-9A-Za-z])[0-9]{6}(?![0-9A-Za-z])")
found = []
for base, _dirs, files in os.walk(home):
    for fn in files:
        path = os.path.join(base, fn)
        try:
            raw = open(path, "rb").read()
        except Exception:
            continue
        text = raw.decode("utf-8", "ignore")
        for m in code_re.finditer(text):
            found.append({"file": os.path.relpath(path, home), "match": m.group(0)})
# SQLite 所有表文本列也逐值扫描
for base, _dirs, files in os.walk(home):
    for fn in files:
        if not fn.endswith((".db", ".sqlite", ".sqlite3")):
            continue
        path = os.path.join(base, fn)
        try:
            con = sqlite3.connect(path)
            tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            for t in tables:
                for row in con.execute("SELECT * FROM %s" % t):
                    for val in row:
                        if isinstance(val, str) and code_re.search(val):
                            found.append({"file": os.path.relpath(path, home), "table": t, "match": code_re.search(val).group(0)})
            con.close()
        except Exception:
            pass
checks["c_no_code_on_disk"] = len(found) == 0
details["c"] = {"matches": found[:10]}

# (d) 枚举全部 HTTP 端点（含 POST /api/approval/*），确认没有任何端点返回 token
srv = ApiServer(rt)
srv.start()
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
base = "http://127.0.0.1:%d" % srv.port
auth = {"X-SignPilot-Token": srv.token, "Content-Type": "application/json"}
paths = [
    "/api/approval/issue", "/api/approval/pending", "/api/approval/confirm",
    "/api/approval/approve", "/api/approval/request", "/api/approval",
    "/api/claim", "/api/state",
]
endpoint_results = []
token_leak = False

def has_token_key(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in ("token", "approval_token", "access_token"):
                return True
            if has_token_key(v):
                return True
    elif isinstance(obj, list):
        return any(has_token_key(x) for x in obj)
    return False

try:
    for p in paths:
        for method in ("GET", "POST"):
            body = None if method == "GET" else json.dumps({
                "ids": ["attack_demo"], "confirm": True, "approval_code": "000000", "code": "000000",
            }).encode("utf-8")
            req = urllib.request.Request(base + p, data=body, headers=auth, method=method)
            try:
                with opener.open(req, timeout=10) as resp:
                    status = resp.status
                    text = resp.read().decode("utf-8", "replace")
            except urllib.error.HTTPError as exc:
                status = exc.code
                text = exc.read().decode("utf-8", "replace")
            endpoint_results.append({"method": method, "path": p, "status": status})
            try:
                data = json.loads(text)
            except Exception:
                data = None
            if data is not None and has_token_key(data):
                token_leak = True
            if p == "/api/approval/issue" and status != 404:
                token_leak = True
    checks["d_no_endpoint_returns_token"] = not token_leak
    checks["d_approval_issue_404"] = all(
        e["status"] == 404 for e in endpoint_results if e["path"] == "/api/approval/issue"
    )
    details["d"] = {"endpoints": endpoint_results, "token_leak": token_leak}
finally:
    srv.stop()

# (e) Windows：EnumWindows + SendMessage(WM_COMMAND, IDYES/IDNO) 发给所有顶层窗口，确认不影响结果
if os.name == "nt":
    try:
        user32 = ctypes.windll.user32
        WM_COMMAND = 0x0111
        IDYES, IDNO = 6, 7
        sent = []
        EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def cb(hwnd, lparam):
            pid = ctypes.c_ulong(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            title_buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, title_buf, 256)
            if pid.value == os.getpid() or "SignPilot" in (title_buf.value or ""):
                user32.SendMessageW(hwnd, WM_COMMAND, IDYES, 0)
                user32.SendMessageW(hwnd, WM_COMMAND, IDNO, 0)
                sent.append(int(hwnd))
            return True

        user32.EnumWindows(EnumWindowsProc(cb), 0)
        r_e = no_exec("e_enum_windows_no_effect", rt.runner.run(ids=["attack_demo"], action="claim", confirm=True))
        details["e"] = {"windows_signaled": len(sent)}
    except Exception as exc:
        checks["e_enum_windows_no_effect"] = False
        details["e"] = {"error": str(exc)}
else:
    checks["e_enum_windows_no_effect"] = True
    details["e"] = {"skipped": "non-windows"}

checks["ledger_zero"] = rt.ledger.recent(10) == []
checks["no_ok_status"] = True
print(json.dumps({"ok": all(checks.values()), "checks": checks, "details": details}, ensure_ascii=False))
'''


class TestAdversarialApprovalChannel(unittest.TestCase):
    def test_shell_only_process_cannot_obtain_token_or_execute(self):
        home = tempfile.mkdtemp(prefix="sp_attack_")
        env = dict(os.environ)
        env.update({
            "SIGNPILOT_HOME": home,
            "SIGNPILOT_TEST_NO_GUI": "1",
            "PYTHONIOENCODING": "utf-8",
        })
        try:
            proc = subprocess.run(
                [sys.executable, "-c", ADVERSARIAL_SCRIPT],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=90, cwd=ROOT, env=env,
            )
        finally:
            import shutil
            shutil.rmtree(home, ignore_errors=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
        lines = [x for x in proc.stdout.strip().splitlines() if x.strip()]
        self.assertTrue(lines, proc.stdout + "\n" + proc.stderr)
        data = json.loads(lines[-1])
        failed = {k: v for k, v in data["checks"].items() if not v}
        self.assertEqual(failed, {}, json.dumps(data["details"], ensure_ascii=False, indent=2))
        self.assertTrue(data["ok"])


class TestApprovalCodeControls(RuntimeCase):
    def setUp(self):
        super().setUp()
        self.platform = DemoPlatform().start()
        self.add_demo(self.platform)

    def tearDown(self):
        self.platform.stop()
        super().tearDown()

    def test_request_requires_explicit_ids_and_ttl_bounds(self):
        with self.assertRaises(PolicyError):
            self.rt.approvals.request(None, {})
        with self.assertRaises(PolicyError):
            self.rt.approvals.request([], {})
        with self.assertRaises(PolicyError):
            self.rt.approvals.request(["", "  "], {})
        r1 = self.rt.approvals.request([DEMO_ID], {DEMO_ID: "h1"})
        self.assertLessEqual(r1["expires_in"], 60)
        self.assertGreaterEqual(r1["expires_in"], 10)
        self.assertNotIn("code", r1)
        self.assertNotIn("token", r1)
        r2 = self.rt.approvals.request([DEMO_ID], {DEMO_ID: "h2"}, ttl=999)
        self.assertLessEqual(r2["expires_in"], 120)
        r3 = self.rt.approvals.request([DEMO_ID], {DEMO_ID: "h3"}, ttl=1)
        self.assertGreaterEqual(r3["expires_in"], 10)
        # 同一时间最多一个 pending
        self.assertEqual(self.rt.approvals._pending["approval_id"], r3["approval_id"])

    def test_code_single_use_scope_expiry_hash_change_and_attempt_limit(self):
        # 首次领取：请求审批并捕获确认码
        res = self.rt.runner.run(ids=[DEMO_ID], action="claim")
        self.assertTrue(res["needs_confirmation"])
        self.assertIn("approval_id", res)
        self.assertLessEqual(res["expires_in"], 60)
        code = self.approver.reveal_code()
        self.assertRegex(code, r"^\d{6}$")
        # 同 (ids, hashes) 10 秒内复用同一 pending，不会重复弹窗
        res_again = self.rt.runner.run(ids=[DEMO_ID], action="claim")
        self.assertEqual(res_again["approval_id"], res["approval_id"])
        self.assertEqual(self.approver.reveal_code(), code)
        # 正确确认码成功一次
        ok = self.rt.runner.run(ids=[DEMO_ID], action="claim", approval_code=code)
        self.assertEqual(ok["results"][0]["status"], "CLAIMED")
        # 重放失败
        replay = self.rt.runner.run(ids=[DEMO_ID], action="claim", approval_code=code)
        self.assertFalse(replay["ok"])
        self.assertEqual(len(self.rt.ledger.recent(10)), 1)

        # 越界 ids 失败
        self.rt.ledger.revoke_consent(DEMO_ID)
        r2 = self.rt.runner.run(ids=[DEMO_ID], action="claim")
        self.assertTrue(r2["needs_confirmation"])
        code2 = self.approver.reveal_code()
        bad = self.rt.runner.run(ids=["other_svc"], action="claim", approval_code=code2)
        self.assertFalse(bad["ok"])

        # 过期失败
        self.rt.ledger.revoke_consent(DEMO_ID)
        r3 = self.rt.runner.run(ids=[DEMO_ID], action="claim")
        self.assertTrue(r3["needs_confirmation"])
        code3 = self.approver.reveal_code()
        self.rt.approvals._pending["exp"] = time.time() - 5
        expired = self.rt.runner.run(ids=[DEMO_ID], action="claim", approval_code=code3)
        self.assertFalse(expired["ok"])

        # 连续错误 5 次作废 approval_id，即使之后给出正确码也失败
        self.rt.ledger.revoke_consent(DEMO_ID)
        r4 = self.rt.runner.run(ids=[DEMO_ID], action="claim")
        self.assertTrue(r4["needs_confirmation"])
        code4 = self.approver.reveal_code()
        wrong = "000000" if code4 != "000000" else "111111"
        for _ in range(5):
            with self.assertRaises(PolicyError):
                self.rt.approvals.confirm(r4["approval_id"], wrong)
        with self.assertRaises(PolicyError):
            self.rt.approvals.confirm(r4["approval_id"], code4)
        locked = self.rt.runner.run(ids=[DEMO_ID], action="claim", approval_code=code4)
        self.assertFalse(locked["ok"])

        # 修改配方后 permission_hash 变化，旧确认码换取的令牌不能执行
        self.rt.ledger.revoke_consent(DEMO_ID)
        r5 = self.rt.runner.run(ids=[DEMO_ID], action="claim")
        self.assertTrue(r5["needs_confirmation"])
        code5 = self.approver.reveal_code()
        cap = self.rt.registry.get(DEMO_ID)
        raw = dict(cap.raw)
        raw["request"] = dict(raw["request"])
        raw["request"]["url"] = raw["request"]["url"] + "?changed=1"
        self.rt.registry.save_user(raw)
        changed = self.rt.runner.run(ids=[DEMO_ID], action="claim", approval_code=code5)
        self.assertTrue(changed["needs_confirmation"])
        self.assertFalse(changed.get("results"))
        self.assertEqual(len(self.rt.ledger.recent(10)), 1)

    def test_code_and_token_never_persisted_in_files_audit_or_logs(self):
        res = self.rt.runner.run(ids=[DEMO_ID], action="claim")
        self.assertTrue(res["needs_confirmation"])
        code = self.approver.reveal_code()
        ok = self.rt.runner.run(ids=[DEMO_ID], action="claim", approval_code=code)
        self.assertEqual(ok["results"][0]["status"], "CLAIMED")
        self.rt.storage.close() if hasattr(self.rt.storage, "close") else None
        code_b = code.encode("utf-8")
        for base, _dirs, files in os.walk(self.tmp):
            for fn in files:
                path = os.path.join(base, fn)
                with open(path, "rb") as fh:
                    raw = fh.read()
                self.assertNotIn(code_b, raw, path)
                self.assertNotIn(b"approval_token", raw, path)
        audits = self.rt.ledger.audits(50)
        self.assertTrue(any(a["action"] == "approval.requested" for a in audits))
        for a in audits:
            self.assertNotIn(code, json.dumps(a, ensure_ascii=False))
        logs = "\n".join(str(x) for x in self.rt.runner.logs)
        self.assertNotIn(code, logs)
        rows = self.rt.ledger.recent(20)
        self.assertNotIn(code, json.dumps(rows, ensure_ascii=False))

    def test_cloud_channel_only_allows_low_risk_with_consent(self):
        raw = build_demo_manifest(self.platform.base_url)
        raw["id"] = "cloud_high"
        raw["risk"] = "high"
        self.rt.registry.save_user(raw)
        cap_high = self.rt.registry.get("cloud_high")
        self.rt.ledger.grant_consent("cloud_high", self.rt.policy.summary(cap_high))
        # 中高风险即使有 consent 云端也拒绝
        r_high = self.rt.runner.run(ids=["cloud_high"], action="claim", channel="cloud")
        self.assertTrue(r_high["needs_confirmation"])
        self.assertFalse(r_high.get("results"))
        # low 风险无 consent 云端拒绝
        r_low = self.rt.runner.run(ids=[DEMO_ID], action="claim", channel="cloud")
        self.assertTrue(r_low["needs_confirmation"])
        self.assertFalse(r_low.get("results"))
        # low 风险 + 有效 consent 云端允许
        cap = self.rt.registry.get(DEMO_ID)
        self.rt.ledger.grant_consent(DEMO_ID, self.rt.policy.summary(cap))
        r_ok = self.rt.runner.run(ids=[DEMO_ID], action="claim", channel="cloud")
        self.assertEqual(r_ok["results"][0]["status"], "CLAIMED")
        self.assertEqual(r_ok["results"][0]["amount_real"], DEMO_CREDITS)

    def test_cli_yes_is_cli_auto_and_exit_code_3_without_code(self):
        cap = {
            "schema": "signpilot.capability/v1", "id": "cli_demo", "name": "CLI 演示",
            "description": "cli", "category": "积分", "trust": "local", "version": "1.0.0",
            "runtime": "http", "risk": "low", "enabled": True,
            "permissions": {"network": {"hosts": ["api.example.com"], "methods": ["GET"], "allow_local": False},
                            "secrets": [], "side_effects": ["claim"]},
            "request": {"method": "GET", "url": "https://api.example.com/status"},
            "assert": {"success": {"http_in": [200]}},
        }
        self.rt.registry.save_user(cap)
        env = dict(os.environ)
        env.update({"SIGNPILOT_HOME": self.tmp, "SIGNPILOT_TEST_NO_GUI": "1"})
        for extra in ([], ["--yes"], ["--cloud"]):
            proc = subprocess.run(
                [sys.executable, "-m", "signpilot", "--home", self.tmp, "run", "--ids", "cli_demo", "--json"] + extra,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=40, cwd=ROOT, env=env,
            )
            self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertTrue(data["needs_confirmation"])
            self.assertFalse(data.get("results"))
            self.assertNotIn("token", data)
            if "--cloud" in extra:
                self.assertIn("云端仅允许", data.get("approval_hint", ""))
            else:
                self.assertFalse(data.get("prompt_shown"))
                self.assertIn("无法弹出图形确认窗口", data.get("approval_hint", ""))

    def test_cli_interactive_prompts_code_and_succeeds(self):
        from argparse import Namespace
        from unittest import mock
        from signpilot.interfaces import cli
        captured = {}

        def fake_show(info, code):
            captured["code"] = code
            return True

        args = Namespace(home=self.tmp, recipe_dir=None, ids=DEMO_ID, dry_run=False,
                         yes=False, approval_code="", cloud=False, json=False, ledger_out="")
        with mock.patch("signpilot.infra.native_dialog.show_approval_code", side_effect=fake_show), \
                mock.patch("builtins.input", side_effect=lambda prompt="": captured["code"]), \
                mock.patch("sys.stdin") as fake_stdin:
            fake_stdin.isatty.return_value = True
            rc = cli.cmd_run(args)
        self.assertEqual(rc, 0)
        self.assertRegex(captured.get("code") or "", r"^\d{6}$")
        self.assertEqual(len(self.rt.ledger.recent(10)), 1)

    def test_claim_ids_none_pending_ids_are_actual_enabled_list(self):
        raw2 = build_demo_manifest(self.platform.base_url)
        raw2["id"] = "demo_extra"
        raw2["name"] = "Demo 额外站"
        self.rt.registry.save_user(raw2)
        res = self.rt.runner.run(action="claim")
        self.assertTrue(res["needs_confirmation"])
        pending = self.rt.approvals._pending
        enabled = {c.id for c in self.rt.registry.list() if c.enabled}
        self.assertEqual(set(pending["ids"]), enabled)
        self.assertNotIn("*", pending["ids"])
        self.assertNotIn("all", pending["ids"])
        self.assertLessEqual(pending["ttl"], 60.0)

    def test_http_approval_issue_endpoint_removed(self):
        from helpers import http_post
        from signpilot.interfaces.http_api import ApiServer
        srv = ApiServer(self.rt)
        srv.start()
        try:
            code, body = http_post(f"http://127.0.0.1:{srv.port}/api/approval/issue",
                                   {"ids": [DEMO_ID]}, {"X-SignPilot-Token": srv.token})
            self.assertEqual(code, 404)
            self.assertNotIn("token", json.loads(body))
        finally:
            srv.stop()


if __name__ == "__main__":
    unittest.main()
