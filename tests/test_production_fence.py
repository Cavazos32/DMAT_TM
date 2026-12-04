"""Server interlocks for delayed operator requests; no machine I/O."""
import contextlib
import unittest
from unittest.mock import Mock, patch

import app as hmi


class ProductionFenceTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.object(hmi, "_CYCLE_CTRL", {
            **hmi._CYCLE_CTRL, "stop_epoch": 5, "stopping": 0, "thread": None,
            "stop": hmi.threading.Event(), "pause_after_step": hmi.threading.Event(),
        }).start()
        patch.object(hmi, "_MACHINE_STATE", {
            **hmi._MACHINE_STATE, "cantidad": 50, "numero_modelo": "P1", "ciclo_error": "",
        }).start()
        patch.object(hmi, "_LOT", {**hmi._LOT, "active": False, "tray_wait": False}).start()
        patch.object(hmi, "_SIDE_READY", dict(hmi._SIDE_READY)).start()
        patch.object(hmi, "_MOTION_DATA", {"modelo_id": "P1"}).start()

    def fake_start_preflight(self):
        deps = {
            "_cycle_blocked_by_routine": "", "_recovery_get": {}, "_target_length_mm": 410,
            "_find_modelo": {"modelo": "P1"}, "_load_cycle_params": {"feed_sides": "LR"},
            "_material_motion_sides_on": "LR", "_tray_plan": ({}, ""),
            "_motion_ready_for_cycle": (True, ""), "_prefeeder_required": False,
            "_send_motion_urgent": None, "_sides_refresh_ready": None, "_announce_trays": None,
        }
        for name, value in deps.items():
            patch.object(hmi, name, return_value=value).start()

    def test_stale_start_and_resume_rejected_before_using_hardware(self):
        with patch.object(hmi, "_material_motion_sides_on") as read:
            self.assertFalse(hmi._cycle_start(stop_epoch=4)[0])
            self.assertFalse(hmi._cycle_resume(stop_epoch=4)[0])
            read.assert_not_called()

    def test_stop_during_start_preflight_prevents_launch(self):
        self.fake_start_preflight()
        def delayed_links():
            hmi._CYCLE_CTRL["stop_epoch"] = 6
            return True, ""
        with patch.object(hmi, "_links_ready_for_cycle", side_effect=delayed_links), patch.object(
            hmi, "_cycle_spawn_worker"
        ) as spawn:
            ok, message = hmi._cycle_start(stop_epoch=5, expected_cantidad=50)
        self.assertFalse(ok)
        self.assertIn("Detener", message)
        self.assertFalse(hmi._LOT["active"])
        spawn.assert_not_called()

    def test_quantity_change_before_launch_prevents_stale_count(self):
        self.fake_start_preflight()
        def delayed_links():
            hmi._MACHINE_STATE["cantidad"] = 80
            return True, ""
        with patch.object(hmi, "_links_ready_for_cycle", side_effect=delayed_links), patch.object(
            hmi, "_cycle_spawn_worker"
        ) as spawn:
            ok, message = hmi._cycle_start(stop_epoch=5, expected_cantidad=50)
        self.assertFalse(ok)
        self.assertIn("cantidad cambió", message)
        self.assertFalse(hmi._LOT["active"])
        spawn.assert_not_called()

    def test_reject_wrong_confirmed_quantity_before_motion(self):
        self.fake_start_preflight()
        with patch.object(hmi, "_links_ready_for_cycle") as check:
            ok, msg = hmi._cycle_start(stop_epoch=5, expected_cantidad=80)
        self.assertFalse(ok)
        self.assertIn("no coincide", msg)
        check.assert_not_called()

    def test_stop_ignores_late_feeder_unlock_from_old_start(self):
        with patch.object(hmi, "_prefeeder_required", return_value=True), patch.object(
            hmi, "_prefeeder_set_feed_lock"
        ) as lock:
            hmi._prefeeder_unlock_for_cycle(stop_epoch=4)
            lock.assert_not_called()

    def test_http_action_rejects_an_old_controller_session(self):
        with patch.object(hmi, "_action_rejected", return_value=({"ok": False}, 400)), patch.object(
            hmi, "_cycle_start"
        ) as start:
            reply = hmi.app.test_client().post("/api/action", json={
                "block": "proceso", "action": "start", "process_session": "old", "stop_epoch": 5,
            })
        self.assertEqual(reply.status_code, 400)
        start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
