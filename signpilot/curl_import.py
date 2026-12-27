"""cURL 命令导入：自动抽取 Cookie/Token 进加密保险箱，生成零明文密钥、可公开分享的 YAML 配方。"""
import json
import re
import shlex
from urllib.parse import urlparse

from .yamlutil import dump_yaml

SENSITIVE_HEADERS = {
    "cookie", "authorization", "proxy-authorization", "x-token", "token", "x-access-token",
    "access-token", "x-auth-token", "x-csrf-token", "csrf-token", "x-xsrf-token", "xsrf-token",
    "api-key", "apikey", "x-api-key", "private-token", "session", "x-session-token", "x-sign",
    "x-signature", "x-ticket", "ticket",
}

KEEP_HEADERS = {
    "user-agent", "accept", "accept-language", "content-type", "origin", "referer",
    "x-requested-with", "cache-control", "pragma", "sec-ch-ua-platform",
}

TOKEN_FIELD_RE = re.compile(r"^(token|access_token|accessToken|jwt|auth_token|session_key|secret|password)$", re.I)


def _normalize_cmd(raw: str) -> str:
    s = raw.strip()
    # PowerShell 反引号换行、cmd ^ 换行、bash \ 换行
    s = re.sub(r"[`\^\\]\s*\r?\n", " ", s)
    s = re.sub(r"^\$env:.*?\r?\n", "", s)  # 去掉 PowerShell 前置环境变量赋值噪音
    s = re.sub(r"^curl\.exe\b", "curl", s, flags=re.I)
    s = re.sub(r"^curl\b", "curl", s)
    if s.lower().startswith("curl ") is False and "curl " in s:
        s = s[s.index("curl "):]
    return s


def slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "_", str(text).strip()).strip("_").lower()
    return s or "recipe"


def default_id_from_url(url: str) -> str:
    u = urlparse(url)
    host = (u.hostname or "example").split(".")
    # 去掉 www/api 等前缀取主域
    main = host[0] if host[0] not in ("www", "api", "m", "gateway") and len(host) > 1 else (host[1] if len(host) > 1 else host[0])
    seg = [s for s in u.path.split("/") if s and not s.isdigit() and len(s) < 24][:2]
    return slugify("_".join([main] + seg))


def parse_curl(raw: str) -> dict:
    s = _normalize_cmd(raw)
    try:
        tokens = shlex.split(s, posix=True)
    except ValueError:
        # Windows cmd 下反斜杠路径可能导致 posix 解析报错，降级处理
        tokens = s.split()
    if tokens and tokens[0].lower() in ("curl", "curl.exe"):
        tokens = tokens[1:]

    method = ""
    url = ""
    headers = {}
    data_parts = []
    insecure = False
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
        elif t in ("--data", "--data-raw", "--data-binary", "-d", "--data-ascii") and i + 1 < len(tokens):
            data_parts.append(tokens[i + 1])
            if not method:
                method = "POST"
            i += 2
        elif t == "--data-urlencode" and i + 1 < len(tokens):
            data_parts.append(tokens[i + 1])
            if not method:
                method = "POST"
            i += 2
        elif t == "-k" or t == "--insecure":
            insecure = True
            i += 1
        elif t.startswith("-") and t not in ("-1", "-2"):
            # 跳过带参选项（-o, --compressed, -A 等）
            if t in ("-o", "--output", "-A", "--user-agent", "-e", "--referer", "--connect-timeout", "-m", "--max-time") and i + 1 < len(tokens):
                i += 2
            else:
                i += 1
        else:
            if not url and t.startswith(("http://", "https://")):
                url = t
            elif not url and not t.startswith("{") and len(t) < 2048:
                url = t
            i += 1

    body = None
    if data_parts:
        joined = "&".join(data_parts)
        try:
            body = json.loads(joined)
        except Exception:
            body = joined
    return {"method": method or ("POST" if body is not None else "GET"),
            "url": url, "headers": headers, "body": body, "insecure": insecure}


