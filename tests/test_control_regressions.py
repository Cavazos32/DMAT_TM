"""Regression tests for the control changes, without real serial or motor I/O."""
import json
import unittest
from unittest.mock import patch

import app as hmi


def side(holgura=True, online=True):
    return {"online": online, "sensors": {"holgura": holgura}}


def inlet(r=True, l=True):
    return {"enc_R": {"material": r}, "enc_L": {"material": l}}


class ControlRegression(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.object(hmi, "_MACHINE_STATE", dict(hmi._MACHINE_STATE)).start()
        patch.object(hmi, "_LOT", {**hmi._LOT, "active": False, "tray_wait": False}).start()
        patch.object(hmi, "_RESET_SECONDARY_FAULTS", set()).start()
        patch.object(hmi, "_PF_CACHED_STATUS", None).start()
        for name in ("_push_event", "_andon_publish_from_state", "_feed_prime_clear", "_gripper_holding_set"):
            patch.object(hmi, name).start()

    def set_error(self, code, message=None, *, keep=False):
        hmi._MACHINE_STATE.update(
            estado="error", ciclo_error=code, mensaje=message or code,
            ciclo_en_curso=keep, post_error_purga=True,
            recovery={**hmi._recovery_blank(), "active": True, "code": code},
        )
        hmi._LOT["active"] = keep

    def test_communication_reset_does_not_command_hardware_or_drop_lot(self):
        for code, keep in (("E043", True), ("E094", False), ("E010", False)):
            with self.subTest(code=code), patch.object(hmi, "_cycle_plc_send") as plc:
                self.set_error(code, keep=keep)
                self.assertEqual(hmi._cycle_reset_error(), (True, ""))
                self.assertEqual(hmi._MACHINE_STATE["estado"], "paused" if keep else "idle")
                self.assertEqual(hmi._LOT["active"], keep)
                self.assertFalse(hmi._MACHINE_STATE["post_error_purga"])
                self.assertFalse(hmi._MACHINE_STATE["recovery"]["active"])
                plc.assert_not_called()
                hmi._gripper_holding_set.assert_not_called()

    def test_communication_reset_waits_for_cycle_worker_to_stop(self):
        self.set_error("E043", keep=True)
        with patch.object(hmi, "_cycle_thread_alive", return_value=True):
            self.assertFalse(hmi._cycle_reset_error()[0])
            self.assertEqual(hmi._MACHINE_STATE["ciclo_error"], "E043")

    def test_physical_and_mixed_faults_keep_recovery(self):
        for code, message, secondary in (("E039", "E039", set()), ("E043", "E043 / E039", set()),
                                         ("E043", "E043", {"E039"})):
            with self.subTest(code=code, message=message, secondary=secondary), (
                patch.object(hmi, "_serial_port", return_value="mock")
            ), patch.object(hmi, "_cycle_plc_send", return_value={"sent": False, "code": "E019"}):
                self.set_error(code, message)
                hmi._RESET_SECONDARY_FAULTS.clear()
                hmi._RESET_SECONDARY_FAULTS.update(secondary)
                self.assertFalse(hmi._cycle_reset_error()[0])
                self.assertEqual(hmi._MACHINE_STATE["ciclo_error"], code)
                self.assertTrue(hmi._MACHINE_STATE["post_error_purga"])

    def test_holgura_needs_all_four_fresh_signals(self):
        cases = [
            ({"R": side(False), "L": side()}, inlet(), False),
            ({"R": side(), "L": side(False)}, inlet(), False),
            ({"R": side(), "L": side(online=False)}, inlet(), False),
            (None, inlet(), False),
            ({"R": side(), "L": side()}, inlet(r=False), False),
            ({"R": side(), "L": side()}, inlet(l=None), False),
            ({"R": side(), "L": side()}, None, False),
            ({"R": side(), "L": side()}, inlet(), True),
        ]
        for pf, motion, expected in cases:
            with self.subTest(pf=pf, motion=motion), patch.object(
                hmi, "_prefeeder_required", return_value=True
            ), patch.object(hmi, "_prefeeder_refresh_cache", return_value=pf), patch.object(
                hmi, "_motion_status_get", return_value=motion
            ):
                hmi._MACHINE_STATE["checklist"] = {"paso": 4}
                hmi._PF_CACHED_STATUS = {"R": side(), "L": side()}
                self.assertIs(hmi._checklist_holgura()[0], expected)
                self.assertEqual(hmi._MACHINE_STATE["checklist"]["paso"], 5 if expected else 4)

    def test_unknown_laser_never_counts_as_off(self):
        for raw in (None, 0, "false", True, False):
            reply = {"op": "status", "enc_R": {"laser": raw}, "enc_L": {"laser": False}}
            with self.subTest(raw=raw), patch.object(hmi, "_motion_status_get", return_value=reply):
                self.assertEqual(hmi._recovery_lasers_clear_now(), raw is False)
                got = hmi._encoder_from_status([json.dumps(reply)])
                self.assertEqual(got["R"], {"laser": raw} if type(raw) is bool else None)

    def test_manual_ack_must_match_side_and_state(self):
        for side_value, on_value, expected in (("L", True, False), ("R", False, False), ("R", True, True)):
            ack = {"op": "set_force_feed_lease", "ok": True, "side": side_value, "on": on_value}
            with self.subTest(ack=ack), patch.object(hmi, "_send_prefeeder_serial", return_value={
                "sent": True, "replies": [json.dumps(ack)]
            }) as serial:
                self.assertEqual(hmi._prefeeder_set_force("R", True, renew=True), expected)
                req = json.loads(serial.call_args.args[0][0])
                self.assertEqual(req["op"], "set_force_feed_lease")
                self.assertTrue(req["renew"])

    def test_manual_api_refuses_bad_input_and_surfaces_failed_release(self):
        with patch.object(hmi, "_prefeeder_required", return_value=True), patch.object(
            hmi, "_prefeeder_set_force", return_value=False
        ) as command, patch.object(hmi, "_PF_MANUAL_HOLD", {"R": 1.0, "L": 0.0}):
            client = hmi.app.test_client()
            body = {"op": "set_force_feed", "side": "R"}
            self.assertEqual(client.post("/api/prefeeder/cmd", json={**body, "on": "false"}).status_code, 400)
            command.assert_not_called()
            resp = client.post("/api/prefeeder/cmd", json={**body, "on": False})
            self.assertEqual(resp.status_code, 503)
            self.assertIs(resp.json["ok"], False)
            self.assertEqual(hmi._PF_MANUAL_HOLD["R"], 0.0)


if __name__ == "__main__":
    unittest.main()
