"""Local desktop reminders and explicit version checks."""
import datetime as dt
import io
import json
import urllib.error
from unittest import mock

from tests.helpers import RuntimeCase, build_demo_manifest, DEMO_TOKEN, http_post
from tests.test_daily_board import clock_at
from signpilot.core.models import ALREADY, Result
from signpilot.interfaces.http_api import ApiServer
from signpilot.interfaces.scheduler import DailyScheduler, RefreshReminders
from signpilot.app.updates import check_for_updates, RELEASES


class TestRefreshReminders(RuntimeCase):
    def setUp(self):
        super().setUp()
        raw = build_demo_manifest("http://127.0.0.1:12345")
        raw.update(utc_offset="+08:00", refresh_at="10:00")
        self.cap = self.rt.registry.save_user(raw)
        # Only these test recipes can generate reminders.
        self.rt.settings.update({"disabled_builtins": ["trae_cn", "qoder_cn"]})
        self.rt.registry.scan()
        self.rt.vault.set("demo_station.token", DEMO_TOKEN)
        self.notify = mock.Mock(return_value=True)
        self.claim = mock.Mock()
        self.sched = self.scheduler()

    def scheduler(self):
        return DailyScheduler(self.rt.settings.load, self.claim,
                              reminders=RefreshReminders(self.rt, self.notify))

    def tick(self, when, scheduler=None):
        with clock_at(when):
            return (scheduler or self.sched).check_once(dt.datetime.fromisoformat(when))

    def test_opt_in_uses_platform_zone_never_claims_or_queries_and_deduplicates(self):
        self.tick("2026-12-28T02:00:00+00:00")
        self.notify.assert_not_called()
        self.rt.settings.update({"refresh_reminders": True})
        with mock.patch.object(self.rt.runner, "run") as run, mock.patch.object(self.rt.http, "request") as req:
            self.tick("2026-12-28T01:59:59+00:00")
            self.notify.assert_not_called()
            self.assertEqual(self.tick("2026-12-28T02:00:00+00:00"), [])
            self.tick("2026-12-28T02:00:15+00:00", self.scheduler())
            self.notify.assert_called_once()
            self.assertIn(self.cap.name, self.notify.call_args.args[1])
            self.tick("2026-12-29T10:00:05+08:00")
            self.assertEqual(self.notify.call_count, 2)
            run.assert_not_called()
            req.assert_not_called()
        self.claim.assert_not_called()
        self.assertEqual(self.rt.ledger.recent(), [])

    def test_no_catch_up_or_reminder_for_completed_or_disabled_services(self):
        self.rt.settings.update({"refresh_reminders": True})
        self.tick("2026-12-28T10:05:00+08:00")
        with clock_at("2026-12-29T10:00:04+08:00"):
            self.rt.runner.board.observe(self.cap, Result(ALREADY, verified=True))
        self.tick("2026-12-29T10:01:00+08:00")
        self.rt.registry.save_user(dict(self.cap.raw, enabled=False))
        self.tick("2026-12-30T10:01:00+08:00")
        self.notify.assert_not_called()

    def test_notification_error_never_delays_a_schedule(self):
        alarms = mock.Mock()
        alarms.check_once.side_effect = OSError("notification error")
        self.rt.settings.update({"refresh_reminders": True, "schedule_enabled": True,
                                 "schedule_times": "08:00"})
        s = DailyScheduler(self.rt.settings.load, self.claim, reminders=alarms)
        self.assertEqual(self.tick("2026-12-28T08:00:00+08:00", s), ["08:00"])
        alarms.check_once.assert_called_once()
        self.claim.assert_called_once()

    def test_simultaneous_slots_are_grouped_in_one_notification(self):
        self.rt.registry.save_user(dict(self.cap.raw, id="other", name="Second recipe", secrets=[]))
        self.rt.settings.update({"refresh_reminders": True})
        self.tick("2026-12-28T10:02:00+08:00")
        self.notify.assert_called_once()
        body = self.notify.call_args.args[1]
        self.assertIn(self.cap.name, body)
        self.assertIn("Second recipe", body)


class TestVersionCheck(RuntimeCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch("signpilot.app.updates.urllib.request.build_opener")
        self.open = patcher.start().return_value.open
        self.addCleanup(patcher.stop)

    def redirect(self, url):
        self.open.reset_mock()
        self.open.side_effect = urllib.error.HTTPError(RELEASES + "/latest", 302, "Found",
                                                       {"Location": url}, io.BytesIO())

    def test_version_numbers_are_not_sorted_as_text(self):
        for latest, available in (("2.6.9", False), ("2.6.10", False), ("2.6.11", True), ("3.0.0", True)):
            self.redirect(RELEASES + "/tag/v" + latest)
            check = check_for_updates("2.6.10")
            self.assertTrue(check["ok"])
            self.assertEqual(check["available"], available)
            self.assertEqual(check["latest"], latest)
            request = self.open.call_args.args[0]
            self.assertEqual((request.get_method(), request.full_url), ("HEAD", RELEASES + "/latest"))
            self.open.assert_called_once()

    def test_reject_unrelated_redirects_or_previews_and_handle_offline(self):
        for url in ["https://example.org/tag/v9.0.1", RELEASES + "/tag/v8.2.0-beta",
                    RELEASES + "/tag/v9.0.1?url=elsewhere", "", RELEASES + "/download/v2.0.0"]:
            self.redirect(url)
            self.assertFalse(check_for_updates("2.6.1")["ok"])
        self.open.side_effect = OSError("private proxy message")
        response = check_for_updates("2.6.1")
        self.assertFalse(response["ok"])
        self.assertNotIn("private proxy", str(response))

    def test_only_explicit_post_checks_for_updates(self):
        server = ApiServer(self.rt)
        server.start()
        self.addCleanup(server.stop)
        self.redirect(RELEASES + "/tag/v9.0.0")
        state = server.state_payload()
        self.assertFalse(state["settings"]["refresh_reminders"])
        self.open.assert_not_called()
        code, payload = http_post(f"http://127.0.0.1:{server.port}/api/updates/check", {},
                                  {"X-SignPilot-Token": server.token})
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(payload)["available"])
        self.open.assert_called_once()
