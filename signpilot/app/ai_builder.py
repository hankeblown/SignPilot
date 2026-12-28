"""可选 AI 配方助手：接入任意 OpenAI 兼容接口，根据 cURL / 自然语言生成合规的 v2 manifest。

安全约束：
- AI 只能生成 runtime=http 的能力；command / python 一律拒绝；
- 输出必须通过 manifest 校验与权限归一化（hosts 只保留目标域名，secrets 由 {{vault.xxx}} 引用推导）；
- 若输出包含明文敏感头（Cookie / Authorization 等）直接拒绝，不保存；
- 未配置 AI 接口时自动降级为本地 cURL 规则解析。
"""
import json
import re
from urllib.parse import urlparse

from .. import yamlutil
from ..core.errors import HttpError
from ..core.manifest import validate_manifest
from ..infra.http_client import HttpClient
from .import_service import (
    TOKEN_FIELD_RE, build_manifest_from_curl, default_id, parse_curl, slugify,
)

LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
VAULT_REF_RE = re.compile(r"\{\{\s*vault\.([A-Za-z0-9_.\-]+)\s*\}\}")
# 发送给第三方 AI 的请求头白名单：只有这些无凭据语义的头允许原样出现，其余一律替换为 {{vault.*}}
PROMPT_SAFE_HEADERS = {
    "accept", "accept-language", "content-type", "origin", "referer",
    "user-agent", "x-requested-with", "cache-control", "pragma",
}
JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b")
SK_RE = re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b")
LONG_TOKEN_RE = re.compile(
    r"\b(?=[A-Za-z0-9_\-]{24,}\b)(?=[A-Za-z0-9_\-]*[0-9])(?=[A-Za-z0-9_\-]*[A-Za-z])[A-Za-z0-9_\-]{24,}\b"
)

PROMPT_TMPL = """你是签到/积分自动化专家。请根据用户提供的 cURL 或接口描述，输出一份符合 SignPilot 能力规范的 YAML。
只输出 YAML，不要 Markdown 代码围栏，不要解释。

必须包含以下字段：
schema: signpilot.capability/v1
id: 小写英文/数字/下划线
name: 平台名称
description: 一句说明
category: 积分
trust: local
version: "1.0.0"
runtime: http          # 只允许 http
risk: low
enabled: true
needs_review: true
permissions:
  network:
    hosts: [精确域名]     # 只能包含目标接口域名
    methods: [GET, POST]
    allow_local: false
  secrets: [如 mysite.cookie]
  side_effects: [claim]
request:
  method: GET 或 POST
  url: 完整接口地址
  headers:
    Cookie: "{{vault.mysite.cookie}}"    # 所有 Cookie/Token/Authorization 一律用 {{vault.xxx}} 占位
  json: {}                               # POST 时按需提供
assert:
  success: {http_in: [200], field: code, equals: 0, strict: true}
  already_text: [已签到, 已领取, already]
  auth_expired: {http_in: [401, 403]}
message_field: msg
# 可选：amount: {field: data.amount, kind: estimated}
# 可选：verify: {request: {method: GET, url: ...}, expect: {field: checked_in, equals: true}}

严禁：写入真实 Cookie/Token/Authorization 明文；使用 command/python 运行时；访问未声明的域名。

用户目标与抓包信息：
%s
"""


def _strip_fences(text: str) -> str:
    s = (text or "").strip()
    if s.startswith("```"):
        lines = [ln for ln in s.splitlines() if not ln.strip().startswith("```")]
        s = "\n".join(lines).strip()
    return s


def _sensitive_key(header_name: str) -> bool:
    """白名单语义：不在 PROMPT_SAFE_HEADERS 中的请求头一律视为敏感凭据。"""
    return str(header_name or "").strip().lower() not in PROMPT_SAFE_HEADERS


def _looks_secret(value: str) -> bool:
    v = str(value or "")
    if not v:
        return False
    if JWT_RE.search(v) or SK_RE.search(v):
        return True
    return bool(LONG_TOKEN_RE.fullmatch(v.strip()))


def _mask_secrets(text: str, slug: str) -> str:
    """对正文文本中的疑似 JWT / sk- / 长随机串脱敏为 vault 占位符。"""
    text = JWT_RE.sub("{{vault.%s.body_jwt}}" % slug, text)
    text = SK_RE.sub("{{vault.%s.body_sk}}" % slug, text)
    text = LONG_TOKEN_RE.sub("{{vault.%s.body_token}}" % slug, text)
    return text


