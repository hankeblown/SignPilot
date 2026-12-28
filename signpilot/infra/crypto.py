"""跨平台凭据保护：Windows DPAPI；其他平台使用 PBKDF2 / HMAC-SHA256 加密流 + 完整性校验。"""
import ctypes
import hashlib
import hmac
import json
import os
import secrets
from ..core.errors import VaultError
from ..core.wincompat import wintypes


class _BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _dpapi(data: bytes, protect: bool, entropy: bytes) -> bytes:
    if os.name != "nt":
        raise VaultError("DPAPI 仅支持 Windows")
    crypt32 = ctypes.windll.crypt32
    fun = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    fun.argtypes = [
        ctypes.POINTER(_BLOB), wintypes.LPCWSTR, ctypes.POINTER(_BLOB),
        ctypes.c_void_p, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(_BLOB),
    ]
    fun.restype = wintypes.BOOL
    buf = (ctypes.c_byte * max(1, len(data))).from_buffer_copy(data or b"\x00")
    in_blob = _BLOB(len(data), buf)
    ebuf = (ctypes.c_byte * max(1, len(entropy))).from_buffer_copy(entropy or b"\x00")
    eblob = _BLOB(len(entropy), ebuf)
    out_blob = _BLOB()
    ok = fun(ctypes.byref(in_blob), None, ctypes.byref(eblob), None, None, 0, ctypes.byref(out_blob))
    if not ok:
        raise VaultError("DPAPI 加解密失败")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out_blob.pbData)


def dpapi_protect(data: bytes, entropy: bytes = b"SignPilotVault.v2") -> bytes:
    return _dpapi(data, True, entropy)


def dpapi_unprotect(data: bytes, entropy: bytes = b"SignPilotVault.v2") -> bytes:
    return _dpapi(data, False, entropy)


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        out.extend(hmac.new(key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest())
        counter += 1
    return bytes(out[:length])


def encrypt_blob(plain: bytes, passphrase: str) -> bytes:
    """口令派生加密（Encrypt-then-MAC），仅用于非 Windows 回退。"""
    nonce = secrets.token_bytes(16)
    enc_key = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), nonce, 120_000, dklen=32)
    mac_key = hmac.new(enc_key, b"mac", hashlib.sha256).digest()
    stream = _keystream(enc_key, nonce, len(plain))
    cipher = bytes(a ^ b for a, b in zip(plain, stream))
    mac = hmac.new(mac_key, nonce + cipher, hashlib.sha256).hexdigest()
    return json.dumps({
        "scheme": "hmac-sha256",
        "nonce": nonce.hex(),
        "data": cipher.hex(),
        "mac": mac,
    }).encode("utf-8")


def decrypt_blob(blob: bytes, passphrase: str) -> bytes:
    try:
        obj = json.loads(blob.decode("utf-8"))
    except Exception as exc:
        raise VaultError(f"保险箱格式损坏：{exc}") from exc
    if obj.get("scheme") != "hmac-sha256":
        raise VaultError("不支持的保险箱加密方案")
    try:
        nonce = bytes.fromhex(obj["nonce"])
        cipher = bytes.fromhex(obj["data"])
        mac = obj["mac"]
    except Exception as exc:
        raise VaultError(f"保险箱字段缺失：{exc}") from exc
    enc_key = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), nonce, 120_000, dklen=32)
    mac_key = hmac.new(enc_key, b"mac", hashlib.sha256).digest()
    expected = hmac.new(mac_key, nonce + cipher, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, mac):
        raise VaultError("保险箱完整性校验失败（口令不匹配或文件被篡改）")
    stream = _keystream(enc_key, nonce, len(cipher))
    return bytes(a ^ b for a, b in zip(cipher, stream))
