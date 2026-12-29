"""Run the desktop bridge against synthetic views only, never against a real account."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock


class BridgeTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows process handles")
    def test_launcher_lifetime_does_not_delay_bridge_reply(self):
        from scripts.build_exe import build_workbuddy
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            exe = build_workbuddy(folder, test_source=Path(__file__).with_name("WorkBuddyChecks.cs"))
            child = root / "IdleClient.exe"
            shutil.copyfile(exe, child)
            with subprocess.Popen([exe, "--launch-fixture"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW) as proc:
                try:
                    self.assertEqual(proc.wait(timeout=10), 0)
                    deadline = time.monotonic() + 5
                    while not (root / "started").exists() and time.monotonic() < deadline:
                        time.sleep(0.05)
                    self.assertTrue((root / "started").exists())
                    out, err = proc.communicate(timeout=1.5)
                    self.assertEqual((out.strip(), err), (b"already", b""))
                finally:
                    (root / "release").touch()
                    # Windows won't remove the fixture until it has exited.
                    for _ in range(100):
                        try:
                            child.unlink()
                            break
                        except PermissionError:
                            time.sleep(0.05)

    def test_timeout_gets_one_fresh_passive_reader_within_the_total_budget(self):
        from signpilot.infra.workbuddy_win import WorkBuddyClient
        client = WorkBuddyClient("packaged-client.exe", "installation")
        for action, total in (("status", 6), ("show_status", 9)):
            for reply in ("already", "ready:100", "login", "blocked", "busy", "station", "background"):
                with self.subTest(action=action, reply=reply), mock.patch("subprocess.run") as run, \
                        mock.patch("signpilot.infra.workbuddy_win.time.monotonic") as clock:
                    clock.return_value = 1

                    def slow_first(*args, **kwargs):
                        if run.call_count == 1:
                            clock.return_value += kwargs["timeout"] + 0.05
                            raise subprocess.TimeoutExpired("wait", kwargs["timeout"])
                        return subprocess.CompletedProcess([], 0, stdout=reply.encode("ascii"))

                    run.side_effect = slow_first
                    self.assertEqual(client(action, total), reply)
                    self.assertEqual([c.args[0][1] for c in run.call_args_list], [action, "status"])
                    first, retry = [c.kwargs["timeout"] for c in run.call_args_list]
                    self.assertGreaterEqual(retry, 1.25)
                    self.assertLessEqual(first + retry, total - 0.04)

    def test_double_timeout_never_returns_a_claim_or_extends_the_deadline(self):
        from signpilot.infra.workbuddy_win import WorkBuddyClient
        client = WorkBuddyClient("packaged-client.exe", "installation")
        for action, total, expected, count in (("show_status", 9, "timeout", 2), ("status", 6, "timeout", 2),
                                               ("show_status", 1, "timeout", 1), ("claim", 12, "uncertain", 1)):
            with self.subTest(action=action, total=total), mock.patch("subprocess.run",
                    side_effect=subprocess.TimeoutExpired("wait", 1)) as run:
                self.assertEqual(client(action, total), expected)
                self.assertEqual(run.call_count, count)
        with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("wait", 6)) as run, \
                mock.patch("signpilot.infra.workbuddy_win.time.monotonic", side_effect=[0, 9.5]):
            self.assertEqual(client("show_status", 9), "timeout")
            self.assertEqual(run.call_count, 1)

    def test_timeout_recovery_rejects_a_claim_or_invalid_reply(self):
        from signpilot.infra.workbuddy_win import WorkBuddyClient
        client = WorkBuddyClient("packaged-client.exe", "installation")
        for invalid in (b"claimed:100", b"ready:-1", b"ready:100\nextra", b""):
            with self.subTest(invalid=invalid), mock.patch("subprocess.run") as run:
                run.side_effect = [subprocess.TimeoutExpired("wait", 6),
                                   subprocess.CompletedProcess([], 0, stdout=invalid)]
                self.assertEqual(client("show_status", 9), "timeout")
                self.assertEqual(run.call_count, 2)

    @unittest.skipUnless(os.name == "nt", "Windows UI Automation")
    def test_native_card_transitions(self):
        from scripts.build_exe import build_workbuddy
        with tempfile.TemporaryDirectory() as folder:
            exe = build_workbuddy(folder, test_source=Path(__file__).with_name("WorkBuddyChecks.cs"))
            p = subprocess.run([exe], capture_output=True, timeout=40)
            self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
            self.assertIn(b"daily reward checks passed", p.stdout)

    def test_bundled_helper_only_accepts_fixed_operations(self):
        from signpilot.infra.workbuddy_win import WorkBuddyClient
        with mock.patch("subprocess.run") as run:
            client = WorkBuddyClient("packaged-client.exe", r"D:\WorkBuddy")
            with self.assertRaises(ValueError):
                client("run-anything", 2)
            run.assert_not_called()
            run.return_value = subprocess.CompletedProcess([], 0, stdout=b"ready:100\r\n")
            self.assertEqual(client("status", 2), "ready:100")
            self.assertEqual(run.call_args.args[0], ["packaged-client.exe", "status", r"D:\WorkBuddy"])
            self.assertEqual(run.call_args.kwargs["timeout"], 2)
            self.assertFalse(run.call_args.kwargs.get("shell"))
            self.assertEqual(client("show_status", 2), "ready:100")
            self.assertEqual(run.call_args.args[0][1], "show_status")

    def test_hung_or_broken_helper_is_never_retried(self):
        from signpilot.infra.workbuddy_win import WorkBuddyClient
        client = WorkBuddyClient("packaged-client.exe", "installation")
        for failure in (subprocess.TimeoutExpired("test", 2), OSError("private")):
            with mock.patch("subprocess.run", side_effect=failure) as run:
                self.assertEqual(client("claim", 2), "uncertain")
                self.assertEqual(run.call_count, 1)

    def test_read_timeout_does_not_imply_a_changed_card(self):
        from signpilot.infra.workbuddy_win import WorkBuddyClient
        client = WorkBuddyClient("packaged-client.exe", "installation")
        with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("test", 1)):
            self.assertEqual(client("status", 1), "timeout")

    def test_reopened_window_rechecks_an_incomplete_card_without_repeating_an_action(self):
        from signpilot.infra.workbuddy_win import WorkBuddyClient
        client = WorkBuddyClient("packaged-client.exe", "installation")
        for transient in ("changed", "unreadable", "uncertain", "hidden"):
            with self.subTest(transient=transient), mock.patch("subprocess.run") as run:
                run.side_effect = [subprocess.CompletedProcess([], 0, stdout=reply.encode("ascii"))
                                   for reply in (transient, "already")]
                self.assertEqual(client("show_status", 6), "already")
                self.assertEqual([call.args[0][1] for call in run.call_args_list], ["show_status", "status"])
                self.assertLess(run.call_args_list[1].kwargs["timeout"], 6)
        for action, reply, timeout in (("claim", "uncertain", 12), ("claim", "changed", 12),
                                       ("status", "changed", 6), ("show_status", "changed", 0.2),
                                       ("show_status", "login", 6), ("show_status", "already", 6)):
            with self.subTest(action=action, reply=reply), mock.patch("subprocess.run") as run:
                run.return_value = subprocess.CompletedProcess([], 0, stdout=reply.encode("ascii"))
                self.assertEqual(client(action, timeout), reply)
                self.assertEqual(run.call_count, 1)

    def test_discovery_is_passive_and_registry_is_not_a_command(self):
        from signpilot.infra.workbuddy_win import install_dir
        self.assertEqual(install_dir(r'"D:\apps\WorkBuddy\WorkBuddy.exe" "%1"'), r"D:\apps\WorkBuddy")
        for value in (r'"C:\bad.exe" "WorkBuddy.exe"', r'"\\share\WorkBuddy.exe" "%1"',
                      r'"D:\apps\WorkBuddy.exe" --run', r'".\WorkBuddy.exe" "%1"', r'"D:\..\WorkBuddy.exe"'):
            self.assertFalse(install_dir(value))
