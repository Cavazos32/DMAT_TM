"""All device inputs and outputs in these routine guard tests are simulated."""
import json
import threading
import unittest
from unittest.mock import patch

import app as hmi


class SpecialRoutineGuards(unittest.TestCase):
    def setUp(self):
        patches = (
            patch.object(hmi, "_CYCLE_CTRL", {"thread": None, "stop": threading.Event(), "stop_epoch": 2}),
            patch.object(hmi, "_ROUTINE", {"thread": None, "stop": threading.Event()}),
            patch.object(hmi, "_MACHINE_STATE", {"rutina": "", "estado": "paused", "ciclo_error": ""}),
            patch.object(hmi, "_LOT", {"active": True}),
            patch.object(hmi, "_push_event"),
            patch.object(hmi, "_andon_publish_from_state"),
        )
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def status(self, **overrides):
        return {
            "op": "status",
            **dict.fromkeys(hmi._PLC_VALVES, False),
            **dict.fromkeys(("fault_cutter", "fault_gripper", "fault_holder", "fault_encoder"), False),
            **overrides,
        }

    def reply(self, op, ok=True):
        return {"sent": True, "replies": [json.dumps({"op": op, "ok": ok})]}

    def test_reset_rejects_missing_confirmation_and_preserves_fault(self):
        for reply, statuses in (
            ({"sent": False}, [self.status()]),
            (self.reply("reset", False), [self.status()]),
            (self.reply("reset"), [self.status(), None]),
            (self.reply("reset"), [self.status(), self.status(op="valve")]),
        ):
            with self.subTest(reply=reply, statuses=statuses), patch.object(
                hmi, "_cycle_plc_send", return_value=reply
            ), patch.object(hmi, "_plc_status_get", side_effect=statuses):
                hmi._MACHINE_STATE["ciclo_error"] = "E018"
                self.assertFalse(hmi._routine_try_reset_fault())
                self.assertEqual(hmi._MACHINE_STATE["ciclo_error"], "E018")

    def test_reset_accepts_ack_and_fresh_valid_status(self):
        hmi._MACHINE_STATE["ciclo_error"] = "E018"
        with patch.object(hmi, "_cycle_plc_send", return_value=self.reply("reset")), patch.object(
            hmi, "_plc_status_get", side_effect=[self.status(), self.status()]
        ):
            self.assertTrue(hmi._routine_try_reset_fault())
            self.assertEqual(hmi._MACHINE_STATE["ciclo_error"], "")

    def test_home_does_not_move_without_plc_status(self):
        with patch.object(hmi, "_plc_status_get", return_value=None), patch.object(
            hmi, "_feed_prime_clear"
        ), patch.object(hmi, "_cycle_motion_send") as motion, patch.object(hmi, "_cycle_plc_send") as plc:
            hmi._posicion_inicial_run()
            motion.assert_not_called()
            plc.assert_not_called()
            self.assertIn("No se confirmó", hmi._MACHINE_STATE["mensaje"])

    def test_home_in_purge_never_confirms_air_off_without_off_status(self):
        hmi._MACHINE_STATE["rutina"] = "purga"
        with patch.object(hmi, "_cycle_plc_send", return_value=self.reply("all_off")), patch.object(
            hmi, "_plc_status_get", side_effect=[self.status(), self.status(gripper=True)]
        ), patch.object(hmi, "_feed_prime_clear"), patch.object(
            hmi, "_cycle_motion_send", return_value=self.reply("lmguide_move")
        ), patch.object(hmi, "_load_motion_tune"), patch.object(hmi, "_lm_cmd_fields", return_value={}), patch.object(
            hmi, "_gripper_holding_set"
        ) as gripper, patch.object(hmi, "_enter_machine_error") as fault:
            hmi._posicion_inicial_run()
            fault.assert_called_once()
            gripper.assert_not_called()
            self.assertEqual(hmi._MACHINE_STATE["rutina"], "")
            self.assertNotIn("aire apagado", hmi._MACHINE_STATE.get("mensaje", ""))

    def test_invalid_side_neither_reads_sensors_nor_saves(self):
        with patch.object(hmi, "_material_sides_validate_want") as sensors, patch.object(
            hmi, "CYCLE_PATH"
        ) as path:
            for invalid in ("", "invalid"):
                with self.subTest(invalid=invalid):
                    self.assertFalse(hmi._sides_enable_manual(invalid)[0])
            sensors.assert_not_called()
            path.write_text.assert_not_called()

    def test_busy_purge_starters_reject_before_any_device_commands(self):
        hmi._ROUTINE["thread"] = threading.current_thread()
        with patch.object(hmi, "_require_links") as links, patch.object(
            hmi, "_enable_feeder_for_purga"
        ) as enable, patch.object(hmi, "_recovery_get", return_value={
            "active": True, "kind": "material", "step": "seleccionar", "selected_sides": "R",
        }):
            for starter in (hmi._purga_start, hmi._recovery_material_continue, hmi._recovery_start_auto_purga):
                with self.subTest(starter=starter):
                    self.assertEqual(starter(), (False, "Hay una rutina en curso."))
            links.assert_not_called()
            enable.assert_not_called()

    def test_stop_between_probe_and_claim_leaves_purge_untouched(self):
        def probe():
            hmi._CYCLE_CTRL["stop_epoch"] += 1
            return True, ""

        with patch.object(hmi, "_require_links", side_effect=probe), patch.object(
            hmi, "_enable_feeder_for_purga"
        ) as enable:
            self.assertFalse(hmi._purga_start()[0])
            enable.assert_not_called()
            self.assertEqual(hmi._MACHINE_STATE["rutina"], "")

    def test_material_resume_only_after_ownership_release(self):
        hmi._ROUTINE["thread"] = threading.current_thread()
        observed = []

        def resume(*, stop_epoch, auto_recovery):
            observed.append((hmi._ROUTINE["thread"], stop_epoch, auto_recovery))
            return True, ""

        with patch.object(hmi, "_cycle_resume", side_effect=resume):
            hmi._run_routine(lambda: hmi._recovery_material_resume_after_release, 2)
        self.assertEqual(observed, [(None, 2, True)])

    def test_stop_invalidates_pending_material_handoff(self):
        hmi._ROUTINE["thread"] = threading.current_thread()

        def worker():
            hmi._CYCLE_CTRL["stop_epoch"] += 1
            return hmi._recovery_material_resume_after_release

        with patch.object(hmi, "_cycle_resume") as resume:
            hmi._run_routine(worker, 2)
        resume.assert_not_called()

    def test_failed_auto_resume_does_not_overwrite_later_stop(self):
        def resume(**_kw):
            hmi._CYCLE_CTRL["stop_epoch"] += 1
            hmi._MACHINE_STATE["estado"] = "idle"
            return False, "Detener canceló la solicitud."

        with patch.object(hmi, "_cycle_resume", side_effect=resume):
            hmi._recovery_material_resume_after_release(2)
        self.assertEqual(hmi._MACHINE_STATE["estado"], "idle")


if __name__ == "__main__":
    unittest.main()
