"""云端账本同步：从 GitHub Raw URL / 本地路径拉取 cloud-ledger/latest.json 并幂等合并。

安全：只有通过 HMAC 验签（cloud.ledger_key）的账本才按可信导入；
未验签或验签失败的账本会降级导入（verified=False、amount_real=0，仅作参考）。
"""
import json
import os

from ..infra.http_client import HttpClient


def fetch_ledger_payload(url: str, http: HttpClient = None, timeout: float = 15.0, allow_local: bool = False):
    url = (url or "").strip()
    if not url:
        raise ValueError("未配置云端账本地址")
    if url.startswith(("http://", "https://")):
        h = http or HttpClient()
        r = h.request("GET", url, timeout=timeout, allow_local=allow_local)
        if not (200 <= r.status < 300):
            raise ValueError(f"拉取失败：HTTP {r.status}")
        data = json.loads(r.text)
    else:
        with open(url, encoding="utf-8") as fh:
            data = json.load(fh)
    rows = data.get("runs") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise ValueError("云端账本格式不正确（需要 {runs: [...]} 或数组）")
    signature = str(data.get("signature") or "") if isinstance(data, dict) else ""
    return {"rows": rows, "signature": signature, "raw": data}


def fetch_ledger_rows(url: str, http: HttpClient = None, timeout: float = 15.0, allow_local: bool = False) -> list:
    return fetch_ledger_payload(url, http=http, timeout=timeout, allow_local=allow_local)["rows"]


def pull_cloud_ledger(runtime, url: str = "", timeout: float = 15.0, allow_local: bool = False) -> dict:
    """拉取并导入云端账本；幂等，可重复调用。"""
    cfg_url = runtime.settings.load().get("cloud_ledger_url") or os.environ.get("SIGNPILOT_CLOUD_LEDGER_URL") or ""
    url = (url or cfg_url or "").strip()
    if not url:
        return {"ok": False, "message": "未配置云端账本地址（设置 → 云端与导出 → 云端账本地址）"}
    try:
        payload = fetch_ledger_payload(url, runtime.http, timeout=timeout, allow_local=allow_local)
    except Exception as exc:
        return {"ok": False, "message": f"拉取云端账本失败：{str(exc)[:140]}"}
    rows = payload["rows"]
    key = runtime.ledger.cloud_ledger_key()
    signature_ok = bool(payload["signature"]) and runtime.ledger.verify_export(rows, payload["signature"], key)
    if payload["signature"] and not key:
        verify_note = "云端账本带签名，但本机未配置 cloud.ledger_key，已按未验签降级导入"
    elif payload["signature"] and not signature_ok:
        verify_note = "云端账本签名校验失败，已按未验签降级导入"
    elif not payload["signature"]:
        verify_note = "云端账本未携带签名，已按未验签降级导入（仅参考，不计真实到账）"
    else:
        verify_note = "云端账本签名校验通过"
    res = runtime.ledger.import_cloud_rows(rows, trusted=signature_ok)
    res["url"] = url
    res["verified"] = signature_ok
    res["verify_note"] = verify_note
    runtime.ledger.audit("sync", "ledger.pull_cloud", url[:120], "ok",
                         f"inserted={res['inserted']} skipped={res['skipped']} trusted={signature_ok}")
    return res
