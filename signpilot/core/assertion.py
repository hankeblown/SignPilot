"""严格断言 DSL：禁止 True==1、0=="0" 之类的隐式宽松匹配。"""
import json
from typing import Any

_MISSING = object()


def dig(obj: Any, path: str, default=None):
    """按点号路径取值，支持数组下标：data.list.0.amount。"""
    if not path:
        return obj
    cur = obj
    for part in str(path).split("."):
        if isinstance(cur, dict):
            if part in cur:
                cur = cur[part]
            else:
                return default
        elif isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return default
        else:
            return default
    return cur


def strict_equal(val: Any, expected: Any) -> bool:
    """类型严格的相等判断。"""
    if isinstance(expected, bool):
        return isinstance(val, bool) and val == expected
    if expected is None:
        return val is None
    if isinstance(expected, (int, float)):
        return isinstance(val, (int, float)) and not isinstance(val, bool) and val == expected
    if isinstance(expected, str):
        return isinstance(val, str) and val == expected
    if isinstance(expected, list):
        return isinstance(val, list) and len(val) == len(expected) and all(
            strict_equal(a, b) for a, b in zip(val, expected)
        )
    if isinstance(expected, dict):
        return isinstance(val, dict) and set(val.keys()) == set(expected.keys()) and all(
            strict_equal(val[k], expected[k]) for k in expected
        )
    return val == expected


def _to_text(val: Any) -> str:
    if isinstance(val, str):
        return val
    try:
        return json.dumps(val, ensure_ascii=False)
    except Exception:
        return str(val)


def check_rule(rule: Any, status: int, body: Any) -> bool:
    """判定规则是否满足。

    支持：all / any / not / http_in / field + equals|in|contains|truthy。
    `strict` 默认 True；显式 strict: false 才允许字符串化宽松比较。
    任何空规则或不认识的规则一律返回 False（fail closed）。
    """
    if not isinstance(rule, dict) or not rule:
        return False
    matched_any = False

    if "all" in rule:
        matched_any = True
        items = rule["all"] if isinstance(rule["all"], list) else [rule["all"]]
        if not items or not all(check_rule(r, status, body) for r in items):
            return False
    if "any" in rule:
        matched_any = True
        items = rule["any"] if isinstance(rule["any"], list) else [rule["any"]]
        if not items or not any(check_rule(r, status, body) for r in items):
            return False
    if "not" in rule:
        matched_any = True
        if check_rule(rule["not"], status, body):
            return False

    if "http_in" in rule:
        matched_any = True
        codes = rule["http_in"] if isinstance(rule["http_in"], list) else [rule["http_in"]]
        if status not in codes:
            return False

    if "field" in rule:
        matched_any = True
        val = dig(body, rule["field"], _MISSING)
        strict = rule.get("strict", True)
        ops = 0
        if "exists" in rule:
            ops += 1
            exists = val is not _MISSING and val is not None
            if bool(rule["exists"]) != exists:
                return False
        if "equals" in rule:
            ops += 1
            expected = rule["equals"]
            if val is _MISSING:
                return False
            if strict:
                if not strict_equal(val, expected):
                    return False
            elif val != expected and str(val) != str(expected):
                return False
        if "in" in rule:
            ops += 1
            options = rule["in"] if isinstance(rule["in"], list) else [rule["in"]]
            if val is _MISSING:
                return False
            if strict:
                if not any(strict_equal(val, o) for o in options):
                    return False
            elif val not in options and str(val) not in [str(o) for o in options]:
                return False
        if "contains" in rule:
            ops += 1
            if val is _MISSING:
                return False
            needle = str(rule["contains"]).lower()
            if needle not in _to_text(val).lower():
                return False
        if "truthy" in rule:
            ops += 1
            if bool(val if val is not _MISSING else None) != bool(rule["truthy"]):
                return False
        if ops == 0:
            return False

    return matched_any


def match_any_text(patterns, text: str) -> bool:
    """文本关键词命中（用于 already_text 等兼容规则）。"""
    if not patterns or not isinstance(patterns, (list, tuple)):
        return False
    hay = (text or "").lower()
    return any(str(p).lower() in hay for p in patterns if str(p))
