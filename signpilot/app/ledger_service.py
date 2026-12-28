"""证据层：回执哈希链、签名、幂等去重、真实/估算收益口径、审计与授权。"""
import datetime
import hashlib
import hmac
import json
import secrets
import uuid
from typing import List, Optional

from ..core.models import CLAIMED, ALREADY, FAILED, SKIPPED, DUPLICATE

GENESIS = "GENESIS"


class LedgerService:
    def __init__(self, storage, vault, settings):
        self.storage = storage
        self.vault = vault
        self.settings = settings

    # ---------- 签名密钥 ----------
    def _signing_key(self) -> str:
        key = self.vault.get("ledger.signing_key", "")
        if not key:
            key = secrets.token_hex(32)
            self.vault.set("ledger.signing_key", key)
        return key

    # ---------- 写入回执 ----------
    def record(self, cap, result, action: str = "claim", runner: str = "local") -> Optional[str]:
        if result.status == SKIPPED:
            return None
        now = datetime.datetime.now()
        ts = now.strftime("%Y-%m-%d %H:%M:%S")
        date_s = now.strftime("%Y-%m-%d")
        run_id = uuid.uuid4().hex[:16]
        status = result.status
        ar = int(result.amount_real or 0)
        ae = int(result.amount_estimated or 0)
        verified = bool(result.verified)
        message = result.message or ""
        idem = None

        if status in (CLAIMED, ALREADY) and verified:
            idem = hashlib.sha256(f"{cap.id}|claim|{date_s}".encode("utf-8")).hexdigest()

        with self.storage.connect() as conn:
            if idem:
                existing = conn.execute(
                    "SELECT id, status FROM runs WHERE idempotency_key=?", (idem,)
                ).fetchone()
                if existing:
                    status = DUPLICATE
                    ar = 0
                    ae = 0
                    message = f"同日已有记录（{existing['status']}），未重复计入收益"
                    idem = None
            row = conn.execute("SELECT value FROM meta WHERE key='receipt_head'").fetchone()
            prev = row["value"] if row else GENESIS
            payload = f"{prev}|{run_id}|{ts}|{cap.id}|{status}|{ar}|{ae}|{1 if verified else 0}"
            receipt_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            sig = hmac.new(self._signing_key().encode("utf-8"), receipt_hash.encode("utf-8"), hashlib.sha256).hexdigest()
            conn.execute(
                "INSERT INTO runs(id, ts, date, service_id, service_name, action, status, message, verified,"
                " amount_real, amount_estimated, error_code, detail, duration_ms, runner, idempotency_key,"
                " prev_hash, receipt_hash, signature) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    run_id, ts, date_s, cap.id, cap.name, action, status, message, 1 if verified else 0,
                    ar, ae, result.error_code or "", (result.detail or "")[:500], int(result.duration_ms or 0),
                    runner, idem, prev, receipt_hash, sig,
                ),
            )
            conn.execute(
                "INSERT INTO meta(key, value) VALUES('receipt_head', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (receipt_hash,),
            )
        return run_id

    # ---------- 云端账本回传 ----------
    def import_cloud_rows(self, rows: list) -> dict:
        """导入云端账本（JSON 数组）：幂等去重、纳入本地哈希链、可被报告与热力图统计。"""
        inserted = 0
        skipped = 0
        today_s = datetime.date.today().isoformat()
        now_s = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        valid_status = {CLAIMED, ALREADY, FAILED, "READY", "DONE", "UNVERIFIED", SKIPPED}
        sign_key = self._signing_key().encode("utf-8")
        with self.storage.connect() as conn:
            for raw in rows or []:
                if not isinstance(raw, dict):
                    continue
                sid = str(raw.get("service_id") or "").strip()[:64]
                if not sid:
                    continue
                status = str(raw.get("status") or "").strip().upper()
                if status not in valid_status:
                    continue
                ts = str(raw.get("ts") or "").strip()[:19] or now_s
                try:
                    datetime.datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
                    date_s = ts[:10]
                except ValueError:
                    ts = now_s
                    date_s = today_s
                action = str(raw.get("action") or "claim").strip()[:20]
                name = str(raw.get("service_name") or sid).strip()[:120]
                ar = int(raw.get("amount_real") or 0)
                ae = int(raw.get("amount_estimated") or 0)
                verified = bool(raw.get("verified"))
                message = str(raw.get("message") or "")[:300]
                err = str(raw.get("error_code") or "")[:60]
                idem = hashlib.sha256(
                    f"cloud|{sid}|{date_s}|{action}|{status}|{ar}|{ae}".encode("utf-8")
                ).hexdigest()
                if conn.execute("SELECT 1 FROM runs WHERE idempotency_key=?", (idem,)).fetchone():
                    skipped += 1
                    continue
                run_id = "c" + uuid.uuid4().hex[:15]
                row = conn.execute("SELECT value FROM meta WHERE key='receipt_head'").fetchone()
                prev = row["value"] if row else GENESIS
                payload = f"{prev}|{run_id}|{ts}|{sid}|{status}|{ar}|{ae}|{1 if verified else 0}"
                receipt_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
                sig = hmac.new(sign_key, receipt_hash.encode("utf-8"), hashlib.sha256).hexdigest()
                conn.execute(
                    "INSERT INTO runs(id, ts, date, service_id, service_name, action, status, message, verified,"
                    " amount_real, amount_estimated, error_code, detail, duration_ms, runner, idempotency_key,"
                    " prev_hash, receipt_hash, signature) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        run_id, ts, date_s, sid, name, action, status, message, 1 if verified else 0,
                        ar, ae, err, "imported from cloud", 0, "cloud", idem, prev, receipt_hash, sig,
                    ),
                )
                conn.execute(
                    "INSERT INTO meta(key, value) VALUES('receipt_head', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (receipt_hash,),
                )
                inserted += 1
        return {"ok": True, "inserted": inserted, "skipped": skipped}

    # ---------- 校验哈希链 ----------
    def verify_chain(self) -> dict:
        with self.storage.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM runs WHERE receipt_hash IS NOT NULL ORDER BY seq ASC"
            ).fetchall()
        prev = GENESIS
        key = self._signing_key().encode("utf-8")
        for row in rows:
            payload = (
                f"{prev}|{row['id']}|{row['ts']}|{row['service_id']}|{row['status']}|"
                f"{row['amount_real']}|{row['amount_estimated']}|{row['verified']}"
            )
            expect = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            sig_expect = hmac.new(key, expect.encode("utf-8"), hashlib.sha256).hexdigest()
            if row["prev_hash"] != prev or row["receipt_hash"] != expect or not hmac.compare_digest(row["signature"] or "", sig_expect):
                return {"ok": False, "count": len(rows), "broken_at": row["id"], "head": prev}
            prev = expect
        return {"ok": True, "count": len(rows), "broken_at": None, "head": prev}

    # ---------- 查询 ----------
    def recent(self, limit: int = 100) -> List[dict]:
        limit = max(1, min(int(limit), 1000))
        with self.storage.connect() as conn:
            rows = conn.execute("SELECT * FROM runs ORDER BY seq DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def last_by_service(self) -> dict:
        out = {}
        for r in self.recent(500):
            if r["service_id"] not in out:
                out[r["service_id"]] = r
        return out

    # ---------- 报告 ----------
    def report(self, days: int = 30, minutes_per_platform: Optional[float] = None) -> dict:
        days = max(1, min(int(days), 365))
        mpp = float(minutes_per_platform if minutes_per_platform is not None else self.settings.get("minutes_per_platform", 1.5))
        today = datetime.date.today()
        today_s = today.isoformat()
        cutoff = (today - datetime.timedelta(days=days - 1)).isoformat()

        with self.storage.connect() as conn:
            rows = [dict(r) for r in conn.execute("SELECT * FROM runs ORDER BY seq DESC").fetchall()]

        valid = [r for r in rows if r["status"] not in (DUPLICATE, SKIPPED)]

        def real_of(rs):
            return sum(int(r["amount_real"] or 0) for r in rs if r["status"] == CLAIMED and r["verified"])

        def est_of(rs):
            return sum(int(r["amount_estimated"] or 0) for r in rs if r["status"] == CLAIMED)

        today_rows = [r for r in valid if r["date"] == today_s]
        period_rows = [r for r in valid if r["date"] >= cutoff]

        success_days = sorted({
            r["date"] for r in valid
            if r["status"] in (CLAIMED, ALREADY) and r["verified"]
        })
        day_set = set(success_days)
        cur = today
        if today_s not in day_set:
            cur = today - datetime.timedelta(days=1)
        streak = 0
        while cur.isoformat() in day_set:
            streak += 1
            cur -= datetime.timedelta(days=1)

        start = today - datetime.timedelta(days=14 * 7 - 1)
        hm = {}
        for r in valid:
            if r["date"] >= start.isoformat() and r["status"] in (CLAIMED, ALREADY) and r["verified"]:
                info = hm.setdefault(r["date"], {"services": set(), "real": 0})
                info["services"].add(r["service_id"])
                if r["status"] == CLAIMED:
                    info["real"] += int(r["amount_real"] or 0)
        heatmap = []
        for i in range(14 * 7):
            d = (start + datetime.timedelta(days=i)).isoformat()
            info = hm.get(d, {"services": set(), "real": 0})
            heatmap.append({"date": d, "count": len(info["services"]), "real": info["real"]})

        by = {}
        for r in period_rows:
            b = by.setdefault(r["service_id"], {
                "service_id": r["service_id"], "name": r["service_name"],
                "real": 0, "estimated": 0, "runs": 0,
                "last_status": "", "last_ts": "", "last_message": "",
            })
            b["runs"] += 1
            if r["status"] == CLAIMED and r["verified"]:
                b["real"] += int(r["amount_real"] or 0)
            if r["status"] == CLAIMED:
                b["estimated"] += int(r["amount_estimated"] or 0)
            if not b["last_ts"]:
                b["last_ts"], b["last_status"], b["last_message"] = r["ts"], r["status"], r["message"]

        claim_rows = [r for r in period_rows if r["action"] == "claim"]
        success_count = sum(1 for r in claim_rows if r["status"] in (CLAIMED, ALREADY))
        failure_count = sum(1 for r in claim_rows if r["status"] == FAILED)
        total_decided = success_count + failure_count
        success_rate = round(100.0 * success_count / total_decided, 1) if total_decided else 100.0

        # 每个平台的成功率（健康度）
        claim_by = {}
        for r in claim_rows:
            stat = claim_by.setdefault(r["service_id"], [0, 0])
            if r["status"] in (CLAIMED, ALREADY):
                stat[0] += 1
            elif r["status"] == FAILED:
                stat[1] += 1
        for b in by.values():
            s_cnt, f_cnt = claim_by.get(b["service_id"], [0, 0])
            b["success_rate"] = round(100.0 * s_cnt / (s_cnt + f_cnt), 1) if (s_cnt + f_cnt) else 100.0

        # 自愈统计（来自审计日志）
        with self.storage.connect() as conn:
            heal_rows = [dict(r) for r in conn.execute(
                "SELECT action FROM audits WHERE action IN ('heal.candidate','heal.apply')"
            ).fetchall()]
        heal_candidates = sum(1 for a in heal_rows if a["action"] == "heal.candidate")
        heal_applied = sum(1 for a in heal_rows if a["action"] == "heal.apply")
        heal_base = max(heal_candidates, heal_applied)
        heal_success_rate = round(100.0 * heal_applied / heal_base, 1) if heal_base else 100.0

        # 价值换算（积分 → 人民币）
        try:
            ppy = float(self.settings.get("points_per_yuan", 100) or 100)
        except Exception:
            ppy = 100.0
        try:
            monthly_cost = float(self.settings.get("monthly_cost", 0) or 0)
        except Exception:
            monthly_cost = 0.0
        period_real = real_of(period_rows)
        period_value_yuan = round(period_real / ppy, 2) if ppy > 0 else 0.0
        today_value_yuan = round(real_of(today_rows) / ppy, 2) if ppy > 0 else 0.0
        payback_rate = round(100.0 * period_value_yuan / monthly_cost, 1) if monthly_cost > 0 else None

        daily = []
        for i in range(min(days, 14)):
            d = (today - datetime.timedelta(days=i)).isoformat()
            dr = [r for r in period_rows if r["date"] == d]
            daily.append({"date": d, "real": real_of(dr), "estimated": est_of(dr)})
        daily.reverse()

        return {
            "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "days": days,
            "today_real": real_of(today_rows),
            "today_estimated": est_of(today_rows),
            "period_real": period_real,
            "period_estimated": est_of(period_rows),
            "today_value_yuan": today_value_yuan,
            "period_value_yuan": period_value_yuan,
            "payback_rate": payback_rate,
            "heal": {
                "candidates": heal_candidates, "applied": heal_applied,
                "success_rate": heal_success_rate,
            },
            "total_real": real_of(valid),
            "total_estimated": est_of(valid),
            "success_count": success_count,
            "failure_count": failure_count,
            "success_rate": success_rate,
            "active_days": len({r["date"] for r in valid if r["status"] in (CLAIMED, ALREADY, "DONE")}),
            "streak_days": streak,
            "minutes_saved": round(success_count * mpp, 1),
            "heatmap": heatmap,
            "daily": daily,
            "by_service": list(by.values()),
            "chain": self.verify_chain(),
        }

    # ---------- 审计 ----------
    def audit(self, actor: str, action: str, target: str = "", result: str = "", detail: str = ""):
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self.storage.connect() as conn:
            conn.execute(
                "INSERT INTO audits(ts, actor, action, target, result, detail) VALUES(?,?,?,?,?,?)",
                (ts, actor, action, target, result, detail[:500]),
            )

    def audits(self, limit: int = 100) -> List[dict]:
        limit = max(1, min(int(limit), 500))
        with self.storage.connect() as conn:
            rows = conn.execute("SELECT * FROM audits ORDER BY seq DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    # ---------- 授权 ----------
    def has_consent(self, capability_id: str) -> bool:
        with self.storage.connect() as conn:
            row = conn.execute(
                "SELECT capability_id FROM consents WHERE capability_id=?", (capability_id,)
            ).fetchone()
        return row is not None

    def grant_consent(self, capability_id: str, scopes: dict):
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self.storage.connect() as conn:
            conn.execute(
                "INSERT INTO consents(capability_id, granted_at, scopes) VALUES(?,?,?) "
                "ON CONFLICT(capability_id) DO UPDATE SET granted_at=excluded.granted_at, scopes=excluded.scopes",
                (capability_id, ts, json.dumps(scopes, ensure_ascii=False)),
            )

    def revoke_consent(self, capability_id: str) -> bool:
        with self.storage.connect() as conn:
            cur = conn.execute("DELETE FROM consents WHERE capability_id=?", (capability_id,))
            return cur.rowcount > 0

    def list_consents(self) -> List[dict]:
        with self.storage.connect() as conn:
            rows = conn.execute("SELECT * FROM consents ORDER BY granted_at DESC").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["scopes"] = json.loads(d.get("scopes") or "{}")
            except Exception:
                d["scopes"] = {}
            out.append(d)
        return out
