#!/usr/bin/env python3
"""配方安全与格式检查器：CI 与本地均可运行，发现明文 Cookie/Token 直接退出码 1。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from signpilot.yamlutil import load_yaml  # noqa: E402
from signpilot.curl_import import check_secret_leak  # noqa: E402


def lint_dir(d):
    problems = 0
    checked = 0
    if not os.path.isdir(d):
        return 0, 0
    for fn in sorted(os.listdir(d)):
        if not fn.lower().endswith((".yaml", ".yml")):
            continue
        p = os.path.join(d, fn)
        rel = os.path.relpath(p, ROOT)
        try:
            spec = load_yaml(open(p, encoding="utf-8").read())
        except Exception as exc:
            print(f"[FAIL] {rel}: YAML 语法错误 {exc}")
            problems += 1
            continue
        checked += 1
        if not isinstance(spec, dict):
            print(f"[FAIL] {rel}: 顶层必须是对象")
            problems += 1
            continue
        if not spec.get("id"):
            print(f"[FAIL] {rel}: 缺少 id 字段")
            problems += 1
        if spec.get("kind", "http") != "command" and not spec.get("request"):
            print(f"[FAIL] {rel}: 缺少 request 节点")
            problems += 1
        leaks = check_secret_leak(spec)
        for l in leaks:
            print(f"[LEAK] {rel}: {l}")
        problems += len(leaks)
    return checked, problems


def main():
    total_c = total_p = 0
    for sub in ("recipes", "my_recipes"):
        c, p = lint_dir(os.path.join(ROOT, sub))
        total_c += c
        total_p += p
    print(f"Checked {total_c} recipes, {total_p} problems.")
    return 1 if total_p else 0


if __name__ == "__main__":
    raise SystemExit(main())
