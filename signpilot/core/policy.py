"""策略引擎：域名/方法白名单、SSRF 防护、密钥 ACL、runtime 约束与确认策略。"""
import hashlib
import ipaddress
import json
import re
import socket
from typing import Tuple
from urllib.parse import urlparse

from .manifest import Capability

LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def _parse_ip_literal(host: str):
    """解析 IP 字面量及其混淆写法：十进制整数、十六进制、八进制、127.1 这类简写。"""
    h = (host or "").strip().strip("[]").rstrip(".").lower()
    if not h:
        return None
    # 去掉 IPv6 zone id
    if "%" in h:
        h = h.split("%", 1)[0]
    # 纯十进制整数（如 2130706433 = 127.0.0.1）
    if re.fullmatch(r"\d+", h):
        try:
            n = int(h)
            if 0 <= n <= 0xFFFFFFFF:
                return ipaddress.ip_address(n)
        except Exception:
            return None
    # 十六进制（0x7f000001）或八进制（0177.0.0.1）
    if h.startswith("0x") or re.fullmatch(r"0x[0-9a-f]+", h):
        try:
            return ipaddress.ip_address(int(h, 16))
        except Exception:
            return None
    # 简写 IPv4：127.1 / 0177.0.0.1 / 127.0.1
    if re.fullmatch(r"[0-9a-fx.]+", h) and "." in h:
        parts = h.split(".")
        if 1 <= len(parts) <= 4:
            try:
                vals = []
                for p in parts:
                    if p.startswith("0x"):
                        vals.append(int(p, 16))
                    elif len(p) > 1 and p.startswith("0") and p.isdigit():
                        vals.append(int(p, 8))
                    else:
                        vals.append(int(p, 10))
                if len(vals) == 1:
                    return ipaddress.ip_address(vals[0])
                if len(vals) == 2:
                    return ipaddress.ip_address((vals[0] << 24) | (vals[1] & 0xFFFFFF))
                if len(vals) == 3:
                    return ipaddress.ip_address((vals[0] << 24) | (vals[1] << 16) | (vals[2] & 0xFFFF))
                return ipaddress.ip_address((vals[0] << 24) | (vals[1] << 16) | (vals[2] << 8) | (vals[3] & 0xFF))
            except Exception:
                pass
    try:
        return ipaddress.ip_address(h)
    except ValueError:
        return None


def is_private_ip(host: str) -> bool:
    ip = _parse_ip_literal(host)
    if ip is None:
        return False
    return bool(
        ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
        or ip.is_unspecified or ip.is_multicast
    )


def _is_local_like(host: str) -> bool:
    h = (host or "").strip().strip("[]").rstrip(".").lower()
    if h in LOCAL_HOSTS or h.endswith(".localhost") or h.endswith(".local"):
        return True
    ip = _parse_ip_literal(h)
    if ip is not None:
        return bool(
            ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
            or ip.is_unspecified or ip.is_multicast
        )
    # 127.x 前缀兜底
    return h.startswith("127.")


def resolve_host_ips(host: str, port: int = 443, timeout: float = 3.0, resolver=None) -> list:
    """解析主机名对应的全部 IP；IP 字面量直接返回，解析失败抛 socket.gaierror（由调用方 fail-closed）。"""
    h = (host or "").strip().strip("[]").rstrip(".").lower()
    if not h:
        raise socket.gaierror("empty host")
    ip = _parse_ip_literal(h)
    if ip is not None:
        return [str(ip)]
    fn = resolver or socket.getaddrinfo
    infos = fn(h, port, 0, socket.SOCK_STREAM)
    out = []
    for info in infos or []:
        if isinstance(info, str):
            addr = info
        else:
            try:
                addr = info[4][0]
            except Exception:
                continue
        if addr and str(addr) not in out:
            out.append(str(addr))
    if not out:
        raise socket.gaierror("no address")
    return out


def check_resolved_ips(ips: list, host: str, allow_local: bool = False) -> Tuple[bool, str]:
    """对 DNS 解析结果逐 IP 校验；任一命中本地/内网且未允许即拒绝（SSRF / DNS rebinding 防护）。"""
    if not ips:
        return False, f"DNS 解析失败，已拒绝请求（{host}）"
    for ip in ips:
        if _is_local_like(str(ip)) and not allow_local:
            return False, f"目标主机 {host} 解析到本地/内网地址 {ip}，已拦截（SSRF 防护）"
    return True, ""


