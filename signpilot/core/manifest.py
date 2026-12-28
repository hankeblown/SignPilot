"""能力 Manifest：加载、校验、权限访问与安全 lint。"""
import os
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from .errors import ManifestError
from .timeutil import is_valid_offset
from .. import yamlutil

SCHEMA_PREFIX = "signpilot.capability/v1"
VALID_RUNTIMES = ("http", "command", "python")
VALID_TRUST = ("builtin", "verified", "community", "local")
VALID_RISK = ("low", "medium", "high")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
_VAULT_RE = re.compile(r"\{\{\s*vault\.([a-zA-Z0-9_.-]+)\s*\}\}")
_JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{8,}")
_SK_RE = re.compile(r"\bsk-[A-Za-z0-9]{16,}\b")


class Capability:
    """对 manifest 原始 dict 的只读包装，提供语义化属性。"""

    def __init__(self, raw: Dict[str, Any], source_path: Optional[str] = None):
        if not isinstance(raw, dict):
            raise ManifestError("manifest 顶层必须是对象")
        self.raw = raw
        self.source_path = source_path

    # ---- 基础字段 ----
    @property
    def id(self) -> str:
        return str(self.raw.get("id", ""))

    @property
    def name(self) -> str:
        return str(self.raw.get("name") or self.id)

    @property
    def description(self) -> str:
        return str(self.raw.get("description") or "")

    @property
    def category(self) -> str:
        return str(self.raw.get("category") or "积分")

    @property
    def trust(self) -> str:
        return str(self.raw.get("trust") or "community")

    @property
    def version(self) -> str:
        return str(self.raw.get("version") or "1.0.0")

    @property
    def runtime(self) -> str:
        return str(self.raw.get("runtime") or "http")

    @property
    def risk(self) -> str:
        return str(self.raw.get("risk") or "low")

    @property
    def enabled(self) -> bool:
        return self.raw.get("enabled", True) is not False

    @property
    def utc_offset(self) -> str:
        v = self.raw.get("utc_offset")
        return str(v).strip() if is_valid_offset(v) else ""

    @property
    def points_value(self) -> Optional[int]:
        v = self.raw.get("points_value")
        if isinstance(v, bool):
            return None
        if isinstance(v, (int, float)):
            return int(v)
        if isinstance(v, str) and v.isdigit():
            return int(v)
        return None

    # ---- 权限 ----
    @property
    def permissions(self) -> Dict[str, Any]:
        p = self.raw.get("permissions")
        return p if isinstance(p, dict) else {}

    @property
    def network(self) -> Dict[str, Any]:
        n = self.permissions.get("network")
        return n if isinstance(n, dict) else {}

    @property
    def hosts(self) -> List[str]:
        hs = self.network.get("hosts") or []
        return [str(h).lower() for h in hs if str(h).strip()]

    @property
    def methods(self) -> List[str]:
        ms = self.network.get("methods") or ["GET"]
        return [str(m).upper() for m in ms if str(m).strip()]

    @property
    def allow_local(self) -> bool:
        return self.network.get("allow_local", False) is True

    @property
    def secrets(self) -> List[str]:
        ss = self.permissions.get("secrets") or []
        return [str(s) for s in ss if str(s).strip()]

    @property
    def side_effects(self) -> List[str]:
        return [str(s) for s in (self.permissions.get("side_effects") or [])]

    # ---- 行为 ----
    @property
    def request(self) -> Dict[str, Any]:
        r = self.raw.get("request")
        return r if isinstance(r, dict) else {}

    @property
    def verify(self) -> Optional[Dict[str, Any]]:
        v = self.raw.get("verify")
        return v if isinstance(v, dict) else None

    @property
    def status_request(self) -> Optional[Dict[str, Any]]:
        s = self.raw.get("status_request")
        return s if isinstance(s, dict) else None

    @property
    def assert_rules(self) -> Dict[str, Any]:
        a = self.raw.get("assert") or self.raw.get("assertion")
        return a if isinstance(a, dict) else {}

    @property
    def amount(self) -> Dict[str, Any]:
        a = self.raw.get("amount")
        return a if isinstance(a, dict) else {}

    @property
    def consent(self) -> Dict[str, Any]:
        c = self.raw.get("consent")
        return c if isinstance(c, dict) else {}

    @property
    def config(self) -> Dict[str, Any]:
        c = self.raw.get("config")
        return c if isinstance(c, dict) else {}

    def to_public_dict(self) -> dict:
        """给 MCP / Web 使用的摘要，不包含完整内部字段。"""
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "trust": self.trust,
            "version": self.version,
            "runtime": self.runtime,
            "risk": self.risk,
            "enabled": self.enabled,
            "points_value": self.points_value,
            "hosts": self.hosts,
            "secrets": self.secrets,
            "side_effects": self.side_effects,
            "source_path": self.source_path or "",
        }


