"""领域层测试：YAML、严格断言、manifest 校验与 lint、策略、cURL 导入。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import RuntimeCase  # noqa: E402

from signpilot import yamlutil  # noqa: E402
from signpilot.app.import_service import build_manifest_from_curl, parse_curl  # noqa: E402
from signpilot.core.assertion import check_rule, dig, match_any_text, strict_equal  # noqa: E402
from signpilot.core.errors import ManifestError  # noqa: E402
from signpilot.core.manifest import Capability, lint_capability, validate_manifest  # noqa: E402
from signpilot.core.policy import PolicyEngine  # noqa: E402
from signpilot.settings import Settings  # noqa: E402


class TestYaml(unittest.TestCase):
    def test_roundtrip_complex(self):
        obj = {
            "id": "t1", "enabled": True, "points": None, "num": 12, "float": 1.5,
            "str_num": "007", "colon": "a: b", "hash": "color #ff0000",
            "url": "https://x.com/a?b=1&c=2", "tpl": "{{vault.a.b}}",
            "nested": {"list": [{"method": "POST", "tags": ["x", "y", "已签到"]}, {"method": "GET"}],
                       "empty_list": [], "empty_dict": {}},
        }
        text = yamlutil.dump_yaml(obj)
        self.assertEqual(yamlutil.parse_text(text), obj)

    def test_block_scalar_and_comments(self):
        text = """
# 顶部注释
name: demo   # 行尾注释
desc: |
  第一行 # 不是注释
  第二行
inline: >
  折叠
  文本
flag: true
not_bool: yes
"""
        data = yamlutil.parse_text(text)
        self.assertEqual(data["name"], "demo")
        self.assertEqual(data["desc"], "第一行 # 不是注释\n第二行")
        self.assertEqual(data["inline"], "折叠 文本")
        self.assertIs(data["flag"], True)
        self.assertEqual(data["not_bool"], "yes")  # 避免 Norway 问题：yes 保持字符串

    def test_list_of_dicts(self):
        text = """
items:
  - key: a
    label: 甲
  - key: b
    label: 乙
