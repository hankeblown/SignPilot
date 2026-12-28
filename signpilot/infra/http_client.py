"""HTTP 客户端：禁用重定向、DNS 解析后 SSRF 校验、对端 IP 复核、charset 识别、重试与响应大小上限。"""
import http.client
import json
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from ..core.errors import HttpError
from ..core.policy import check_resolved_ips, resolve_host_ips

MAX_BYTES = 2 * 1024 * 1024
RETRY_STATUS = (429, 500, 502, 503, 504)
_CHARSET_RE = re.compile(r"charset=([\w\-]+)", re.I)
_META_CHARSET_RE = re.compile(rb'<meta[^>]+charset=["\']?([\w\-]+)', re.I)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass
class Response:
    status: int
    headers: Dict[str, str] = field(default_factory=dict)
    text: str = ""
    data: Any = None
    url: str = ""

    def header(self, name: str, default: str = "") -> str:
        for k, v in self.headers.items():
            if k.lower() == name.lower():
                return v
        return default


def _decode_body(raw: bytes, content_type: str) -> str:
    charset = ""
    m = _CHARSET_RE.search(content_type or "")
    if m:
        charset = m.group(1)
    if not charset:
        m2 = _META_CHARSET_RE.search(raw[:4096])
        if m2:
            charset = m2.group(1).decode("ascii", "ignore")
    candidates = [charset] if charset else []
    candidates += ["utf-8", "gb18030"]
    for enc in candidates:
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "replace")


def _is_local(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host in ("127.0.0.1", "localhost", "::1")


class _PeerCheckedHTTPConnection(http.client.HTTPConnection):
    _sp_validator = None

    def connect(self):
        super().connect()
        _check_peer(self)


class _PeerCheckedHTTPSConnection(http.client.HTTPSConnection):
    _sp_validator = None

    def connect(self):
        super().connect()
        _check_peer(self)


def _check_peer(conn):
    validator = getattr(type(conn), "_sp_validator", None)
    if validator is None:
        return
    try:
        peer = conn.sock.getpeername()[0]
    except Exception:
        peer = ""
    ok, reason = validator(str(peer))
    if not ok:
        try:
            conn.close()
        except Exception:
            pass
        raise HttpError(reason)


class HttpClient:
    def __init__(self, max_bytes: int = MAX_BYTES, resolver=None):
        self.max_bytes = max_bytes
        self.resolver = resolver

    @staticmethod
    def _is_local(url: str) -> bool:
        return _is_local(url)

    def _resolve_and_validate(self, url: str, allow_local: bool):
        """urlopen 前解析 DNS 并校验全部 IP；解析失败或命中本地/内网一律 fail-closed。"""
        p = urllib.parse.urlparse(url)
        host = (p.hostname or "").strip().lower()
        if not host:
            raise HttpError("URL 缺少主机名")
        port = p.port or (443 if (p.scheme or "").lower() == "https" else 80)
        try:
            ips = resolve_host_ips(host, port, resolver=self.resolver)
        except Exception:
            raise HttpError(f"DNS 解析失败，已拒绝请求（{host}）")
        ok, reason = check_resolved_ips(ips, host, allow_local)
        if not ok:
            raise HttpError(reason)
        return host, ips

    def _build_opener(self, url: str, host: str, ips: list, allow_local: bool):
        allowed = set(ips)

        def validator(peer: str):
            ok, reason = check_resolved_ips([peer], host, allow_local)
            if not ok:
                return False, reason
            if peer not in allowed:
                return False, f"连接对端地址 {peer} 与 DNS 解析结果不一致，已拦截（DNS rebinding 防护）"
            return True, ""

        class Conn(_PeerCheckedHTTPConnection):
            _sp_validator = validator

        class SConn(_PeerCheckedHTTPSConnection):
            _sp_validator = validator

        class H(urllib.request.HTTPHandler):
            def http_open(self, req):
                return self.do_open(Conn, req)

        class HS(urllib.request.HTTPSHandler):
            def https_open(self, req):
                return self.do_open(SConn, req, context=self._context, check_hostname=self._check_hostname)

        handlers = [H(), HS(), _NoRedirect()]
        handlers.append(urllib.request.ProxyHandler({}) if _is_local(url) else urllib.request.ProxyHandler())
        return urllib.request.build_opener(*handlers)

    def request(
        self,
        method: str,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        json_body: Any = None,
        body: Optional[str] = None,
        timeout: float = 15.0,
        retries: int = 0,
        backoff: float = 0.3,
        allow_local: bool = False,
    ) -> Response:
        method = (method or "GET").upper()
        hdrs = {str(k): str(v) for k, v in (headers or {}).items() if v is not None}
        data = None
        if json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            if not any(k.lower() == "content-type" for k in hdrs):
                hdrs["Content-Type"] = "application/json"
        elif body is not None:
            data = body.encode("utf-8") if isinstance(body, str) else body
        elif method in ("POST", "PUT", "PATCH"):
            data = b""

        attempt = 0
        while True:
            host, ips = self._resolve_and_validate(url, allow_local)
            opener = self._build_opener(url, host, ips, allow_local)
            try:
                req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
                try:
                    with opener.open(req, timeout=timeout) as resp:
                        status = getattr(resp, "status", 200)
                        raw = resp.read(self.max_bytes)
                        resp_headers = dict(resp.headers.items())
                        final_url = resp.geturl()
                except urllib.error.HTTPError as exc:
                    with exc:
                        status = exc.code
                        try:
                            raw = exc.read(self.max_bytes) if exc.fp else b""
                        except Exception:
                            raw = b""
                        resp_headers = dict(exc.headers.items()) if exc.headers else {}
                        final_url = url
                if status in RETRY_STATUS and attempt < retries:
                    delay = backoff * (2 ** attempt) + random.uniform(0, 0.05)
                    ra = ""
                    for k, v in resp_headers.items():
                        if k.lower() == "retry-after":
                            ra = str(v)
                    if ra.isdigit():
                        delay = min(float(ra), 3.0)
                    time.sleep(delay)
                    attempt += 1
                    continue
                text = _decode_body(raw, resp_headers.get("Content-Type", ""))
                parsed = None
                stripped = text.lstrip()
                if stripped.startswith("{") or stripped.startswith("["):
                    try:
                        parsed = json.loads(stripped)
                    except Exception:
                        parsed = None
                return Response(status=status, headers=resp_headers, text=text, data=parsed, url=final_url)
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
                if attempt < retries:
                    time.sleep(backoff * (2 ** attempt) + random.uniform(0, 0.05))
                    attempt += 1
                    continue
                raise HttpError(f"网络请求失败：{exc}") from exc
