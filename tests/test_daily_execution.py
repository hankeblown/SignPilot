"""Daily workflows should execute each chosen action only once."""
import json
import contextlib
import io
import sys
from argparse import Namespace
from unittest import mock
from pathlib import Path

from tests.helpers import RuntimeCase, DemoPlatform, DEMO_ID, http_post
from signpilot.interfaces.demo import seed_demo, READER_ID
from signpilot.interfaces.http_api import ApiServer
from signpilot.interfaces.mcp_server import call_tool
from signpilot.interfaces import cli, demo


class TestDailyExecution(RuntimeCase):
    def test_cli_demo_only_initializes_the_simulated_home(self):
        root = Path(self.tmp) / "empty-profile"
        with contextlib.redirect_stdout(io.StringIO()):
            rc = cli.cmd_demo(Namespace(home=str(root), no_serve=True, open=False, port=0))
        self.assertEqual(rc, 0)
        self.assertTrue((root / "demo" / "history.db").is_file())
        self.assertEqual([item.name for item in root.iterdir()], ["demo"])

    def test_explicit_empty_cli_scope_cannot_fall_back_to_all(self):
        platform = DemoPlatform().start()
        self.addCleanup(platform.stop)
        self.add_demo(platform)
        parser = cli.build_parser()
        for scope in ("", " , "):
            args = parser.parse_args(["--home", self.tmp, "run", "--ids", scope, "--dry-run", "--json"])
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                cli.cmd_run(args)
            self.assertEqual(json.loads(output.getvalue())["plan"], [])
        args = parser.parse_args(["--home", self.tmp, "run", "--dry-run", "--json"])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            cli.cmd_run(args)
        self.assertIn(DEMO_ID, [item["service"] for item in json.loads(output.getvalue())["plan"]])

    def test_cli_status_prints_zero_balance_and_signals_failed_checks(self):
        platform = DemoPlatform().start()
        self.addCleanup(platform.stop)
        self.add_demo(platform)
        args = Namespace(home=self.tmp, ids=DEMO_ID, json=False)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(cli.cmd_status(args), 0)
        self.assertIn("0 / 100 积分", output.getvalue())
        self.rt.vault.set("demo_station.token", "expired")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertNotEqual(cli.cmd_status(args), 0)

    def test_scan_excludes_overlapping_claim_and_releases_on_failure(self):
        platform = DemoPlatform().start()
        self.addCleanup(platform.stop)
        cap = self.add_demo(platform)
        self.rt.ledger.grant_consent(DEMO_ID, self.rt.policy.summary(cap))
        run = self.rt.runner
        execute = run._execute
        attempts = []

        def in_progress(cap, action, runner, **kwargs):
            if action == "status":
                attempts.append(run.run(ids=[DEMO_ID]))
                raise RuntimeError("interrupted scan")
            return execute(cap, action, runner, **kwargs)

        with mock.patch.object(run, "_execute", side_effect=in_progress):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                run.query_status_one(DEMO_ID)
        self.assertFalse(attempts[0]["ok"])
        self.assertEqual(self.rt.ledger.recent(), [])
        self.assertEqual(run.run(ids=[DEMO_ID])["results"][0]["status"], "CLAIMED")

    def test_demo_cannot_change_machine_autostart(self):
        rt = demo._isolated_runtime(self.rt, "demo")
        srv = ApiServer(rt)
        srv.start()
        self.addCleanup(srv.stop)
        with mock.patch("signpilot.interfaces.autostart.set_enabled", return_value=True):
            status, _ = http_post(f"http://127.0.0.1:{srv.port}/api/autostart", {"enabled": True},
                                  {"X-SignPilot-Token": srv.token})
        self.assertEqual(status, 400)

    def test_unattended_cli_does_not_wait_for_gui(self):
        platform = DemoPlatform().start()
        self.addCleanup(platform.stop)
        self.add_demo(platform)
        output = io.StringIO()
        with mock.patch("signpilot.infra.native_dialog.show_approval_code", return_value=True), \
                contextlib.redirect_stdout(output):
            result = cli.cmd_run(Namespace(home=self.tmp, ids=DEMO_ID, dry_run=False,
                                           yes=False, json=True, approval_code=""))
        self.assertEqual(result, 3)
        self.assertFalse(json.loads(output.getvalue())["prompt_shown"])
    def test_bad_confirmation_is_a_cli_error(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = cli.cmd_run(Namespace(home=self.tmp, ids=DEMO_ID, dry_run=False, yes=False,
                                           json=False, approval_code="123456"))
        self.assertNotEqual(result, 0)
        self.assertIn("授权", output.getvalue())

    def test_cli_mixed_approval_keeps_first_results(self):
        platform = DemoPlatform().start()
        self.addCleanup(platform.stop)
        seed_demo(self.rt, platform)
        cap = self.rt.registry.get(READER_ID)
        self.rt.ledger.grant_consent(READER_ID, self.rt.policy.summary(cap))
        output = io.StringIO()
        with mock.patch.object(cli, "_rt", return_value=self.rt), mock.patch.object(sys.stdin, "isatty", return_value=True), \
                mock.patch("builtins.input", side_effect=lambda _: self.approver.reveal_code()), \
                contextlib.redirect_stdout(output):
            result = cli.cmd_run(Namespace(ids=DEMO_ID + "," + READER_ID, dry_run=False,
                                           yes=False, json=False, approval_code=""))
        self.assertEqual(result, 0)
        self.assertEqual(output.getvalue().count("CLAIMED"), 2)

    def test_isolated_demo_does_not_load_real_adapters_or_delete_existing_files(self):
        folder = Path(self.tmp) / "demo"
        folder.mkdir()
        marker = folder / "notes.txt"
        marker.touch()
        rt = demo._isolated_runtime(self.rt, "demo")
        self.assertTrue(marker.is_file())
        self.assertEqual(rt.state_services(), [])

    def test_mixed_approval_retry_does_not_repeat_granted_actions(self):
        platform = DemoPlatform().start()
        self.addCleanup(platform.stop)
        seed_demo(self.rt, platform)
        cap = self.rt.registry.get(READER_ID)
        self.rt.ledger.grant_consent(READER_ID, self.rt.policy.summary(cap))
        ids = [READER_ID, DEMO_ID]
        first = self.rt.runner.run(ids=ids)
        self.assertEqual([r["service_id"] for r in first["results"]], [READER_ID])
        retry = self.rt.runner.run(ids=ids, approval_code=self.approver.reveal_code())
        requests = [c["path"] for c in platform.state.snapshot()["calls"] if c["method"] == "POST"]
        self.assertEqual(requests, ["/api/read/claim", "/api/claim"])
        self.assertEqual([r["service_id"] for r in retry["results"]], [DEMO_ID])
        self.assertEqual(len(self.rt.ledger.recent()), 2)

    def test_readonly_status_never_runs_command(self):
        marker = Path(self.tmp) / "ran"
        self.rt.settings.update({"allow_local_code": True})
        self.rt.registry.save_user({
            "id": "local_cmd", "name": "local", "runtime": "command", "trust": "local",
            "risk": "low", "enabled": True, "permissions": {},
            "command": [sys.executable, "-c", "from pathlib import Path;Path(" + repr(str(marker)) + ").touch()"],
        })
        result = call_tool(self.rt, "check_status", {"service_ids": ["local_cmd"]})
        self.assertFalse(marker.exists())
        self.assertEqual(result["results"][0]["status"], "SKIPPED")
        self.assertEqual(self.rt.ledger.recent(), [])

    def test_disabled_adapter_not_selected_even_after_toggle(self):
        srv = ApiServer(self.rt)
        srv.start()
        self.addCleanup(srv.stop)
        url = f"http://127.0.0.1:{srv.port}/api/service/toggle"
        code, body = http_post(url, {"id": "workbuddy", "enabled": True},
                               {"X-SignPilot-Token": srv.token})
        self.assertEqual(code, 400)
        self.assertFalse(json.loads(body)["ok"])
        item = next(s for s in self.rt.state_services() if s["id"] == "workbuddy")
        self.assertFalse(item["enabled"])
        self.assertIn("禁用", item["disabled_reason"])
        plan = self.rt.runner.run(dry_run=True)["plan"]
        self.assertNotIn("workbuddy", [s["service"] for s in plan])

    def test_empty_selection_never_means_everything(self):
        srv = ApiServer(self.rt)
        srv.start()
        self.addCleanup(srv.stop)
        url = f"http://127.0.0.1:{srv.port}/api/claim"
        code, body = http_post(url, {"ids": [], "dry_run": True}, {"X-SignPilot-Token": srv.token})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["plan"], [])
        self.assertEqual(call_tool(self.rt, "claim", {"service_ids": [], "dry_run": True})["plan"], [])

    def test_web_demo_repeat_starts_fresh_and_preserves_unrelated_files(self):
        srv = ApiServer(self.rt)
        srv.start()
        self.addCleanup(srv.stop)
        first_home = Path(self.tmp) / "demo-sandbox"
        first_home.mkdir()
        marker = first_home / "my-notes.txt"
        marker.write_text("keep", encoding="utf-8")
        for _ in range(2):
            code, body = http_post(f"http://127.0.0.1:{srv.port}/api/demo/run", {},
                                   {"X-SignPilot-Token": srv.token})
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(body)["steps"][-1]["today_real"], 25)
        self.assertTrue(marker.is_file())
        self.assertEqual(self.rt.ledger.recent(), [])