def iter_strings(node: Any, path: str = ""):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from iter_strings(v, f"{path}.{k}" if path else str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from iter_strings(v, f"{path}[{i}]")
    elif isinstance(node, str):
        yield path, node


def vault_refs(node: Any) -> List[str]:
    keys = []
    for _, s in iter_strings(node):
        for m in _VAULT_RE.finditer(s):
            if m.group(1) not in keys:
                keys.append(m.group(1))
    return keys


def _steps(cap_raw: dict) -> List[tuple]:
    """返回 [(stage, step_dict)]：request / verify.request / status_request。"""
    out = []
    if isinstance(cap_raw.get("request"), dict):
        out.append(("request", cap_raw["request"]))
    verify = cap_raw.get("verify")
    if isinstance(verify, dict) and isinstance(verify.get("request"), dict):
        out.append(("verify", verify["request"]))
    sr = cap_raw.get("status_request")
    if isinstance(sr, dict):
        out.append(("status_request", sr))
    return out


def validate_manifest(raw: Any) -> List[str]:
    """静态校验，返回错误列表（空列表代表合法）。"""
    errors: List[str] = []
    if not isinstance(raw, dict):
        return ["manifest 顶层必须是对象"]

    schema = raw.get("schema")
    if schema is not None and not str(schema).startswith(SCHEMA_PREFIX):
        errors.append(f"schema 必须以 {SCHEMA_PREFIX} 开头")

    cid = raw.get("id")
    if not isinstance(cid, str) or not ID_RE.match(cid):
        errors.append("id 必须为 2-64 位小写字母/数字/下划线/中划线")

    if not str(raw.get("name") or "").strip():
        errors.append("缺少 name")

    runtime = str(raw.get("runtime") or "http")
    if runtime not in VALID_RUNTIMES:
        errors.append(f"runtime 必须是 {VALID_RUNTIMES} 之一")

    trust = str(raw.get("trust") or "community")
    if trust not in VALID_TRUST:
        errors.append(f"trust 必须是 {VALID_TRUST} 之一")

    risk = str(raw.get("risk") or "low")
    if risk not in VALID_RISK:
        errors.append(f"risk 必须是 {VALID_RISK} 之一")

    if runtime in ("command", "python") and trust != "local":
        errors.append("command/python 能力必须声明 trust: local（仅限本机、需显式开启）")

    perms = raw.get("permissions")
    if not isinstance(perms, dict):
        errors.append("缺少 permissions 声明")
        perms = {}
    net = perms.get("network") if isinstance(perms.get("network"), dict) else {}
    hosts = [str(h).lower() for h in (net.get("hosts") or []) if str(h).strip()]
    methods = [str(m).upper() for m in (net.get("methods") or ["GET"]) if str(m).strip()]
    secrets = [str(s) for s in (perms.get("secrets") or []) if str(s).strip()]

    if runtime == "http":
        if not hosts:
            errors.append("http 能力必须在 permissions.network.hosts 声明允许访问的域名")
        req = raw.get("request")
        if not isinstance(req, dict) or not str(req.get("url") or "").strip():
            errors.append("http 能力缺少 request.url")
        if not methods:
            errors.append("permissions.network.methods 不能为空")

    if "refresh_at" in raw and not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", str(raw["refresh_at"])):
        errors.append('refresh_at 必须为 "HH:MM"，例如 "10:00"')
    sr = raw.get("status_request")
    if isinstance(sr, dict) and "quota" in sr:
        spec = sr["quota"]
        if not isinstance(spec, dict) or not isinstance(spec.get("remaining"), str) or not spec["remaining"].strip():
            errors.append("status_request.quota.remaining 必须是余额字段路径")
        else:
            if "limit" in spec and (not isinstance(spec["limit"], str) or not spec["limit"].strip()):
                errors.append("status_request.quota.limit 必须是额度上限字段路径")
            if "unit" in spec and (not isinstance(spec["unit"], str) or not 1 <= len(spec["unit"].strip()) <= 16):
                errors.append("status_request.quota.unit 必须是 1 至 16 字的单位")
    if "utc_offset" in raw and raw.get("utc_offset") is not None:
        if not is_valid_offset(raw.get("utc_offset")):
            errors.append('utc_offset 必须为显式偏移字符串，例如 "+08:00" 或 "-05:00"')
    if runtime == "command":
        cmd = raw.get("command")
        if isinstance(cmd, list):
            if not cmd or any(not isinstance(x, str) or not x.strip() for x in cmd):
                errors.append("command 列表不能为空，且每个参数必须是非空字符串")
        elif isinstance(cmd, str):
            if not cmd.strip():
                errors.append("command 能力缺少 command 字段")
        else:
            errors.append("command 能力缺少 command 字段（需为非空字符串或字符串列表）")

    # 所有 HTTP 步骤的 URL / 方法必须在白名单内
    for stage, step in _steps(raw):
        url = str(step.get("url") or "")
        method = str(step.get("method") or "GET").upper()
        p = urlparse(url)
        host = (p.hostname or "").lower()
        if not url:
            errors.append(f"{stage}.url 不能为空")
            continue
        if p.scheme not in ("http", "https"):
            errors.append(f"{stage}.url 仅允许 http/https")
        if hosts and host and host not in hosts:
            errors.append(f"{stage}.url 的主机 {host} 未在 permissions.network.hosts 中声明")
        if methods and method not in methods:
            errors.append(f"{stage}.method {method} 未在 permissions.network.methods 中声明")

    # 所有 {{vault.x}} 引用必须声明在 permissions.secrets 中
    for ref in vault_refs(raw):
        if ref not in secrets:
            errors.append(f"引用了未声明的密钥 {ref}（需加入 permissions.secrets）")

    # 断言结构基本检查
    assertion = raw.get("assert") or raw.get("assertion")
    if assertion is not None and not isinstance(assertion, dict):
        errors.append("assert 必须是对象")

    return errors


def load_capability_file(path: str) -> Capability:
    if not os.path.isfile(path):
        raise ManifestError(f"文件不存在：{path}")
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    raw = yamlutil.load_yaml(text)
    errors = validate_manifest(raw)
    if errors:
        raise ManifestError("；".join(errors))
    return Capability(raw, source_path=path)


def lint_capability(cap: Capability) -> List[str]:
    """安全与质量 lint：明文密钥、未声明引用、弱断言、外发风险等。"""
    issues: List[str] = []
    raw = cap.raw

    # 1) 明文敏感信息（跳过权限声明与元数据字段，避免把 key 名称误判成明文）
    _meta_top = {
        "permissions", "vault_schema", "config_schema", "consent", "assert", "assertion",
        "schema", "id", "name", "description", "category", "trust", "runtime", "risk",
        "version", "enabled", "points_value", "message_field", "healed_from", "healed_at",
    }
    for path, s in iter_strings(raw):
        low_path = path.lower()
        if low_path.split(".")[0].split("[")[0] in _meta_top:
            continue
        if "{{" in s:
            continue
        if low_path.endswith(("headers.cookie", "headers.authorization", "headers.proxy-authorization")):
            if len(s.strip()) > 8:
                issues.append(f"[明文密钥] {path} 疑似直接写入 Cookie/Authorization，应改用 {{{{vault.<key>}}}}")
        if re.search(r"password|passwd|secret|cookie|token|apikey|api_key", low_path.split(".")[-1]) and len(s.strip()) >= 12:
            if low_path.split(".")[-1] not in ("key",):
                issues.append(f"[明文密钥] {path} 字段疑似包含明文凭据")
        if _JWT_RE.search(s):
            issues.append(f"[明文密钥] {path} 疑似包含 JWT 明文")
        if _SK_RE.search(s):
            issues.append(f"[明文密钥] {path} 疑似包含 API Key 明文")

    # 2) 未声明密钥引用（validate 已拦，但 lint 可能被单独调用）
    for ref in vault_refs(raw):
        if ref not in cap.secrets:
            issues.append(f"[越权引用] {{{{vault.{ref}}}}} 未在 permissions.secrets 中声明")

    # 3) 断言质量
    rules = cap.assert_rules
    if cap.runtime == "http":
        success = rules.get("success")
        if not success:
            issues.append("[弱断言] 未声明 assert.success，运行结果只会是 UNVERIFIED，无法判定成功")
        elif isinstance(success, dict) and set(success.keys()) <= {"http_in"}:
            issues.append("[弱断言] assert.success 只检查 HTTP 状态码，业务失败码可能被误判成功")
        if raw.get("needs_review"):
            issues.append("[待复核] 该能力由自动导入生成，请确认断言规则与副作用")

    # 4) 风险提示
    if cap.runtime in ("command", "python"):
        issues.append("[高风险] 代码类能力仅允许本地执行，需要 settings.allow_local_code=true")
    if cap.runtime == "command" and isinstance(raw.get("command"), str):
        issues.append("[建议] command 建议使用 list 形式（避免 Windows 引号/空格拆分歧义）")
    if cap.risk == "high":
        issues.append("[提示] 高风险能力每次执行都需要用户确认")
    if not cap.verify and cap.runtime == "http":
        issues.append("[提示] 未配置 verify 二次核验，领取金额只会记为估算值")
    if not cap.status_request and cap.runtime == "http":
        issues.append("[提示] 未配置 status_request，不支持只读状态查询")
    if cap.network.get("allow_local") and cap.runtime == "http":
        issues.append("[提示] 允许访问本地/回环地址（仅用于本地演示或自托管服务）")

    return issues
