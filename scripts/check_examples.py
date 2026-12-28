#!/usr/bin/env python3
"""校验示例能力：manifest 合法性 + 安全 lint（明文密钥 / 越权引用直接失败）。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from signpilot.core.manifest import lint_capability, load_capability_file  # noqa: E402


def main() -> int:
    d = os.path.join(ROOT, "examples", "capabilities")
    total = problems = 0
    if not os.path.isdir(d):
        print("examples/capabilities 不存在")
        return 1
    for fn in sorted(os.listdir(d)):
        if not fn.lower().endswith((".yaml", ".yml")):
            continue
        total += 1
        try:
            cap = load_capability_file(os.path.join(d, fn))
        except Exception as exc:
            print(f"[FAIL] {fn}: {exc}")
            problems += 1
            continue
        issues = lint_capability(cap)
        for issue in issues:
            print(f"[lint] {fn}: {issue}")
        severe = [i for i in issues if i.startswith(("[明文密钥]", "[越权引用]"))]
        if severe:
            problems += len(severe)
        else:
            print(f"[OK] {fn} ({cap.id})")
    print(f"Checked {total} examples, {problems} problems.")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
