import json
import os
import threading
import time
import unittest
from unittest import mock

from signpilot.app.approval_service import ApprovalService
from signpilot.core.errors import PolicyError
from signpilot.infra import native_dialog
from signpilot.interfaces.http_api import ApiServer
from tests.helpers import FakeApprover, RuntimeCase, http_post


class TestDesktopPrompt(unittest.TestCase):
    def setUp(self):
        self.approvals = ApprovalService()
        self.dismissed = threading.Event()
        self.appeared = threading.Event()
        self.addCleanup(self.dismissed.set)

    def request(self, service="demo"):
        return self.approvals.request([service], {service: "test"}, channel="desktop")

    def test_prompt_in_flight_does_not_block_approval_response(self):
        class Display:
            def show(inner, code, details, ttl):
                self.appeared.set()
                return self.dismissed.wait(3)

            def visible(inner, thread_id):
                return self.appeared.is_set()

            def close(inner, thread_id):
                self.dismissed.set()

        with mock.patch.object(native_dialog, "_desktop_display", return_value=Display()):
            self.approvals.prompter = native_dialog.desktop_prompter(self.approvals)
            started = time.monotonic()
            answer = self.request()
            self.assertTrue(answer["prompt_shown"])
            self.assertLess(time.monotonic() - started, 1.5)
            self.assertFalse(self.dismissed.is_set())
            self.assertEqual(self.approvals.pending_summary()["approval_id"], answer["approval_id"])
            self.assertNotIn("code", answer)
            self.approvals.prompter = None
            self.request("replacement")
            self.assertTrue(self.dismissed.wait(1), "obsolete prompts should disappear")

    def test_unavailable_gui_is_not_a_visible_or_authorized_prompt(self):
        with mock.patch.dict(os.environ, SIGNPILOT_TEST_NO_GUI="1"):
            self.approvals.prompter = native_dialog.desktop_prompter(self.approvals)
            self.assertFalse(self.request()["prompt_shown"])
            self.assertIsNone(self.approvals.pending_summary())

    def test_native_failure_cannot_mark_a_prompt_visible(self):
        native = mock.Mock()
        native.visible.return_value = False
        native.show.side_effect = OSError("desktop unavailable")
        with mock.patch.object(native_dialog, "_desktop_display", return_value=native):
            self.approvals.prompter = native_dialog.desktop_prompter(self.approvals)
            self.assertFalse(self.request()["prompt_shown"])
            self.assertIsNone(self.approvals.pending_summary())

    def test_failed_prompt_does_not_suppress_immediate_retry(self):
        self.approvals.prompter = mock.Mock(side_effect=[False, True])
        first = self.request()
        second = self.request()
        self.assertNotEqual(first["approval_id"], second["approval_id"])
        self.assertTrue(second["prompt_shown"])
        self.assertEqual(self.approvals.prompter.call_count, 2)

    def test_closed_desktop_prompt_does_not_suppress_another_request(self):
        display = mock.Mock()
        display.visible.return_value = True
        display.show.side_effect = lambda *args: self.dismissed.wait(3)
        with mock.patch.object(native_dialog, "_desktop_display", return_value=display):
            self.approvals.prompter = native_dialog.desktop_prompter(self.approvals)
            first = self.request()
            self.assertTrue(first["prompt_shown"])
            self.assertEqual(self.request()["approval_id"], first["approval_id"])
            self.dismissed.set()
            for _ in range(50):
                if self.approvals._pending.get("prompt_closed"):
                    break
                time.sleep(0.01)
            self.assertTrue(self.approvals.is_pending(first["approval_id"]))
            self.assertTrue(self.approvals.pending_summary()["window_closed"])
            second = self.request()
            self.assertNotEqual(first["approval_id"], second["approval_id"])
            self.assertEqual(display.show.call_count, 2)

    def test_code_is_above_long_permission_lists(self):
        text = native_dialog.format_prompt({"summary": [
            {"service": "test", "name": "Long list", "risk": "high",
             "urls": [{"method": "GET", "url": "https://example.test/" + "a" * 300}]}
        ]}, "001234")
        self.assertIn("001234", text.splitlines()[0])
        self.assertIn("Long list", text)
        self.assertIn("example.test", text)

    def test_prompt_fits_on_active_monitor_even_with_negative_origin(self):
        self.assertEqual(native_dialog.prompt_position((-1600, -200, 0, 700), 460, 300), (-476, 100))
        self.assertEqual(native_dialog.prompt_position((0, 0, 1024, 768), 400, 350), (608, 16))
        self.assertEqual(native_dialog.prompt_position((10, 20, 810, 620), 900, 800), (10, 20))

    def test_only_the_current_unexpired_prompt_stays_open(self):
        seen = []
        self.approvals.prompter = lambda info, code: seen.append(code) is None
        first = self.request()["approval_id"]
        self.assertTrue(self.approvals.is_pending(first))
        self.approvals.confirm(first, seen.pop())
        self.assertFalse(self.approvals.is_pending(first))
        second = self.request()["approval_id"]
        with mock.patch("signpilot.app.approval_service.time.time", return_value=time.time() + 120):
            self.assertFalse(self.approvals.is_pending(second))


