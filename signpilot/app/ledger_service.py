"""证据层：回执哈希链、签名、幂等去重、真实/估算收益口径、审计与授权。"""
import copy
import datetime
import hashlib
import hmac
import json
import os
import secrets
import time
import uuid
from typing import List, Optional

from ..core import timeutil
from ..core.models import ALREADY, BUILTIN_REWARDS, CLAIMED, DUPLICATE, FAILED, SKIPPED
from .stability import outcome_for

GENESIS = "GENESIS"


class LedgerService:
    def __init__(self, storage, vault, settings):
        self.storage = storage
        self.vault = vault
        self.settings = settings
        self.registry = None
        self._report_cache = {}
        self._report_ttl = 4.0

    def _invalidate_report(self):
        self._report_cache.clear()

    # ---------- 签名密钥 ----------
    def _signing_key(self) -> str:
        key = self.vault.get("ledger.signing_key", "")
        if not key:
            key = secrets.token_hex(32)
            self.vault.set("ledger.signing_key", key)
        return key

    # ---------- 写入回执 ----------
    @staticmethod
    def _prior_reward(conn, sid, day, status):
        # 已领状态不能占用后续真实领取的金额。兼容旧版本使用不同本地 / 云端幂等键的记录。
        return conn.execute(
            "SELECT status FROM runs WHERE service_id=? AND date=? AND action='claim' AND verified=1 "
            "AND (status='CLAIMED' OR (status='ALREADY' AND ?='ALREADY')) LIMIT 1",
            (sid, day, status),
        ).fetchone()

    def record(self, cap, result, action: str = "claim", runner: str = "local") -> Optional[str]:
        if result.status == SKIPPED:
            return None
        offset = timeutil.resolve_offset(cap, self.settings)
        now = timeutil.now_in(offset)
        ts = now.strftime("%Y-%m-%d %H:%M:%S")
        date_s = now.strftime("%Y-%m-%d")
        run_id = uuid.uuid4().hex[:16]
        status = result.status
        ar = int(result.amount_real or 0)
        ae = int(result.amount_estimated or 0)
        verified = bool(result.verified)
        message = result.message or ""
        idem = None

        if action == "claim" and status in (CLAIMED, ALREADY) and verified:
            idem = hashlib.sha256(f"{cap.id}|claim|{date_s}|{status}".encode("utf-8")).hexdigest()

        with self.storage.connect() as conn:
            # Serialize receipt-head reads with writes from other CLI / desktop processes.
            conn.execute("BEGIN IMMEDIATE")
            if idem:
                existing = self._prior_reward(conn, cap.id, date_s, status)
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
        self._invalidate_report()
        return run_id

    # ---------- 云端账本签名 ----------
    @staticmethod
    def _rows_blob(rows: list) -> str:
        return json.dumps(rows or [], ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    def sign_export(self, rows: list, key: str = "") -> str:
        """用云端账本密钥对导出的 rows 做 HMAC-SHA256 签名。"""
        k = str(key or "").strip()
        if not k:
            return ""
        return hmac.new(k.encode("utf-8"), self._rows_blob(rows).encode("utf-8"), hashlib.sha256).hexdigest()

    def verify_export(self, rows: list, signature: str, key: str = "") -> bool:
        k = str(key or "").strip()
        if not k or not signature:
            return False
        expected = self.sign_export(rows, k)
        return hmac.compare_digest(expected, str(signature).strip())

    def cloud_ledger_key(self) -> str:
        """云端账本签名密钥：优先 Vault（cloud.ledger_key），其次环境变量。"""
        try:
            k = self.vault.get("cloud.ledger_key", "")
        except Exception:
            k = ""
        if not k:
            k = os.environ.get("SIGNPILOT_CLOUD_LEDGER_KEY") or os.environ.get("SIGNPILOT_SECRET_CLOUD_LEDGER_KEY", "")
        return str(k or "").strip()

    # ---------- 云端账本回传 ----------
    def import_cloud_rows(self, rows: list, trusted: bool = False) -> dict:
        """导入云端账本（JSON 数组）：幂等去重、纳入本地哈希链。

        安全：默认不信任外部账本（trusted=False）——强制 verified=False、amount_real=0，
        只保留估算值并打上 [未验签] 标记，避免伪造 JSON 刷高“真实到账”。
        只有调用方完成 HMAC 验签后才可传 trusted=True。
        """
        inserted = 0
        skipped = 0
        downgraded = 0
        today_s = timeutil.today_in(timeutil.resolve_offset(None, self.settings)).isoformat()
        now_s = timeutil.now_in(timeutil.resolve_offset(None, self.settings)).strftime("%Y-%m-%d %H:%M:%S")
        valid_status = {CLAIMED, ALREADY, FAILED, "READY", "DONE", "UNVERIFIED", SKIPPED}
        sign_key = self._signing_key().encode("utf-8")
        with self.storage.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            for raw in rows or []:
                if not isinstance(raw, dict):
                    continue
                sid = str(raw.get("service_id") or "").strip()[:64]
                if not sid:
                    continue
                status = str(raw.get("status") or "").strip().upper()
                if status not in valid_status:
                    continue
                cap = self.registry.get(sid) if self.registry is not None else None
                offset = timeutil.resolve_offset(cap, self.settings)
                raw_ts = str(raw.get("ts") or "").strip()
                ts = timeutil.normalize_ts(raw_ts, offset) if raw_ts else now_s
                try:
                    datetime.datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    ts = now_s
                # 以行 ts（UTC 或带时区）换算到能力偏移后的自然日为准；date 仅作 fallback
                date_s = (timeutil.normalize_date(raw_ts, offset)
                          or timeutil.normalize_date(raw.get("date"), offset)
                          or today_s)
                action = str(raw.get("action") or "claim").strip()[:20]
                name = str(raw.get("service_name") or sid).strip()[:120]
                ar = int(raw.get("amount_real") or 0)
                ae = int(raw.get("amount_estimated") or 0)
                verified = bool(raw.get("verified"))
                message = str(raw.get("message") or "")[:300]
                err = str(raw.get("error_code") or "")[:60]
                runner_tag = "cloud"
                if not trusted and (verified or ar):
                    verified = False
                    ar = 0
                    downgraded += 1
                    runner_tag = "cloud-unverified"
                    if not message.startswith("[未验签]"):
                        message = ("[未验签] " + message)[:300]
                idem = hashlib.sha256(
                    f"cloud|{sid}|{date_s}|{action}|{status}|{ar}|{ae}".encode("utf-8")
                ).hexdigest()
                daily_reward = verified and action == "claim" and status in (CLAIMED, ALREADY)
                if ((daily_reward and self._prior_reward(conn, sid, date_s, status))
                        or conn.execute("SELECT 1 FROM runs WHERE idempotency_key=?", (idem,)).fetchone()):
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
                        ar, ae, err, "imported from cloud", 0, runner_tag, idem, prev, receipt_hash, sig,
                    ),
                )
                conn.execute(
                    "INSERT INTO meta(key, value) VALUES('receipt_head', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (receipt_hash,),
                )
                inserted += 1
        self._invalidate_report()
        return {"ok": True, "inserted": inserted, "skipped": skipped, "downgraded": downgraded, "trusted": bool(trusted)}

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

    def history(self, query="", result="", date="", page=1) -> dict:
        """Browse claims by event time, independent of receipt/import order."""
        conditions = {
            "": "1",
            "credited": "status='CLAIMED' AND verified=1 AND amount_real>0",
            "issue": ("status IN ('FAILED','UNVERIFIED') OR "
                      "(status IN ('CLAIMED','ALREADY','DONE') AND COALESCE(verified,0)=0)"),
            "duplicate": "status='DUPLICATE'",
        }
        if not isinstance(query, str) or len(query) > 200 or not isinstance(result, str) or result not in conditions:
            raise ValueError("无效的记录筛选条件")
        if type(page) is not int or page < 1 or page > 10000000:
            raise ValueError("无效的页码")
        if not isinstance(date, str) or (date and datetime.date.fromisoformat(date).isoformat() != date):
            raise ValueError("无效的日期")
        where = "action='claim' AND (" + conditions[result] + ")"
        params = []
        if date:
            where += " AND date=?"
            params.append(date)
        if query.strip():
            fields = ("service_name", "service_id", "message", "error_code")
            where += " AND (" + " OR ".join("instr(lower(" + f + "),lower(?))>0" for f in fields) + ")"
            params.extend([query.strip()] * len(fields))
        size = 12
        with self.storage.connect() as conn:
            # Count and select from the same snapshot while a tray run finishes.
            conn.execute("BEGIN")
            total = conn.execute("SELECT COUNT(*) FROM runs WHERE " + where, params).fetchone()[0]
            pages = max(1, (total + size - 1) // size)
            page = min(page, pages)
            rows = conn.execute(
                "SELECT ts, date, service_id, service_name, status, verified, amount_real, amount_estimated, "
                "message, error_code, runner, duration_ms FROM runs WHERE " + where +
                " ORDER BY ts DESC, seq DESC LIMIT ? OFFSET ?", [*params, size, (page - 1) * size]
            ).fetchall()
        return {"total": total, "page": page, "pages": pages, "rows": [dict(r) for r in rows]}

    def last_by_service(self) -> dict:
        with self.storage.connect() as conn:
            ids = [r[0] for r in conn.execute("SELECT DISTINCT service_id FROM runs")]
        return self.daily_receipts(dict.fromkeys(ids))[0]

    def daily_receipts(self, dates: dict, period_starts=None):
        """Use event time, not import order. Repeats and later errors cannot erase a receipt."""
        latest, proofs = {}, {}
        with self.storage.connect() as conn:
            for sid, day in dates.items():
                row = conn.execute(
                    "SELECT * FROM runs WHERE service_id=? AND action='claim' "
                    "ORDER BY ts DESC, seq DESC LIMIT 1", (sid,)
                ).fetchone()
                if not row:
                    continue
                latest[sid] = dict(row)
                if day:
                    proof = conn.execute(
                        "SELECT status, amount_real, ts FROM runs WHERE service_id=? AND date=? "
                        "AND action='claim' AND verified=1 AND status IN ('CLAIMED','ALREADY','DONE') "
                        "ORDER BY (status='CLAIMED') DESC, ts DESC, seq DESC LIMIT 1", (sid, day)
                    ).fetchone()
                    if proof:
                        proofs[sid] = dict(proof)
                    elif period_starts and sid in period_starts:
                        # A late retry can be newer than yesterday's proof. Hold
                        # the offer until refresh, never credit the amount twice.
                        start = period_starts[sid]
                        if start.date().isoformat() < day and row["ts"] >= start.strftime("%Y-%m-%d %H:%M:%S"):
                            previous = conn.execute(
                                "SELECT 1 FROM runs WHERE service_id=? AND action='claim' AND date=? AND ts>=? "
                                "AND (status='UNAVAILABLE' OR (verified=1 AND status IN ('CLAIMED','ALREADY','DONE'))) "
                                "LIMIT 1", (sid, start.date().isoformat(), start.strftime("%Y-%m-%d %H:%M:%S"))
                            ).fetchone()
                            latest[sid]["pending_refresh"] = bool(previous)
        return latest, proofs

    # ---------- 报告 ----------
    def report(self, days: int = 30, minutes_per_platform: Optional[float] = None) -> dict:
        days = max(1, min(int(days), 365))
        mpp = float(minutes_per_platform if minutes_per_platform is not None else self.settings.get("minutes_per_platform", 1.5))
        today = timeutil.today_in(timeutil.resolve_offset(None, self.settings))
        today_s = today.isoformat()
        cutoff = (today - datetime.timedelta(days=days - 1)).isoformat()
        cache_key = (
            days, mpp, today_s,
            str(self.settings.get("points_per_yuan", 100)),
            str(self.settings.get("monthly_cost", 0)),
        )
        cached = self._report_cache.get(cache_key)
        if cached and (time.time() - cached[0]) < self._report_ttl:
            return copy.deepcopy(cached[1])

        with self.storage.connect() as conn:
            rows = [dict(r) for r in conn.execute("SELECT * FROM runs ORDER BY seq DESC").fetchall()]

        # 旧账本可能同时含本地和云端的已核验领取。仅在读报告时去重，不改历史回执。
        seen = set()
        valid = []
        for r in rows:
            if r["status"] in (DUPLICATE, SKIPPED):
                continue
            if r["action"] == "claim" and r["verified"] and r["status"] == CLAIMED:
                key = (r["service_id"], r["date"])
                if key in seen:
                    continue
                seen.add(key)
            valid.append(r)

        def real_of(rs):
            return sum(int(r["amount_real"] or 0) for r in rs if r["status"] == CLAIMED and r["verified"])

        def est_of(rs):
            return sum(int(r["amount_estimated"] or 0) for r in rs if r["status"] == CLAIMED)

        def pending_amount(r):
            return (r["service_id"] in BUILTIN_REWARDS and r["action"] == "claim"
                    and r["status"] == CLAIMED and r["verified"] and not r["amount_real"])

        def pending_of(rs):
            return sum(1 for r in rs if pending_amount(r))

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
                info = hm.setdefault(r["date"], {"services": set(), "real": 0, "pending_amount": 0})
                info["services"].add(r["service_id"])
                if pending_amount(r):
                    info["pending_amount"] += 1
                if r["status"] == CLAIMED:
                    info["real"] += int(r["amount_real"] or 0)
        heatmap = []
        for i in range(14 * 7):
            d = (start + datetime.timedelta(days=i)).isoformat()
            info = hm.get(d, {"services": set(), "real": 0})
            heatmap.append({"date": d, "count": len(info["services"]), "real": info["real"],
                            "pending_amount": info.get("pending_amount", 0)})

        by = {}
        for r in period_rows:
            b = by.setdefault(r["service_id"], {
                "service_id": r["service_id"], "name": r["service_name"],
                "real": 0, "estimated": 0, "runs": 0,
                "last_status": "", "last_ts": "", "last_message": "",
            })
            b["runs"] += 1
            b["pending_amount"] = b.get("pending_amount", 0) + int(pending_amount(r))
            if r["status"] == CLAIMED and r["verified"]:
                b["real"] += int(r["amount_real"] or 0)
            if r["status"] == CLAIMED:
                b["estimated"] += int(r["amount_estimated"] or 0)
            if not b["last_ts"]:
                b["last_ts"], b["last_status"], b["last_message"] = r["ts"], r["status"], r["message"]

        # Match the 7/14-day report. A status of ALREADY is not a successful
        # attempt, and an unresolved submission is neither a win nor a failure.
        outcomes = {"success": 0, "failure": 0, "uncertain": 0}
        claim_by = {}
        for r in period_rows:
            if r["action"] != "claim":
                continue
            outcome = outcome_for("claim", r["status"], r["verified"], r["error_code"],
                                  builtin=r["service_id"] in BUILTIN_REWARDS)
            if outcome == "skipped":
                continue
            outcomes[outcome] += 1
            stat = claim_by.setdefault(r["service_id"], [0, 0])
            stat[0] += int(outcome == "success")
            stat[1] += 1
        success_count = outcomes["success"]
        attempts = sum(outcomes.values())
        success_rate = round(100.0 * success_count / attempts, 1) if attempts else None
        for b in by.values():
            successes, n = claim_by.get(b["service_id"], [0, 0])
            b["success_rate"] = round(100.0 * successes / n, 1) if n else None

        # 自愈统计（来自审计日志）
        with self.storage.connect() as conn:
            heal_rows = [dict(r) for r in conn.execute(
                "SELECT action FROM audits WHERE action IN ('heal.candidate','heal.apply')"
            ).fetchall()]
        heal_candidates = sum(1 for a in heal_rows if a["action"] == "heal.candidate")
        heal_applied = sum(1 for a in heal_rows if a["action"] == "heal.apply")
        heal_base = max(heal_candidates, heal_applied)
        # 注意：这里统计的是“候选被应用的比例”（应用率），不是修复成功率
        heal_apply_rate = round(100.0 * heal_applied / heal_base, 1) if heal_base else None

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
            daily.append({"date": d, "real": real_of(dr), "estimated": est_of(dr), "pending_amount": pending_of(dr)})
        daily.reverse()

        result = {
            "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "days": days,
            "today_real": real_of(today_rows),
            "today_pending_amount": pending_of(today_rows),
            "today_estimated": est_of(today_rows),
            "period_real": period_real,
            "period_pending_amount": pending_of(period_rows),
            "period_estimated": est_of(period_rows),
            "today_value_yuan": today_value_yuan,
            "period_value_yuan": period_value_yuan,
            "payback_rate": payback_rate,
            "heal": {
                "candidates": heal_candidates, "applied": heal_applied,
                "apply_rate": heal_apply_rate,
                "success_rate": None,
                "note": "apply_rate 为候选方案被应用的比例，不代表修复成功率",
            },
            "total_real": real_of(valid),
            "total_pending_amount": pending_of(valid),
            "total_estimated": est_of(valid),
            "success_count": success_count,
            "failure_count": outcomes["failure"],
            "uncertain_count": outcomes["uncertain"],
            "success_rate": success_rate,
            "active_days": len({r["date"] for r in valid if r["status"] in (CLAIMED, ALREADY, "DONE")}),
            "streak_days": streak,
            "minutes_saved": round(success_count * mpp, 1),
            "heatmap": heatmap,
            "daily": daily,
            "by_service": list(by.values()),
            "chain": self.verify_chain(),
        }
        self._report_cache[cache_key] = (time.time(), result)
        return result

    # ---------- 审计 ----------
    def audit(self, actor: str, action: str, target: str = "", result: str = "", detail: str = ""):
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self.storage.connect() as conn:
            conn.execute(
                "INSERT INTO audits(ts, actor, action, target, result, detail) VALUES(?,?,?,?,?,?)",
                (ts, actor, action, target, result, detail[:500]),
            )
        self._invalidate_report()

    def audits(self, limit: int = 100) -> List[dict]:
        limit = max(1, min(int(limit), 500))
        with self.storage.connect() as conn:
            rows = conn.execute("SELECT * FROM audits ORDER BY seq DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    # ---------- 授权 ----------
    def has_consent(self, capability_id: str, permission_hash: str = None) -> bool:
        with self.storage.connect() as conn:
            row = conn.execute(
                "SELECT capability_id, scopes FROM consents WHERE capability_id=?", (capability_id,)
            ).fetchone()
        if row is None:
            return False
        if permission_hash is not None:
            try:
                scopes = json.loads(row["scopes"] or "{}")
            except Exception:
                scopes = {}
            if scopes.get("permission_hash") != permission_hash:
                return False
        return True

    def grant_consent(self, capability_id: str, scopes: dict):
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self.storage.connect() as conn:
            conn.execute(
                "INSERT INTO consents(capability_id, granted_at, scopes) VALUES(?,?,?) "
                "ON CONFLICT(capability_id) DO UPDATE SET granted_at=excluded.granted_at, scopes=excluded.scopes",
                (capability_id, ts, json.dumps(scopes, ensure_ascii=False)),
            )
        self._invalidate_report()

    def revoke_consent(self, capability_id: str) -> bool:
        with self.storage.connect() as conn:
            cur = conn.execute("DELETE FROM consents WHERE capability_id=?", (capability_id,))
            removed = cur.rowcount > 0
        self._invalidate_report()
        return removed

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
