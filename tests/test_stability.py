import contextlib
import http.client
import io
import json
from types import SimpleNamespace
from unittest import mock

from signpilot.core.models import ALREADY, CLAIMED, FAILED, READY, UNAVAILABLE, UNVERIFIED, Result
from signpilot.interfaces.http_api import ApiServer
from signpilot.interfaces import cli
from signpilot.runtime import Runtime
from tests.helpers import RuntimeCase, http_post
from tests.test_daily_board import clock_at


class TestStability(RuntimeCase):
    def setUp(self):
        super().setUp()
        self.rt.registry.workbuddy_client = mock.Mock(return_value="already")
        self.rt.registry.scan()
        self.cap = self.rt.registry.get("workbuddy")

    def report(self, days=7):
        return self.rt.runner.stability.report(days)

    def row(self, days=7):
        return next(item for item in self.report(days)["platforms"] if item["id"] == "workbuddy")

    def record(self, status, duration, verified=False, error="", amount=0, runner="local"):
        self.rt.ledger.record(self.cap, Result(status, verified=verified, error_code=error,
                                              duration_ms=duration, amount_real=amount), runner=runner)

    def test_no_samples_no_rate(self):
        row = self.row()
        self.assertIsNone(row["claims"]["success_rate"])
        self.assertIsNone(row["checks"]["p95_ms"])
        self.assertEqual(self.report()["covered_days"], 0)

    def test_text_reports_do_not_turn_missing_data_into_percentages_or_zero_rewards(self):
        def run(cmd, days=7):
            output = io.StringIO()
            with mock.patch.object(cli, "_rt", return_value=self.rt), contextlib.redirect_stdout(output):
                self.assertEqual(cmd(SimpleNamespace(json=False, days=days)), 0)
            return output.getvalue()

        self.assertNotIn("None%", run(cli.cmd_report))
        self.assertIn("连续 0 天", run(cli.cmd_stability))
        self.record(CLAIMED, 333, True)
        report = run(cli.cmd_report)
        self.assertIn("待核对", report)
        self.assertNotIn("+0", report)
        self.assertIn("连续 1 天", run(cli.cmd_stability))

    def test_dashboard_distinguishes_unpriced_receipts_and_existing_rewards(self):
        self.record(ALREADY, 50, True)
        self.assertIsNone(self.rt.ledger.report(30)["success_rate"])
        self.record(CLAIMED, 160, True)
        rep = self.rt.ledger.report(30)
        self.assertEqual(rep["daily"][-1]["pending_amount"], 1)
        self.assertEqual(rep["heatmap"][-1]["pending_amount"], 1)
        self.assertEqual(rep["period_pending_amount"], 1)
        self.assertEqual(rep["total_pending_amount"], 1)
        self.assertEqual(rep["today_real"], 0)
        self.assertEqual(rep["success_count"], 1)

    def test_unconfirmed_attempts_do_not_inflate_dashboard_success(self):
        self.record(FAILED, 200, error="VERIFY_FAILED")
        self.record(UNVERIFIED, 190, error="CLAIM_UNCERTAIN")
        self.record(CLAIMED, 160, True, amount=25)
        rep = self.rt.ledger.report(30)
        self.assertEqual(rep["success_count"], 1)
        self.assertEqual(rep["failure_count"], 0)
        self.assertEqual(rep["uncertain_count"], 2)
        self.assertEqual(rep["success_rate"], 33.3)
        self.assertEqual(rep["daily"][-1]["pending_amount"], 0)

    def test_checks_separate_from_claims_cache_and_personal_data(self):
        self.rt.runner.run(ids=["workbuddy"], action="status")
        self.rt.runner.query_status_one("workbuddy")
        self.assertEqual(self.rt.registry.workbuddy_client.call_count, 1)
        self.assertEqual(self.row()["checks"]["attempts"], 1)
        self.assertEqual(self.row()["claims"]["attempts"], 0)
        self.assertFalse(self.rt.ledger.recent())
        self.rt.runner.stability.observe(self.cap, Result(FAILED, "private", error_code="raw-private",
                                                          duration_ms=900, extra={"token": "private"}))
        self.assertEqual(self.row()["checks"]["failure_rate"], 50.0)
        with self.rt.storage.connect() as db:
            raw = [dict(r) for r in db.execute("select * from check_samples")]
        self.assertNotIn("private", json.dumps(raw))

    def test_exclude_ineligible_duplicates_and_nonlocal_receipts(self):
        self.record(UNAVAILABLE, 12)
        self.record(ALREADY, 13, True)
        self.record(FAILED, 4, error="POLICY_DENIED")
        self.record(FAILED, 1800, runner="cloud")
        self.record(FAILED, 300)
        self.record(UNVERIFIED, 200)
        self.record(CLAIMED, 100, True, amount=25)
        self.record(CLAIMED, 99, True, amount=25)
        m = self.row()["claims"]
        self.assertEqual((m["attempts"], m["success"], m["failure"], m["uncertain"]), (3, 1, 1, 1))
        self.assertEqual((m["skipped"], m["success_rate"], m["failure_rate"]), (4, 33.3, 33.3))
        self.assertEqual((m["mean_ms"], m["p95_ms"]), (200, 300))
        self.assertEqual(self.row()["with_amount"], 1)

    def test_confirmed_claim_without_amount_not_mistaken_for_verified_points(self):
        self.record(CLAIMED, 300, True)
        row = self.row()
        self.assertEqual((row["claims"]["success"], row["with_amount"]), (1, 0))
        self.assertEqual(row["claims"]["success_rate"], 100.0)
        self.assertFalse(self.report()["complete"])

    def test_windows_boundaries_missing_dates_and_retention(self):
        for day in (1, 15, 16, 22, 23, 25, 29):
            with clock_at(f"2026-12-{day:02}T23:55:00+08:00"):
                self.rt.runner.stability.observe(self.cap, Result(READY, duration_ms=14))
        with clock_at("2026-12-29T23:56:00+08:00"):
            self.assertEqual(self.report()["covered_days"], 3)
            self.assertEqual(self.report(14)["covered_days"], 5)
            self.assertEqual(self.report(14)["consecutive_days"], 1)
            self.assertEqual(len(self.report(14)["calendar"]), 14)
            self.assertFalse(self.report(14)["complete"])
            with self.rt.storage.connect() as db:
                self.assertEqual(db.execute("select count(*) from check_samples").fetchone()[0], 5)

    def test_fourteen_real_dates_are_required_and_demo_has_no_samples(self):
        for day in range(1, 15):
            with clock_at(f"2026-12-{day:02}T01:00:00+08:00"):
                self.rt.runner.stability.observe(self.cap, Result(READY))
        with clock_at("2026-12-14T23:59:59+08:00"):
            self.assertTrue(self.report(14)["complete"])
            self.assertEqual(self.report(14)["consecutive_days"], 14)
            self.assertEqual(self.row()["covered_days"], 7)
            demo = Runtime(self.tmp, demo=True)
            self.assertEqual(demo.runner.stability.report(7)["covered_days"], 0)

    def test_skipped_window_does_not_inflate_success_rate(self):
        for code in ["WB_CLOSED", "WB_BACKGROUND", "WB_STATION"]:
            self.rt.runner.stability.observe(self.cap, Result(UNAVAILABLE, error_code=code))
        self.rt.runner.stability.observe(self.cap, Result(UNVERIFIED, error_code="WB_TIMEOUT"))
        m = self.row()["checks"]
        self.assertEqual((m["skipped"], m["attempts"], m["failure_rate"]), (3, 1, 100.0))

    def test_endpoint_read_only_validated_no_implicit_network(self):
        server = ApiServer(self.rt)
        server.start()
        self.addCleanup(server.stop)
        url = f"http://127.0.0.1:{server.port}/api/stability"
        auth = {"X-SignPilot-Token": server.token}
        self.assertEqual(http_post(url, {"days": 7}, {})[0], 403)
        for value in ("14", 6, False, 7.0, None):
            self.assertEqual(http_post(url, {"days": value}, auth)[0], 400)
        status, payload = http_post(url, {"days": 14}, auth)
        self.assertEqual((status, json.loads(payload)["days"]), (200, 14))
        self.rt.registry.workbuddy_client.assert_not_called()

    def test_expired_console_session_receives_a_complete_error_and_reconnects(self):
        server = ApiServer(self.rt)
        server.start()
        self.addCleanup(server.stop)
        client = http.client.HTTPConnection("127.0.0.1", server.port, timeout=4)
        self.addCleanup(client.close)
        client.request("POST", "/api/stability", body='{"days":7}')
        response = client.getresponse()
        self.assertEqual(response.status, 403)
        self.assertFalse(json.loads(response.read())["ok"])
        self.assertTrue(response.will_close)
        client.request("POST", "/api/stability", body='{"days":7}', headers={"X-SignPilot-Token": server.token})
        response = client.getresponse()
        self.assertTrue(json.loads(response.read())["ok"])