def _clean_body_secrets(obj, slug: str, vault_map: dict):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if TOKEN_FIELD_RE.match(str(k)) and isinstance(v, str) and len(v) >= 8:
                key = "%s.body_%s" % (slug, slugify(k))
                vault_map[key] = v
                out[k] = "{{vault.%s}}" % key
            else:
                out[k] = _clean_body_secrets(v, slug, vault_map)
        return out
    if isinstance(obj, list):
        return [_clean_body_secrets(v, slug, vault_map) for v in obj]
    return obj


def check_secret_leak(spec: dict) -> list:
    """扫描配方 spec 中是否残留疑似明文 Cookie/Token/JWT/Bearer，返回问题描述列表。"""
    findings = []

    def walk(node, path):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{path}.{k}" if path else str(k))
        elif isinstance(node, list):
            for idx, v in enumerate(node):
                walk(v, f"{path}[{idx}]")
        elif isinstance(node, str):
            s = node.strip()
            if "{{" in s or not s:
                return
            if path.lower().endswith(("headers.cookie", "headers.authorization", "headers.proxy-authorization")):
                if len(s) > 8 and s.lower() not in ("cookie",):
                    findings.append(f"{path}: 疑似明文 Cookie/Authorization（应使用 {{vault.xxx}}）")
            elif TOKEN_FIELD_RE.match(path.split(".")[-1]) and len(s) >= 12:
                findings.append(f"{path}: 疑似明文 Token 字段（应使用 {{vault.xxx}}）")
            if re.search(r"eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}", s):
                findings.append(f"{path}: 疑似 JWT 明文")
            if re.search(r"\bsk-[A-Za-z0-9]{16,}\b", s):
                findings.append(f"{path}: 疑似 API Key 明文")

    walk(spec, "")
    return findings


def build_recipe_from_curl(raw: str, name: str = "", recipe_id: str = "", category: str = "积分",
                           points_value=None, idempotency_hint: str = "已签到") -> dict:
    parsed = parse_curl(raw)
    if not parsed["url"]:
        raise ValueError("未能从 cURL 命令中识别出 URL")
    slug = slugify(recipe_id or default_id_from_url(parsed["url"]))
    vault_map = {}
    headers_out = {}
    vault_schema = []
    for k, v in parsed["headers"].items():
        lk = k.lower()
        if lk in SENSITIVE_HEADERS or lk.startswith("x-") and ("token" in lk or "auth" in lk or "cookie" in lk):
            key = "%s.%s" % (slug, slugify(lk))
            vault_map[key] = v
            headers_out[k] = "{{vault.%s}}" % key
            vault_schema.append({"key": key, "label": "请求头 " + k, "secret": True, "required": True})
        elif lk in KEEP_HEADERS or lk.startswith("x-"):
            if lk in ("content-length", "host", "connection"):
                continue
            headers_out[k] = v

    body = _clean_body_secrets(parsed["body"], slug, vault_map)
    for k in vault_map:
        if k not in [s["key"] for s in vault_schema]:
            vault_schema.append({"key": k, "label": "请求体字段 " + k.split(".")[-1], "secret": True, "required": True})

    req = {"method": parsed["method"], "url": parsed["url"]}
    if headers_out:
        req["headers"] = headers_out
    if body is not None:
        req["json" if isinstance(body, (dict, list)) else "body"] = body

    hints = []
    for h in [idempotency_hint.strip(), "已签", "已经签", "已领", "已经领", "already"]:
        if h and h not in hints:
            hints.append(h)
    spec = {
        "id": slug,
        "name": name.strip() or slug.upper(),
        "version": "1.0",
        "description": "由 cURL 导入生成的 %s 配方" % (parsed["url"].split("/")[2] if "://" in parsed["url"] else slug),
        "category": category,
        "icon": (name.strip() or slug)[:1].upper(),
        "color": "#4f7cff",
        "points_value": int(points_value) if points_value not in (None, "") else None,
        "vault_schema": vault_schema,
        "request": req,
        "already_text": hints,
    }
    if category == "积分":
        spec["expect_json"] = {"http_in": [200, 201, 204]}
        spec["message_field"] = "msg"
        spec["amount_field"] = "data.amount"
    yaml_text = dump_yaml(spec)
    return {
        "spec": spec,
        "yaml": yaml_text,
        "recipe_id": slug,
        "secrets": vault_map,
        "secret_keys": list(vault_map.keys()),
    }
