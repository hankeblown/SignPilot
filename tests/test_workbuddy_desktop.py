"""Offline integration of the Windows-only client. No WorkBuddy account or UI is accessed."""
import json
from unittest import mock

from signpilot.interfaces.http_api import ApiServer
from signpilot.core.models import ALREADY, CLAIMED, READY, UNVERIFIED, UNAVAILABLE
from tests.helpers import RuntimeCase, http_post
from tests.test_daily_board import clock_at


class DesktopRewardsTests(RuntimeCase):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.answer = "ready:100"

        def client(action, timeout):
            self.calls.append(action)
            return self.answer

        self.rt.registry.workbuddy_client = client
        self.rt.registry.scan()

    def service(self):
        return next(s for s in self.rt.state_services() if s["id"] == "workbuddy")

    def check(self):
        return self.rt.runner.run(ids=["workbuddy"], action="status")["results"][0]

    def claim(self):
        return self.approve_and_run(ids=["workbuddy"], channel="api", pending_only=True)

    def test_refresh_is_passive_and_query_cannot_claim(self):
        service = self.service()
        self.assertTrue(service["enabled"])
        self.assertEqual(service["risk"], "high")
        self.assertEqual(self.calls, [])
        self.assertEqual(self.check()["status"], READY)
        self.assertEqual(self.calls, ["status"])
        self.assertEqual(self.rt.ledger.recent(), [])
        self.assertEqual(self.service()["daily"]["stage"], "ready")

    def test_claim_needs_real_approval_channel_and_same_day_is_excluded(self):
        first = self.rt.runner.run(ids=["workbuddy"], channel="api", pending_only=True)
        self.assertTrue(first["needs_confirmation"])
        self.assertEqual(self.calls, [])
        self.answer = "claimed:100"
        result = self.rt.runner.run(ids=["workbuddy"], channel="api", pending_only=True,
                                    approval_id=first["approval_id"], approval_code=self.approver.reveal_code())
        item = result["results"][0]
        self.assertEqual(item["status"], CLAIMED)
        self.assertTrue(item["verified"])
        self.assertEqual(item["amount_real"], 0, "card promise is not a balance receipt")
        self.assertEqual(item["amount_estimated"], 100)
        self.assertTrue(self.service()["daily"]["completed"])
        self.assertEqual(self.claim()["results"], [])
        self.assertEqual(self.calls, ["claim"])

    def test_already_received_is_never_another_claim(self):
        self.answer = "already"
        item = self.check()
        self.assertEqual(item["status"], ALREADY)
        self.assertTrue(item["verified"])
        self.assertEqual(self.claim()["results"], [])
        self.assertEqual(self.calls, ["status"])

    def test_expired_login_and_absent_card_do_not_mean_success(self):
        self.answer = "login"
        self.assertEqual(self.check()["error_code"], "AUTH_EXPIRED")
        self.assertEqual(self.service()["daily"]["stage"], "login")
        self.answer = "no_offer"
        self.assertEqual(self.check()["status"], UNAVAILABLE)
        self.assertFalse(self.service()["daily"]["completed"])
        self.assertEqual(self.claim()["results"], [])
        self.assertEqual(self.calls, ["status", "status"])

    def test_no_replay_after_ambiguous_delivery(self):
        self.answer = "uncertain"
        self.assertEqual(self.claim()["results"][0]["status"], UNVERIFIED)
        self.assertFalse(self.service()["daily"]["can_batch"])
        self.assertEqual(self.claim()["results"], [])
        self.assertEqual(self.calls, ["claim"])

    def test_station_only_never_requests_an_approval_or_activates_the_client(self):
        self.answer = "station"
        self.assertNotEqual(self.check()["status"], READY)
        self.assertEqual(self.service()["daily"]["error_code"], "WB_STATION")
        self.assertFalse(self.service()["daily"]["can_batch"])
        self.assertEqual(self.calls, ["status"])
        self.assertEqual(self.claim()["results"], [])
        self.assertFalse(self.approver.calls)
        self.answer = "already"
        self.assertEqual(self.check()["status"], ALREADY)
        self.assertEqual(self.calls, ["status", "status"])
        self.assertEqual(self.rt.ledger.recent(), [])

    def test_card_rotates_after_approval_without_waking_or_claiming(self):
        self.assertEqual(self.check()["status"], READY)
        self.answer = "station"
        item = self.claim()["results"][0]
        self.assertEqual((item["status"], item["error_code"]), ("SKIPPED", "WB_STATION"))
        self.assertEqual(self.calls, ["status", "claim"])
        self.assertEqual(self.service()["daily"]["stage"], "station")
        self.assertEqual(self.rt.ledger.recent(), [])
        self.assertFalse(self.service()["daily"]["can_batch"])

    def test_fresh_station_replaces_an_old_window_error_even_after_upgrade(self):
        with clock_at("2026-12-29T11:25:00+08:00"):
            for state in ("closed", "background", "hidden", "timeout", "blocked", "changed", "no_offer", "login"):
                with self.subTest(state=state):
                    self.answer = state
                    self.check()
                    self.answer = "station"
                    self.check()
                    daily = self.service()["daily"]
                    self.assertEqual(daily["error_code"], "WB_STATION")
                    self.assertEqual(daily["stage"], "station")
                    self.assertFalse(daily["can_batch"])
            # Reproduce a row written by v2.6.4, without querying again.
            with self.rt.storage.connect() as conn:
                conn.execute("UPDATE status_cache SET hold_at=checked_at, hold_status='UNAVAILABLE', "
                             "hold_error='WB_CLOSED' WHERE service_id='workbuddy'")
            self.assertEqual(self.service()["daily"]["stage"], "station")
        with clock_at("2026-12-29T11:31:00+08:00"):
            self.assertEqual(self.service()["daily"]["stage"], "unchecked")
        self.assertFalse(self.rt.ledger.recent())
        self.assertNotIn("claim", self.calls)

    def test_window_errors_expire_and_do_not_erase_an_already_claimed_day(self):
        with clock_at("2026-12-29T11:25:00+08:00"):
            self.answer = "closed"
            self.check()
        with clock_at("2026-12-29T11:31:00+08:00"):
            self.assertEqual(self.service()["daily"]["stage"], "unchecked")
            for answer in ("already", "hidden", "station", "closed", "no_offer"):
                self.answer = answer
                self.check()
                self.assertTrue(self.service()["daily"]["completed"])
                self.assertNotIn("workbuddy", self.rt.daily_targets())
            self.assertEqual(self.claim()["results"], [])
            self.assertNotIn("claim", self.calls)

    def test_silent_skip_keeps_the_original_confirmation_time_until_midnight(self):
        with clock_at("2026-12-29T11:20:00+08:00"):
            self.answer = "already"
            self.check()
        with clock_at("2026-12-29T12:42:01+08:00"):
            for reply in ("station", "timeout", "background", "closed"):
                self.answer = reply
                self.check()
                day = self.service()["daily"]
                self.assertTrue(day["completed"])
                self.assertEqual(day["checked_at"], "2026-12-29 11:20:00")
                # A cache hit is not a new client observation.
                self.assertEqual(day["last_checked_at"], "2026-12-29 11:20:00")
                self.assertEqual(self.calls, ["status"])
        with clock_at("2026-12-30T00:01:00+08:00"):
            self.assertFalse(self.service()["daily"]["completed"])
            self.assertIsNone(self.service()["daily"]["checked_at"])
        self.assertEqual(self.rt.ledger.recent(), [])

    def test_station_does_not_authorize_replay_after_missing_receipt(self):
        self.answer = "uncertain"
        self.assertEqual(self.claim()["results"][0]["error_code"], "WB_UNCERTAIN")
        for status in ("station", "hidden", "station", "ready:100"):
            self.answer = status
            self.check()
            self.assertEqual(self.service()["daily"]["error_code"], "WB_UNCERTAIN")
            self.assertFalse(self.service()["daily"]["can_batch"])
        self.assertEqual(self.claim()["results"], [])
        self.assertEqual(self.calls.count("claim"), 1)
        self.answer = "already"
        self.check()
        self.assertTrue(self.service()["daily"]["completed"])

    def test_closed_client_and_changed_card_have_actionable_diagnostics(self):
        for reply, expected in (("closed", "WB_CLOSED"), ("blocked", "WB_BLOCKED"),
                                ("background", "WB_BACKGROUND"),
                                ("unreadable", "WB_UNREADABLE"),
                                ("hidden", "WB_HIDDEN"), ("timeout", "WB_TIMEOUT"),
                                ("no_offer", "WB_NO_OFFER"), ("changed", "WB_CHANGED")):
            with self.subTest(reply=reply):
                self.answer = reply
                self.check()
                self.assertEqual(self.service()["daily"]["error_code"], expected)
                self.assertFalse(self.service()["daily"]["can_batch"])

    def test_background_client_is_distinct_from_exit_and_only_an_explicit_check_restores_it(self):
        self.answer = "background"
        self.assertEqual(self.check()["error_code"], "WB_BACKGROUND")
        self.assertFalse(self.service()["daily"]["can_batch"])
        self.assertEqual(self.claim()["results"], [])
        self.assertEqual(self.calls, ["status"])
        self.answer = "already"
        result = self.rt.runner.query_status_one("workbuddy", show_client=True)
        self.assertEqual(result.status, ALREADY)
        self.assertEqual(self.calls, ["status", "show_status"])
        self.assertTrue(self.service()["daily"]["completed"])
        self.assertFalse(self.rt.ledger.recent())

    def test_query_rejects_claim_output_and_malformed_data(self):
        for reply in ["claimed:100", "ready:-1", "ready:0", "ready:100\nignored", "token-example", ""]:
            self.answer = reply
            with self.subTest(reply=reply):
                item = self.check()
                self.assertNotIn(item["status"], (READY, CLAIMED, ALREADY))
                self.assertNotIn("token-example", json.dumps(item))

    def test_disabled_or_untrusted_contexts_never_run_the_client(self):
        self.rt.settings.update({"disabled_builtins": ["workbuddy"]})
        self.rt.registry.scan()
        self.assertFalse(self.service()["enabled"])
        self.assertEqual(self.claim()["results"], [])
        self.check()
        self.rt.runner.run(ids=["workbuddy"], channel="cloud", runner="cloud")
        self.assertEqual(self.calls, [])

    def test_agent_scan_offers_native_support_only_with_the_desktop_client(self):
        server = ApiServer(self.rt)
        server.start()
        self.addCleanup(server.stop)
        scan = {"installed": [{"recipe_id": "workbuddy", "support": "disabled"}]}
        with mock.patch("signpilot.infra.agent_scan.scan_installed_agents", return_value=scan):
            status, body = http_post(f"http://127.0.0.1:{server.port}/api/agents/scan", {},
                                     {"X-SignPilot-Token": server.token})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["installed"][0]["support"], "native")
        self.assertEqual(self.calls, [])

    def test_foreground_check_requires_an_explicit_single_desktop_target(self):
        server = ApiServer(self.rt)
        server.start()
        self.addCleanup(server.stop)
        url = f"http://127.0.0.1:{server.port}/api/status"
        auth = {"X-SignPilot-Token": server.token}
        status, _ = http_post(url, {"ids": ["workbuddy", "other"], "show_client": True}, auth)
        self.assertEqual(status, 400)
        status, _ = http_post(url, {"ids": ["workbuddy"], "show_client": True}, {})
        self.assertEqual(status, 403)
        self.assertEqual(self.calls, [])
        status, body = http_post(url, {"ids": ["workbuddy"], "show_client": True}, auth)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["results"][0]["status"], READY)
        self.assertEqual(self.calls, ["show_status"])
        self.assertEqual(self.rt.ledger.recent(), [])
        self.assertEqual(self.service()["daily"]["stage"], "ready")

    def test_only_explicit_station_reads_have_extra_time_for_a_slow_restore(self):
        server = ApiServer(self.rt)
        server.start()
        self.addCleanup(server.stop)
        url = f"http://127.0.0.1:{server.port}/api/status"
        auth = {"X-SignPilot-Token": server.token}
        target = {"ids": ["workbuddy"]}
        client = mock.Mock(return_value="already")
        self.rt.registry.workbuddy_client = client
        self.rt.registry.scan()
        for display, setting, expected in ((True, 15, 9), (False, 15, 6), (True, 3, 3)):
            self.rt.runner.board.forget("workbuddy")  # Exercise the actual reader in each case.
            self.rt.settings.update({"timeout_sec": setting})
            status, body = http_post(url, {**target, "show_client": display}, auth)
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["results"][0]["status"], ALREADY)
            client.assert_called_once_with("show_status" if display else "status", expected)
            client.reset_mock()
        self.assertEqual(self.rt.ledger.recent(), [])
