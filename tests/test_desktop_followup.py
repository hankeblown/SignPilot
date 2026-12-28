"""Local desktop reminders and explicit version checks."""
import datetime as dt
import io
import json
import os
import threading
import unittest
import urllib.error
from unittest import mock

from tests.helpers import RuntimeCase, build_demo_manifest, DEMO_TOKEN, http_post
from tests.test_daily_board import clock_at
from signpilot.core.models import ALREADY, Result
from signpilot.infra.notify import windows_toasts_disabled
from signpilot.interfaces.http_api import ApiServer
from signpilot.interfaces.scheduler import DailyScheduler, RefreshReminders
from signpilot.interfaces import tray
from signpilot.app.updates import check_for_updates, RELEASES
from signpilot.runtime import Runtime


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

    def test_rejected_or_failed_notification_retries_then_stays_deduplicated(self):
        self.rt.settings.update({"refresh_reminders": True})
        self.notify.side_effect = [False, OSError("shell unavailable"), True]
        for second in (0, 15, 30, 45, 60, 90, 270):
            when = dt.datetime.fromisoformat("2026-12-28T10:00:00+08:00") + dt.timedelta(seconds=second)
            self.tick(when.isoformat(), self.scheduler())
            self.assertEqual(self.notify.call_count, min(3, second // 30 + 1))
        with self.rt.storage.connect() as conn:
            marker = conn.execute("SELECT value FROM meta WHERE key=?", ("refresh_reminded:" + self.cap.id,)).fetchone()
        self.assertEqual(marker[0], "2026-12-28T10:00:00+08:00")
        self.claim.assert_not_called()
        self.assertFalse(self.rt.ledger.recent())

    def test_failed_retries_are_bounded_across_restarts_and_reset_next_day(self):
        self.rt.settings.update({"refresh_reminders": True})
        self.notify.return_value = False
        for minute in range(6):
            self.tick(f"2026-12-28T10:0{minute}:00+08:00", self.scheduler())
        self.assertEqual(self.notify.call_count, 3)
        with self.rt.storage.connect() as conn:
            self.assertIsNone(conn.execute("SELECT value FROM meta WHERE key=?",
                                           ("refresh_reminded:" + self.cap.id,)).fetchone())
        self.notify.return_value = True
        self.tick("2026-12-29T10:00:00+08:00")
        self.assertEqual(self.notify.call_count, 4)

    def test_corrupt_cooldown_does_not_block_other_platforms_or_erase_a_success(self):
        self.rt.registry.save_user(dict(self.cap.raw, id="other", name="Second recipe"))
        self.rt.settings.update({"refresh_reminders": True})
        self.rt.storage.meta_set("refresh_attempt:" + self.cap.id, "{")
        self.tick("2026-12-28T10:00:00+08:00")
        self.notify.assert_called_once()
        self.assertIn("Second recipe", self.notify.call_args.args[1])
        self.rt.storage.meta_set("refresh_attempt:" + self.cap.id, "[]")
        self.tick("2026-12-28T10:04:30+08:00")
        self.notify.assert_called_once()

    def test_toggle_off_and_reopen_profile_between_retries(self):
        self.rt.settings.update({"refresh_reminders": True})
        self.notify.side_effect = [False, True]
        self.tick("2026-12-28T10:00:00+08:00")
        self.rt = Runtime(self.tmp)
        self.tick("2026-12-28T10:00:15+08:00", self.scheduler())
        self.rt.settings.update({"refresh_reminders": False})
        self.tick("2026-12-28T10:01:00+08:00", self.scheduler())
        self.notify.assert_called_once()
        self.rt.settings.update({"refresh_reminders": True})
        self.tick("2026-12-28T10:01:15+08:00", self.scheduler())
        self.rt = Runtime(self.tmp)
        self.tick("2026-12-28T10:04:59+08:00", self.scheduler())
        self.assertEqual(self.notify.call_count, 2)
        self.claim.assert_not_called()
        self.assertFalse(self.rt.ledger.recent())

    def test_retry_rechecks_eligibility_and_expires_at_five_minutes(self):
        self.rt.registry.save_user(dict(self.cap.raw, id="other", name="Second recipe"))
        self.rt.settings.update({"refresh_reminders": True})
        self.notify.return_value = False
        self.tick("2026-12-28T10:03:30+08:00")
        with clock_at("2026-12-28T10:03:35+08:00"):
            self.rt.runner.board.observe(self.cap, Result(ALREADY, verified=True))
        self.tick("2026-12-28T10:04:45+08:00")
        self.tick("2026-12-28T10:05:15+08:00")
        self.assertEqual(self.notify.call_count, 2)
        self.assertIn("Second recipe", self.notify.call_args.args[1])
        self.assertNotIn(self.cap.name, self.notify.call_args.args[1])

    def test_inflight_reminder_does_not_hold_database_or_duplicate(self):
        self.rt.settings.update({"refresh_reminders": True})
        when = "2026-12-28T10:00:00+08:00"
        entered, release = threading.Event(), threading.Event()

        def send(*args):
            entered.set()
            release.wait(4)
            return True

        self.notify.side_effect = send
        with clock_at(when):
            now = dt.datetime.fromisoformat(when)
            first = threading.Thread(target=self.sched.check_once, args=(now,))
            first.start()
            try:
                self.assertTrue(entered.wait(2))
                second = threading.Thread(target=self.scheduler().check_once, args=(now,))
                second.start()
                second.join(2)
                self.assertFalse(second.is_alive())
                self.assertEqual(self.notify.call_count, 1)
            finally:
                release.set()
                first.join(2)

    def test_quiet_hours_use_pc_time_including_overnight_and_no_catch_up(self):
        # Convert a PC-local refresh instant to a different platform clock.
        pc = dt.datetime(2026, 12, 28, 7, 59)
        platform = pc.astimezone(dt.timezone(dt.timedelta(hours=-4)))
        self.rt.registry.save_user(dict(self.cap.raw, refresh_at=platform.strftime("%H:%M"), utc_offset="-04:00"))
        self.rt.settings.update({"refresh_reminders": True, "refresh_quiet_hours": "22:00-08:00"})
        self.tick(pc.isoformat())
        self.tick((pc + dt.timedelta(minutes=2)).isoformat(), self.scheduler())
        self.notify.assert_not_called()
        self.rt.registry.save_user(dict(self.cap.raw, refresh_at=(platform + dt.timedelta(minutes=1)).strftime("%H:%M"),
                                        utc_offset="-04:00"))
        self.tick((pc + dt.timedelta(minutes=1)).isoformat())
        self.notify.assert_called_once()

    def test_quiet_start_inclusive_never_mutes_scheduled_work(self):
        pc = dt.datetime(2026, 12, 28, 12, 0)
        refresh = pc.astimezone(dt.timezone(dt.timedelta(hours=8))).strftime("%H:%M")
        self.rt.registry.save_user(dict(self.cap.raw, refresh_at=refresh))
        self.rt.settings.update({"refresh_reminders": True, "refresh_quiet_hours": "12:00-13:30",
                                 "schedule_enabled": True, "schedule_times": "12:00"})
        self.assertEqual(self.tick(pc.isoformat()), ["12:00"])
        self.notify.assert_not_called()
        self.claim.assert_called_once()

    def test_invalid_quiet_hours_do_not_make_a_corrupt_profile_noisy(self):
        self.rt.settings.update({"refresh_reminders": True, "refresh_quiet_hours": "broken"})
        self.tick("2026-12-28T10:00:00+08:00")
        self.notify.assert_not_called()

    def test_quiet_configuration_is_validated_before_any_settings_change(self):
        srv = ApiServer(self.rt)
        srv.start()
        self.addCleanup(srv.stop)
        self.assertEqual(srv.state_payload()["settings"]["refresh_quiet_hours"], "")
        url = f"http://127.0.0.1:{srv.port}/api/config"
        headers = {"X-SignPilot-Token": srv.token}
        for bad in (None, True, 0, [], {}, "10:00", "9:00-10:00", "10:00-10:00", "00:00-24:00", "23:60-09:00"):
            with self.subTest(bad=bad):
                status, _ = http_post(url, {"refresh_quiet_hours": bad, "refresh_reminders": True}, headers)
                self.assertEqual(status, 400)
                self.assertIs(self.rt.settings.get("refresh_reminders"), False)
        for valid in ("22:00-07:30", "00:00-00:01", ""):
            status, payload = http_post(url, {"refresh_quiet_hours": valid}, headers)
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(payload)["settings"]["refresh_quiet_hours"], valid)

    def test_windows_notification_hint_only_probed_in_desktop_mode(self):
        srv = ApiServer(self.rt)
        with mock.patch("signpilot.interfaces.http_api.windows_toasts_disabled", return_value=True) as probe:
            self.assertFalse(srv.state_payload()["windows_toasts_disabled"])
            probe.assert_not_called()
            self.rt.notifier.desktop_fn = self.notify
            self.assertTrue(srv.state_payload()["windows_toasts_disabled"])
            self.rt.demo = True
            self.assertFalse(srv.state_payload()["windows_toasts_disabled"])
            probe.assert_called_once_with()
        self.notify.assert_not_called()


@unittest.skipUnless(os.name == "nt", "Windows tray structures")
class TestNativeReminders(unittest.TestCase):
    def test_only_explicit_windows_opt_out_surfaces_a_warning(self):
        import winreg
        with mock.patch("winreg.OpenKey") as open_key, mock.patch("winreg.QueryValueEx") as read:
            for raw, expected in [((0, winreg.REG_DWORD), True), ((1, winreg.REG_DWORD), False),
                                  (("0", winreg.REG_SZ), False)]:
                read.return_value = raw
                self.assertIs(windows_toasts_disabled(), expected)
                self.assertEqual(open_key.call_args.args[-1], winreg.KEY_QUERY_VALUE)
            read.side_effect = FileNotFoundError
            self.assertFalse(windows_toasts_disabled())
            open_key.side_effect = PermissionError
            self.assertFalse(windows_toasts_disabled())

    def test_taskbar_recreation_after_popup_import_and_tray_restart(self):
        from signpilot.infra import toast_win  # noqa: F401 - also binds user32.RegisterClassW

        # Use real hidden windows and messages. Never register a visible icon in the suite.
        for _ in range(2):
            icon = tray.TrayIcon("test", None, None, None)
            added = threading.Event()
            with mock.patch.object(icon, "_add_icon", side_effect=lambda _: added.set()) as add, \
                    mock.patch.object(icon, "_remove_icon"):
                icon.start()
                try:
                    self.assertTrue(icon._ready.wait(3))
                    self.assertIsNotNone(icon.hwnd)
                    added.clear()
                    msg = tray._user32.RegisterWindowMessageW("TaskbarCreated")
                    self.assertTrue(msg)
                    self.assertTrue(tray._user32.PostMessageW(icon.hwnd, msg, 0, 0))
                    self.assertTrue(added.wait(3))
                    self.assertEqual(add.call_count, 2)
                finally:
                    icon.stop()
                    icon._thread.join(3)
                self.assertFalse(icon._thread.is_alive())
                self.assertIsNone(icon.hwnd)

    def test_refresh_is_realtime_and_respects_windows_quiet_time(self):
        icon = tray.TrayIcon("test", None, None, None)
        icon.hwnd = 1
        with mock.patch.object(tray.ctypes.windll.shell32, "Shell_NotifyIconW", return_value=1) as send:
            self.assertTrue(icon.notify_refresh("Title", "Body"))
            info = send.call_args.args[1]._obj
            self.assertEqual(info.uFlags, 0x10 | 0x40)
            self.assertEqual(info.dwInfoFlags & 0x80, 0x80)
            self.assertTrue(icon.notify_refresh("📅" * 80, "测" + "🕑" * 200))
            long_info = send.call_args.args[1]._obj
            self.assertEqual(long_info.szInfoTitle, "📅" * 30)
            self.assertEqual(long_info.szInfo, "测" + "🕑" * 124)
            send.return_value = 0
            self.assertFalse(icon.notify_refresh("Title", "Body"))
            icon.notify_balloon("Action", "Result")
            self.assertEqual(send.call_args.args[1]._obj.uFlags, 0x10)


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
