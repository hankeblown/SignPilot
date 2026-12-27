"""密钥保险箱：Windows DPAPI 加密落盘；跨平台回退为口令派生加密；全程支持日志脱敏与环境变量注入。"""
import ctypes
import hashlib
import hmac
import json
import os
import re
import threading
import secrets as _secrets

from . import VAULT_PATH, ensure_dirs


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_ulong), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _dpapi(data: bytes, protect: bool) -> bytes:
    blob_in = _DATA_BLOB(len(data), ctypes.cast(ctypes.create_string_buffer(data), ctypes.POINTER(ctypes.c_byte)))
    blob_out = _DATA_BLOB()
    crypt32 = ctypes.windll.crypt32
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    entropy = ctypes.create_string_buffer(b"SignPilotVault.v1")
    eblob = _DATA_BLOB(len(entropy.raw), ctypes.cast(entropy, ctypes.POINTER(ctypes.c_byte)))
    ok = fn(ctypes.byref(blob_in), None, ctypes.byref(eblob), None, None, 0, ctypes.byref(blob_out))
    if not ok:
        raise OSError("DPAPI 加解密失败")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _stream_xor(data: bytes, key: bytes, nonce: bytes) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < len(data):
        block = hmac.new(key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        out.extend(block)
        counter += 1
    return bytes(a ^ b for a, b in zip(data, out))


class Vault:
    """本机加密密钥库；绝不通过 API 向外暴露明文值。"""

    def __init__(self, path: str = None):
        self.path = path or VAULT_PATH
        self._lock = threading.RLock()

    def _encrypt(self, plain: bytes) -> bytes:
        if os.name == "nt":
            return json.dumps({"scheme": "dpapi", "data": _dpapi(plain, True).hex()}).encode("utf-8")
        passphrase = os.environ.get("SIGNPILOT_VAULT_KEY") or "signpilot-local-default"
        nonce = _secrets.token_bytes(16)
        key = hashlib.pbkdf2_hmac("sha256", passphrase.encode(), nonce, 60000, dklen=32)
        cipher = _stream_xor(plain, key, nonce)
        mac = hmac.new(key, cipher, hashlib.sha256).digest()
        return json.dumps({"scheme": "hmac", "nonce": nonce.hex(), "data": (cipher + mac).hex()}).encode("utf-8")

    def _decrypt(self, raw: bytes) -> bytes:
        obj = json.loads(raw.decode("utf-8"))
        if obj.get("scheme") == "dpapi":
            return _dpapi(bytes.fromhex(obj["data"]), False)
        nonce = bytes.fromhex(obj["nonce"])
        passphrase = os.environ.get("SIGNPILOT_VAULT_KEY") or "signpilot-local-default"
        key = hashlib.pbkdf2_hmac("sha256", passphrase.encode(), nonce, 60000, dklen=32)
        blob = bytes.fromhex(obj["data"])
        cipher, mac = blob[:-32], blob[-32:]
        if not hmac.compare_digest(hmac.new(key, cipher, hashlib.sha256).digest(), mac):
            raise ValueError("保险箱校验失败（口令或密钥不匹配）")
        return _stream_xor(cipher, key, nonce)

    def _read_all(self) -> dict:
        if not os.path.isfile(self.path):
            return {}
        try:
            with open(self.path, "rb") as fh:
                return json.loads(self._decrypt(fh.read()).decode("utf-8"))
        except Exception:
            return {}

    def _write_all(self, data: dict):
        ensure_dirs()
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(self._encrypt(json.dumps(data, ensure_ascii=False).encode("utf-8")))
        os.replace(tmp, self.path)

    @staticmethod
    def _env_name(key: str) -> str:
        return "SIGNPILOT_SECRET_" + re.sub(r"[^A-Za-z0-9]", "_", key).upper()

    def get(self, key: str, default: str = "") -> str:
        env_val = os.environ.get(self._env_name(key))
        if env_val:
            return env_val
        with self._lock:
            return self._read_all().get(key, default)

    def set(self, key: str, value: str):
        if not key:
            raise ValueError("密钥名称不能为空")
        with self._lock:
            data = self._read_all()
            data[key] = value
            self._write_all(data)

    def set_many(self, mapping: dict):
        with self._lock:
            data = self._read_all()
            data.update(mapping)
            self._write_all(data)

    def delete(self, key: str):
        with self._lock:
            data = self._read_all()
            if key in data:
                del data[key]
                self._write_all(data)

    def has(self, key: str) -> bool:
        return bool(self.get(key, ""))

    def status(self) -> dict:
        """只返回 key -> 是否已配置，绝不返回明文。"""
        with self._lock:
            names = set(self._read_all().keys())
        for env in os.environ:
            if env.startswith("SIGNPILOT_SECRET_"):
                names.add(env[len("SIGNPILOT_SECRET_"):].lower())
        return {k: self.has(k) for k in sorted(names)}

    def secrets_for_redaction(self) -> list:
        with self._lock:
            vals = [str(v) for v in self._read_all().values() if v and len(str(v)) >= 4]
        return vals


_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]{8,}", re.I)
_TOKEN_JSON_RE = re.compile(r'("(?:access_?token|token|cookie|authorization|password|secret)"\s*:\s*")([^"]{4,})(")', re.I)
_SK_RE = re.compile(r"\bsk-[A-Za-z0-9]{12,}\b")


def redact(text, vault: Vault = None) -> str:
    if text is None:
        return ""
    s = str(text)
    if vault is not None:
        for val in vault.secrets_for_redaction():
            if val and val in s:
                s = s.replace(val, "***")
    s = _BEARER_RE.sub(r"\1***", s)
    s = _TOKEN_JSON_RE.sub(r"\1***\3", s)
    s = _SK_RE.sub("sk-***", s)
    return s
