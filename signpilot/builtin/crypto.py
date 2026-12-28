# -*- coding: utf-8 -*-
"""纯标准库加解密工具：AES-128/256、CBC、GCM、Windows DPAPI。

仅用于读取本机当前用户已登录客户端的会话凭据，令牌不落地、不打印。
"""

import base64
import ctypes
import hashlib
import hmac
import os
from ..core.wincompat import wintypes

_RCON = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36]


def _gmul(a, b):
    p = 0
    for _ in range(8):
        if b & 1:
            p ^= a
        hi = a & 0x80
        a = (a << 1) & 0xFF
        if hi:
            a ^= 0x1B
        b >>= 1
    return p & 0xFF


def _build_sbox():
    out = []
    for i in range(256):
        inv = 0
        if i:
            for x in range(1, 256):
                if _gmul(i, x) == 1:
                    inv = x
                    break
        s = inv
        for k in (1, 2, 3, 4):
            s ^= ((inv << k) | (inv >> (8 - k))) & 0xFF
        out.append(s ^ 0x63)
    return out


_SBOX = _build_sbox()
_INV_SBOX = [0] * 256
for _i, _v in enumerate(_SBOX):
    _INV_SBOX[_v] = _i


def _expand_key(key):
    """AES-128 / AES-256 密钥扩展，返回 (Nr+1) 个 16 字节轮密钥。"""
    nk = len(key) // 4
    if nk not in (4, 8):
        raise ValueError("仅支持 AES-128 / AES-256")
    nr = nk + 6
    w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    for i in range(nk, 4 * (nr + 1)):
        t = list(w[i - 1])
        if i % nk == 0:
            t = t[1:] + t[:1]
            t = [_SBOX[b] for b in t]
            t[0] ^= _RCON[i // nk - 1]
        elif nk > 6 and i % nk == 4:
            t = [_SBOX[b] for b in t]
        w.append([w[i - nk][j] ^ t[j] for j in range(4)])
    return [[w[r * 4 + c][k] for c in range(4) for k in range(4)] for r in range(nr + 1)]


def _xtimes(a, n):
    r = 0
    for _ in range(8):
        if n & 1:
            r ^= a
        hi = a & 0x80
        a = (a << 1) & 0xFF
        if hi:
            a ^= 0x1B
        n >>= 1
    return r & 0xFF


def _encrypt_block(block, rks):
    nr = len(rks) - 1
    state = [block[i] ^ rks[0][i] for i in range(16)]

    def sub_shift(s):
        out = [0] * 16
        for c in range(4):
            for r in range(4):
                out[r + 4 * c] = _SBOX[s[r + 4 * ((c + r) % 4)]]
        return out

    def mix_col(s):
        out = [0] * 16
        for c in range(4):
            a = s[4 * c:4 * c + 4]
            out[4 * c + 0] = _gmul(a[0], 2) ^ _gmul(a[1], 3) ^ a[2] ^ a[3]
            out[4 * c + 1] = a[0] ^ _gmul(a[1], 2) ^ _gmul(a[2], 3) ^ a[3]
            out[4 * c + 2] = a[0] ^ a[1] ^ _gmul(a[2], 2) ^ _gmul(a[3], 3)
            out[4 * c + 3] = _gmul(a[0], 3) ^ a[1] ^ a[2] ^ _gmul(a[3], 2)
        return out

    for rnd in range(1, nr):
        state = sub_shift(state)
        state = mix_col(state)
        state = [state[i] ^ rks[rnd][i] for i in range(16)]
    state = sub_shift(state)
    return bytes(state[i] ^ rks[nr][i] for i in range(16))


def _decrypt_block(block, rks):
    nr = len(rks) - 1
    state = [block[i] ^ rks[nr][i] for i in range(16)]

    def inv_sub_shift(s):
        out = [0] * 16
        for c in range(4):
            for r in range(4):
                out[r + 4 * ((c + r) % 4)] = _INV_SBOX[s[r + 4 * c]]
        return out

    def inv_mix_col(s):
        out = [0] * 16
        for c in range(4):
            a = s[4 * c:4 * c + 4]
            out[4 * c + 0] = _xtimes(a[0], 14) ^ _xtimes(a[1], 11) ^ _xtimes(a[2], 13) ^ _xtimes(a[3], 9)
            out[4 * c + 1] = _xtimes(a[0], 9) ^ _xtimes(a[1], 14) ^ _xtimes(a[2], 11) ^ _xtimes(a[3], 13)
            out[4 * c + 2] = _xtimes(a[0], 13) ^ _xtimes(a[1], 9) ^ _xtimes(a[2], 14) ^ _xtimes(a[3], 11)
            out[4 * c + 3] = _xtimes(a[0], 11) ^ _xtimes(a[1], 13) ^ _xtimes(a[2], 9) ^ _xtimes(a[3], 14)
        return out

    for rnd in range(nr - 1, 0, -1):
        state = inv_sub_shift(state)
        state = [state[i] ^ rks[rnd][i] for i in range(16)]
        state = inv_mix_col(state)
    state = inv_sub_shift(state)
    return bytes(state[i] ^ rks[0][i] for i in range(16))


def aes_cbc_decrypt(data, key, iv, strict_padding=True):
    """AES-CBC 解密。strict_padding=False 时返回原始明文（Trae 自行做 SHA512 校验）。"""
    if len(key) not in (16, 32) or len(iv) != 16:
        raise ValueError("AES key/iv 长度错误")
    if not data or len(data) % 16:
        raise ValueError("密文长度非 16 字节对齐")
    rks = _expand_key(key)
    out = bytearray()
    prev = iv
    for off in range(0, len(data), 16):
        blk = data[off:off + 16]
        dec = _decrypt_block(blk, rks)
        out.extend(a ^ b for a, b in zip(dec, prev))
        prev = blk
    if not strict_padding:
        return bytes(out)
    pad = out[-1]
    if pad < 1 or pad > 16 or bytes(out[-pad:]) != bytes([pad] * pad):
        raise ValueError("PKCS7 padding 校验失败")
    return bytes(out[:-pad])


def _gf128_mul(x, y):
    z, v = 0, y
    for i in range(127, -1, -1):
        if (x >> i) & 1:
            z ^= v
        v = (v >> 1) ^ 0xE1000000000000000000000000000000 if (v & 1) else (v >> 1)
    return z


def aes_gcm_decrypt(key, nonce, sealed, aad=b""):
    """AES-GCM 解密（key 16/32 字节，nonce 12 字节），严格校验 tag。"""
    if len(key) not in (16, 32) or len(nonce) != 12 or len(sealed) < 16:
        raise ValueError("GCM 参数不合法")
    ct, tag = sealed[:-16], sealed[-16:]
    rks = _expand_key(key)
    j0 = nonce + b"\x00\x00\x00\x01"
    high = int.from_bytes(j0, "big") & ~0xFFFFFFFF
    low = (int.from_bytes(j0[-4:], "big") + 1) & 0xFFFFFFFF
    out = bytearray()
    for off in range(0, len(ct), 16):
        ctr = (high | low).to_bytes(16, "big")
        ks = _encrypt_block(ctr, rks)
        chunk = ct[off:off + 16]
        out.extend(a ^ b for a, b in zip(chunk, ks))
        low = (low + 1) & 0xFFFFFFFF
    h = int.from_bytes(_encrypt_block(b"\x00" * 16, rks), "big")
    y = 0
    for off in range(0, len(aad), 16):
        blk = aad[off:off + 16].ljust(16, b"\x00")
        y = _gf128_mul(y ^ int.from_bytes(blk, "big"), h)
    for off in range(0, len(ct), 16):
        blk = ct[off:off + 16].ljust(16, b"\x00")
        y = _gf128_mul(y ^ int.from_bytes(blk, "big"), h)
    lens = (len(aad) * 8) << 64 | (len(ct) * 8)
    y = _gf128_mul(y ^ lens, h)
    expect = bytes(a ^ b for a, b in zip(y.to_bytes(16, "big"), _encrypt_block(j0, rks)))
    if not hmac.compare_digest(expect, tag):
        raise ValueError("GCM 认证失败")
    return bytes(out)


class _DPAPI_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _dpapi_call(data: bytes, protect: bool, entropy: bytes = None) -> bytes:
    if os.name != "nt":
        raise OSError("DPAPI 仅支持 Windows")
    fun = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    # 每次调用现设 argtypes，防止其他模块改写同一函数指针对象导致冲突
    fun.argtypes = [ctypes.POINTER(_DPAPI_BLOB), wintypes.LPCWSTR, ctypes.POINTER(_DPAPI_BLOB),
                    ctypes.c_void_p, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(_DPAPI_BLOB)]
    fun.restype = wintypes.BOOL
    buf = (ctypes.c_byte * len(data)).from_buffer_copy(data)
    in_blob = _DPAPI_BLOB(len(data), buf)
    out_blob = _DPAPI_BLOB()
    eb = None
    p_eb = None
    if entropy is not None:
        ebuf = (ctypes.c_byte * len(entropy)).from_buffer_copy(entropy)
        eb = _DPAPI_BLOB(len(entropy), ebuf)
        p_eb = ctypes.byref(eb)
    if not fun(ctypes.byref(in_blob), None, p_eb, None, None, 0, ctypes.byref(out_blob)):
        raise OSError("DPAPI 加解密失败")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out_blob.pbData)


def dpapi_protect(data):
    """DPAPI 加密（当前用户）。"""
    return _dpapi_call(data, True, None)


def dpapi_unprotect(data):
    """调用当前用户 Windows DPAPI CryptUnprotectData。"""
    return _dpapi_call(data, False, None)


def chromium_v10_decrypt(blob, key):
    """Chromium/Electron os_crypt v10 载荷解密。"""
    if blob[:3] != b"v10":
        raise ValueError("不是 v10 格式的凭据文件")
    return aes_gcm_decrypt(key, blob[3:15], blob[15:])


def read_chromium_key(app_dir):
    """从同目录 Local State 的 os_crypt.encrypted_key 解出 32 字节 AES 密钥。"""
    import json
    with open(os.path.join(app_dir, "Local State"), encoding="utf-8") as fh:
        state = json.load(fh)
    ek = base64.b64decode((state.get("os_crypt") or {}).get("encrypted_key") or "")
    if ek[:5] != b"DPAPI":
        raise ValueError("os_crypt.encrypted_key 格式异常")
    return dpapi_unprotect(ek[5:])
