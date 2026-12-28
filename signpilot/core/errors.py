"""领域错误类型。"""


class SignPilotError(Exception):
    """所有领域错误的基类。"""


class ManifestError(SignPilotError):
    """能力 manifest 校验失败。"""


class PolicyError(SignPilotError):
    """策略拒绝（域名、密钥、runtime、SSRF 等）。"""


class VaultError(SignPilotError):
    """保险箱读写或解密失败。"""


class VaultPermissionError(PolicyError):
    """能力引用了未声明的密钥。"""


class HttpError(SignPilotError):
    """网络请求失败。"""
