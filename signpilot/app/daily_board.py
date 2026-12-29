"""Per-service daily rewards. Reading the dashboard never contacts a platform."""
import datetime
import hashlib
import json
import math
import threading

from ..core import timeutil
from ..core.assertion import dig
from ..core.models import (
    ALREADY, CLAIMED, DONE, FAILED, READY, SKIPPED, UNAVAILABLE, UNVERIFIED,
    BUILTIN_REWARDS, E_AUTH, E_POLICY, E_RATE, E_VERIFY,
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


def period_start(cap, now):
    refresh = _refresh(cap, now)
    if refresh:
        return refresh - datetime.timedelta(days=1)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def _revision(cap):
    return hashlib.sha256(json.dumps(cap.raw, sort_keys=True, default=str).encode()).hexdigest()


_BLOCKING = (E_AUTH, E_POLICY, E_RATE, E_VERIFY)
UNCERTAIN_CLAIMS = ("WB_UNCERTAIN", "CLAIM_UNCERTAIN", E_VERIFY)
_WINDOW_ERRORS = {"WB_CLOSED", "WB_BACKGROUND", "WB_HIDDEN", "WB_UNREADABLE",
                  "WB_TIMEOUT", "WB_NO_OFFER", "WB_CHANGED", "WB_BLOCKED"}


def _desktop_reward(cap):
    return cap.id == "workbuddy" and getattr(cap, "desktop_only", False)


def _stage(enabled, completed, missing, status, error, can_check):
    if not enabled:
        return "off"
    if completed:
        return "done"
    if missing or error == E_AUTH:
        return "login"
    if status == UNAVAILABLE:
        return "waiting"
    if status == UNVERIFIED or error in _BLOCKING:
        return "attention"
    if status == "UNKNOWN" and can_check:
        return "unchecked"
    if status == SKIPPED and error == "WB_STATION":
        return "station"
    return "ready" if status in (READY, "UNKNOWN") else "retry"


class DailyBoard:
    """Separate short-lived balances, eligibility observations and receipt evidence."""

    def __init__(self, settings, storage):
        self.settings = settings
        self.storage = storage
        self._quotas = {}
        self._lock = threading.Lock()

    def forget(self, cid):
        with self._lock, self.storage.connect() as conn:
            conn.execute("DELETE FROM status_cache WHERE service_id=?", (cid,))
            self._quotas.pop(cid, None)

    def observe(self, cap, result):
        # A read-only query must never create a receipt or persist a balance,
        # provider message, response, account identifier or authentication data.
        if result.extra.get("cached"):
            return
        now = timeutil.now_in(timeutil.resolve_offset(cap, self.settings))
        at = now.isoformat()
        rev = _revision(cap)
        status, error = result.status, result.error_code or ""
        if status == ALREADY and not result.verified:
            status, error = UNVERIFIED, E_VERIFY
        with self._lock, self.storage.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            hold = ("", "", "")
            if _desktop_reward(cap) and (error in _WINDOW_ERRORS or error == "WB_STATION"):
                # A window can reopen or rotate to a different card in seconds.
                # Keep a confirmed day or an in-flight operation, never a stale window.
                previous = conn.execute(
                    "SELECT hold_at,hold_status,hold_error FROM status_cache WHERE service_id=? AND revision=?",
                    (cap.id, rev)).fetchone()
                if previous and (previous["hold_status"] == ALREADY or
                                 previous["hold_error"] in ("WB_BUSY", "WB_UNCERTAIN", E_POLICY, E_RATE, E_VERIFY)):
                    hold = tuple(previous)
            elif status in (ALREADY, UNAVAILABLE, UNVERIFIED) or error in _BLOCKING:
                hold = (at, status, error)
            elif status != READY:
                # A transient error cannot turn an earlier "already claimed"
                # or "unavailable" into a second batch candidate.
                previous = conn.execute(
                    "SELECT hold_at,hold_status,hold_error FROM status_cache WHERE service_id=? AND revision=?",
                    (cap.id, rev)).fetchone()
                if previous:
                    hold = tuple(previous)
            conn.execute(
                "INSERT OR REPLACE INTO status_cache "
                "(service_id,revision,checked_at,status,error_code,hold_at,hold_status,hold_error) "
                "VALUES (?,?,?,?,?,?,?,?)", (cap.id, rev, at, status, error, *hold))
            quota = result.extra.get("quota") if status in (READY, ALREADY) else None
            if quota:
                self._quotas[cap.id] = (now, rev, quota)
            else:
                self._quotas.pop(cap.id, None)

    def snapshot(self, clocks):
        """One read for the entire dashboard, including updates by other processes."""
        with self._lock, self.storage.connect() as conn:
            rows = {r["service_id"]: dict(r) for r in conn.execute("SELECT * FROM status_cache")}
            for cid, (at, rev, quota) in list(self._quotas.items()):
                if cid not in clocks:
                    continue
                row = rows.get(cid)
                now = clocks.get(cid)
                if (now and at.date() == now.date() and at.utcoffset() == now.utcoffset()
                        and datetime.timedelta(0) <= now - at < FRESH_FOR
                        and row and row["checked_at"] == at.isoformat() and row["revision"] == rev):
                    row["quota"] = quota
                else:
                    self._quotas.pop(cid, None)
            return rows

    @staticmethod
    def _current_check(cap, row, now, start, last):
        if not row or row["revision"] != _revision(cap):
            return None, None
        try:
            at = datetime.datetime.fromisoformat(row["checked_at"])
            held_at = datetime.datetime.fromisoformat(row["hold_at"]) if row["hold_at"] else None
        except (TypeError, ValueError):
            return None, None
        if (at.utcoffset() != now.utcoffset() or at > now
                or (last and last["ts"] > at.strftime("%Y-%m-%d %H:%M:%S"))):
            return None, None
        last_checked = at.strftime("%Y-%m-%d %H:%M:%S")
        fresh = at >= start and at.date() == now.date() and now - at < FRESH_FOR
        held = (held_at is not None and held_at.utcoffset() == now.utcoffset() and held_at <= now
                and (held_at >= start or row["hold_error"] in (E_AUTH, E_POLICY)))
        # Older versions persisted a window failure even after finding the station.
        # Interpret these rows in place so upgrades do not require a cache reset.
        if held and _desktop_reward(cap) and (row["hold_error"] in _WINDOW_ERRORS or
                (row["hold_error"] == E_AUTH and row["error_code"] == "WB_STATION")):
            held = False
        if not held and not fresh:
            return last_checked, None
        status, error = (row["hold_status"], row["hold_error"]) if held else (row["status"], row["error_code"])
        if held and held_at.date() != now.date() and status == ALREADY:
            # Yesterday's offer is still closed. It is not today's completion.
            status = UNAVAILABLE
        # A passive check may see a closed window or an unrelated carousel
        # card. Keep the time of the earlier verified state, not this attempt.
        confirmed = held and _desktop_reward(cap) and status == ALREADY
        return last_checked, {
            "at": held_at if confirmed or not fresh else at, "status": status, "error": error,
            "observed": row["status"] if fresh else status,
            "check_error": row["error_code"] if fresh else error,
            "quota": row.get("quota") if fresh else None,
        }

    def describe(self, cap, last, proof, missing, now, row=None):
        day = now.date().isoformat()
        refresh = _refresh(cap, now)
        start = period_start(cap, now)
        last_checked, check = self._current_check(cap, row, now, start, last)
        today = last if last and last["date"] == day else None
        completed = bool(proof)
        status, error = "UNKNOWN", ""
        # Calendar-day accounting is independent of a provider's refresh hour.
        if today:
            status, error = today["status"], today["error_code"]
            if status in (CLAIMED, ALREADY, DONE) and not today["verified"]:
                status = UNVERIFIED
            if status == UNAVAILABLE and today["ts"] < start.strftime("%Y-%m-%d %H:%M:%S"):
                status, error = "UNKNOWN", ""
        if last and last.get("pending_refresh") and error not in _BLOCKING:
            status = UNAVAILABLE
        if proof:
            status, error = proof["status"], ""
        elif check:
            status, error = check["status"], check["error"]
            completed = status == ALREADY
        # A provider may continue advertising a reward while processing the claim.
        # A later READY cannot override an unknown outcome for the same day.
        # Some rewards refresh after midnight. Retain the hold through the
        # later of the local day boundary and the next provider refresh.
        if (cap.id in BUILTIN_REWARDS and getattr(cap, "trust", "") == "builtin" and last
                and last["error_code"] in UNCERTAIN_CLAIMS and not completed
                and (today or last["ts"] >= start.strftime("%Y-%m-%d %H:%M:%S"))):
            status, error = UNVERIFIED, last["error_code"]
        if not cap.enabled or missing:
            status = "DISABLED" if not cap.enabled else "MISSING"
            check, error, completed = None, "", False
            last_checked = None

        can_check = bool(cap.enabled and not missing and
                         (cap.runtime == "python" or (cap.runtime == "http" and cap.status_request)))
        stage = _stage(cap.enabled, completed, missing, status, error, can_check)
        return {
            "date": day, "utc_offset": now.tzname(), "status": status, "stage": stage,
            "error_code": error, "completed": completed,
            "received": proof["amount_real"] if proof and proof["status"] == CLAIMED else 0,
            "last_checked_at": last_checked,
            "checked_at": check["at"].strftime("%Y-%m-%d %H:%M:%S") if check else None,
            "check_status": check["observed"] if check else None,
            "check_error": check["check_error"] if check and check["observed"] == FAILED else "",
            "quota": check["quota"] if check else None,
            "next_refresh": refresh.strftime("%Y-%m-%d %H:%M") if refresh else None,
            "can_check": can_check,
            "can_batch": stage in ("ready", "unchecked", "retry"),
        }