class TestReprompt(RuntimeCase):
    def setUp(self):
        super().setUp()
        self.server = ApiServer(self.rt, on_shutdown=lambda: None)
        self.server.start()
        self.addCleanup(self.server.stop)
        self.url = f"http://127.0.0.1:{self.server.port}/api/approval/redisplay"
        self.auth = {"X-SignPilot-Token": self.server.token}

    def pending(self, channel="api"):
        return self.rt.approvals.request(["a"], {"a": "scope-A"},
                                         [{"service": "a", "name": "mock"}], channel=channel)["approval_id"]

    def test_replacement_is_bound_to_existing_scope_and_does_not_claim(self):
        with mock.patch("signpilot.app.approval_service.secrets.randbelow", side_effect=[137291, 671309]):
            first = self.pending()
            old_code = self.approver.reveal_code()
            with mock.patch.object(self.rt.runner, "run") as run:
                status, raw = http_post(self.url, {"approval_id": first}, self.auth)
                self.assertEqual(status, 200)
                answer = json.loads(raw)
                self.assertTrue(answer["ok"])
                self.assertTrue(answer["prompt_shown"])
                self.assertNotEqual(first, answer["approval_id"])
                self.assertNotIn(old_code, raw)
                self.assertNotIn(self.approver.reveal_code(), raw)
                self.assertNotIn("token", raw)
                run.assert_not_called()
        self.assertEqual(self.rt.ledger.recent(), [])
        self.assertEqual(self.approver.calls[0]["summary"], self.approver.calls[1]["summary"])
        for approval, code in [(first, old_code), (answer["approval_id"], old_code)]:
            with self.assertRaises(PolicyError):
                self.rt.approvals.confirm(approval, code)
        token = self.rt.approvals.confirm(answer["approval_id"], self.approver.reveal_code())
        grant = self.rt.approvals.consume_token(token, ["a"])
        self.assertEqual(grant["hashes"], {"a": "scope-A"})
        with self.assertRaises(PolicyError):
            self.rt.approvals.redisplay(answer["approval_id"])

    def test_unauthenticated_stale_and_out_of_scope_requests_never_prompt(self):
        first = self.pending()
        self.assertEqual(http_post(self.url, {"approval_id": first})[0], 403)
        for body in [{}, {"approval_id": "wrong"}, {"approval_id": first, "ids": ["b"]},
                     {"approval_id": first, "approval_code": "000000"}]:
            self.assertFalse(json.loads(http_post(self.url, body, self.auth)[1])["ok"])
        self.assertEqual(len(self.approver.calls), 1)
        with mock.patch("signpilot.app.approval_service.time.time", return_value=time.time() + 125):
            self.assertFalse(json.loads(http_post(self.url, {"approval_id": first}, self.auth)[1])["ok"])
        self.server.on_shutdown = None
        self.assertFalse(json.loads(http_post(self.url, {"approval_id": first}, self.auth)[1])["ok"])
        self.assertEqual(len(self.approver.calls), 1)

    def test_failed_display_can_be_requested_again_but_never_authorizes(self):
        self.rt.approvals.prompter = mock.Mock(return_value=False)
        first = self.pending()
        self.assertIsNone(self.rt.approvals.pending_summary())
        self.rt.approvals.prompter = FakeApprover()
        res = json.loads(http_post(self.url, {"approval_id": first}, self.auth)[1])
        self.assertTrue(res["prompt_shown"])
        self.assertEqual(self.rt.ledger.recent(), [])

    def test_redisplay_does_not_reset_wrong_code_budget(self):
        approval = self.pending()
        for _ in range(4):
            with self.assertRaises(PolicyError):
                self.rt.approvals.confirm(approval, "invalid")
        replacement = self.rt.approvals.redisplay(approval)["approval_id"]
        with self.assertRaises(PolicyError):
            self.rt.approvals.confirm(replacement, "invalid")
        self.assertFalse(self.rt.approvals.is_pending(replacement))
        with self.assertRaises(PolicyError):
            self.rt.approvals.redisplay(replacement)

    def test_other_channels_cannot_be_reopened_by_the_dashboard(self):
        for channel in ("mcp", "cli", "cloud"):
            self.rt.approvals = ApprovalService()
            self.rt.approvals.prompter = self.approver
            with self.assertRaises(PolicyError):
                self.rt.approvals.redisplay(self.pending(channel))
