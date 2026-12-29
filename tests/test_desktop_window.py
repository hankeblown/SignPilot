"""Regression checks for the app-mode browser and the local login redirect."""
from pathlib import Path
import socket
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
import urllib.request
from unittest import mock

from signpilot.infra import edge_win
from signpilot.interfaces import desktop


ROOT = "http://127.0.0.1:31234/"
ENTRY = ROOT + "?token=local-test"


class DesktopWindowTest(unittest.TestCase):
    def test_approval_dialog_follows_the_dedicated_browser_after_edge_relaunches(self):
        window = desktop.MainWindow("mock")
        window._port = 8912
        window._proc = mock.Mock(pid=23)
        window._proc.poll.return_value = 0
        ws = "ws://127.0.0.1:8912/devtools/browser/local"
        with mock.patch.object(edge_win, "http_json", side_effect=[
                    [{"type": "page", "url": ROOT}], {"webSocketDebuggerUrl": ws}]), \
                mock.patch.object(edge_win, "CdpSession") as connection:
            connection.return_value.call.return_value = {
                "processInfo": [{"type": "renderer", "id": 4}, {"type": "browser", "id": 42}]}
            self.assertEqual(window.browser_pid(ENTRY), 42)
            connection.return_value.call.assert_called_once_with("SystemInfo.getProcessInfo")
            connection.return_value.close.assert_called_once()

    def test_dialog_owner_lookup_ignores_foreign_pages_and_nonlocal_debugger(self):
        with mock.patch.object(edge_win, "http_json", side_effect=[
                    [{"type": "page", "url": ROOT + "other"}],
                    [{"type": "page", "url": ROOT}], {"webSocketDebuggerUrl": "ws://example.test/browser"},
                    [{"type": "page", "url": ROOT}], OSError("closed")]), \
                mock.patch.object(edge_win, "CdpSession") as connection:
            for _ in range(3):
                self.assertIsNone(edge_win.app_browser_pid(8912, ENTRY))
            connection.assert_not_called()

    def test_desktop_waits_for_window_teardown_before_releasing_its_lock(self):
        # Simulate a tray/API shutdown from a daemon thread. The main loop must
        # remain alive during cleanup even if the server takes a moment to stop.
        opened, stopping, allow_stop, returned = (threading.Event() for _ in range(4))
        events = []
        callbacks = {}

        def server(*args, **kwargs):
            callbacks.update(kwargs)
            return mock.Mock(url=ENTRY, port=31234, stop=server_stop)

        def server_stop():
            stopping.set()
            allow_stop.wait(3)
            events.append("server")

        def run():
            try:
                desktop.run_desktop(runtime)
            finally:
                returned.set()

        with tempfile.TemporaryDirectory() as home, \
                mock.patch.object(desktop, "_acquire_mutex", return_value=True), \
                mock.patch.object(desktop, "_release_lock", side_effect=lambda *a: events.append("lock")), \
                mock.patch.object(desktop, "ApiServer", side_effect=server), \
                mock.patch.object(desktop, "TrayIcon"), mock.patch.object(desktop, "DailyScheduler"), \
                mock.patch.object(desktop, "RefreshReminders"), mock.patch.object(desktop, "MainWindow") as window:
            runtime = SimpleNamespace(home=home, demo=True, settings=mock.Mock(), approvals=mock.Mock(),
                                      notifier=mock.Mock())
            window.return_value.open.side_effect = lambda url: opened.set()
            window.return_value.close.side_effect = lambda: events.append("window")
            main = threading.Thread(target=run, daemon=True)
            main.start()
            self.assertTrue(opened.wait(2))
            shutdown = threading.Thread(target=callbacks["on_shutdown"], daemon=True)
            shutdown.start()
            try:
                self.assertTrue(stopping.wait(2))
                self.assertFalse(returned.wait(0.4), "desktop exited before it could close the window")
            finally:
                allow_stop.set()
                shutdown.join(3)
                main.join(3)
            self.assertTrue(returned.is_set())
            self.assertEqual(events, ["server", "window", "lock"])
            self.assertFalse((Path(home) / "session.json").exists())

    def test_closed_debug_port_does_not_stall_window_relaunch(self):
        with socket.socket() as closed, tempfile.TemporaryDirectory() as profile:
            # A bound socket without listen() models a browser that already exited.
            closed.bind(("127.0.0.1", 0))
            port = closed.getsockname()[1]
            marker = Path(profile) / "sp_last_cdp_port.txt"
            marker.write_text(str(port))
            start = time.monotonic()
            self.assertFalse(edge_win.app_window_open(port, ENTRY))
            edge_win.cleanup_profile_browser(profile)
            self.assertLess(time.monotonic() - start, 1.6)
            self.assertFalse(marker.exists())

    def test_double_click_while_browser_starts_coalesces_but_a_closed_window_reopens(self):
        with tempfile.TemporaryDirectory() as profile, \
                mock.patch.object(desktop, "_find_edge", return_value="edge"), \
                mock.patch.object(edge_win, "http_json", return_value=[]), \
                mock.patch.object(edge_win, "launch_edge_app") as launch:
            proc = mock.Mock()
            proc.poll.return_value = None
            launch.return_value = proc, 8912
            window = desktop.MainWindow(profile)
            window.open(ENTRY)
            window.open(ENTRY)
            self.assertEqual(launch.call_count, 1)
            proc.poll.return_value = 0
            window.open(ENTRY)
            self.assertEqual(launch.call_count, 2)

    def test_session_redirect_still_matches_the_same_app(self):
        for url in (ROOT, ENTRY, ROOT + "#today"):
            with self.subTest(url=url), mock.patch.object(edge_win, "http_json", return_value=[
                {"type": "page", "url": url},
            ]):
                self.assertTrue(edge_win.app_window_open(8912, ENTRY))

    def test_other_pages_and_partial_token_matches_are_not_the_app(self):
        pages = [{"type": "page", "url": url} for url in (
            "http://127.0.0.1:31235/", ROOT + "help", ENTRY + "-other", ROOT + "?token=other",
            "https://127.0.0.1:31234/", "http://[invalid", "about:blank",
        )] + [{"type": "worker", "url": ROOT}]
        with mock.patch.object(edge_win, "http_json", return_value=pages):
            self.assertFalse(edge_win.app_window_open(8912, ENTRY))

    def test_app_mode_never_opens_a_second_tab_even_if_cdp_is_late(self):
        for tabs in ([], [{"type": "page", "url": ROOT}]):
            opened = []
            with self.subTest(tabs=tabs), tempfile.TemporaryDirectory() as profile, \
                    mock.patch.object(edge_win.subprocess, "Popen") as launch, \
                    mock.patch.object(edge_win, "http_json", return_value=tabs), \
                    mock.patch.object(edge_win.time, "sleep") as wait, \
                    mock.patch.object(urllib.request.OpenerDirector, "open",
                                      side_effect=lambda req, **kw: opened.append(req.full_url)):
                _, port = edge_win.launch_edge_app("edge", profile, ENTRY, debug_port=8912)
                self.assertEqual(port, 8912)
                self.assertEqual([arg for arg in launch.call_args.args[0] if ENTRY in arg], ["--app=" + ENTRY])
                self.assertEqual(opened, [], "launch must never create a second /json/new target")
                self.assertEqual(wait.call_count, 0)

    def test_wake_focuses_the_redirected_page_and_releases_connection(self):
        pages = [{"type": "page", "url": ROOT + "other", "webSocketDebuggerUrl": "wrong"},
                 {"type": "page", "url": ROOT, "webSocketDebuggerUrl": "correct"}]
        with mock.patch.object(edge_win, "http_json", return_value=pages), \
                mock.patch.object(edge_win, "CdpSession") as connection:
            self.assertTrue(edge_win.focus_app_page(8912, ENTRY))
            self.assertEqual(connection.call_args.args[0], "correct")
            connection.return_value.call.assert_any_call("Page.bringToFront")
            connection.return_value.close.assert_called_once()
            connection.return_value.call.side_effect = OSError("closed")
            self.assertFalse(edge_win.focus_app_page(8912, ENTRY))
            self.assertEqual(connection.return_value.close.call_count, 2)