"""
        data = yamlutil.parse_text(text)
        self.assertEqual(data["items"][1]["label"], "乙")


class TestAssertion(unittest.TestCase):
    def test_strict_equality(self):
        self.assertTrue(strict_equal(1, 1))
        self.assertFalse(strict_equal(True, 1))
        self.assertFalse(strict_equal(1, True))
        self.assertFalse(strict_equal("0", 0))
        self.assertFalse(strict_equal(0, "0"))
        self.assertTrue(strict_equal(True, True))
        self.assertFalse(strict_equal(None, False))

    def test_rule_strict_and_loose(self):
        body = {"code": 0, "msg": "签到成功"}
        self.assertTrue(check_rule({"field": "code", "equals": 0}, 200, body))
        self.assertFalse(check_rule({"field": "code", "equals": "0"}, 200, body))
        self.assertTrue(check_rule({"field": "code", "equals": "0", "strict": False}, 200, body))
        self.assertFalse(check_rule({"field": "missing", "equals": 0}, 200, body))
        self.assertTrue(check_rule({"field": "msg", "contains": "成功"}, 200, body))
        self.assertFalse(check_rule({"field": "msg", "contains": "失败"}, 200, body))
        self.assertTrue(check_rule({"http_in": [200, 201]}, 200, body))
        self.assertFalse(check_rule({"http_in": [200]}, 500, body))
        # bool 与 int 不混用
        self.assertFalse(check_rule({"field": "flag", "equals": 1}, 200, {"flag": True}))
        self.assertTrue(check_rule({"field": "flag", "equals": True}, 200, {"flag": True}))

    def test_composite_rules(self):
        body = {"a": 1, "b": "ok"}
        rule = {"all": [{"field": "a", "equals": 1}, {"field": "b", "equals": "ok"}]}
        self.assertTrue(check_rule(rule, 200, body))
        rule_any = {"any": [{"field": "a", "equals": 2}, {"field": "b", "equals": "ok"}]}
        self.assertTrue(check_rule(rule_any, 200, body))
        rule_not = {"not": {"field": "a", "equals": 2}}
        self.assertTrue(check_rule(rule_not, 200, body))
        self.assertFalse(check_rule({}, 200, body))
        self.assertFalse(check_rule({"unknown": 1}, 200, body))
        self.assertFalse(check_rule({"field": "a"}, 200, body))

    def test_dig_and_text(self):
        self.assertEqual(dig({"a": [{"b": {"c": 7}}]}, "a.0.b.c"), 7)
        self.assertIsNone(dig({"a": []}, "a.0.b"))
        self.assertTrue(match_any_text(["已签到"], "您今日已签到"))
        self.assertFalse(match_any_text([], "已签到"))


class TestManifestAndPolicy(RuntimeCase):
    def _cap(self, **overrides):
        raw = {
            "schema": "signpilot.capability/v1",
            "id": "demo_cap",
            "name": "示例",
            "runtime": "http",
            "trust": "community",
            "risk": "low",
            "permissions": {
                "network": {"hosts": ["api.example.com"], "methods": ["GET", "POST"]},
                "secrets": ["demo_cap.token"],
            },
            "request": {"method": "POST", "url": "https://api.example.com/claim",
                        "headers": {"Authorization": "Bearer {{vault.demo_cap.token}}"}},
            "assert": {"success": {"field": "code", "equals": 0}},
        }
        raw.update(overrides)
        return Capability(raw)

    def test_validate_ok_and_errors(self):
        self.assertEqual(validate_manifest(self._cap().raw), [])
        bad = self._cap()
        bad.raw["permissions"]["secrets"] = []
        errors = validate_manifest(bad.raw)
        self.assertTrue(any("未声明的密钥" in e for e in errors))

        bad_host = self._cap()
        bad_host.raw["permissions"]["network"]["hosts"] = ["other.com"]
        self.assertTrue(any("未在 permissions.network.hosts" in e for e in validate_manifest(bad_host.raw)))

        bad_method = self._cap()
        bad_method.raw["permissions"]["network"]["methods"] = ["GET"]
        self.assertTrue(any("未在 permissions.network.methods" in e for e in validate_manifest(bad_method.raw)))

        cmd = self._cap(runtime="command", command="echo hi", trust="community")
        self.assertTrue(any("trust: local" in e for e in validate_manifest(cmd.raw)))

        self.assertTrue(validate_manifest("not-a-dict"))

    def test_lint_detects_plaintext_and_weak_assert(self):
        raw = self._cap().raw
        raw["request"]["headers"] = {"Cookie": "session=abcdef1234567890"}
        raw["permissions"]["secrets"] = []
        raw["assert"] = {"success": {"http_in": [200]}}
        cap = Capability(raw)
        issues = lint_capability(cap)
        self.assertTrue(any("明文密钥" in i for i in issues))
        self.assertTrue(any("弱断言" in i for i in issues))
        self.assertTrue(any("verify" in i for i in issues))

    def test_policy_hosts_methods_and_ssrf(self):
        policy = PolicyEngine(self.rt.settings)
        cap = self._cap()
        self.assertTrue(policy.check_url(cap, "https://api.example.com/claim", "POST")[0])
        self.assertFalse(policy.check_url(cap, "https://evil.com/claim", "POST")[0])
        self.assertFalse(policy.check_url(cap, "http://api.example.com/claim", "POST")[0])  # 非 HTTPS
        self.assertFalse(policy.check_url(cap, "https://api.example.com/claim", "DELETE")[0])
        # SSRF：本地/内网默认拒绝
        self.assertFalse(policy.check_url(cap, "http://127.0.0.1:8080/x", "GET")[0])
        self.assertFalse(policy.check_url(cap, "http://10.0.0.5/x", "GET")[0])
        # allow_local 且声明了 hosts 才允许本地
        local = self._cap()
        local.raw["permissions"]["network"] = {"hosts": ["127.0.0.1"], "methods": ["GET"], "allow_local": True}
        self.assertTrue(policy.check_url(local, "http://127.0.0.1:8080/x", "GET")[0])
        self.assertFalse(policy.check_url(local, "http://169.254.169.254/latest", "GET")[0])

    def test_policy_runtime_and_confirmation(self):
        policy = PolicyEngine(self.rt.settings)
        cmd = self._cap(runtime="command", command="echo hi", trust="local")
        self.assertFalse(policy.check_capability(cmd, "local")[0])  # 默认未开启
        self.rt.settings.update({"allow_local_code": True})
        self.assertTrue(policy.check_capability(cmd, "local")[0])
        self.assertFalse(policy.check_capability(cmd, "cloud")[0])  # 云端永远禁止
        cap = self._cap()
        self.assertTrue(policy.needs_confirmation(cap, False))
        self.assertFalse(policy.needs_confirmation(cap, True))
        high = self._cap(risk="high")
        self.assertTrue(policy.needs_confirmation(high, True))

    def test_load_missing_or_bad(self):
        from signpilot.core.manifest import load_capability_file
        p = os.path.join(self.tmp, "bad.yaml")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("id: bad\nname: x\nruntime: http\npermissions: {}\n")
        with self.assertRaises(ManifestError):
            load_capability_file(p)
        with self.assertRaises(ManifestError):
            load_capability_file(os.path.join(self.tmp, "nope.yaml"))


class TestCurlImport(RuntimeCase):
    def test_parse_variants(self):
        p1 = parse_curl("curl 'https://a.com/x' -H 'Cookie: a=1' --data-raw '{\"k\":1}'")
        self.assertEqual(p1["method"], "POST")
        self.assertEqual(p1["headers"]["Cookie"], "a=1")
        self.assertEqual(p1["body"], {"k": 1})
        p2 = parse_curl("curl.exe -X GET \"https://b.com/api\" -H \"Authorization: Bearer zzz\"")
        self.assertEqual(p2["method"], "GET")
        self.assertEqual(p2["headers"]["Authorization"], "Bearer zzz")
        p3 = parse_curl("curl -b 'sid=abc' https://c.com/api/sign")
        self.assertEqual(p3["headers"]["Cookie"], "sid=abc")
        self.assertEqual(p3["url"], "https://c.com/api/sign")

    def test_build_extracts_secrets_and_lints(self):
        raw = ("curl 'https://api.example.com/sign' -H 'Cookie: session=supersecretcookie' "
               "-H 'X-Client: web' -H 'Content-Type: application/json' --data-raw '{\"token\":\"abcdefghijkl\"}'")
        built = build_manifest_from_curl(raw, name="示例站")
        manifest, secrets = built["manifest"], built["secrets"]
        self.assertIn("example", built["id"])
        self.assertEqual(manifest["trust"], "local")
        self.assertTrue(manifest["needs_review"])
        self.assertTrue(any(v == "session=supersecretcookie" for v in secrets.values()))
        self.assertTrue(any(v == "abcdefghijkl" for v in secrets.values()))
        dumped = yamlutil.dump_yaml(manifest)
        self.assertNotIn("supersecretcookie", dumped)
        self.assertNotIn("abcdefghijkl", dumped)
        cap = Capability(manifest)
        issues = lint_capability(cap)
        self.assertTrue(any("弱断言" in i for i in issues))
        self.assertTrue(any("待复核" in i for i in issues))
        # 导入后保存到用户目录，密钥进保险箱
        self.rt.vault.set_many(secrets)
        saved = self.rt.registry.save_user(manifest)
        self.assertIsNotNone(saved)
        self.assertTrue(self.rt.vault.has(saved.secrets[0]))

    def test_build_rejects_no_url(self):
        with self.assertRaises(ValueError):
            build_manifest_from_curl("curl -X POST")


if __name__ == "__main__":
    unittest.main()