class PolicyEngine:
    def __init__(self, settings, resolver=None):
        self.settings = settings
        self.resolver = resolver

    # ---------- runtime 约束 ----------
    def check_capability(self, cap: Capability, runner: str = "local") -> Tuple[bool, str]:
        if cap.runtime == "http":
            return True, ""
        if cap.runtime == "python" and cap.trust == "builtin":
            if getattr(cap, "desktop_only", False) and not cap.enabled:
                return False, "该桌面平台已停用"
            if getattr(cap, "unavailable_reason", ""):
                return False, cap.unavailable_reason
            if runner != "local":
                return False, "云端/远程执行器禁止本机内置适配器"
            return True, ""
        if cap.runtime in ("command", "python"):
            if runner != "local":
                return False, "云端/远程执行器禁止代码类能力"
            if cap.trust != "local":
                return False, "代码类能力必须声明 trust: local"
            if not self.settings.get("allow_local_code", False):
                return False, "未开启本地代码能力（settings.allow_local_code=false）"
            return True, ""
        return False, f"不支持的 runtime：{cap.runtime}"

    # ---------- 网络访问控制 ----------
    def check_url(self, cap: Capability, url: str, method: str = "GET", resolve: bool = False) -> Tuple[bool, str]:
        method = (method or "GET").upper()
        p = urlparse(url or "")
        scheme = (p.scheme or "").lower()
        host = (p.hostname or "").lower().rstrip(".")
        if scheme not in ("http", "https"):
            return False, "仅允许 http/https 协议"
        if not host:
            return False, "URL 缺少主机名"

        local_like = _is_local_like(host)
        if local_like:
            if not cap.allow_local:
                return False, f"目标主机 {host} 属于本地/内网地址，已拦截（SSRF 防护）"
        else:
            if scheme != "https":
                return False, "生产请求必须使用 HTTPS"

        if host not in [h.rstrip(".") for h in cap.hosts]:
            return False, f"目标主机 {host} 不在能力声明的 hosts 白名单中"
        if method not in cap.methods:
            return False, f"请求方法 {method} 不在能力声明的方法白名单中"
        if resolve and not local_like:
            try:
                ips = resolve_host_ips(host, p.port or (443 if scheme == "https" else 80), resolver=self.resolver)
            except Exception:
                return False, "DNS 解析失败，已拒绝请求"
            ok, reason = check_resolved_ips(ips, host, cap.allow_local)
            if not ok:
                return False, reason
        return True, ""

    # ---------- 密钥 ACL ----------
    def check_secret_key(self, cap: Capability, key: str) -> Tuple[bool, str]:
        if key not in cap.secrets:
            return False, f"能力 {cap.id} 未在 permissions.secrets 中声明密钥 {key}"
        return True, ""

    # ---------- 授权指纹 ----------
    def permission_hash(self, cap: Capability) -> str:
        """把能力的关键权限与目标绑定成指纹；自愈改 URL / hosts / 密钥后旧授权自动失效。"""
        raw = cap.raw
        req = raw.get("request") if isinstance(raw.get("request"), dict) else {}
        verify = raw.get("verify") if isinstance(raw.get("verify"), dict) else {}
        vreq = verify.get("request") if isinstance(verify.get("request"), dict) else {}
        sr = raw.get("status_request") if isinstance(raw.get("status_request"), dict) else {}
        cmd_raw = raw.get("command")
        command_norm = [str(x) for x in cmd_raw] if isinstance(cmd_raw, list) else str(cmd_raw or "")
        canonical = {
            "runtime": cap.runtime,
            "risk": cap.risk,
            "trust": cap.trust,
            "permissions": getattr(cap, "permissions", {}),
            "request": {"method": str(req.get("method") or "").upper(), "url": str(req.get("url") or "")},
            "verify": {"method": str(vreq.get("method") or "").upper(), "url": str(vreq.get("url") or "")},
            "status_request": {"method": str(sr.get("method") or "").upper(), "url": str(sr.get("url") or "")},
            "command": command_norm,
        }
        blob = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    # ---------- 确认策略 ----------
    def needs_confirmation(self, cap: Capability, consent_granted: bool) -> bool:
        if cap.risk in ("medium", "high"):
            return True  # 中/高风险每次都要本次人工确认（consent 不能免除）
        if consent_granted:
            return False
        return True

    def summary(self, cap: Capability) -> dict:
        urls = []
        for stage in ("request", "verify", "status_request"):
            step = cap.raw.get(stage)
            if stage == "verify" and isinstance(step, dict):
                step = step.get("request")
            if isinstance(step, dict) and step.get("url"):
                urls.append({"stage": stage, "method": str(step.get("method") or "GET").upper(), "url": str(step["url"])})
        return {
            "service": cap.id,
            "name": cap.name,
            "trust": cap.trust,
            "risk": cap.risk,
            "runtime": cap.runtime,
            "hosts": cap.hosts,
            "methods": cap.methods,
            "secrets": cap.secrets,
            "side_effects": cap.side_effects,
            "urls": urls,
            "permission_hash": self.permission_hash(cap),
            "note": "确认后，代理将按以上范围访问你的账户并执行动作；可随时在授权中心撤销。",
        }
