import datetime
import json
import os
from pathlib import Path
from unittest import mock

from tests.helpers import DEMO_ID, RuntimeCase, DemoPlatform, http_post
from signpilot.core.models import CLAIMED, Result
from signpilot.interfaces.http_api import ApiServer
from signpilot.interfaces.scheduler import DailyScheduler
from signpilot.infra.agent_scan import scan_installed_agents


class TestDailyFollowup(RuntimeCase):
    def test_already_before_received_does_not_discard_late_amount(self):
        platform = DemoPlatform().start()
        self.addCleanup(platform.stop)
        cap = self.add_demo(platform)
        self.rt.ledger.record(cap, Result("ALREADY", verified=True))
        self.rt.ledger.record(cap, Result(CLAIMED, amount_real=20, verified=True))
        self.assertEqual(self.rt.ledger.report()["today_real"], 20)

    def test_legacy_duplicate_amount_is_counted_once_without_mutating_rows(self):
        platform = DemoPlatform().start()
        self.addCleanup(platform.stop)
        cap = self.add_demo(platform)
        self.rt.ledger.record(cap, Result(CLAIMED, amount_real=20, verified=True))
        with self.rt.storage.connect() as conn:
            conn.execute("INSERT INTO runs (id, ts, date, service_id, action, status, verified, amount_real, runner) "
                         "SELECT 'old_cloud', ts, date, service_id, action, status, verified, amount_real, 'cloud' FROM runs")
        report = self.rt.ledger.report()
        self.assertEqual(report["today_real"], 20)
        self.assertEqual(report["by_service"][0]["real"], 20)
        self.assertEqual(len(self.rt.ledger.recent()), 2)

    def test_missed_slot_is_not_replayed_after_current_slot(self):
        cfg = {"schedule_enabled": True, "schedule_times": "08:00,10:00", "schedule_catchup": True}
        fired = []
        file = os.path.join(self.tmp, "slots.json")
        now = datetime.datetime.now().replace(hour=10, minute=1, second=0)
        first = DailyScheduler(lambda: cfg, fired.append, file)
        self.assertEqual(first.check_once(now), ["10:00"])
        reopened = DailyScheduler(lambda: cfg, fired.append, file)
        self.assertEqual(reopened.check_once(now + datetime.timedelta(seconds=15)), [])
        self.assertEqual(len(fired), 1)

    def test_scheduler_can_stop_and_join(self):
        thread = DailyScheduler(lambda: {}, lambda _: None)
        thread.start()
        thread.stop()
        thread.join(2)
        self.assertFalse(thread.is_alive())

    def test_scan_does_not_offer_disabled_adapter(self):
        (Path(self.tmp) / "WorkBuddy").mkdir()
        data = scan_installed_agents(extra_roots=[self.tmp], reg_names=[], ext_names=[], isolated=True)
        item = next(x for x in data["installed"] if x["key"] == "workbuddy")
        self.assertEqual(item["support"], "disabled")
        self.assertIn("禁用", item["note"])

    def test_pending_desktop_approval_visible_without_code_and_consumable_once(self):
        platform = DemoPlatform().start()
        self.addCleanup(platform.stop)
        self.add_demo(platform, risk="medium")
        srv = ApiServer(self.rt)
        srv.start()
        self.addCleanup(srv.stop)
        res = self.rt.runner.run(ids=[DEMO_ID], channel="desktop")
        pending = srv.state_payload().get("pending_approval")
        self.assertIsNotNone(pending)
        self.assertEqual(pending["approval_id"], res["approval_id"])
        self.assertEqual([s["service"] for s in pending["scopes"]], [DEMO_ID])
        code = self.approver.reveal_code()
        self.assertEqual(set(pending), {"approval_id", "expires_in", "scopes"})
        self.assertNotIn('"' + code + '"', json.dumps(pending))
        auth = {"X-SignPilot-Token": srv.token}
        url = f"http://127.0.0.1:{srv.port}/api/claim"
        body = {"ids": [DEMO_ID], "approval_code": code, "approval_id": "stale"}
        self.assertFalse(json.loads(http_post(url, body, auth)[1])["ok"])
        self.assertEqual(self.rt.ledger.recent(), [])
        body["approval_id"] = pending["approval_id"]
        result = json.loads(http_post(url, body, auth)[1])
        self.assertEqual(result["results"][0]["status"], CLAIMED)
        self.assertIsNone(srv.state_payload()["pending_approval"])
        self.assertFalse(json.loads(http_post(url, body, auth)[1])["ok"])
        self.assertEqual(len(self.rt.ledger.recent()), 1)

    def test_headless_or_expired_request_not_presented_as_ready(self):
        platform = DemoPlatform().start()
        self.addCleanup(platform.stop)
        self.add_demo(platform, risk="medium")
        srv = ApiServer(self.rt)
        self.rt.approvals.prompter = None
        self.rt.runner.run(ids=[DEMO_ID], channel="desktop")
        self.assertIsNone(srv.state_payload().get("pending_approval", "missing"))
        self.rt.approvals.prompter = self.approver
        with mock.patch("time.time", return_value=2000000000):
            self.rt.runner.run(ids=[DEMO_ID], channel="desktop")
            self.assertIsNotNone(srv.state_payload()["pending_approval"])
        with mock.patch("time.time", return_value=2000000061):
            self.assertIsNone(srv.state_payload()["pending_approval"])

    def test_completed_platform_excluded_from_tray_and_scheduled_batches(self):
        platform = DemoPlatform().start()
        self.addCleanup(platform.stop)
        cap = self.add_demo(platform)
        item = next(s for s in self.rt.state_services() if s["id"] == DEMO_ID)
        self.assertTrue(item["daily"].get("can_batch"))
        self.rt.ledger.record(cap, Result(CLAIMED, amount_real=20, verified=True))
        self.assertNotIn(DEMO_ID, self.rt.daily_targets())
        self.assertEqual(platform.state.snapshot()["calls"], [])

    def test_same_reward_not_counted_twice_across_cloud_and_local(self):
        platform = DemoPlatform().start()
        self.addCleanup(platform.stop)
        cap = self.add_demo(platform)
        self.rt.ledger.record(cap, Result(CLAIMED, amount_real=20, verified=True))
        receipt = self.rt.ledger.recent()[0]
        result = self.rt.ledger.import_cloud_rows([receipt], trusted=True)
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(self.rt.ledger.report()["today_real"], 20)
        self.assertTrue(self.rt.ledger.verify_chain()["ok"])

    def test_cloud_first_then_local_same_reward_counts_once(self):
        platform = DemoPlatform().start()
        self.addCleanup(platform.stop)
        cap = self.add_demo(platform)
        self.rt.ledger.import_cloud_rows([{"service_id": DEMO_ID, "status": CLAIMED,
                                          "verified": True, "amount_real": 20}], trusted=True)
        self.rt.ledger.record(cap, Result(CLAIMED, amount_real=20, verified=True))
        self.assertEqual(self.rt.ledger.report()["today_real"], 20)
        self.assertEqual(self.rt.ledger.recent()[0]["status"], "DUPLICATE")
        self.assertTrue(self.rt.ledger.verify_chain()["ok"])
