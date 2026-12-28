"""P0-05 DNS 解析后 SSRF 校验：解析到本地/内网拒绝、解析失败 fail-closed、混合解析、DNS rebinding 对端复核。"""
import os
import socket
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import MockHttpServer, RuntimeCase  # noqa: E402

from signpilot.core.errors import HttpError  # noqa: E402
from signpilot.core.manifest import Capability  # noqa: E402
from signpilot.core.policy import PolicyEngine, check_resolved_ips, resolve_host_ips  # noqa: E402
from signpilot.infra.http_client import HttpClient  # noqa: E402


class FakeResolver:
    def __init__(self, mapping):
        self.mapping = {k.lower(): v for k, v in mapping.items()}
        self.calls = []

    def __call__(self, host, port, *args, **kwargs):
        h = (host or "").lower()
        self.calls.append((h, port))
        if h not in self.mapping:
            raise socket.gaierror(f"fake nxdomain: {h}")
        val = self.mapping[h]
        if isinstance(val, Exception):
            raise val
        return list(val)


MAPPING = {
    "evil.example.com": ["127.0.0.1"],
    "intranet.example.com": ["10.0.0.5"],
    "meta.example.com": ["169.254.169.254"],
    "v6.example.com": ["::1"],
    "public.example.com": ["93.184.216.34"],
    "mixed.example.com": ["93.184.216.34", "127.0.0.1"],
    "nxdomain.example.com": socket.gaierror("nxdomain"),
}


def _cap(host, allow_local=False, methods=("GET",), risk="low"):
    return Capability({
        "schema": "signpilot.capability/v1", "id": "ssrf_cap", "name": "SSRF",
        "runtime": "http", "trust": "local", "risk": risk, "enabled": True,
        "permissions": {"network": {"hosts": [host], "methods": list(methods), "allow_local": allow_local},
                        "secrets": [], "side_effects": ["claim"]},
        "request": {"method": "GET", "url": f"https://{host}/"},
        "assert": {"success": {"http_in": [200]}},
    })


class TestDnsSsrfPolicy(unittest.TestCase):
    def setUp(self):
        self.resolver = FakeResolver(MAPPING)
        self.policy = PolicyEngine(None, resolver=self.resolver)

    def test_resolve_and_check_ips(self):
        self.assertEqual(resolve_host_ips("public.example.com", 443, resolver=self.resolver), ["93.184.216.34"])
        ok, reason = check_resolved_ips(["93.184.216.34"], "public.example.com", False)
        self.assertTrue(ok, reason)
        for ips in (["127.0.0.1"], ["10.0.0.5"], ["169.254.169.254"], ["::1"],
                    ["93.184.216.34", "127.0.0.1"]):
            ok, reason = check_resolved_ips(ips, "evil.example.com", False)
            self.assertFalse(ok, ips)
            self.assertIn("SSRF", reason)
        ok, reason = check_resolved_ips([], "evil.example.com", False)
        self.assertFalse(ok)
        self.assertIn("DNS", reason)

    def test_policy_check_url_resolve_rejects_private_and_fails_closed(self):
        for host in ("evil.example.com", "intranet.example.com", "meta.example.com", "v6.example.com", "mixed.example.com"):
            ok, reason = self.policy.check_url(_cap(host), f"https://{host}/x", "GET", resolve=True)
            self.assertFalse(ok, host)
            self.assertIn("SSRF", reason)
        ok, reason = self.policy.check_url(_cap("public.example.com"), "https://public.example.com/x", "GET", resolve=True)
        self.assertTrue(ok, reason)
        ok, reason = self.policy.check_url(_cap("nxdomain.example.com"), "https://nxdomain.example.com/x", "GET", resolve=True)
        self.assertFalse(ok)
        self.assertIn("DNS", reason)

    def test_policy_literal_obfuscated_still_blocked_without_dns(self):
        cap = _cap("example.com")
        before = len(self.resolver.calls)
        for host in ("2130706433", "0x7f000001", "0177.0.0.1", "127.1", "127.0.0.1", "localhost"):
            ok, reason = self.policy.check_url(cap, f"http://{host}/", "GET", resolve=True)
            self.assertFalse(ok, host)
            self.assertIn("SSRF", reason)
        self.assertEqual(len(self.resolver.calls), before)


class TestDnsSsrfHttpClient(RuntimeCase):
    def test_httpclient_rejects_hosts_resolving_local(self):
        http = HttpClient(resolver=FakeResolver(MAPPING))
        for host in ("evil.example.com", "intranet.example.com", "meta.example.com", "v6.example.com",
                     "mixed.example.com", "nxdomain.example.com", "does-not-exist.example.com"):
            with self.assertRaises(HttpError) as ctx:
                http.request("GET", f"https://{host}/x", timeout=2)
            msg = str(ctx.exception)
            self.assertTrue(("SSRF" in msg) or ("DNS" in msg), msg)

    def test_allow_local_explicitly_allows_loopback(self):
        srv = MockHttpServer()
        try:
            http = HttpClient(resolver=FakeResolver({"localhost": ["127.0.0.1"]}))
            r = http.request("GET", f"http://localhost:{srv.port}/json", timeout=5, allow_local=True)
            self.assertEqual(r.status, 200)
            self.assertEqual(r.data["code"], 0)
            # 默认 allow_local=False 时同样拒绝
            with self.assertRaises(HttpError):
                http.request("GET", f"http://localhost:{srv.port}/json", timeout=5)
        finally:
            srv.stop()

    def test_dns_rebinding_peer_mismatch_rejected(self):
        srv = MockHttpServer()
        try:
            # 解析结果声称是公网 IP，但 localhost 实际连接到 127.0.0.1：连接后 getpeername 复核必须拒绝
            resolver = FakeResolver({"localhost": ["93.184.216.34"]})
            http = HttpClient(resolver=resolver)
            with self.assertRaises(HttpError) as ctx:
                http.request("GET", f"http://localhost:{srv.port}/json", timeout=5)
            msg = str(ctx.exception)
            self.assertIn("SSRF", msg)
        finally:
            srv.stop()


if __name__ == "__main__":
    unittest.main()
