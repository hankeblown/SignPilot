"""Opening an official login client must never trigger a status query or a claim."""
import json
import subprocess
import unittest
from unittest import mock

from signpilot.interfaces.http_api import ApiServer
from tests.helpers import RuntimeCase, http_post


class ClientLoginApiTests(RuntimeCase):
    def start(self, opener=None):
        server = ApiServer(self.rt, on_open_client=opener)
        server.start()
        self.addCleanup(server.stop)
        return server

    @staticmethod
    def post(server, body, auth=True):
        status, data = http_post(f"http://127.0.0.1:{server.port}/api/client/open", body,
                                 {"X-SignPilot-Token": server.token} if auth else {})
        return status, json.loads(data)

    def test_login_does_not_change_participation_or_contact_a_platform(self):
        self.rt.settings.update({"disabled_builtins": ["trae_cn"]})
        self.rt.registry.scan()
        opened = []
        server = self.start(lambda cid: opened.append(cid) or "opened")
        with mock.patch.object(self.rt.runner, "_execute", side_effect=AssertionError("unexpected run")):
            for cid in ("workbuddy", "trae_cn", "qoder_cn"):
                self.assertIn(cid, server.state_payload()["login_clients"])
                code, result = self.post(server, {"id": cid})
                self.assertEqual(code, 200)
                self.assertTrue(result["ok"])
                self.assertNotIn("已登录", result["message"])
            self.assertEqual(opened, ["workbuddy", "trae_cn", "qoder_cn"])
            self.assertFalse(self.rt.registry.get("trae_cn").enabled)
            self.assertEqual(self.rt.ledger.recent(), [])
            self.assertFalse(self.rt.approvals.pending_summary())

    def test_only_fixed_clients_are_accepted_by_an_authenticated_desktop(self):
        opener = mock.Mock(return_value="opened")
        server = self.start(opener)
        self.assertEqual(self.post(server, {"id": "workbuddy"}, auth=False)[0], 403)
        for body in ({}, {"id": "demo_station"}, {"id": ["trae_cn"]}, {"id": "qoder_cn", "args": []},
                     {"id": "workbuddy", "url": "https://invalid.invalid"}, {"id": "anything.exe"}):
            self.assertEqual(self.post(server, body)[0], 400)
        plain = self.start()
        self.assertEqual(plain.state_payload()["login_clients"], [])
        self.assertEqual(self.post(plain, {"id": "workbuddy"})[0], 400)
        self.rt.demo = True
        self.assertEqual(server.state_payload()["login_clients"], [])
        self.assertEqual(self.post(server, {"id": "workbuddy"})[0], 400)
        opener.assert_not_called()

    def test_unsafe_or_missing_installation_is_not_reported_as_opened(self):
        opener = mock.Mock()
        server = self.start(opener)
        for answer in ("missing", "blocked", "failed", "a private error"):
            opener.return_value = answer
            _, result = self.post(server, {"id": "workbuddy"})
            self.assertFalse(result["ok"])
            self.assertNotIn("private", result["message"])


class ClientLauncherTests(unittest.TestCase):
    def test_helper_only_receives_a_fixed_client_id(self):
        from signpilot.infra.client_login import ClientLauncher
        launch = ClientLauncher("bundled-helper.exe")
        with mock.patch("subprocess.run") as run:
            self.assertEqual(launch("other"), "blocked")
            run.assert_not_called()
            run.return_value = subprocess.CompletedProcess([], 0, stdout=b"opened\r\n")
            self.assertEqual(launch("qoder_cn"), "opened")
            self.assertEqual(run.call_args.args[0], ["bundled-helper.exe", "open_client", "qoder_cn"])
            self.assertFalse(run.call_args.kwargs.get("shell"))
            run.side_effect = subprocess.TimeoutExpired("helper", 6)
            self.assertEqual(launch("trae_cn"), "failed")
            self.assertEqual(run.call_count, 2)
