import json
from unittest import mock

from signpilot.builtin import adapters
from signpilot.core.errors import HttpError
from signpilot.interfaces.http_api import ApiServer
from tests.helpers import DEMO_ID, DemoPlatform, RuntimeCase, http_post


class StatusBudgetTests(RuntimeCase):
    def add_station(self):
        platform = DemoPlatform().start()
        self.addCleanup(platform.stop)
        return self.add_demo(platform)

    def test_status_uses_one_short_read_and_does_not_change_claim_timeout(self):
        cap = self.add_station()
        with mock.patch.object(self.rt.http, "request", side_effect=HttpError("slow")) as request:
            self.rt.runner.query_status_one(DEMO_ID, timeout=1.75)
            self.assertEqual(request.call_args.kwargs["timeout"], 1.75)
            self.assertEqual(request.call_args.kwargs["retries"], 0)
            self.rt.runner.run(ids=[DEMO_ID], action="status")
            self.assertLessEqual(request.call_args.kwargs["timeout"], 6)
            self.rt.runner._execute_claim(cap)
            self.assertEqual(request.call_args.kwargs["timeout"], self.rt.settings.get("timeout_sec", 15))
            self.assertEqual(request.call_args.kwargs["retries"], 0)

    def test_agent_check_propagates_budget_once_per_id(self):
        self.add_station()
        server = ApiServer(self.rt)
        server.start()
        self.addCleanup(server.stop)
        with mock.patch.object(self.rt.http, "request", side_effect=HttpError("slow")) as request:
            status, body = http_post(f"http://127.0.0.1:{server.port}/api/agents/check",
                                     {"ids": [DEMO_ID, DEMO_ID], "timeout": 2},
                                     {"X-SignPilot-Token": server.token})
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["results"][DEMO_ID]["status"], "FAILED")
            self.assertEqual(request.call_count, 1)
            self.assertLessEqual(request.call_args.kwargs["timeout"], 2)

    def test_builtin_status_has_no_twenty_second_transport_wait(self):
        for adapter, auth, fake in [(adapters.TraeCNAdapter(), "_headers", {}),
                                    (adapters.QoderCNAdapter(), "_token", "test")]:
            with self.subTest(name=adapter.name), mock.patch.object(adapter, auth, return_value=fake), \
                    mock.patch.object(adapters, "_open_no_redirect", side_effect=TimeoutError("timeout")) as send:
                cap = adapters.BuiltinCapability(adapter)
                self.rt.runner._execute_builtin(cap, "status")
                self.assertGreater(send.call_count, 0)
                for call in send.call_args_list:
                    self.assertLessEqual(call.kwargs["timeout"], 6)
