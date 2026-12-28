"""P1-05 command 支持 list argv：校验、lint 提示、permission_hash 归一化、不经 shell 执行。"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import ROOT, RuntimeCase  # noqa: E402

from signpilot.core.manifest import Capability, lint_capability, validate_manifest  # noqa: E402
from signpilot.core.policy import PolicyEngine  # noqa: E402


def _raw(command):
    return {
        "schema": "signpilot.capability/v1", "id": "cmd_demo", "name": "命令演示",
        "runtime": "command", "trust": "local", "risk": "low", "enabled": True,
        "permissions": {}, "command": command,
    }


class TestCommandManifest(unittest.TestCase):
    def test_validate_accepts_list_and_string_rejects_bad_shapes(self):
        self.assertEqual(validate_manifest(_raw(["python", "-c", "print(1)"])), [])
        self.assertEqual(validate_manifest(_raw("python -c 'print(1)'")), [])
        for bad in ([], ["python", ""], ["python", 123], [None], "", "   ", None, 123, {"a": 1}):
            errors = validate_manifest(_raw(bad))
            self.assertTrue(errors, bad)

    def test_lint_warns_for_string_command_but_not_list(self):
        str_issues = lint_capability(Capability(_raw("python -c 'print(1)'")))
        self.assertTrue(any(i.startswith("[建议]") and "list" in i for i in str_issues), str_issues)
        list_issues = lint_capability(Capability(_raw(["python", "-c", "print(1)"])))
        self.assertFalse(any(i.startswith("[建议]") and "list" in i for i in list_issues), list_issues)

    def test_permission_hash_normalizes_list_argv(self):
        policy = PolicyEngine(None)
        h_list = policy.permission_hash(Capability(_raw(["python", "-c", "print(1)"])))
        h_list2 = policy.permission_hash(Capability(_raw(["python", "-c", "print(1)"])))
        h_changed = policy.permission_hash(Capability(_raw(["python", "-c", "print(2)"])))
        h_order = policy.permission_hash(Capability(_raw(["python", "print(1)", "-c"])))
        h_string = policy.permission_hash(Capability(_raw("python -c 'print(1)'")))
        self.assertEqual(h_list, h_list2)
        self.assertNotEqual(h_list, h_changed)
        self.assertNotEqual(h_list, h_order)
        self.assertNotEqual(h_list, h_string)

    def test_example_command_uses_list(self):
        path = os.path.join(ROOT, "examples", "capabilities", "example_command.yaml")
        from signpilot import yamlutil
        with open(path, encoding="utf-8") as fh:
            raw = yamlutil.load_yaml(fh.read())
        self.assertIsInstance(raw.get("command"), list)
        self.assertEqual(validate_manifest(raw), [])


class TestCommandExecution(RuntimeCase):
    def test_list_argv_preserves_spaces_and_special_chars_without_shell(self):
        script_dir = os.path.join(self.tmp, "dir with space")
        os.makedirs(script_dir, exist_ok=True)
        script = os.path.join(script_dir, "echo args.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write("import json, sys\nprint(json.dumps(sys.argv[1:], ensure_ascii=False))\n")
        self.rt.settings.update({"allow_local_code": True})
        args = ["arg with spaces", "a&b", "x|y", '"quoted"', "semi;colon"]
        raw = _raw([sys.executable, script] + args)
        raw["id"] = "cmd_list"
        self.rt.registry.save_user(raw)
        res = self.approve_and_run(ids=["cmd_list"], action="claim")
        item = res["results"][0]
        self.assertEqual(item["status"], "DONE", item)
        self.assertTrue(item["verified"])
        self.assertEqual(json.loads(item["detail"]), args)

    def test_string_command_remains_compatible(self):
        self.rt.settings.update({"allow_local_code": True})
        raw = _raw(f'"{sys.executable}" -c "print(123)"')
        raw["id"] = "cmd_str"
        self.rt.registry.save_user(raw)
        res = self.approve_and_run(ids=["cmd_str"], action="claim")
        item = res["results"][0]
        self.assertEqual(item["status"], "DONE", item)
        self.assertIn("123", item["detail"])


if __name__ == "__main__":
    unittest.main()
