"""Offline receipts. The standard runner still asks a person before any real submission."""
from unittest import mock

from signpilot.builtin.adapters import BuiltinCapability, TraeCNAdapter, QoderCNAdapter
from signpilot.core.models import ALREADY, CLAIMED, UNVERIFIED, READY, Result
from tests.helpers import RuntimeCase
from tests.test_daily_board import clock_at


class RewardProofTests(RuntimeCase):
    def enabled_reward(self, adapter):
        # Windows clients default to disabled on Linux. Exercise the receipt
        # rules with an enabled adapter, including after a registry rescan.
        adapter.enabled = True
        source = mock.patch("signpilot.builtin.adapters.builtin_adapters", return_value=[adapter])
        source.start()
        self.addCleanup(source.stop)
        self.rt.registry.scan()
        return self.rt.registry.get(adapter.recipe_id)

    def test_recheck_uses_the_session_that_submitted_the_claim(self):
        # Changing the signed-in account during a claim must never confirm it
        # with another account's receipt. Nothing from the session goes to disk.
        trae = TraeCNAdapter()
        before = {"enable": True, "checked_in": False}
        with mock.patch.object(trae, "_headers", side_effect=[{"session": "qa-private"}, {}]) as auth, \
                mock.patch.object(trae, "_status", side_effect=[before, {"checked_in": True}]) as check, \
                mock.patch("signpilot.builtin.adapters._tra_post", return_value=(200, {"code": 0})):
            r = self.rt.runner._execute_builtin(BuiltinCapability(trae), "claim")
        self.assertTrue(r.verified)
        self.assertEqual(auth.call_count, 1)
        self.assertIs(check.call_args_list[0].args[0], check.call_args_list[1].args[0])
        self.assertNotIn("qa-private", str(r.to_dict()))
        qoder = QoderCNAdapter()
        offer = {"id": "daily", "action": "", "kind": "CREDITS", "status": "CLAIMABLE", "amount": 30}
        with mock.patch.object(qoder, "_token", side_effect=["qa-private", "other"]) as auth, \
                mock.patch.object(qoder, "_campaigns", side_effect=[[offer], [dict(offer, status="CLAIMED")]]) as check, \
                mock.patch("signpilot.builtin.adapters._qd_req", return_value=(200, {"status": "CLAIMED"})):
            r = self.rt.runner._execute_builtin(BuiltinCapability(qoder), "claim")
        self.assertTrue(r.verified)
        self.assertEqual(auth.call_count, 1)
        self.assertEqual([c.args[0] for c in check.call_args_list], ["qa-private"] * 2)
        self.assertNotIn("qa-private", str(r.to_dict()))

    def test_qoder_unknown_result_stays_on_hold_across_midnight_until_refresh(self):
        cap = self.enabled_reward(QoderCNAdapter())
        with clock_at("2026-12-29T18:25:00+08:00"):
            self.rt.ledger.record(cap, Result(UNVERIFIED, error_code="CLAIM_UNCERTAIN"))
        with clock_at("2026-12-30T09:59:00+08:00"):
            self.rt.runner.board.observe(cap, Result(READY))
            self.assertNotIn(cap.id, self.rt.daily_targets())
            result = self.rt.runner.run(ids=[cap.id])
            self.assertFalse(result["needs_confirmation"])
            self.assertEqual(result["results"][0]["error_code"], "SKIP_UNCERTAIN")
        with clock_at("2026-12-30T10:01:00+08:00"):
            self.rt.runner.board.observe(cap, Result(READY))
            self.assertIn(cap.id, self.rt.daily_targets())

    def run_trae(self, reply, after, before=None):
        adapter = TraeCNAdapter()
        state = {"enable": True, "checked_in": False} if before is None else before
        with mock.patch.object(adapter, "_headers", return_value={}), \
                mock.patch.object(adapter, "_status", side_effect=[state, after]), \
                mock.patch("signpilot.builtin.adapters._tra_post", return_value=reply) as submit:
            result = self.rt.runner._execute_builtin(BuiltinCapability(adapter), "claim")
        return result, submit.call_count

    def test_trae_can_recover_missing_amount_only_from_its_own_second_check(self):
        r, count = self.run_trae((200, {"code": 0}), {"checked_in": True, "credits": 150})
        self.assertEqual((r.status, r.verified, r.amount_real, r.amount_estimated, count),
                         (CLAIMED, True, 150, 0, 1))
        self.assertIn("150", r.message)

    def test_trae_does_not_turn_conflicting_or_invalid_values_into_income(self):
        for value in (True, -1, "wrong", None, 0, 1.25, 2**64):
            r, _ = self.run_trae((200, {"code": 0}), {"checked_in": True, "credits": value})
            self.assertEqual((r.status, r.verified, r.amount_real), (CLAIMED, True, 0))
        r, _ = self.run_trae((200, {"code": 0, "credits": 60}), {"checked_in": True, "credits": 150})
        self.assertEqual((r.verified, r.amount_real), (True, 0))
        self.assertIn("不一致", r.message)

    def test_malformed_trae_status_never_submits(self):
        for value in (None, 0, "false"):
            r, count = self.run_trae((200, {"code": 0}), {"checked_in": True},
                                     {"enable": True, "checked_in": value})
            self.assertEqual(count, 0)
            self.assertNotIn(r.status, (CLAIMED, READY))

    def test_ambiguous_post_does_not_become_a_confirmation_or_retry(self):
        r, count = self.run_trae((503, {"code": 0, "credits": 150}), {"checked_in": True})
        self.assertEqual((r.status, r.verified, count), (UNVERIFIED, False, 1))
        r, _ = self.run_trae((200, {"code": 0, "credits": 150}), TimeoutError())
        self.assertEqual((r.status, r.verified, r.amount_real), (UNVERIFIED, False, 0))

    def test_qoder_never_picks_the_first_of_multiple_ambiguous_offers(self):
        adapter = QoderCNAdapter()
        item = {"id": "a", "kind": "CREDITS", "action": "CLAIM_BENEFIT", "status": "CLAIMABLE", "amount": 30}
        with mock.patch.object(adapter, "_token", return_value="test"), \
                mock.patch.object(adapter, "_campaigns", return_value=[item, dict(item, id="b")]), \
                mock.patch("signpilot.builtin.adapters._qd_req") as submit:
            self.assertNotEqual(adapter.status(None).status, READY)
            self.assertNotEqual(adapter.run(None).status, CLAIMED)
            submit.assert_not_called()

    def test_qoder_no_receipt_is_not_a_failure_that_can_be_auto_retried(self):
        adapter = QoderCNAdapter()
        item = {"id": "a", "kind": "CREDITS", "action": "CLAIM_BENEFIT", "status": "CLAIMABLE", "amount": 30}
        with mock.patch.object(adapter, "_token", return_value="test"), \
                mock.patch.object(adapter, "_campaigns", return_value=[item]), \
                mock.patch("signpilot.builtin.adapters._qd_req", side_effect=TimeoutError("private")) as submit:
            result = adapter.run(None)
            self.assertEqual((result.status, result.error_code), (UNVERIFIED, "CLAIM_UNCERTAIN"))
            self.assertNotIn("private", result.message)
            self.assertEqual(submit.call_count, 1)

    def test_uncertain_claim_is_held_even_if_an_old_offer_resurfaces(self):
        cap = self.enabled_reward(TraeCNAdapter())
        self.rt.ledger.record(cap, Result(UNVERIFIED, error_code="CLAIM_UNCERTAIN"))
        self.rt.runner.board.observe(cap, Result(READY))
        self.assertNotIn(cap.id, self.rt.daily_targets())
        result = self.rt.runner.run(ids=[cap.id], channel="api")
        self.assertFalse(result["needs_confirmation"])
        self.assertEqual(result["results"][0]["error_code"], "SKIP_UNCERTAIN")
        self.rt.runner.board.observe(cap, Result(ALREADY, verified=True))
        self.assertTrue(next(s for s in self.rt.state_services() if s["id"] == cap.id)["daily"]["completed"])

    def test_cached_workbuddy_does_not_even_launch_a_reader(self):
        read = mock.Mock(return_value="already")
        self.rt.registry.workbuddy_client = read
        self.rt.registry.scan()
        with clock_at("2026-12-29T12:00:00+08:00"):
            self.rt.runner.query_status_one("workbuddy")
        with clock_at("2026-12-29T16:10:00+08:00"):
            current = self.rt.runner.run(ids=["workbuddy"], action="status")["results"][0]
            self.assertEqual(current["status"], ALREADY)
            self.assertTrue(current["extra"].get("cached"))
            self.assertEqual(read.call_count, 1)
            self.rt.runner.query_status_one("workbuddy", show_client=True)
            self.assertEqual(read.call_args.args[0], "show_status")
        with clock_at("2026-12-30T00:01:00+08:00"):
            read.return_value = "closed"
            self.assertEqual(self.rt.runner.query_status_one("workbuddy").error_code, "WB_CLOSED")
            self.assertEqual(read.call_count, 3)

    def test_verified_workbuddy_receipt_does_not_relaunch_reader(self):
        read = mock.Mock(return_value="closed")
        self.rt.registry.workbuddy_client = read
        self.rt.registry.scan()
        self.rt.ledger.record(self.rt.registry.get("workbuddy"), Result(CLAIMED, verified=True))
        self.assertEqual(self.rt.runner.query_status_one("workbuddy").status, ALREADY)
        read.assert_not_called()

    def test_qoder_clear_failure_is_explained(self):
        adapter = QoderCNAdapter()
        item = {"id": "a", "kind": "CREDITS", "action": "", "status": "UNAVAILABLE",
                "reason": "REDEMPTION_CODE_OUT_OF_STOCK"}
        with mock.patch.object(adapter, "_token", return_value="test"), \
                mock.patch.object(adapter, "_campaigns", return_value=[item]):
            self.assertEqual(adapter.status(None).error_code, "QD_SOLD_OUT")
