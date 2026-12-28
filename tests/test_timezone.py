"""P2-05 显式 UTC 偏移时区：utc_offset 校验、{{date}}、账本幂等键与云端行归一化。"""
import datetime
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import RuntimeCase  # noqa: E402

from signpilot.app.run_service import render_value  # noqa: E402
from signpilot.core import timeutil  # noqa: E402
from signpilot.core.manifest import Capability, validate_manifest  # noqa: E402
from signpilot.core.models import CLAIMED, Result  # noqa: E402
from signpilot.interfaces.cli import _write_ledger_export  # noqa: E402


def _raw(cid="tz_demo", offset="+08:00"):
    raw = {
        "schema": "signpilot.capability/v1", "id": cid, "name": "时区演示",
        "runtime": "http", "trust": "local", "risk": "low", "enabled": True,
        "permissions": {"network": {"hosts": ["api.example.com"], "methods": ["GET"]},
                        "secrets": [], "side_effects": ["claim"]},
        "request": {"method": "GET", "url": "https://api.example.com/x"},
        "assert": {"success": {"http_in": [200]}},
    }
    if offset is not None:
        raw["utc_offset"] = offset
    return raw


class TestTimezoneUtil(unittest.TestCase):
    def test_offset_validation(self):
        for ok in ("+08:00", "-05:00", "+00:00", "+14:00", "-14:00"):
            self.assertTrue(timeutil.is_valid_offset(ok), ok)
        for bad in ("UTC", "Asia/Shanghai", "+8:00", "08:00", "+25:00", "+08:60", "", None, 8, "+8:0"):
            self.assertFalse(timeutil.is_valid_offset(bad), bad)
        with self.assertRaises(ValueError):
            timeutil.parse_offset("Asia/Shanghai")

    def test_normalize_date_utc_to_capability_offset(self):
        self.assertEqual(timeutil.normalize_date("2026-12-28T16:30:00Z", "+08:00"), "2026-12-29")
        self.assertEqual(timeutil.normalize_date("2026-12-28T16:30:00Z", "-05:00"), "2026-12-28")
        self.assertEqual(timeutil.normalize_date("2026-12-28T16:30:00+00:00", "+08:00"), "2026-12-29")
        # 无时区时间/纯日期视为已是能力本地时间
        self.assertEqual(timeutil.normalize_date("2026-12-28 16:30:00", "+08:00"), "2026-12-28")
        self.assertEqual(timeutil.normalize_date("2026-12-29", "+08:00"), "2026-12-29")
        self.assertEqual(timeutil.normalize_ts("2026-12-28T16:30:00Z", "+08:00"), "2026-12-29 00:30:00")
        self.assertEqual(timeutil.normalize_date("bad", "+08:00"), "")

    def test_manifest_utc_offset_validation(self):
        self.assertEqual(validate_manifest(_raw(offset="+08:00")), [])
        self.assertEqual(validate_manifest(_raw(offset="-05:00")), [])
        self.assertEqual(validate_manifest(_raw(offset=None)), [])
        for bad in ("UTC", "Asia/Shanghai", "+8:00", "+25:00", "+08:60", 8, ""):
            errors = validate_manifest(_raw(offset=bad))
            self.assertTrue(any("utc_offset" in e for e in errors), (bad, errors))
        self.assertEqual(Capability(_raw(offset="+08:00")).utc_offset, "+08:00")
        self.assertEqual(Capability(_raw(offset=None)).utc_offset, "")

    def test_render_value_date_uses_capability_offset(self):
        fixed = datetime.datetime(2026, 12, 28, 16, 30, tzinfo=datetime.timezone.utc)
        cap_plus = Capability(_raw(offset="+08:00"))
        cap_minus = Capability(_raw(offset="-05:00"))
        cap_none = Capability(_raw(offset=None))
        self.assertEqual(render_value("{{date}}", cap_plus, None, None, now=fixed), "2026-12-29")
        self.assertEqual(render_value("{{date}}", cap_minus, None, None, now=fixed), "2026-12-28")
        self.assertEqual(render_value("{{date}}", cap_none, None, {"timezone_offset": "-05:00"}, now=fixed), "2026-12-28")
        self.assertEqual(render_value("{{date}}", cap_none, None, {"timezone_offset": "bad"}, now=fixed), "2026-12-29")
        self.assertEqual(render_value({"d": "{{date}}"}, cap_plus, None, None, now=fixed), {"d": "2026-12-29"})