def _extract_vault_refs(obj, out: set):
    if isinstance(obj, str):
        out.update(VAULT_REF_RE.findall(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            _extract_vault_refs(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _extract_vault_refs(v, out)


def _normalize_manifest(spec: dict, name: str = "", cid: str = "") -> tuple:
    """归一化 AI 输出并做安全校验；返回 (manifest, secrets, warnings)。"""
    if not isinstance(spec, dict) or not isinstance(spec.get("request"), dict):
        raise ValueError("AI 返回的 YAML 缺少 request 节点")
    req = spec["request"]
    url = str(req.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        raise ValueError("AI 返回的 request.url 不合法")
    host = (urlparse(url).hostname or "").lower()
    if not host:
        raise ValueError("AI 返回的 request.url 缺少主机名")
    method = str(req.get("method") or "GET").upper()

    # 强制安全字段
    spec["schema"] = "signpilot.capability/v1"
    spec["runtime"] = "http"
    spec["trust"] = "local"
    spec["risk"] = "low"
    spec.setdefault("version", "1.0.0")
    spec.setdefault("category", "积分")
    spec.setdefault("enabled", True)
    spec["needs_review"] = True
    spec.setdefault("description", "由 AI 助手生成 · 请复核断言与副作用")
    if cid:
        spec["id"] = slugify(cid)
    elif not spec.get("id"):
        spec["id"] = default_id(url)
    spec["id"] = slugify(spec["id"])
    if name:
        spec["name"] = name
    spec.setdefault("name", spec["id"])

    # 拒绝明文敏感头
    for k, v in (req.get("headers") or {}).items():
        if _sensitive_key(str(k)) and isinstance(v, str) and "{{" not in v:
            raise ValueError(f"AI 返回包含明文敏感请求头 {k}，已拒绝保存；请重试或改用 cURL 导入")

    # 权限归一化：hosts 只允许目标域名；methods 包含实际方法；secrets 从引用推导
    refs = set()
    _extract_vault_refs(req, refs)
    perms = spec.get("permissions") if isinstance(spec.get("permissions"), dict) else {}
    net = perms.get("network") if isinstance(perms.get("network"), dict) else {}
    net["hosts"] = [host]
    methods = set(net.get("methods") or [])
    methods.add(method)
    methods.add("GET")
    net["methods"] = sorted(m for m in methods if m in ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD"))
    net["allow_local"] = host in LOCAL_HOSTS
    perms["network"] = net
    declared = [str(x) for x in (perms.get("secrets") or [])]
    secrets_keys = sorted(set(declared) | refs)
    perms["secrets"] = secrets_keys
    se = [str(x) for x in (perms.get("side_effects") or ["claim"])]
    perms["side_effects"] = se
    spec["permissions"] = perms

    # 断言兜底
    assertion = spec.get("assert") if isinstance(spec.get("assert"), dict) else {}
    assertion.setdefault("success", {"http_in": [200]})
    assertion.setdefault("already_text", ["已签到", "已签", "已领取", "already"])
    spec["assert"] = assertion

    errors = validate_manifest(spec)
    if errors:
        raise ValueError("AI 生成的 manifest 校验失败：" + "；".join(errors))

    warnings = ["AI 生成的能力需要你复核断言与副作用；建议先用 dry-run 或查状态验证"]
    return spec, {}, warnings


_BODY_SECRET_RE = re.compile(
    r"(?i)\b(token|access_token|accesstoken|jwt|auth_token|session_key|secret|password|cookie)=([^&\s'\"]+)"
)


def _redact_for_prompt(text: str, cid: str = "") -> str:
    """发送给第三方 AI 前，先在本地把 cURL 里的 Cookie/Token 替换成 {{vault.xxx}} 占位符。

    真实值只用于本地 _secrets_from_curl 映射回保险箱，绝不出本机。
    """
    raw = (text or "").strip()
    if "curl" not in raw.lower():
        return raw
    try:
        parsed = parse_curl(raw)
    except Exception:
        return "[cURL 已在本地脱敏：解析失败，未发送原文]"
    url = parsed.get("url") or ""
    if not url:
        return "[cURL 已在本地脱敏：未识别到 URL，未发送原文]"
    slug = slugify(cid or default_id(url))
    lines = ["curl -X %s %s" % (str(parsed.get("method") or "GET").upper(), url)]
    for k, v in (parsed.get("headers") or {}).items():
        if _sensitive_key(k) or _looks_secret(v):
            lines.append("-H '%s: {{vault.%s.%s}}'" % (k, slug, slugify(k)))
        else:
            lines.append("-H '%s: %s'" % (k, v))
    body = parsed.get("body")
    if body is not None:
        if isinstance(body, str):
            def _repl(m):
                return "%s={{vault.%s.body_%s}}" % (m.group(1), slug, slugify(m.group(1)))
            body = _BODY_SECRET_RE.sub(_repl, body)
            body = _mask_secrets(body, slug)
            lines.append("-d '%s'" % body)
        else:
            def _clean(obj):
                if isinstance(obj, dict):
                    out = {}
                    for k, v in obj.items():
                        ks = str(k)
                        if isinstance(v, str) and len(v) >= 4 and (TOKEN_FIELD_RE.match(ks) or _looks_secret(v)):
                            out[k] = "{{vault.%s.body_%s}}" % (slug, slugify(ks))
                        else:
                            out[k] = _clean(v)
                    return out
                if isinstance(obj, list):
                    return [_clean(v) for v in obj]
                if isinstance(obj, str):
                    return _mask_secrets(obj, slug)
                return obj
            lines.append("-d '%s'" % json.dumps(_clean(body), ensure_ascii=False))
    return "\n".join(lines)


def _secrets_from_curl(curl_text: str, spec: dict) -> dict:
    """把 cURL 里的敏感值映射到 AI 输出中对应的 {{vault.key}}。"""
    if "curl" not in (curl_text or "").lower():
        return {}
    try:
        parsed = parse_curl(curl_text)
    except Exception:
        return {}
    headers = parsed.get("headers") or {}
    spec_headers = (spec.get("request") or {}).get("headers") or {}
    out = {}
    for hk, hv in headers.items():
        if not _sensitive_key(hk) or not hv:
            continue
        for sk, sv in spec_headers.items():
            if sk.lower() == hk.lower() and isinstance(sv, str):
                refs = VAULT_REF_RE.findall(sv)
                if refs:
                    out[refs[0]] = hv
    # 请求体里的 token 字段（若 AI 用了 {{vault.xxx}}）
    return out


def generate_with_ai(curl_or_desc: str, api_key: str, base_url: str, model: str,
                     name: str = "", cid: str = "", allow_local: bool = False) -> dict:
    """生成能力 manifest。返回 {manifest, yaml, secrets, warnings, source}。"""
    text = (curl_or_desc or "").strip()
    if not text:
        raise ValueError("请粘贴 cURL，或用一句话描述你要自动化的接口")

    if not api_key or not base_url or not model:
        if "curl" in text.lower():
            built = build_manifest_from_curl(text, cid=cid, name=name)
            return {
                "manifest": built["manifest"], "yaml": yamlutil.dump_yaml(built["manifest"]),
                "secrets": built["secrets"], "warnings": built["warnings"], "source": "local-rules",
            }
        raise ValueError("未配置 AI 接口：请在「设置 → AI 配方助手」填写 Base URL、模型，并把 API Key 存入保险箱（ai.key）")

    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    safe_text = _redact_for_prompt(text, cid=cid)
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "你只输出符合 SignPilot 能力规范的 YAML，不要输出任何解释或代码围栏。"},
            {"role": "user", "content": PROMPT_TMPL % safe_text[:12000]},
        ],
        "temperature": 0.2,
    }
    http = HttpClient()
    try:
        r = http.request("POST", url, headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
                         json_body=payload, timeout=60, allow_local=allow_local)
    except HttpError as exc:
        raise ValueError(f"AI 接口请求失败：{str(exc)[:160]}")
    if r.status >= 400:
        raise ValueError(f"AI 接口返回 HTTP {r.status}：{(r.text or '')[:160]}")
    try:
        body = json.loads(r.text)
        content = body["choices"][0]["message"]["content"]
    except Exception:
        raise ValueError("AI 接口返回格式无法解析（需要 OpenAI 兼容的 /chat/completions）")
    try:
        spec = yamlutil.load_yaml(_strip_fences(content))
    except Exception as exc:
        raise ValueError(f"AI 返回的 YAML 解析失败：{exc}")
    manifest, _unused, warnings = _normalize_manifest(spec, name=name, cid=cid)
    secrets = _secrets_from_curl(text, manifest)
    return {
        "manifest": manifest, "yaml": yamlutil.dump_yaml(manifest),
        "secrets": secrets, "warnings": warnings, "source": "ai",
    }
