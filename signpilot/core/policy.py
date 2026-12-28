"""策略引擎：域名/方法白名单、SSRF 防护、密钥 ACL、runtime 约束与确认策略。"""
import ipaddress
from typing import Tuple
from urllib.parse import urlparse

from .manifest import Capability

LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def is_private_ip(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return bool(
        ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified or ip.is_multicast
    )


class PolicyEngine:
    def __init__(self, settings):
        self.settings = settings

    # ---------- runtime 约束 ----------
    def check_capability(self, cap: Capability, runner: str = "local") -> Tuple[bool, str]:
        if cap.runtime == "http":
            return True, ""
        if cap.runtime == "python" and cap.trust == "builtin":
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
    def check_url(self, cap: Capability, url: str, method: str = "GET") -> Tuple[bool, str]:
        method = (method or "GET").upper()
        p = urlparse(url or "")
        scheme = (p.scheme or "").lower()
        host = (p.hostname or "").lower()
        if scheme not in ("http", "https"):
            return False, "仅允许 http/https 协议"
        if not host:
            return False, "URL 缺少主机名"

        local_like = host in LOCAL_HOSTS or is_private_ip(host)
        if local_like:
            if not cap.allow_local:
                return False, f"目标主机 {host} 属于本地/内网地址，已拦截（SSRF 防护）"
            if scheme == "http" and host not in LOCAL_HOSTS:
                # 内网 IP 也允许 http（自托管场景），但必须显式 allow_local
                pass
        else:
            if scheme != "https":
                return False, "生产请求必须使用 HTTPS"
            # 粗粒度拦截十进制/八进制混淆形式的本地地址
            if host.endswith(".localhost") or host.startswith("127."):
                return False, f"目标主机 {host} 属于本地地址，已拦截（SSRF 防护）"

        if host not in cap.hosts:
            return False, f"目标主机 {host} 不在能力声明的 hosts 白名单中"
        if method not in cap.methods:
            return False, f"请求方法 {method} 不在能力声明的方法白名单中"
        return True, ""

    # ---------- 密钥 ACL ----------
    def check_secret_key(self, cap: Capability, key: str) -> Tuple[bool, str]:
        if key not in cap.secrets:
            return False, f"能力 {cap.id} 未在 permissions.secrets 中声明密钥 {key}"
        return True, ""

    # ---------- 确认策略 ----------
    def needs_confirmation(self, cap: Capability, consent_granted: bool) -> bool:
        if cap.risk == "high":
            return True
        if cap.runtime == "python" and cap.trust == "builtin":
            return False  # 本机内置适配器只读本机登录态，无需额外授权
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
            "note": "确认后，代理将按以上范围访问你的账户并执行动作；可随时在授权中心撤销。",
        }