class TestTimezoneLedger(RuntimeCase):
    def test_record_idempotency_uses_capability_offset_date(self):
        self.rt.registry.save_user(_raw(cid="tz_plus", offset="+08:00"))
        self.rt.registry.save_user(_raw(cid="tz_minus", offset="-05:00"))
        fixed = datetime.datetime(2026, 12, 28, 16, 30, tzinfo=datetime.timezone.utc)

        def fake_now(offset, now=None):
            return fixed.astimezone(timeutil.parse_offset(offset))

        with mock.patch("signpilot.core.timeutil.now_in", side_effect=fake_now):
            cap_plus = self.rt.registry.get("tz_plus")
            cap_minus = self.rt.registry.get("tz_minus")
            res = Result(CLAIMED, "ok", amount_real=100, verified=True)
            self.rt.ledger.record(cap_plus, res, action="claim")
            self.rt.ledger.record(cap_minus, res, action="claim")
            rows = {r["service_id"]: r for r in self.rt.ledger.recent(10)}
            self.assertEqual(rows["tz_plus"]["date"], "2026-12-29")
            self.assertEqual(rows["tz_plus"]["ts"], "2026-12-29 00:30:00")
            self.assertEqual(rows["tz_minus"]["date"], "2026-12-28")
            self.assertEqual(rows["tz_minus"]["ts"], "2026-12-28 11:30:00")
            # 同一能力同日再记录 → DUPLICATE 幂等命中
            self.rt.ledger.record(cap_plus, res, action="claim")
            dup = [r for r in self.rt.ledger.recent(10) if r["service_id"] == "tz_plus"]
            self.assertEqual(len(dup), 2)
            self.assertEqual(dup[0]["status"], "DUPLICATE")
            # 报告的自然日也按默认偏移
            rep = self.rt.ledger.report(7)
            self.assertEqual(rep["today_real"], 100)

    def test_import_cloud_rows_normalizes_ts_and_dedupes_across_formats(self):
        self.rt.registry.save_user(_raw(cid="tz_demo", offset="+08:00"))
        rows = [
            {"service_id": "tz_demo", "service_name": "TZ", "action": "claim", "status": "CLAIMED",
             "ts": "2026-12-28T16:30:00Z", "date": "2026-12-28",
             "amount_real": 20, "amount_estimated": 20, "verified": True, "message": "ok"},
            {"service_id": "tz_demo", "service_name": "TZ", "action": "claim", "status": "CLAIMED",
             "ts": "2026-12-29 00:30:00", "date": "2026-12-29",
             "amount_real": 20, "amount_estimated": 20, "verified": True, "message": "ok"},
            {"service_id": "tz_demo", "service_name": "TZ", "action": "claim", "status": "CLAIMED",
             "date": "2026-12-29", "amount_real": 20, "amount_estimated": 20, "verified": True, "message": "ok"},
        ]
        res = self.rt.ledger.import_cloud_rows(rows, trusted=True)
        self.assertEqual(res["inserted"], 1)
        self.assertEqual(res["skipped"], 2)
        saved = self.rt.ledger.recent(10)[0]
        self.assertEqual(saved["date"], "2026-12-29")
        self.assertEqual(saved["ts"], "2026-12-29 00:30:00")

    def test_cli_ledger_export_date_uses_capability_offset(self):
        self.rt.registry.save_user(_raw(cid="tz_export", offset="+08:00"))
        fixed = datetime.datetime(2026, 12, 28, 16, 30, tzinfo=datetime.timezone.utc)

        def fake_now(offset, now=None):
            return fixed.astimezone(timeutil.parse_offset(offset))

        res = {"results": [{"service_id": "tz_export", "name": "TZ", "action": "claim",
                            "status": "CLAIMED", "amount_real": 10, "amount_estimated": 0,
                            "verified": True, "message": "ok", "error_code": ""}]}
        path = os.path.join(self.tmp, "export.json")
        with mock.patch("signpilot.core.timeutil.now_in", side_effect=fake_now):
            _write_ledger_export(path, res, runtime=self.rt)
        with open(path, encoding="utf-8") as fh:
            payload = json.load(fh)
        self.assertEqual(payload["runs"][0]["date"], "2026-12-29")
        self.assertEqual(payload["runs"][0]["ts"], "2026-12-29 00:30:00")


if __name__ == "__main__":
    unittest.main()
