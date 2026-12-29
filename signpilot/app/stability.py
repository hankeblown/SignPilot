"""Local 7/14-day measurements. No polling and no synthetic days.

Read-only checks never become ledger entries. Claim statistics use the original
local receipts, including the actual elapsed time on pre-upgrade versions.
"""
import datetime as dt
import math

from ..core import timeutil
from ..core.models import (
    ALREADY, CLAIMED, DUPLICATE, FAILED, READY, SKIPPED, UNAVAILABLE, UNVERIFIED,
    BUILTIN_REWARDS as PLATFORMS, E_AUTH, E_POLICY, E_VERIFY,
)

_NO_SAMPLE = {E_POLICY, "WB_CLOSED", "WB_BACKGROUND", "WB_HIDDEN", "WB_STATION", "WB_BUSY",
              "WB_BLOCKED", "WB_NO_OFFER", "WB_CHANGED", "QD_AMBIGUOUS"}


def outcome_for(action, status, verified, code, *, builtin=True):
    if status in (SKIPPED, DUPLICATE) or code in _NO_SAMPLE:
        return "skipped"
    if action == "check":
        if status in (READY, UNAVAILABLE) or (status == ALREADY and verified):
            return "success"
        return "failure"
    if status in (ALREADY, UNAVAILABLE) or (builtin and code == E_AUTH):
        return "skipped"
    if status == CLAIMED and verified:
        return "success"
    if status in (UNVERIFIED, CLAIMED) or code in (E_VERIFY, "CLAIM_UNCERTAIN", "WB_UNCERTAIN"):
        return "uncertain"
    return "failure" if status == FAILED else "skipped"


def _metrics(rows):
    result = {key: sum(1 for _, outcome, _ in rows if outcome == key)
              for key in ("success", "failure", "uncertain", "skipped")}
    n = result["attempts"] = len(rows) - result["skipped"]
    times = sorted(ms for _, outcome, ms in rows if outcome != "skipped" and type(ms) is int and ms > 0)
    result.update(
        success_rate=round(result["success"] * 100 / n, 1) if n else None,
        failure_rate=round(result["failure"] * 100 / n, 1) if n else None,
        mean_ms=round(sum(times) / len(times)) if times else None,
        p95_ms=times[math.ceil(len(times) * .95) - 1] if times else None,
        timed=len(times),
    )
    return result


class Stability:
    def __init__(self, storage, *, enabled=True):
        self.storage = storage
        self.enabled = enabled

    def observe(self, cap, result):
        if (not self.enabled or cap.id not in PLATFORMS or cap.trust != "builtin" or
                result.extra.get("cached") or result.error_code == E_POLICY):
            return
        today = timeutil.today_in("+08:00")
        outcome = outcome_for("check", result.status, result.verified, result.error_code)
        # Limit the stored fields to day, a fixed platform ID, category and elapsed time.
        # Never store an account, server response, text, URL, token, reward or balance.
        with self.storage.connect() as db:
            db.execute("INSERT INTO check_samples(day,service_id,outcome,duration_ms) VALUES(?,?,?,?)",
                       (today.isoformat(), cap.id, outcome, max(0, int(result.duration_ms))))
            db.execute("DELETE FROM check_samples WHERE day < ?", ((today - dt.timedelta(days=13)).isoformat(),))

    def report(self, days=7):
        if type(days) is not int or days not in (7, 14):
            raise ValueError("请选择最近 7 天或 14 天")
        today = timeutil.today_in("+08:00")
        dates = [(today - dt.timedelta(days=i)).isoformat() for i in reversed(range(days))]
        checks = {key: [] for key in PLATFORMS}
        claims = {key: [] for key in PLATFORMS}
        amounts = dict.fromkeys(PLATFORMS, 0)
        if self.enabled:
            params = (dates[0], dates[-1], *PLATFORMS)
            with self.storage.connect() as db:
                db.execute("BEGIN")
                for day, key, outcome, ms in db.execute(
                        "SELECT day,service_id,outcome,duration_ms FROM check_samples "
                        "WHERE day BETWEEN ? AND ? AND service_id IN (?,?,?)", params):
                    checks[key].append((day, outcome, ms))
                for day, key, status, verified, code, ms, amount in db.execute(
                        "SELECT date,service_id,status,verified,error_code,duration_ms,amount_real FROM runs "
                        "WHERE date BETWEEN ? AND ? AND service_id IN (?,?,?) "
                        "AND action='claim' AND runner='local'", params):
                    outcome = outcome_for("claim", status, verified, code)
                    claims[key].append((day, outcome, ms))
                    if outcome == "success" and type(amount) is int and amount > 0:
                        amounts[key] += 1

        active = {key: {day for day, outcome, _ in checks[key] + claims[key] if outcome != "skipped"}
                  for key in PLATFORMS}
        calendar = [{"date": day, "platforms": [sid for sid in PLATFORMS if day in active[sid]]}
                    for day in dates]
        covered = sum(bool(row["platforms"]) for row in calendar)
        streak = 0
        for row in reversed(calendar):
            if not row["platforms"]:
                break
            streak += 1
        platforms = [{"id": sid, "name": name, "covered_days": len(active[sid]), "with_amount": amounts[sid],
                      "checks": _metrics(checks[sid]), "claims": _metrics(claims[sid])}
                     for sid, name in PLATFORMS.items()]
        return {"days": days, "start": dates[0], "end": dates[-1], "calendar": calendar,
                "covered_days": covered, "consecutive_days": streak, "complete": covered == days,
                "all_platform_days": sum(len(r["platforms"]) == len(PLATFORMS) for r in calendar),
                "platforms": platforms, "claims": _metrics([r for rows in claims.values() for r in rows]),
                "checks": _metrics([r for rows in checks.values() for r in rows])}
