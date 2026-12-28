"""Regression coverage for a read-only per-platform daily view."""
import datetime as dt
from unittest import mock

from tests.helpers import DEMO_ID, RuntimeCase, DemoPlatform, build_demo_manifest, http_post
from signpilot.builtin.adapters import BuiltinCapability, TraeCNAdapter, QoderCNAdapter
from signpilot.core import timeutil
from signpilot.core.manifest import validate_manifest
from signpilot.core.models import Result, CLAIMED, FAILED, ALREADY
from signpilot.interfaces.http_api import ApiServer
from signpilot.interfaces.mcp_server import call_tool


def clock_at(when):
    instant = dt.datetime.fromisoformat(when)
    return mock.patch("signpilot.core.timeutil.now_in",
                      side_effect=lambda offset, now=None: instant.astimezone(timeutil.parse_offset(offset)))


class TestDailyBoard(RuntimeCase):
    def setUp(self):
        super().setUp()
        self.platform = DemoPlatform().start()
        self.addCleanup(self.platform.stop)
        self.cap = self.add_demo(self.platform, utc_offset="+08:00")

    def service(self):
        return next(s for s in ApiServer(self.rt).state_payload()["services"] if s["id"] == DEMO_ID)

    def test_status_is_cached_without_ledger_or_polling_remote(self):
        self.assertEqual(self.service().get("daily", {}).get("status"), "UNKNOWN")
        self.assertFalse(self.platform.state.snapshot()["calls"])
        with clock_at("2026-12-28T12:00:00+08:00"):
            self.rt.runner.run(ids=[DEMO_ID], action="status")
            d = self.service()["daily"]
            self.assertEqual(d["status"], "READY")
            self.assertEqual(d["checked_at"], "2026-12-28 12:00:00")
            self.assertEqual(d["quota"], {"remaining": 0, "limit": 100, "unit": "积分"})
            self.assertEqual(self.rt.ledger.recent(), [])
            listed = call_tool(self.rt, "list_services", {})
            item = next(x for x in listed["services"] if x["id"] == DEMO_ID)
            self.assertEqual(item["daily"], d)
        with clock_at("2026-12-28T12:05:01+08:00"):
            self.assertIsNone(self.service()["daily"]["quota"])
            self.assertEqual(self.service()["daily"]["status"], "UNKNOWN")
        self.assertEqual(len(self.platform.state.snapshot()["calls"]), 1)

    def test_claim_invalidates_quota_and_duplicate_preserves_today_amount(self):
        self.rt.runner.query_status_one(DEMO_ID)
        self.assertEqual(self.service().get("daily", {}).get("status"), "READY")
        self.approve_and_run(ids=[DEMO_ID])
        d = self.service()["daily"]
        self.assertIsNone(d["quota"])
        self.assertEqual(d["status"], CLAIMED)
        self.assertTrue(d["completed"])
        self.rt.runner.run(ids=[DEMO_ID])
        self.rt.runner.run(ids=[DEMO_ID], action="status")
        d = self.service()["daily"]
        self.assertEqual(d["quota"]["remaining"], 20)
        self.assertEqual(d["received"], 20)
        self.assertTrue(d["completed"])
        self.assertEqual(self.rt.ledger.report()["today_real"], 20)

    def test_rollover_uses_service_timezone_and_keeps_last_receipt(self):
        self.rt.settings.update({"timezone_offset": "-05:00"})
        with clock_at("2026-12-28T15:59:58+00:00"):
            self.rt.ledger.record(self.cap, Result(CLAIMED, amount_real=10, verified=True))
            self.rt.runner.run(ids=[DEMO_ID], action="status")
        with clock_at("2026-12-28T16:00:01+00:00"):
            service = self.service()
            self.assertEqual(service.get("daily", {}).get("date"), "2026-12-29")
            self.assertEqual(service["daily"]["status"], "UNKNOWN")
            self.assertEqual(service["daily"]["received"], 0)
            self.assertEqual(service["last_status"], CLAIMED)

    def test_newer_failure_and_old_import_do_not_erase_proof(self):
        with clock_at("2026-12-28T09:00:00+08:00"):
            self.rt.ledger.record(self.cap, Result(CLAIMED, amount_real=9, verified=True))
            self.rt.ledger.record(self.cap, Result(FAILED, error_code="NETWORK"))
            self.rt.ledger.import_cloud_rows([{"service_id": DEMO_ID, "ts": "2026-12-20 06:00:00",
                                               "status": ALREADY, "verified": True}], trusted=True)
            item = self.service()
            self.assertEqual(item["last_status"], FAILED)
            self.assertTrue(item["daily"]["completed"])
            self.assertEqual(item["daily"]["received"], 9)

    def test_unsigned_or_unverified_claim_is_not_completed(self):
        with clock_at("2026-12-28T09:00:00+08:00"):
            self.rt.ledger.import_cloud_rows([{"service_id": DEMO_ID, "ts": "2026-12-28 07:00:00",
                                               "status": CLAIMED, "verified": True, "amount_real": 15}])
            d = self.service().get("daily", {})
            self.assertEqual(d.get("status"), "UNVERIFIED")
            self.assertFalse(d["completed"])
            self.assertEqual(d["received"], 0)

    def test_missing_quota_does_not_fall_back_to_reward(self):
        raw = self.cap.raw
        raw["status_request"].pop("quota", None)
        self.rt.registry.save_user(raw)
        self.rt.runner.run(ids=[DEMO_ID], action="status")
        d = self.service().get("daily", {})
        self.assertIn("quota", d)
        self.assertIsNone(d["quota"])

    def test_no_business_match_is_not_ready(self):
        raw = self.cap.raw
        raw["status_request"]["ready"]["field"] = "absent"
        self.rt.registry.save_user(raw)
        item = self.rt.runner.run(ids=[DEMO_ID], action="status")["results"][0]
        self.assertEqual(item["status"], "UNVERIFIED")

    def test_invalid_quota_mapping_and_time_rejected(self):
        for quota in (None, {"remaining": ""}, {"remaining": 4}, {"remaining": "x", "limit": []}):
            raw = build_demo_manifest(self.platform.base_url)
            raw["status_request"]["quota"] = quota
            self.assertTrue(any("quota" in e for e in validate_manifest(raw)))
        raw = build_demo_manifest(self.platform.base_url)
        raw["refresh_at"] = "24:10"
        self.assertTrue(any("refresh_at" in e for e in validate_manifest(raw)))

    def test_only_numeric_balances_allowed(self):
        for field in ("checked_in", "msg", "data.absent"):
            raw = self.cap.raw
            raw["status_request"]["quota"] = {"remaining": field}
            self.rt.registry.save_user(raw)
            self.rt.runner.query_status_one(DEMO_ID)
            daily = self.service().get("daily", {})
            self.assertIn("quota", daily)
            self.assertIsNone(daily["quota"])

    def test_refresh_boundary_expires_cached_status(self):
        raw = self.cap.raw
        raw["refresh_at"] = "10:00"
        self.rt.registry.save_user(raw)
        with clock_at("2026-12-28T09:59:00+08:00"):
            self.rt.runner.query_status_one(DEMO_ID)
            self.assertEqual(self.service().get("daily", {}).get("next_refresh"), "2026-12-28 10:00")
        with clock_at("2026-12-28T10:00:00+08:00"):
            d = self.service()["daily"]
            self.assertEqual(d["next_refresh"], "2026-12-29 10:00")
            self.assertEqual(d["status"], "UNKNOWN")
            self.assertIsNone(d["quota"])

    def test_trae_inactive_campaign_is_not_ready(self):
        adapter = TraeCNAdapter()
        with mock.patch.object(adapter, "_headers", return_value={}), \
                mock.patch.object(adapter, "_status", return_value={"enable": False, "checked_in": False}):
            self.assertEqual(adapter.status(None).status, "UNAVAILABLE")

    def test_qoder_does_not_invent_unknown_reward(self):
        adapter = QoderCNAdapter()
        items = [{"id": "test", "kind": "CREDITS", "action": "", "status": "CLAIMED", "amount": 0}]
        with mock.patch.object(adapter, "_token", return_value="example"), \
                mock.patch.object(adapter, "_campaigns", return_value=items):
            result = adapter.status(None)
            self.assertFalse(result.amount)
            self.assertNotIn("100", result.message)

    def test_qoder_verification_requires_the_same_campaign(self):
        adapter = QoderCNAdapter()
        old = {"id": "old", "kind": "CREDITS", "action": "", "status": "CLAIMED", "amount": 12}
        offer = dict(old, id="new", status="CLAIMABLE", amount=30)
        with mock.patch.object(adapter, "_token", return_value="example"), \
                mock.patch.object(adapter, "_campaigns", return_value=[old, offer]), \
                mock.patch("signpilot.builtin.adapters._qd_req", return_value=(200, {"status": "CLAIMED"})):
            result = self.rt.runner._execute_builtin(BuiltinCapability(adapter), "claim")
            self.assertEqual(result.status, FAILED)
            self.assertEqual(result.error_code, "VERIFY_FAILED")
            self.assertEqual(result.amount_real, 0)

    def test_qoder_verified_amount_comes_from_same_campaign(self):
        adapter = QoderCNAdapter()
        offer = {"id": "id1", "kind": "CREDITS", "action": "", "status": "CLAIMABLE", "amount": 30}
        claimed = dict(offer, status="CLAIMED", amount=22)
        with mock.patch.object(adapter, "_token", return_value="example"), \
                mock.patch.object(adapter, "_campaigns", side_effect=[[offer], [claimed]]), \
                mock.patch("signpilot.builtin.adapters._qd_req", return_value=(200, {"status": "CLAIMED"})):
            result = self.rt.runner._execute_builtin(BuiltinCapability(adapter), "claim")
            self.assertTrue(result.verified)
            self.assertEqual(result.amount_real, 22)

    def test_update_login_removes_old_query_from_board(self):
        srv = ApiServer(self.rt)
        srv.start()
        self.addCleanup(srv.stop)
        self.rt.runner.query_status_one(DEMO_ID)
        self.assertEqual(self.service()["daily"]["status"], "READY")
        http_post(f"http://127.0.0.1:{srv.port}/api/vault/set",
                  {"key": "demo_station.token", "value": "another-account"}, {"X-SignPilot-Token": srv.token})
        self.assertIsNone(self.service()["daily"]["quota"])
        self.assertEqual(self.service()["daily"]["status"], "UNKNOWN")

    def test_ready_does_not_requeue_a_completed_reward_in_same_period(self):
        self.rt.ledger.record(self.cap, Result(CLAIMED, amount_real=9, verified=True))
        self.rt.runner.query_status_one(DEMO_ID)
        d = self.service()["daily"]
        self.assertTrue(d["completed"])
        self.assertFalse(d["can_batch"])

    def test_before_refresh_unavailable_is_not_a_day_long_block(self):
        raw = self.cap.raw
        raw["refresh_at"] = "10:00"
        cap = self.rt.registry.save_user(raw)
        with clock_at("2026-12-28T09:45:00+08:00"):
            self.rt.ledger.record(cap, Result("UNAVAILABLE"))
            self.assertFalse(self.service()["daily"]["can_batch"])
        with clock_at("2026-12-28T10:01:00+08:00"):
            self.assertTrue(self.service()["daily"]["can_batch"])
