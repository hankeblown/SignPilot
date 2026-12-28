"""云端账本同步：从 GitHub Raw URL / 本地路径拉取 cloud-ledger/latest.json 并幂等合并。"""
import json
import os

from ..infra.http_client import HttpClient


def fetch_ledger_rows(url: str, http: HttpClient = None, timeout: float = 15.0) -> list:
    url = (url or "").strip()
    if not url:
        raise ValueError("未配置云端账本地址")
    if url.startswith(("http://", "https://")):
        h = http or HttpClient()
        r = h.request("GET", url, timeout=timeout)
        if not (200 <= r.status < 300):
            raise ValueError(f"拉取失败：HTTP {r.status}")
        data = json.loads(r.text)
    else:
        with open(url, encoding="utf-8") as fh:
            data = json.load(fh)
    rows = data.get("runs") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise ValueError("云端账本格式不正确（需要 {runs: [...]} 或数组）")
    return rows


def pull_cloud_ledger(runtime, url: str = "", timeout: float = 15.0) -> dict:
    """拉取并导入云端账本；幂等，可重复调用。"""
    cfg_url = runtime.settings.load().get("cloud_ledger_url") or os.environ.get("SIGNPILOT_CLOUD_LEDGER_URL") or ""
    url = (url or cfg_url or "").strip()
    if not url:
        return {"ok": False, "message": "未配置云端账本地址（设置 → 云端与导出 → 云端账本地址）"}
    try:
        rows = fetch_ledger_rows(url, runtime.http, timeout=timeout)
    except Exception as exc:
        return {"ok": False, "message": f"拉取云端账本失败：{str(exc)[:140]}"}
    res = runtime.ledger.import_cloud_rows(rows)
    res["url"] = url
    runtime.ledger.audit("sync", "ledger.pull_cloud", url[:120], "ok", f"inserted={res['inserted']} skipped={res['skipped']}")
    return res
