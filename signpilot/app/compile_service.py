"""自愈编译器：在接口升级/失效后，探测同源候选接口，生成并验证候选 manifest（需人工确认才应用）。"""
import copy
import datetime
from urllib.parse import urlparse

from ..core.errors import HttpError
from ..core.manifest import Capability, validate_manifest
from .run_service import render_value


class CompileService:
    def __init__(self, registry, vault, policy, settings, http, ledger):
        self.registry = registry
        self.vault = vault
        self.policy = policy
        self.settings = settings
        self.http = http
        self.ledger = ledger

    # ---------- 候选路径 ----------
    @staticmethod
    def _status_candidates(current_path: str) -> list:
        base = (current_path.rsplit("/", 1)[0] if "/" in current_path else "")
        out = []
        if "/api/" in current_path:
            v2 = current_path.replace("/api/", "/api/v2/", 1)
            out.append(v2.rsplit("/", 1)[0] + "/status")
        out += [base + "/status", "/api/v2/status", "/api/v2/checkin/status", "/api/status"]
        seen = []
        for p in out:
            if p and p not in seen:
                seen.append(p)
        return seen

    @staticmethod
    def _claim_from_status(status_path: str) -> str:
        if status_path.endswith("/status"):
            return status_path[: -len("/status")] + "/claim"
        return "/api/v2/claim"

    # ---------- 探测 ----------
    def _probe_status(self, cap: Capability, url: str):
        headers = render_value(cap.request.get("headers") or {}, cap, self.vault, self.settings)
        ok, _reason = self.policy.check_url(cap, url, "GET")
        if not ok:
            return None
        try:
            resp = self.http.request("GET", url, headers=headers, timeout=float(self.settings.get("timeout_sec", 15)),
                                     retries=0, allow_local=cap.allow_local)
        except HttpError:
            return None
        if resp.status != 200 or not isinstance(resp.data, dict):
            return None
        data = resp.data
        if str(data.get("code")) in ("401", "403", "404"):
            return None
        looks_status = any(k in data for k in ("checked_in", "signed", "is_sign", "checked", "status"))
        if not looks_status and not (data.get("code") == 0 and "msg" in data):
            return None
        return data

    def _dry_run(self, cap2: Capability):
        sr = cap2.status_request
        if not sr:
            return False, "候选缺少 status_request"
        method = str(sr.get("method") or "GET").upper()
        url = str(render_value(sr.get("url") or "", cap2, self.vault, self.settings))
        headers = render_value(sr.get("headers") or {}, cap2, self.vault, self.settings)
        ok, reason = self.policy.check_url(cap2, url, method)
        if not ok:
            return False, reason
        try:
            resp = self.http.request(method, url, headers=headers, timeout=float(self.settings.get("timeout_sec", 15)),
                                     retries=0, allow_local=cap2.allow_local)
        except Exception as exc:
            return False, str(exc)[:120]
        return (200 <= resp.status < 300), f"HTTP {resp.status}"

    @staticmethod
    def _diff(old, new, path=""):
        out = []
        if isinstance(old, dict) and isinstance(new, dict):
            for k in sorted(set(old.keys()) | set(new.keys())):
                p = f"{path}.{k}" if path else str(k)
                if k not in old:
                    out.append({"field": p, "old": None, "new": new[k]})
                elif k not in new:
                    out.append({"field": p, "old": old[k], "new": None})
                else:
                    out.extend(CompileService._diff(old[k], new[k], p))
        elif isinstance(old, list) and isinstance(new, list):
            if old != new:
                out.append({"field": path, "old": old, "new": new})
        elif old != new:
            out.append({"field": path, "old": old, "new": new})
        return out

    @staticmethod
    def _bump(version: str) -> str:
        try:
            parts = [int(x) for x in str(version).split(".")]
            while len(parts) < 3:
                parts.append(0)
            parts[-1] += 1
            return ".".join(str(p) for p in parts)
        except Exception:
            return "1.0.1"

    # ---------- 对外入口 ----------
    def heal(self, cid: str, apply: bool = False) -> dict:
        cap = self.registry.get(cid)
        if cap is None:
            return {"ok": False, "message": f"能力不存在：{cid}"}
        if cap.runtime != "http":
            return {"ok": False, "message": "仅支持 http 能力的自愈"}
        ok, reason = self.policy.check_capability(cap, "local")
        if not ok:
            return {"ok": False, "message": f"策略拒绝：{reason}"}

        parsed = urlparse(str(cap.request.get("url") or ""))
        origin = f"{parsed.scheme}://{parsed.netloc}"
        current_path = parsed.path or "/"
        status_path = None
        for cand in self._status_candidates(current_path):
            if self._probe_status(cap, origin + cand) is not None:
                status_path = cand
                break
        if not status_path:
            return {"ok": False, "message": "未发现可用的新状态接口，建议手动检查或粘贴 cURL 重新导入"}

        claim_path = self._claim_from_status(status_path)
        cand = copy.deepcopy(cap.raw)
        old_claim_url = cand.get("request", {}).get("url")
        cand.setdefault("request", {})["url"] = origin + claim_path
        if isinstance(cand.get("verify"), dict) and isinstance(cand["verify"].get("request"), dict):
            cand["verify"]["request"]["url"] = origin + status_path
        if isinstance(cand.get("status_request"), dict):
            cand["status_request"]["url"] = origin + status_path
        elif isinstance(cand.get("verify"), dict) and isinstance(cand["verify"].get("request"), dict):
            sr = copy.deepcopy(cand["verify"]["request"])
            sr["claimed"] = cand["verify"].get("expect") or {}
            cand["status_request"] = sr
        else:
            cand["status_request"] = {
                "method": "GET", "url": origin + status_path,
                "headers": copy.deepcopy(cand.get("request", {}).get("headers") or {}),
                "claimed": {"field": "checked_in", "equals": True, "strict": True},
                "ready": {"field": "checked_in", "equals": False, "strict": True},
            }
        diff = self._diff(cap.raw, cand)
        cand["version"] = self._bump(cap.version)
        cand["healed_from"] = old_claim_url
        cand["healed_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        errors = validate_manifest(cand)
        if errors:
            return {"ok": False, "message": "候选 manifest 校验失败：" + "；".join(errors)}
        cap2 = Capability(cand)
        dry_ok, dry_msg = self._dry_run(cap2)
        if not dry_ok:
            return {"ok": False, "message": f"候选修复 dry-run 未通过：{dry_msg}"}

        self.ledger.audit("heal", "heal.candidate", cid, "ok", f"{old_claim_url} -> {origin + claim_path}")
        if apply:
            saved = self.registry.save_user(cand)
            self.ledger.audit("heal", "heal.apply", cid, "ok", f"{old_claim_url} -> {origin + claim_path}")
            return {
                "ok": True, "applied": True, "service_id": saved.id if saved else cid,
                "diff": diff, "dry_run": {"ok": dry_ok, "message": dry_msg},
                "candidate": cand, "message": "候选修复已应用（需重新运行领取验证）",
            }
        return {
            "ok": True, "applied": False, "diff": diff,
            "dry_run": {"ok": dry_ok, "message": dry_msg},
            "candidate": cand,
            "message": "已生成候选修复，确认后加 --apply（或 API apply=true）应用",
        }
