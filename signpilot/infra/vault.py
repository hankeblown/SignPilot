"""加密保险箱：密钥永不出边界，能力只能读取自己声明过的 key；脱敏覆盖文件值与环境变量值。"""
import json
import os
import re
import secrets
import sys
import threading

from ..core.errors import VaultError, VaultPermissionError
from . import crypto

ENTROPY = b"SignPilotVault.v2"
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]{8,}", re.I)
_TOKEN_JSON_RE = re.compile(
    r'("(?:access_?token|token|cookie|authorization|password|secret)"\s*:\s*")([^"]{4,})(")', re.I
)
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{8,}\b")
_SK_RE = re.compile(r"\bsk-[A-Za-z0-9]{12,}\b")


def env_name(key: str) -> str:
    return "SIGNPILOT_SECRET_" + re.sub(r"[^A-Za-z0-9]", "_", key).upper()


class Vault:
    """本机加密密钥库。

    - Windows：DPAPI（绑定当前用户，文件拷走无法解密）。
    - 其他平台：优先环境变量 SIGNPILOT_VAULT_KEY，否则使用本机 0600 随机密钥文件。
    - 读取优先级：环境变量 SIGNPILOT_SECRET_<KEY> > 本地加密文件。
    """

    def __init__(self, path: str):
        self.path = str(path)
        self._lock = threading.RLock()
        self._cache = None
        self._cache_mtime = 0.0
        self._key_cache = None
        self._warned = False

    # ---------- 加解密 ----------
    def _fallback_passphrase(self) -> str:
        env = os.environ.get("SIGNPILOT_VAULT_KEY")
        if env:
            return env
        home = os.path.dirname(os.path.abspath(self.path))
        key_file = os.path.join(home, "vault.key")
        if os.path.isfile(key_file):
            try:
                with open(key_file, "rb") as fh:
                    return fh.read().decode("utf-8")
            except Exception as exc:
                raise VaultError(f"无法读取本机密钥文件：{exc}") from exc
        os.makedirs(home, exist_ok=True)
        passphrase = secrets.token_urlsafe(32)
        fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(passphrase)
        except Exception as exc:
            raise VaultError(f"无法写入本机密钥文件：{exc}") from exc
        if not self._warned:
            self._warned = True
            print(
                "[SignPilot] 提示：非 Windows 平台已生成本机密钥文件 vault.key（权限 0600）。"
                "如需更强保护，请设置环境变量 SIGNPILOT_VAULT_KEY。",
                file=sys.stderr,
            )
        return passphrase

    def _encrypt(self, plain: bytes) -> bytes:
        if os.name == "nt":
            return crypto.dpapi_protect(plain, ENTROPY)
        return crypto.encrypt_blob(plain, self._fallback_passphrase())

    def _decrypt(self, raw: bytes) -> bytes:
        if raw[:1] == b"{":  # 非 Windows 回退格式是 JSON
            return crypto.decrypt_blob(raw, self._fallback_passphrase())
        if os.name != "nt":
            raise VaultError("保险箱文件格式无法识别")
        return crypto.dpapi_unprotect(raw, ENTROPY)

    # ---------- 持久化 ----------
    def _read_all(self) -> dict:
        if not os.path.isfile(self.path):
            return {}
        mtime = os.path.getmtime(self.path)
        with self._lock:
            if self._cache is not None and mtime == self._cache_mtime:
                return self._cache
            with open(self.path, "rb") as fh:
                raw = fh.read()
            if not raw.strip():
                data = {}
            else:
                try:
                    plain = self._decrypt(raw)
                    data = json.loads(plain.decode("utf-8"))
                    if not isinstance(data, dict):
                        data = {}
                except VaultError:
                    raise
                except Exception as exc:
                    raise VaultError(f"保险箱读取失败：{exc}") from exc
            self._cache = data
            self._cache_mtime = mtime
            return data

    def _write_all(self, data: dict):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        blob = self._encrypt(json.dumps(data, ensure_ascii=False).encode("utf-8"))
        tmp = self.path + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(blob)
        os.replace(tmp, self.path)
        self._cache = dict(data)
        self._cache_mtime = os.path.getmtime(self.path)

    # ---------- 对外 API ----------
    def get(self, key: str, default: str = "") -> str:
        env_val = os.environ.get(env_name(key))
        if env_val:
            return env_val
        with self._lock:
            return self._read_all().get(key, default)

    def get_for(self, cap, key: str) -> str:
        """能力只能读取自己在 permissions.secrets 中声明过的 key。"""
        allowed = getattr(cap, "secrets", []) or []
        if key not in allowed:
            raise VaultPermissionError(f"能力 {getattr(cap, 'id', '?')} 未声明密钥 {key}，已拒绝读取")
        return self.get(key, "")

    def has(self, key: str) -> bool:
        return bool(self.get(key, ""))

    def set(self, key: str, value: str):
        if not key:
            raise ValueError("密钥名称不能为空")
        with self._lock:
            data = dict(self._read_all())
            data[key] = value
            self._write_all(data)

    def set_many(self, mapping: dict):
        if not mapping:
            return
        with self._lock:
            data = dict(self._read_all())
            data.update(mapping)
            self._write_all(data)

    def delete(self, key: str) -> bool:
        with self._lock:
            data = dict(self._read_all())
            if key not in data:
                return False
            del data[key]
            self._write_all(data)
            return True

    def status(self) -> dict:
        """只返回 key -> 是否已配置，绝不返回明文。"""
        with self._lock:
            names = set(self._read_all().keys())
        for env in os.environ:
            if env.startswith("SIGNPILOT_SECRET_"):
                names.add(env[len("SIGNPILOT_SECRET_"):].lower())
        return {k: self.has(k) for k in sorted(names)}

    def secret_values(self) -> list:
        """用于脱敏的全部敏感值：本地保险箱 + 环境变量注入的密钥。"""
        vals = []
        try:
            with self._lock:
                vals.extend(str(v) for v in self._read_all().values() if v and len(str(v)) >= 4)
        except VaultError:
            pass
        for k, v in os.environ.items():
            if k.startswith("SIGNPILOT_SECRET_") and v and len(v) >= 4:
                vals.append(v)
        hook = os.environ.get("SIGNPILOT_WEBHOOK")
        if hook and len(hook) >= 4:
            vals.append(hook)
        # 长值优先替换，避免短值破坏长值
        return sorted(set(vals), key=len, reverse=True)


def redact(text, vault: Vault = None) -> str:
    """全链路脱敏：保险箱值 + 环境变量密钥 + 常见凭据模式。"""
    if text is None:
        return ""
    s = str(text)
    if vault is not None:
        for val in vault.secret_values():
            if val and val in s:
                s = s.replace(val, "***")
    s = _BEARER_RE.sub(r"\1***", s)
    s = _TOKEN_JSON_RE.sub(r"\1***\3", s)
    s = _JWT_RE.sub("***", s)
    s = _SK_RE.sub("sk-***", s)
    return s
