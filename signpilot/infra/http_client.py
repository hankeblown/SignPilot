"""HTTP 客户端：禁用重定向、charset 识别、429/5xx 指数退避重试、响应大小上限。"""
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


class HttpClient:
    def __init__(self, max_bytes: int = MAX_BYTES):
        self.max_bytes = max_bytes
        self._no_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        self._default = urllib.request.build_opener(_NoRedirect())

    def _opener(self, url: str):
        return self._no_proxy if _is_local(url) else self._default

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
            try:
                req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
                try:
                    resp = self._opener(url).open(req, timeout=timeout)
                    status = getattr(resp, "status", 200)
                    raw = resp.read(self.max_bytes)
                    resp_headers = dict(resp.headers.items())
                    final_url = resp.geturl()
                    resp.close()
                except urllib.error.HTTPError as exc:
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
