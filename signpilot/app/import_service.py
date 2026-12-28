"""cURL 导入：解析命令、把敏感值抽进保险箱、生成可复核的 manifest。"""
import json
import re
import shlex
from urllib.parse import urlparse

SENSITIVE_HEADERS = {
    "cookie", "authorization", "proxy-authorization", "x-token", "token", "x-access-token",
    "access-token", "x-auth-token", "x-csrf-token", "csrf-token", "x-xsrf-token", "xsrf-token",
    "api-key", "apikey", "x-api-key", "private-token", "session", "x-session-token", "x-sign",
    "x-signature", "x-ticket", "ticket",
}
KEEP_HEADERS = {
    "user-agent", "accept", "accept-language", "content-type", "origin", "referer",
    "x-requested-with", "cache-control", "pragma",
}
TOKEN_FIELD_RE = re.compile(r"^(token|access_token|accessToken|jwt|auth_token|session_key|secret|password|cookie)$", re.I)
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


def slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "_", str(text).strip()).strip("_").lower()
    if not s or not s[0].isalnum():
        s = "c_" + s
    return s[:48] or "recipe"


def default_id(url: str) -> str:
    u = urlparse(url)
    host = (u.hostname or "site").split(".")
    main = host[0] if host[0] not in ("www", "api", "m", "gateway") and len(host) > 1 else (host[1] if len(host) > 1 else host[0])
    return slugify(main)


def _normalize_cmd(raw: str) -> str:
    s = (raw or "").strip()
    s = re.sub(r"[`\^\\]\s*\r?\n", " ", s)
    s = re.sub(r"^\$env:.*?\r?\n", "", s)
    s = re.sub(r"^curl\.exe\b", "curl", s, flags=re.I)
    if not s.lower().startswith("curl") and "curl " in s.lower():
        s = s[s.lower().index("curl "):]
    return s


def parse_curl(raw: str) -> dict:
    s = _normalize_cmd(raw)
    try:
        tokens = shlex.split(s, posix=True)
    except ValueError:
        tokens = s.split()
    if tokens and tokens[0].lower() in ("curl", "curl.exe"):
        tokens = tokens[1:]

    method = ""
    url = ""
    headers = {}
    data_parts = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t in ("-X", "--request") and i + 1 < len(tokens):
            method = tokens[i + 1].upper()
            i += 2
        elif t.startswith("-X") and len(t) > 2:
            method = t[2:].upper()
            i += 1
        elif t in ("-H", "--header") and i + 1 < len(tokens):
            h = tokens[i + 1]
            if ":" in h:
                k, v = h.split(":", 1)
                headers[k.strip()] = v.strip()
            i += 2
        elif t in ("-b", "--cookie") and i + 1 < len(tokens):
            headers["Cookie"] = tokens[i + 1]
            i += 2
        elif t in ("--data", "--data-raw", "--data-binary", "-d", "--data-ascii", "--data-urlencode") and i + 1 < len(tokens):
            data_parts.append(tokens[i + 1])
            if not method:
                method = "POST"
            i += 2
        elif t.startswith("-"):
            if t in ("-o", "--output", "-A", "--user-agent", "-e", "--referer", "-m", "--max-time", "--connect-timeout") and i + 1 < len(tokens):
                i += 2
            else:
                i += 1
        else:
            if not url and (t.startswith(("http://", "https://")) or "." in t or ":" in t):
                url = t if t.startswith(("http://", "https://")) else "https://" + t
            i += 1

    body = None
    if data_parts:
        joined = "&".join(data_parts)
        try:
            body = json.loads(joined)
        except Exception:
            body = joined
    if not method:
        method = "POST" if body is not None else "GET"
    return {"method": method, "url": url, "headers": headers, "body": body}


def _clean_body(obj, slug: str, secrets: dict):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if TOKEN_FIELD_RE.match(str(k)) and isinstance(v, str) and len(v) >= 8:
                key = f"{slug}.body_{slugify(k)}"
                secrets[key] = v
                out[k] = "{{vault.%s}}" % key
            else:
                out[k] = _clean_body(v, slug, secrets)
        return out
    if isinstance(obj, list):
        return [_clean_body(v, slug, secrets) for v in obj]
    return obj


def build_manifest_from_curl(raw: str, cid: str = "", name: str = "", category: str = "积分"):
    parsed = parse_curl(raw)
    if not parsed["url"]:
        raise ValueError("未能从 cURL 中识别出 URL")
    u = urlparse(parsed["url"])
    host = (u.hostname or "").lower()
    if not host:
        raise ValueError("URL 缺少主机名")
    slug = slugify(cid or default_id(parsed["url"]))
    method = parsed["method"].upper()
    secrets = {}
    headers_out = {}
    for k, v in parsed["headers"].items():
        lk = k.lower()
        sensitive = lk in SENSITIVE_HEADERS or (lk.startswith("x-") and any(x in lk for x in ("token", "auth", "cookie", "sign")))
        if sensitive:
            key = f"{slug}.{slugify(lk)}"
            secrets[key] = v
            headers_out[k] = "{{vault.%s}}" % key
        elif lk in KEEP_HEADERS or lk.startswith("x-"):
            if lk in ("content-length", "host", "connection"):
                continue
            headers_out[k] = v
    body = _clean_body(parsed["body"], slug, secrets)
    request = {"method": method, "url": parsed["url"]}
    if headers_out:
        request["headers"] = headers_out
    if body is not None:
        request["json" if isinstance(body, (dict, list)) else "body"] = body

    manifest = {
        "schema": "signpilot.capability/v1",
        "id": slug,
        "name": (name or slug).strip(),
        "description": f"由 cURL 导入生成（{host}）· 请复核断言与副作用",
        "category": category,
        "trust": "local",
        "version": "1.0.0",
        "runtime": "http",
        "risk": "low",
        "enabled": True,
        "needs_review": True,
        "permissions": {
            "network": {
                "hosts": [host],
                "methods": sorted({method, "GET"}),
                "allow_local": host in LOCAL_HOSTS,
            },
            "secrets": list(secrets.keys()),
            "side_effects": ["claim"],
        },
        "request": request,
        "assert": {
            "success": {"http_in": [200, 201]},
            "already_text": ["已签到", "已签", "已领取", "already"],
        },
        "message_field": "msg",
        "amount": {"field": "data.amount", "kind": "estimated"},
    }
    return {"manifest": manifest, "secrets": secrets, "id": slug, "warnings": [
        "自动导入仅按 HTTP 200/201 判定成功，请补充业务码断言（assert.success.field/equals）",
        "未配置 verify 二次核验，金额只会记为估算值",
    ]}
