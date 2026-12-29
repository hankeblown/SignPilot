"""纯标准库 Chrome DevTools Protocol 客户端（自带 RFC6455 WebSocket 实现，无需第三方 websockets 库）。"""
import base64
import json
import os
import socket
import struct
import urllib.parse
import urllib.request

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http_json(port: int, path: str, method: str = "GET", timeout: float = 5):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method)
    with _OPENER.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def find_page_ws(port: int, host_substr: str = "") -> str:
    tabs = http_json(port, "/json/list")
    for t in tabs:
        if t.get("type") != "page":
            continue
        u = t.get("url") or ""
        if u.startswith(("devtools://", "chrome://", "edge://")):
            continue
        if not host_substr or host_substr.lower() in u.lower():
            return t["webSocketDebuggerUrl"]
    return ""


class MiniWebSocket:
    def __init__(self, ws_url: str, timeout: float = 15):
        u = urllib.parse.urlparse(ws_url)
        self.host = u.hostname
        self.port = u.port or 80
        self.path = (u.path or "/") + (("?" + u.query) if u.query else "")
        self.sock = socket.create_connection((self.host, self.port), timeout=timeout)
        self.sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET {self.path} HTTP/1.1\r\n"
               f"Host: {self.host}:{self.port}\r\n"
               "Upgrade: websocket\r\n"
               "Connection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\n"
               "Sec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("WebSocket 握手被关闭")
            buf += chunk
        header, rest = buf.split(b"\r\n\r\n", 1)
        if b" 101" not in header.split(b"\r\n")[0]:
            raise ConnectionError(f"WebSocket 握手失败：{header.splitlines()[0]!r}")
        self._rx = bytearray(rest)
        self._id = 0

    def _recv_exact(self, n: int) -> bytes:
        while len(self._rx) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("WebSocket 连接断开")
            self._rx.extend(chunk)
        out = bytes(self._rx[:n])
        del self._rx[:n]
        return out

    def send_text(self, text: str):
        data = text.encode("utf-8")
        n = len(data)
        header = bytearray([0x81])
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", n))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", n))
        mask = os.urandom(4)
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self.sock.sendall(bytes(header) + masked)

    def recv_text(self) -> str:
        chunks = []
        while True:
            b1, b2 = self._recv_exact(2)
            fin = (b1 & 0x80) != 0
            opcode = b1 & 0x0F
            masked = (b2 & 0x80) != 0
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._recv_exact(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else None
            payload = self._recv_exact(n) if n else b""
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x8:  # close
                raise ConnectionError("WebSocket 收到关闭帧")
            if opcode == 0x9:  # ping -> pong（空载荷响应即可）
                self.sock.sendall(b"\x8a\x80\x00\x00\x00\x00")
                continue
            if opcode in (0x1, 0x0):
                chunks.append(payload)
            if fin and chunks:
                return b"".join(chunks).decode("utf-8", "replace")

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


class CdpSession:
    def __init__(self, ws_url: str, timeout: float = 15):
        self.ws = MiniWebSocket(ws_url, timeout=timeout)
        self._id = 0

    def call(self, method: str, params: dict = None) -> dict:
        self._id += 1
        mid = self._id
        self.ws.send_text(json.dumps({"id": mid, "method": method, "params": params or {}}))
        for _ in range(200):
            msg = json.loads(self.ws.recv_text())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(str(msg["error"])[:160])
                return msg.get("result", {})
        raise TimeoutError(f"CDP {method} 未收到响应")

    def close(self):
        self.ws.close()
