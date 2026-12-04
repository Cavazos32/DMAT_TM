"""Checklist side scope must not alter intentional single-side production."""
import json
import unittest
from unittest.mock import patch

import app as hmi


class ChecklistSideTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.object(hmi, "_MACHINE_STATE", {
            **hmi._MACHINE_STATE, "rutina": "", "estado": "idle",
            "ciclo_en_curso": False, "ciclo_error": "", "post_error_purga": False,
            "recovery": {}, "checklist": {"ok": False, "empleado": "12345", "paso": 5},
        }).start()
        patch.object(hmi, "_LOT", {**hmi._LOT, "active": False, "tray_wait": False}).start()
        patch.object(hmi, "_SIDE_READY", {**hmi._SIDE_READY, "R": True, "L": True, "both_empty_lock": False}).start()
        patch.object(hmi, "_PF_CACHED_STATUS", None).start()
        patch.object(hmi, "_ROUTINE", dict(hmi._ROUTINE)).start()
        patch.object(hmi, "_checklist_bypassed", return_value=False).start()

    def test_checklist_cut_uses_both_and_retains_production_setting(self):
        for persisted in ("L", "R"):
            params = {"feed_sides": persisted, "cut_comp_l_mm": 1.0, "cut_comp_r_mm": 2.0}
            with self.subTest(persisted=persisted), patch.object(
                hmi, "_load_cycle_params", return_value=params
            ), patch.object(hmi, "_target_length_mm", return_value=410):
                hmi._MACHINE_STATE.update(rutina="checklist")
                plan = hmi._active_cut_plan()
                self.assertEqual({plan["first_side"], plan["second_side"]}, {"L", "R"})
                self.assertEqual(hmi._cut_mm_of(410, params), plan["last_mm"])
                self.assertEqual(hmi._run_sides(), "LR")
                hmi._MACHINE_STATE.update(rutina="", checklist={"ok": True})
                self.assertEqual(hmi._active_cut_plan()["first_side"], persisted)
                self.assertEqual(hmi._run_sides(), persisted)
                self.assertEqual(params["feed_sides"], persisted)

    def test_checklist_normal_purge_explicitly_enables_both(self):
        pending = []

        def claim(fn, *, on_claim, **_kwargs):
            on_claim()
            pending.append(fn)
            return True, ""

        with patch.object(hmi, "_require_links", return_value=(True, "")), patch.object(
            hmi, "_enable_feeder_for_purga"
        ) as enable, patch.object(hmi, "_start_routine", side_effect=claim), patch.object(
            hmi, "_routine_try_reset_fault", return_value=True
        ), patch.object(hmi, "_routine_plc_off_confirmed", return_value=True), patch.object(
            hmi, "_routine_move_lm_mm", return_value=True
        ), patch.object(hmi, "_gripper_holding_set"), patch.object(hmi, "_set_routine_ui"):
            self.assertTrue(hmi._purga_start()[0])
            enable.assert_not_called()
            pending[0]()
            enable.assert_called_once_with("LR")
            self.assertTrue(hmi._ROUTINE["checklist_dual"])
            self.assertIsNone(hmi._purge_feed_side())
            self.assertFalse(hmi._purga_limpiar_action({"side": "L"})[0])

    def test_single_side_manual_purge_does_not_require_the_other_side(self):
        hmi._MACHINE_STATE.update(rutina="purga", checklist={"ok": True})
        for selected, other in (("R", "L"), ("L", "R")):
            with self.subTest(selected=selected), patch.object(
                hmi, "_load_cycle_params", return_value={"feed_sides": selected}
            ), patch.object(hmi, "_send_motion_urgent"), patch.object(
                hmi, "_feed_stage_payload", side_effect=lambda side, **kw: {"op": "feed_stage", "side": side}
            ), patch.object(hmi, "_set_machine_ui"), patch.object(
                hmi, "_cycle_motion_send", return_value={"sent": True}
            ) as motion, patch.object(hmi, "_read_feed_stage", return_value=(
                True, True, "", {selected: {"laser": True}, other: None}, ""
            )):
                hmi._SIDE_READY.update({"R": True, "L": True, other: False})
                self.assertTrue(hmi._feed_laser()[0])
                self.assertEqual(motion.call_args.args[0]["side"], selected)

    def test_production_and_material_recovery_do_not_take_checklist_scope(self):
        for side, other in (("L", "R"), ("R", "L")):
            with self.subTest(side=side), patch.object(hmi, "_load_cycle_params", return_value={"feed_sides": side}):
                hmi._LOT.update(active=True, sides="LR", cycle_sides=side)
                hmi._SIDE_READY.update({side: True, other: False})
                self.assertFalse(hmi._checklist_dual_active())
                self.assertEqual(hmi._run_sides(), side)
                hmi._LOT["active"] = False
                hmi._MACHINE_STATE["recovery"] = {"active": True, "kind": "material", "side": side}
                self.assertFalse(hmi._checklist_dual_active())
                self.assertEqual(hmi._run_sides(), side)

    def test_checklist_probes_both_prefeeder_connections(self):
        with patch.object(hmi, "_load_cycle_params", return_value={"feed_sides": "R"}):
            sides = hmi._checklist_prefeeder_side_map({"R": {"online": True}, "L": {"online": False}})
            self.assertEqual(sides, {"R": {"online": True, "watched": True},
                                     "L": {"online": False, "watched": True}})

    def test_checklist_will_not_start_sample_cut_without_both_material_inputs(self):
        with patch.object(hmi, "_checklist_motion_free", return_value=""), patch.object(
            hmi, "_MOTION_DATA", {"modelo_id": "sample"}
        ), patch.object(hmi, "_target_length_mm", return_value=410), patch.object(
            hmi, "_find_modelo", return_value={"item": "sample"}
        ), patch.object(hmi, "_require_links", return_value=(True, "")), patch.object(
            hmi, "_material_sides_validate_want", return_value=(False, "Falta material en L.")
        ) as sensor, patch.object(hmi, "_start_routine") as start:
            self.assertEqual(hmi._checklist_piezas(), (False, "Falta material en L."))
            sensor.assert_called_once_with("LR")
            start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
