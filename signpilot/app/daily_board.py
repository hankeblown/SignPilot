"""Per-service daily rewards. Reading the dashboard never contacts a platform."""
import datetime
import hashlib
import json
import math
import threading

from ..core import timeutil
from ..core.assertion import dig
from ..core.models import (
    ALREADY, CLAIMED, DONE, FAILED, UNAVAILABLE, UNVERIFIED,
    E_AUTH, E_POLICY, E_RATE, E_VERIFY,
)

FRESH_FOR = datetime.timedelta(minutes=5)


def _number(value):
    # Zero is a valid balance. Strings, booleans and invalid JSON numbers are not.
    if type(value) in (int, float) and 0 <= value <= 2**53 - 1 and math.isfinite(value):
        return value
    return None


def quota_from_response(step, data):
    """A reward amount is not an account balance. Read only explicitly mapped fields."""
    spec = step.get("quota")
    if not spec:
        return None
    remaining = _number(dig(data, spec["remaining"]))
    if remaining is None:
        return None
    limit = _number(dig(data, spec["limit"])) if spec.get("limit") else None
    return {"remaining": remaining, "limit": limit, "unit": spec.get("unit", "额度")}


def _refresh(cap, now):
    hhmm = cap.raw.get("refresh_at") or getattr(cap, "refresh_at", "")
    if not hhmm:
        return None
    hour, minute = map(int, hhmm.split(":"))
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return target if target > now else target + datetime.timedelta(days=1)


def _revision(cap):
    return hashlib.sha256(json.dumps(cap.raw, sort_keys=True, default=str).encode()).digest()


class DailyBoard:
    """Keep only the latest display fields in memory, separate from claim receipts."""

    def __init__(self, settings):
        self.settings = settings
        self._checks = {}
        self._lock = threading.Lock()

    def forget(self, cid):
        with self._lock:
            self._checks.pop(cid, None)

    def observe(self, cap, result):
        now = timeutil.now_in(timeutil.resolve_offset(cap, self.settings))
        check = {
            "at": now, "status": result.status, "error_code": result.error_code,
            "quota": result.extra.get("quota"), "source": _revision(cap),
        }
        with self._lock:
            self._checks[cap.id] = check

    def describe(self, cap, last, proof, missing, now):
        day = now.date().isoformat()
        refresh = _refresh(cap, now)
        with self._lock:
            check = self._checks.get(cap.id)
        if check:
            at = check["at"]
            if (at.date() != now.date() or at.utcoffset() != now.utcoffset()
                    or not datetime.timedelta(0) <= now - at < FRESH_FOR
                    or (refresh and at < refresh - datetime.timedelta(days=1))
                    or check["source"] != _revision(cap)
                    or (last and last["ts"] > at.strftime("%Y-%m-%d %H:%M:%S"))):
                check = None

        today = last if last and last["date"] == day else None
        # The daily claim ledger stays on calendar days. A blocked activity can
        # become available at its published refresh time without a new receipt.
        if today and refresh and today["status"] == UNAVAILABLE:
            period_start = (refresh - datetime.timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
            if today["ts"] < period_start:
                today = None
        completed = bool(proof)
        status = "UNKNOWN"
        error = ""
        if today:
            status = today["status"]
            error = today["error_code"]
            if status in (CLAIMED, ALREADY, DONE) and not today["verified"]:
                status = UNVERIFIED
        if proof:
            status, error = proof["status"], ""
        if check:
            if check["status"] == ALREADY:
                completed = True
            if not proof:
                status, error = check["status"], check["error_code"]
        if not cap.enabled or missing:
            status = "DISABLED" if not cap.enabled else "MISSING"
            check, error, completed = None, "", False

        return {
            "date": day, "utc_offset": now.tzname(), "status": status,
            "error_code": error, "completed": completed,
            "received": proof["amount_real"] if proof and proof["status"] == CLAIMED else 0,
            "checked_at": check["at"].strftime("%Y-%m-%d %H:%M:%S") if check else None,
            "check_status": check["status"] if check else None,
            "check_error": check["error_code"] if check and check["status"] == FAILED else "",
            "quota": check["quota"] if check else None,
            "next_refresh": refresh.strftime("%Y-%m-%d %H:%M") if refresh else None,
            "can_check": bool(cap.enabled and not missing and
                              (cap.runtime == "python" or (cap.runtime == "http" and cap.status_request))),
            "can_batch": bool(cap.enabled and not missing and not completed
                              and status not in (UNAVAILABLE, UNVERIFIED)
                              and error not in (E_AUTH, E_VERIFY, E_RATE, E_POLICY)),
        }
