"""No live releases, certificates, accounts or system settings used here."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock

from signpilot.app import updates
from signpilot.interfaces.http_api import ApiServer
from tests.helpers import RuntimeCase, http_post


class FakeBody(io.BytesIO):
    status = 200

    def __init__(self, content, advertised=None):
        super().__init__(content)
        self.headers = {"Content-Length": str(len(content) if advertised is None else advertised)}


class TransferTests(unittest.TestCase):
    def test_completed_install_cleanup_preserves_recovery_and_unrelated_files(self):
        from signpilot.infra.update_win import WindowsInstaller
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = WindowsInstaller(root / "SignPilot.exe", root / "UpdateHost.exe", root)
            work = root / ".signpilot-update-abcdefgh"
            work.mkdir()
            (work / "result.txt").write_bytes(b"rolled-back")
            (work / "UpdateHost.exe").write_bytes(b"done")
            self.assertEqual(client.collect(), "rolled-back")
            self.assertFalse(work.exists())
            work.mkdir()
            (work / "result.txt").write_bytes(b"rejected")
            (work / "UpdateHost.exe").write_bytes(b"done")
            (work / "previous.exe").write_bytes(b"keep-old")
            self.assertEqual(client.collect(), "recovery")
            self.assertEqual((work / "previous.exe").read_bytes(), b"keep-old")
            other = root / ".signpilot-update-unrelate"
            other.mkdir()
            (other / "notes.txt").write_bytes(b"private")
            (other / "result.txt").write_bytes(b"installed")
            (other / "SignPilot.exe").write_bytes(b"not-ours")
            client.collect()
            self.assertEqual((other / "SignPilot.exe").read_bytes(), b"not-ours")

    def test_urls_only_github_release_cdn_over_https(self):
        for url in ["https://github.com/hankeblown/SignPilot/releases/download/v2.7.1/SignPilot.exe",
                    "https://release-assets.githubusercontent.com/github-production-release-asset/1/a?sig=abc"]:
            self.assertTrue(updates.allowed_download(url), url)
        for url in ["http://github.com/a", "https://127.0.0.1/a", "https://github.com@example.org/1",
                    "https://github.com.evil.example/a", "https://github.com/other/project/",
                    "https://release-assets.githubusercontent.com:445/a", "file:///tmp/a",
                    "https://github.com/hankeblown/SignPilot/releases/download/v2.7.1/../../malware",
                    "https://release-assets.githubusercontent.com@localhost/a", "//example.org"]:
            self.assertFalse(updates.allowed_download(url), url)

    def test_only_one_exact_asset_hash_is_accepted(self):
        digest = "ac" * 32
        for sep in (" *", "  "):
            self.assertEqual(updates.checksum((digest + sep + "SignPilot.exe\r\n").encode()), digest)
        for value in [digest + " *not.exe", digest + "  ../SignPilot.exe", digest[:32] + "  SignPilot.exe",
                      digest + "  SignPilot.exe\n" + digest + "  SignPilot.exe", "zz" * 32 + "  SignPilot.exe"]:
            with self.assertRaises(ValueError):
                updates.checksum(value.encode())

    def test_download_guards_before_any_network_and_rejects_oversize_truncated_or_cancelled_data(self):
        with mock.patch("signpilot.app.updates.urllib.request.build_opener") as get:
            stop = threading.Event()
            for ver, name in [("v3", "SignPilot.exe"), ("3.0.0-rc", "SignPilot.exe"), ("3.0.0", "../fake.exe")]:
                with self.assertRaises(ValueError):
                    updates.fetch_asset(ver, name, stop)
            get.assert_not_called()
            for response in [FakeBody(b"abc", 77), FakeBody(b"x" * 9900), FakeBody(b"x", 2**32)]:
                get.return_value.open.return_value = response
                with self.assertRaises(ValueError):
                    updates.fetch_asset("2.8.0", "SHA256SUMS.txt", stop)
            stop.set()
            with self.assertRaises(InterruptedError):
                updates.fetch_asset("2.8.0", "SignPilot.exe", stop)

    def test_verified_download_needs_both_digest_and_expected_publisher(self):
        from signpilot.infra.update_win import WindowsInstaller
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            target, helper = root / "SignPilot.exe", root / "UpdateHost.exe"
            target.write_bytes(b"old")
            helper.write_bytes(b"helper")
            client = WindowsInstaller(target, helper, root)
            payload = b"new bytes"
            good = hashlib.sha256(payload).hexdigest().encode() + b" *SignPilot.exe"
            files = {"SHA256SUMS.txt": good, "SignPilot.exe": payload, "SignPilot.exe.p7s": b"sig"}
            with mock.patch.object(client, "_native", return_value="local") as native, \
                    mock.patch("signpilot.infra.update_win.fetch_asset", side_effect=lambda v, n, *a: files[n]):
                files["SignPilot.exe"] = b"corrupted"
                with self.assertRaises(ValueError):
                    client.prepare("2.8.0", threading.Event(), lambda p: None)
                self.assertEqual(target.read_bytes(), b"old")
                self.assertFalse(list(root.glob(".signpilot-update-*")))
                files["SignPilot.exe"] = payload
                native.side_effect = ["local", "invalid"]
                with self.assertRaises(ValueError):
                    client.prepare("2.8.0", threading.Event(), lambda p: None)
                self.assertFalse(list(root.glob(".signpilot-update-*")))
                native.side_effect = ["local", "ok"]
                client.prepare("2.8.0", threading.Event(), lambda p: None)
                self.assertEqual(target.read_bytes(), b"old")
                self.assertTrue(list(root.glob(".signpilot-update-*")))
                client.discard()
                self.assertFalse(list(root.glob(".signpilot-update-*")))


class ControllerTests(RuntimeCase):
    def test_startup_checks_signature_type_locally_and_explains_last_rollback(self):
        self.make()
        self.client.identity.return_value = "personal"
        self.client.collect.return_value = "rolled-back"
        self.up.inspect_installation()
        self.assertEqual(self.up.state()["signature"], "personal")
        self.assertEqual(self.up.state()["previous"], "rolled-back")
        self.latest.assert_not_called()
        self.client.identity.return_value = "invalid"
        self.up.inspect_installation()
        self.assertFalse(self.up.prepare()["ok"])
        self.rt.settings.update({"auto_update": True})
        self.up.tick()
        self.latest.assert_not_called()
        self.client.prepare.assert_not_called()

    def test_opt_out_during_download_discards_automatic_candidate(self):
        self.make()
        self.rt.settings.update({"auto_update": True})
        self.client.prepare.side_effect = lambda *_: self.rt.settings.update({"auto_update": False})
        self.up.tick()
        self.up.wait(3)
        self.assertEqual(self.up.state()["phase"], "idle")
        self.client.discard.assert_called_once()
        self.client.launch.assert_not_called()

    def make(self):
        self.client = mock.Mock()
        self.client.prepare.side_effect = lambda v, stop, report: (report("downloading"), report("verifying"))
        self.exit = mock.Mock()
        self.up = updates.UpdateController("2.7.0", self.rt, self.client, self.exit)
        self.latest = mock.patch("signpilot.app.updates.check_for_updates",
                                 return_value={"ok": True, "latest": "2.7.1", "available": True}).start()
        self.addCleanup(mock.patch.stopall)

    def test_default_does_not_connect_and_automatic_check_runs_once_per_day(self):
        self.make()
        self.up.tick()
        self.latest.assert_not_called()
        self.rt.settings.update({"auto_update": True})
        self.up.tick()
        self.up.wait(3)
        self.up.tick()
        self.latest.assert_called_once()
        self.assertEqual(self.up.state()["phase"], "ready")
        self.client.launch.assert_not_called()
        self.up.close()
        self.client.launch.assert_called_once_with(False)

    def test_disabled_automatic_installer_discards_unconfirmed_download(self):
        self.make()
        self.up.prepare()
        self.up.wait(3)
        self.assertEqual(self.up.state()["phase"], "ready")
        self.up.close()
        self.client.launch.assert_not_called()
        self.client.discard.assert_called_once()

    def test_no_downgrade_prerelease_or_malformed_version(self):
        for tag in ("2.7.0", "2.6.99", "2.8.0rc", "2.7.3/../", "2.7.0\n", ""):
            self.make()
            self.latest.return_value = {"ok": True, "available": True, "latest": tag}
            self.up.prepare()
            self.up.wait(3)
            self.client.prepare.assert_not_called()
            mock.patch.stopall()

    def test_busy_or_pending_approval_never_interrupted(self):
        self.make()
        self.up.prepare()
        self.up.wait(3)
        self.rt.runner.active = True
        self.assertFalse(self.up.restart()["ok"])
        self.rt.runner.active = False
        self.rt.runner._scanning.add("trae_cn")
        self.assertFalse(self.up.restart()["ok"])
        self.rt.runner._scanning.clear()
        with mock.patch.object(self.rt.approvals, "pending_summary", return_value={"approval_id": "fake"}):
            self.assertFalse(self.up.restart()["ok"])
        self.exit.assert_not_called()
        self.client.launch.assert_not_called()
        self.assertTrue(self.up.restart()["ok"])
        self.client.launch.assert_called_once_with(True)
        self.exit.assert_called_once()
        self.assertFalse(self.rt.runner.run(ids=[], action="status")["ok"])
        self.up.close()
        self.client.launch.assert_called_once()

    def test_single_flight_and_no_exception_leak(self):
        self.make()
        wake = threading.Event()

        def fail(*args):
            wake.wait(2)
            raise OSError("confidential redirect URL")

        self.client.prepare.side_effect = fail
        self.up.prepare()
        self.up.prepare()
        wake.set()
        self.up.wait(3)
        self.client.prepare.assert_called_once()
        self.assertEqual(self.up.state()["phase"], "error")
        self.assertNotIn("confidential", json.dumps(self.up.state()))
        self.assertFalse(self.up.restart()["ok"])
        self.exit.assert_not_called()

    def test_update_routes_are_desktop_only_and_reject_caller_paths(self):
        server = ApiServer(self.rt)
        server.start()
        self.addCleanup(server.stop)
        base = f"http://127.0.0.1:{server.port}/api"
        auth = {"X-SignPilot-Token": server.token}
        for route in ("prepare", "restart"):
            url = base + "/updates/" + route
            self.assertEqual(http_post(url, {}, {})[0], 403)
            self.assertIn(http_post(url, {}, auth)[0], (400, 409))
            self.assertEqual(http_post(url, {"url": "https://untrusted.example"}, auth)[0], 400)
            for body in ([], None, False, "download"):
                self.assertEqual(http_post(url, body, auth)[0], 400)
        self.assertEqual(http_post(base + "/config", {"auto_update": "yes"}, auth)[0], 400)
        self.assertFalse(self.rt.settings.get("auto_update"))
