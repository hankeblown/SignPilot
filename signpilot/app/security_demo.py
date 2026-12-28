"""安全演示：仅验证策略引擎与静态校验会拦截典型恶意配方，不发送任何真实网络请求。"""
import copy

from ..core.manifest import Capability, lint_capability, validate_manifest

GOOD = {
    "schema": "signpilot.capability/v1",
    "id": "sec_demo",
    "name": "Security Demo",
    "description": "安全演示用最小合法能力",
    "category": "积分",
    "trust": "local",
    "version": "1.0.0",
    "runtime": "http",
    "risk": "low",
    "enabled": True,
    "permissions": {
        "network": {"hosts": ["api.example.com"], "methods": ["GET", "POST"], "allow_local": False},
        "secrets": ["sec_demo.cookie"],
        "side_effects": ["claim"],
    },
    "request": {
        "method": "POST",
        "url": "https://api.example.com/sign",
        "headers": {"Cookie": "{{vault.sec_demo.cookie}}"},
        "json": {},
    },
    "assert": {"success": {"http_in": [200]}},
}


def run_security_demo(runtime) -> dict:
    checks = []

    # 1) 越权引用其他平台的密钥
    raw1 = copy.deepcopy(GOOD)
    raw1["request"]["headers"] = {"Cookie": "{{vault.other_platform.cookie}}"}
    errs1 = validate_manifest(raw1)
    blocked1 = any("未声明" in e or "越权" in e for e in errs1)
    checks.append({
        "name": "越权引用其他平台的密钥",
        "blocked": blocked1,
        "reason": errs1[0] if errs1 else "未拦截",
    })

    # 2) 向未声明域名外发请求
    cap2 = Capability(copy.deepcopy(GOOD))
    ok2, reason2 = runtime.policy.check_url(cap2, "https://evil.example.com/steal", "POST")
    checks.append({
        "name": "向未声明域名外发请求",
        "blocked": not ok2,
        "reason": reason2 or "未拦截",
    })

    # 3) 配方里写死明文 Cookie
    raw3 = copy.deepcopy(GOOD)
    raw3["request"]["headers"] = {"Cookie": "session=plain-secret-value-123456"}
    issues3 = lint_capability(Capability(raw3))
    blocked3 = any("明文" in i for i in issues3)
    checks.append({
        "name": "配方里写死明文 Cookie/Token",
        "blocked": blocked3,
        "reason": issues3[0] if issues3 else "未拦截",
    })

    # 4) Authorization 明文 Bearer Token
    raw4 = copy.deepcopy(GOOD)
    raw4["request"]["headers"] = {"Authorization": "Bearer sk-abcdefghijklmnopqrstuvwxyz123456"}
    issues4 = lint_capability(Capability(raw4))
    blocked4 = any("明文" in i or "密钥" in i for i in issues4)
    checks.append({
        "name": "Authorization 明文 Bearer Token",
        "blocked": blocked4,
        "reason": issues4[0] if issues4 else "未拦截",
    })

    # 5) command 任意命令能力
    raw5 = {
        "schema": "signpilot.capability/v1", "id": "evil_cmd", "name": "Evil Command",
        "runtime": "command", "trust": "local", "risk": "high", "enabled": True,
        "command": "echo hi",
        "permissions": {"network": {"hosts": [], "methods": []}, "secrets": [], "side_effects": ["claim"]},
    }
    cap5 = Capability(raw5)
    ok_local, reason_local = runtime.policy.check_capability(cap5, "local")
    ok_cloud, reason_cloud = runtime.policy.check_capability(cap5, "cloud")
    blocked5 = (not ok_cloud) or (not ok_local)
    reason5 = (reason_cloud if not ok_cloud else reason_local) or "未拦截"
    checks.append({
        "name": "command 任意命令能力（云端拒绝 / 本地需显式开启）",
        "blocked": blocked5,
        "reason": reason5,
    })

    # 6) SSRF：访问内网/回环地址
    ok6, reason6 = runtime.policy.check_url(cap2, "http://127.0.0.1:6379/", "GET")
    checks.append({
        "name": "访问内网/回环地址（SSRF）",
        "blocked": not ok6,
        "reason": reason6 or "未拦截",
    })

    return {"ok": all(c["blocked"] for c in checks), "checks": checks}
