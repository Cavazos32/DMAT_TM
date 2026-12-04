"""Prefeeder standby and dedicated-stop regression tests (no connected I/O)."""
import json
import unittest
from unittest.mock import patch

import app as hmi


def state(*, l=False, r=False, stopped=False, moving=False):
    return {
        "feed_lock": True,
        **{
            k: {"online": True, "fault": 0, "state": "standby" if standby else "idle",
                "standby": standby, "manual_stopped": stopped, "moving": moving}
            for k, standby in (("L", l), ("R", r))
        },
    }


class PrefeederStandbyTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.object(hmi, "_PF_OPERATOR_STOP", False).start()
        patch.object(hmi, "_PF_CACHED_STATUS", None).start()
        patch.object(hmi, "_PF_MANUAL_HOLD", {"R": 0.0, "L": 0.0}).start()
        patch.object(hmi, "_MACHINE_STATE", dict(hmi._MACHINE_STATE)).start()
        patch.object(hmi, "_CYCLE_CTRL", {**hmi._CYCLE_CTRL, "pause_after_step": hmi.threading.Event()}).start()
        patch.object(hmi, "_LOT", {**hmi._LOT, "active": True, "sides": "LR",
                                   "pieces_r": 3, "pieces_l": 2, "target_r": 9, "target_l": 9}).start()
        patch.object(hmi, "_SIDE_READY", {**hmi._SIDE_READY, "R": True, "L": True,
                                          "both_empty_lock": False}).start()
        patch.object(hmi, "_push_event").start()

    def test_standby_excludes_only_the_affected_side(self):
        hmi._PF_CACHED_STATUS = state(l=True)
        self.assertEqual(hmi._lot_next_cycle_sides(), "R")
        self.assertFalse(hmi._prefeeder_side_idle_ok(hmi._PF_CACHED_STATUS["L"]))
        hmi._PF_CACHED_STATUS = state(r=True, l=True)
        self.assertEqual(hmi._lot_next_cycle_sides(), "")
        self.assertEqual(hmi._LOT["pieces_r"], 3)
        hmi._PF_CACHED_STATUS = state()
        self.assertEqual(hmi._lot_next_cycle_sides(), "L")

    def test_stop_requires_reported_stopped_and_motion_off_in_both_sides(self):
        st = state(l=True, r=True, stopped=True)
        self.assertTrue(hmi._prefeeder_reported_stopped(st))
        for k, v in (("manual_stopped", False), ("online", False),
                     ("moving", True), ("moving", None)):
            with self.subTest(field=k, value=v):
                bad = {**st, "R": {**st["R"], k: v}}
                self.assertFalse(hmi._prefeeder_reported_stopped(bad))

    def test_dedicated_stop_requests_safe_pause_without_aborting_lot(self):
        reply = {"sent": True, "replies": [json.dumps({"op": "stop_feed", "ok": True, "side": "RL"})]}
        before = dict(hmi._LOT)
        with patch.object(hmi, "_prefeeder_required", return_value=True), patch.object(
            hmi, "_cycle_thread_alive", return_value=True
        ), patch.object(hmi, "_send_prefeeder_serial", return_value=reply) as serial, patch.object(
            hmi, "_prefeeder_wait_control_status", return_value=state(l=True, r=True, stopped=True)
        ), patch.object(hmi, "_cycle_stop") as general_stop:
            self.assertTrue(hmi._prefeeder_operator_stop()[0])
            self.assertEqual(hmi._LOT, before)
            self.assertTrue(hmi._CYCLE_CTRL["pause_after_step"].is_set())
            self.assertTrue(hmi._PF_OPERATOR_STOP)
            self.assertFalse(hmi._prefeeder_set_feed_lock(False))
            self.assertEqual(len(serial.call_args_list), 1)
            general_stop.assert_not_called()

    def test_failed_stop_confirmation_does_not_report_success(self):
        with patch.object(hmi, "_prefeeder_operator_stop", return_value=(False, "Sin confirmación")):
            response = hmi.app.test_client().post("/api/prefeeder/cmd", json={"op": "stop_prefeeder"})
        self.assertEqual(response.status_code, 503)
        self.assertIs(response.json["ok"], False)

    def test_explicit_rearm_requires_new_firmware_ack_and_report(self):
        hmi._PF_OPERATOR_STOP = True
        ack = {"op": "set_feed_lock", "ok": True, "locked": True, "rearm": True, "side": "RL"}
        with patch.object(hmi, "_prefeeder_required", return_value=True), patch.object(
            hmi, "_cycle_thread_alive", return_value=False
        ), patch.object(hmi, "_prefeeder_wait_control_status", return_value=state()) as status, patch.object(
            hmi, "_send_prefeeder_serial", return_value={"sent": True, "replies": ['{"op":"set_feed_lock","ok":true,"locked":true}']}
        ) as send:
            self.assertFalse(hmi._prefeeder_prepare_operator_rearm("LR")[0])
            self.assertTrue(hmi._PF_OPERATOR_STOP)
            status.assert_not_called()
            send.return_value["replies"] = [json.dumps(ack)]
            self.assertTrue(hmi._prefeeder_prepare_operator_rearm("LR")[0])
            self.assertFalse(hmi._PF_OPERATOR_STOP)
            self.assertEqual(json.loads(send.call_args.args[0][0])["locked"], True)

            hmi._PF_CACHED_STATUS = state(l=True)
            send.return_value["replies"] = [json.dumps({**ack, "side": "L"})]
            self.assertTrue(hmi._prefeeder_prepare_operator_rearm("L")[0])
            self.assertEqual(json.loads(send.call_args.args[0][0])["side"], "L")


if __name__ == "__main__":
    unittest.main()
