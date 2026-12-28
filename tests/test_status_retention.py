"""Read-only status, eligibility and balances have separate lifetimes."""
import contextlib
import io
import json
from argparse import Namespace
from unittest import mock

from signpilot.core.models import (
    ALREADY, CLAIMED, E_AUTH, E_NETWORK, E_POLICY, E_RATE, E_VERIFY,
    FAILED, READY, UNAVAILABLE, UNVERIFIED, Result,
)
from signpilot.runtime import Runtime
from signpilot.interfaces import cli
from signpilot.interfaces.http_api import ApiServer
from tests.helpers import DEMO_ID, RuntimeCase, build_demo_manifest, DEMO_TOKEN, http_post
from tests.test_daily_board import clock_at


class TestStatusRetention(RuntimeCase):
    def setUp(self):
        super().setUp()
        self.raw = build_demo_manifest("http://127.0.0.1:12345")
        self.raw["utc_offset"] = "+08:00"
        self.cap = self.rt.registry.save_user(self.raw)
        self.rt.vault.set("demo_station.token", DEMO_TOKEN)

    def state(self, rt=None):
        return next(x["daily"] for x in (rt or self.rt).state_services() if x["id"] == DEMO_ID)

    def query(self, status, error="", verified=True):
        result = Result(status, "never-store-this-message", verified=verified and status == ALREADY,
                        error_code=error, detail="private-debug", extra={
                            "quota": {"remaining": 987654321, "unit": "private-unit"},
                            "account": "private-account"})
        with mock.patch.object(self.rt.runner, "_execute", return_value=result) as execute:
            self.rt.runner.run(ids=[DEMO_ID], action="status")
            self.assertEqual(execute.call_args.args[1], "status")

    def test_confirmation_lasts_until_midnight_but_quota_only_five_minutes(self):
        with clock_at("2026-12-28T11:30:00+08:00"):
            self.query(ALREADY)
        with clock_at("2026-12-28T11:34:59+08:00"):
            self.assertEqual(self.state()["quota"]["remaining"], 987654321)
        with clock_at("2026-12-28T11:35:00+08:00"):
            d = self.state()
            self.assertIsNone(d["quota"])
            self.assertTrue(d["completed"])
            self.assertEqual(d["stage"], "done")
            self.assertEqual(d["received"], 0)
            self.assertEqual(d["checked_at"], "2026-12-28 11:30:00")
            self.assertNotIn(DEMO_ID, self.rt.daily_targets())
            self.assertEqual(self.rt.ledger.recent(), [])
            self.assertEqual(self.rt.ledger.report()["today_real"], 0)
        with clock_at("2026-12-29T00:00:00+08:00"):
            self.assertEqual(self.state()["stage"], "unchecked")
            self.assertFalse(self.state()["completed"])

    def test_held_status_survives_restart_without_saving_quota_or_responses(self):
        with clock_at("2026-12-28T11:30:00+08:00"):
            self.query(ALREADY)
            reopened = Runtime(self.tmp)
            d = self.state(reopened)
            self.assertTrue(d["completed"])
            self.assertIsNone(d["quota"])
            self.assertNotIn(DEMO_ID, reopened.daily_targets())
            with self.rt.storage.connect() as conn:
                rows = [dict(x) for x in conn.execute("SELECT * FROM status_cache")]
            self.assertEqual(len(rows), 1)
            for forbidden in ("987654321", "private-", "never-store", DEMO_TOKEN):
                self.assertNotIn(forbidden, json.dumps(rows))

    def test_no_offer_or_login_or_unverified_do_not_rejoin_batch_on_expiry(self):
        for status, code, stage in [(UNAVAILABLE, "", "waiting"), (FAILED, E_AUTH, "login"),
                                    (FAILED, E_POLICY, "attention"), (FAILED, E_RATE, "attention"),
                                    (FAILED, E_VERIFY, "attention"), (UNVERIFIED, "", "attention")]:
            with self.subTest(status=status, code=code):
                self.rt.runner.board.forget(DEMO_ID)
                with clock_at("2026-12-28T11:30:00+08:00"):
                    self.query(status, code)
                with clock_at("2026-12-28T13:10:00+08:00"):
                    self.assertNotIn(DEMO_ID, self.rt.daily_targets())
                    self.assertEqual(self.state()["stage"], stage)
                    self.assertTrue(self.state()["can_check"])
                    self.query(READY)
                    self.assertEqual(self.state()["stage"], "ready")
                    self.assertIn(DEMO_ID, self.rt.daily_targets())

    def test_unverified_already_is_not_completion(self):
        with clock_at("2026-12-28T11:30:00+08:00"):
            self.query(ALREADY, verified=False)
            self.assertFalse(self.state()["completed"])
            self.assertEqual(self.state()["status"], UNVERIFIED)
            self.assertNotIn(DEMO_ID, self.rt.daily_targets())

    def test_failed_poll_preserves_confirmation_and_new_ready_clears_it(self):
        with clock_at("2026-12-28T11:30:00+08:00"):
            self.query(ALREADY)
        with clock_at("2026-12-28T11:45:00+08:00"):
            self.query(FAILED, E_NETWORK)
            self.assertTrue(self.state()["completed"])
            self.assertEqual(self.state()["check_error"], E_NETWORK)
            self.assertNotIn(DEMO_ID, self.rt.daily_targets())
        with clock_at("2026-12-28T13:00:00+08:00"):
            self.assertTrue(self.state()["completed"])
            self.query(READY)
            self.assertTrue(self.state()["can_batch"])

    def test_platform_refresh_releases_hold_at_exact_boundary(self):
        self.raw["refresh_at"] = "10:00"
        self.rt.registry.save_user(self.raw)
        for status in (UNAVAILABLE, ALREADY):
            with self.subTest(status=status):
                self.rt.runner.board.forget(DEMO_ID)
                with clock_at("2026-12-28T10:01:00+08:00"):
                    self.query(status)
                with clock_at("2026-12-29T09:59:59+08:00"):
                    self.assertNotIn(DEMO_ID, self.rt.daily_targets())
                    self.assertFalse(self.state()["completed"])
                    self.assertEqual(self.state()["stage"], "waiting")
                with clock_at("2026-12-29T10:00:00+08:00"):
                    self.assertEqual(self.state()["stage"], "unchecked")
                    self.assertIn(DEMO_ID, self.rt.daily_targets())

    def test_receipt_from_previous_day_can_hold_but_never_credit_today(self):
        self.raw["refresh_at"] = "10:00"
        cap = self.rt.registry.save_user(self.raw)
        with clock_at("2026-12-28T11:00:00+08:00"):
            self.rt.ledger.record(cap, Result(CLAIMED, verified=True, amount_real=15))
        with clock_at("2026-12-29T09:59:59+08:00"):
            self.assertNotIn(DEMO_ID, self.rt.daily_targets())
            self.assertEqual(self.state()["received"], 0)
            self.assertFalse(self.state()["completed"])
        with clock_at("2026-12-29T10:00:00+08:00"):
            self.assertIn(DEMO_ID, self.rt.daily_targets())

    def test_live_marker_is_invalidated_by_recipe_change_clock_reversal_or_forget(self):
        with clock_at("2026-12-28T11:30:00+08:00"):
            self.query(ALREADY)
        with clock_at("2026-12-28T11:29:59+08:00"):
            self.assertFalse(self.state()["completed"])
        with clock_at("2026-12-28T11:31:00+08:00"):
            self.raw["name"] = "changed"
            self.rt.registry.save_user(self.raw)
            self.assertFalse(self.state()["completed"])
            self.query(ALREADY)
            reopened = Runtime(self.tmp)
            self.assertTrue(self.state(reopened)["completed"])
            self.rt.runner.board.forget(DEMO_ID)
            self.assertFalse(self.state(reopened)["completed"])

    def test_renewed_login_is_required_even_across_midnight(self):
        with clock_at("2026-12-28T23:59:59+08:00"):
            self.query(FAILED, E_AUTH)
        with clock_at("2026-12-29T00:01:00+08:00"):
            self.assertEqual(self.state()["stage"], "login")
            self.assertNotIn(DEMO_ID, self.rt.daily_targets())
            self.query(READY)
            self.assertIn(DEMO_ID, self.rt.daily_targets())

    def test_pending_queue_is_rechecked_inside_run_lock_and_respects_empty_selection(self):
        self.rt.runner.board.observe(self.cap, Result(UNAVAILABLE))
        pending = self.rt.daily_targets
        active = []

        def targets():
            active.append(self.rt.runner.active)
            return pending()

        with mock.patch.object(self.rt.runner, "daily_targets", targets):
            for ids in ([], [DEMO_ID]):
                plan = self.rt.runner.run(ids=ids, pending_only=True, dry_run=True)
                self.assertEqual(plan["plan"], [])
                self.assertEqual(plan["needs_confirmation"], [])
        self.assertTrue(active and all(active))

    def test_approval_cannot_requeue_service_completed_while_dialog_is_open(self):
        server = ApiServer(self.rt)
        server.start()
        self.addCleanup(server.stop)
        url = f"http://127.0.0.1:{server.port}/api/claim"
        auth = {"X-SignPilot-Token": server.token}
        data = {"ids": [DEMO_ID], "pending_only": True}
        pending = json.loads(http_post(url, data, auth)[1])
        self.assertTrue(pending.get("needs_confirmation"))
        data.update(approval_id=pending["approval_id"], approval_code=self.approver.reveal_code())
        self.rt.runner.board.observe(self.cap, Result(ALREADY, verified=True))
        with mock.patch.object(self.rt.runner, "_execute", return_value=Result(READY)) as execute:
            response = json.loads(http_post(url, data, auth)[1])
        self.assertTrue(response["ok"])
        execute.assert_not_called()
        self.assertEqual(response["results"], [])
        self.assertEqual(self.rt.ledger.recent(), [])
        self.assertTrue(self.state()["completed"])

    def test_previous_query_timestamp_is_distinct_from_current_balance(self):
        with clock_at("2026-12-28T11:30:00+08:00"):
            self.query(READY)
        with clock_at("2026-12-28T12:00:00+08:00"):
            state = self.state()
            self.assertEqual(state["last_checked_at"], "2026-12-28 11:30:00")
            self.assertIsNone(state["quota"])
            self.assertEqual(state["status"], "UNKNOWN")
            self.assertEqual(state["stage"], "unchecked")
            self.assertNotIn(DEMO_ID, self.rt.runner.board._quotas)

    def test_cli_credential_change_invalidates_only_its_own_query_across_processes(self):
        with clock_at("2026-12-28T11:30:00+08:00"):
            self.query(ALREADY)
            with mock.patch.object(cli, "_rt", return_value=Runtime(self.tmp)), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.cmd_vault(Namespace(vault_cmd="set", key="other.token", value="other")), 0)
                self.assertTrue(self.state()["completed"])
                self.assertEqual(cli.cmd_vault(Namespace(vault_cmd="set", key="demo_station.token", value="new")), 0)
            self.assertIsNone(self.state()["last_checked_at"])
            self.assertIsNone(self.state()["quota"])
            self.assertFalse(self.state()["completed"])

    def test_last_failed_retry_must_not_reopen_yesterdays_reward_before_refresh(self):
        self.raw["refresh_at"] = "10:00"
        cap = self.rt.registry.save_user(self.raw)
        with clock_at("2026-12-28T11:00:00+08:00"):
            self.rt.ledger.record(cap, Result(CLAIMED, verified=True, amount_real=15))
        with clock_at("2026-12-28T12:00:00+08:00"):
            self.rt.ledger.record(cap, Result(FAILED, error_code=E_NETWORK))
        with clock_at("2026-12-29T07:00:00+08:00"):
            self.assertFalse(self.state()["can_batch"])
            self.assertEqual(self.state()["stage"], "waiting")
            self.assertEqual(self.state()["received"], 0)
        with clock_at("2026-12-29T10:00:00+08:00"):
            self.assertTrue(self.state()["can_batch"])

    def test_invalid_hold_data_is_ignored_without_creating_receipts(self):
        self.query(ALREADY)
        with self.rt.storage.connect() as conn:
            conn.execute("UPDATE status_cache SET hold_at='not-a-time'")
        self.assertEqual(self.state()["stage"], "unchecked")
        self.assertEqual(self.rt.ledger.recent(), [])
