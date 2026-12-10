"""Regresión de dimensionamiento, plan congelado y correlación de movimiento."""

import math
import unittest

import app


STEPS = float(app.LMGUIDE_STEPS_PER_MM)
LENGTH = 230.0


def cfg(dual=0.0, comp_r=0.0, comp_l=0.0, length=LENGTH, steps=STEPS):
    built, err = app._build_frozen_cut_cfg(length, dual, comp_r, comp_l, steps)
    if err:
        raise AssertionError(err)
    return built


class CutPositioningTests(unittest.TestCase):
    def test_zero_compensations(self):
        item = cfg()
        base = abs(LENGTH) - app.LMGUIDE_PIECE_OFFSET_MM
        self.assertEqual(item["r_mm"], app._snap_lm_mm(base))
        self.assertEqual(item["l_mm"], app._snap_lm_mm(base))
        self.assertEqual(item["r_puu"], item["l_puu"])

    def test_dual_positive_and_negative(self):
        pos = cfg(dual=0.5)
        neg = cfg(dual=-0.5)
        zero = cfg()
        self.assertAlmostEqual(pos["r_mm"] - zero["r_mm"], 0.5, places=6)
        self.assertAlmostEqual(pos["l_mm"] - zero["l_mm"], 0.5, places=6)
        self.assertAlmostEqual(neg["r_mm"] - zero["r_mm"], -0.5, places=6)
        self.assertAlmostEqual(neg["l_mm"] - zero["l_mm"], -0.5, places=6)

    def test_individual_compensations(self):
        item = cfg(comp_r=0.4, comp_l=-0.3)
        base = abs(LENGTH) - app.LMGUIDE_PIECE_OFFSET_MM
        self.assertAlmostEqual(item["r_mm"], app._snap_lm_mm(base + 0.4), places=6)
        self.assertAlmostEqual(item["l_mm"], app._snap_lm_mm(base - 0.3), places=6)

    def test_order_by_integer_puu(self):
        r_smaller = app._plan_from_frozen(cfg(comp_r=0.2, comp_l=0.6), "LR")
        self.assertEqual(r_smaller["first_side"], "R")
        self.assertEqual(r_smaller["second_side"], "L")
        self.assertGreater(r_smaller["first_puu"], r_smaller["second_puu"])

        l_smaller = app._plan_from_frozen(cfg(comp_r=0.8, comp_l=0.1), "LR")
        self.assertEqual(l_smaller["first_side"], "L")
        self.assertEqual(l_smaller["second_side"], "R")

        equal = app._plan_from_frozen(cfg(comp_r=0.4, comp_l=0.4), "LR")
        self.assertEqual(equal["r_puu"], equal["l_puu"])
        self.assertTrue(equal["same_puu"])
        self.assertEqual(equal["first_side"], "R")
        self.assertEqual(equal["second_side"], "L")

    def test_tenth_and_half_and_one_mm(self):
        tenth = app._plan_from_frozen(cfg(comp_r=0.0, comp_l=0.1), "LR")
        self.assertNotEqual(tenth["r_puu"], tenth["l_puu"])
        half = app._plan_from_frozen(cfg(comp_r=0.0, comp_l=0.5), "LR")
        one = app._plan_from_frozen(cfg(comp_r=0.0, comp_l=1.0), "LR")
        self.assertNotEqual(half["r_puu"], half["l_puu"])
        self.assertNotEqual(one["r_puu"], one["l_puu"])
        self.assertNotEqual(half["second_puu"], one["second_puu"])

    def test_dual_shift_changes_both_puu(self):
        base = cfg()
        for delta in (0.5, 1.0):
            shifted = cfg(dual=delta)
            self.assertNotEqual(shifted["r_puu"], base["r_puu"])
            self.assertNotEqual(shifted["l_puu"], base["l_puu"])
            expect_r = app._mm_to_puu_scaled(shifted["r_mm"], STEPS)
            expect_l = app._mm_to_puu_scaled(shifted["l_mm"], STEPS)
            self.assertEqual(shifted["r_puu"], expect_r)
            self.assertEqual(shifted["l_puu"], expect_l)
            self.assertEqual(
                shifted["r_puu"] - base["r_puu"],
                app._mm_to_puu_scaled(base["r_mm"] + delta, STEPS)
                - app._mm_to_puu_scaled(base["r_mm"], STEPS),
            )

    def test_puu_constant_across_simulated_lot(self):
        frozen = cfg(dual=0.5, comp_r=2.0, comp_l=1.8)
        for cycles in (100, 1000):
            seen = set()
            for _ in range(cycles):
                plan = app._plan_from_frozen(frozen, "LR")
                seen.add((plan["r_puu"], plan["l_puu"], plan["r_mm"], plan["l_mm"]))
            self.assertEqual(len(seen), 1)
            only = next(iter(seen))
            self.assertEqual(only[0], frozen["r_puu"])
            self.assertEqual(only[1], frozen["l_puu"])

    def test_single_side_keeps_compensated_position(self):
        frozen = cfg(dual=0.5, comp_r=0.0, comp_l=1.0)
        both = app._plan_from_frozen(frozen, "LR")
        only_l = app._plan_from_frozen(frozen, "L")
        only_r = app._plan_from_frozen(frozen, "R")
        self.assertEqual(only_l["first_mm"], both["l_mm"])
        self.assertEqual(only_l["first_puu"], both["l_puu"])
        self.assertEqual(only_r["first_mm"], both["r_mm"])
        self.assertEqual(only_r["first_puu"], both["r_puu"])
        self.assertFalse(only_l["sequential"])
        self.assertEqual(only_l["first_side"], "L")

    def test_invalid_compensation_is_rejected(self):
        for bad in ("abc", None, float("nan"), float("inf"), True):
            if bad is None:
                continue
            comps, err = app._validate_cut_comp_values(
                {
                    "cut_comp_dual_mm": bad,
                    "cut_comp_r_mm": 0.0,
                    "cut_comp_l_mm": 0.0,
                }
            )
            self.assertIsNone(comps)
            self.assertTrue(err)
        built, err = app._build_frozen_cut_cfg(LENGTH, "x", 0.0, 0.0, STEPS)
        self.assertIsNone(built)
        self.assertTrue(err)
        built, err = app._build_frozen_cut_cfg(LENGTH, 0.0, 0.0, 0.0, 0.0)
        self.assertIsNone(built)
        self.assertTrue(err)
        built, err = app._build_frozen_cut_cfg(-1.0, 0.0, 0.0, 0.0, STEPS)
        self.assertIsNone(built)
        self.assertTrue(err)

    def test_reply_correlation(self):
        good = {
            "op": "lmguide_move",
            "ok": True,
            "move_id": 7,
            "puu": -3000,
            "actual_puu": -3000,
        }
        self.assertTrue(app._lm_reply_matches(good, 7, -3000))
        self.assertFalse(app._lm_reply_matches(good, 8, -3000))
        self.assertFalse(app._lm_reply_matches(good, 7, -3010))
        late = dict(good, move_id=6)
        self.assertFalse(app._lm_reply_matches(late, 7, -3000))
        missing = {"op": "lmguide_move", "ok": True}
        self.assertFalse(app._lm_reply_matches(missing, 7, -3000))

    def test_confirmation_requires_matching_target(self):
        app._lm_confirm_invalidate()
        self.assertFalse(app._lm_cut_position_ready(-100))
        app._LM_CUT_CONFIRM.update(
            {"valid": True, "move_id": 3, "target_puu": -100, "actual_puu": -100}
        )
        self.assertTrue(app._lm_cut_position_ready(-100))
        self.assertFalse(app._lm_cut_position_ready(-101))
        app._lm_confirm_invalidate()
        self.assertFalse(app._lm_cut_position_ready(-100))

    def test_latch_rebuild_keeps_valid_cut_confirmation(self):
        app._LM_CUT_CONFIRM.update(
            {"valid": True, "move_id": 8, "target_puu": -3033, "actual_puu": -3033}
        )
        app._cycle_latch_reset()
        self.assertTrue(app._lm_cut_position_ready(-3033))
        app._cycle_latch_after_completed_index(4)
        self.assertTrue(app._lm_cut_position_ready(-3033))
        app._cycle_latch_mark_step_done(4)
        self.assertTrue(app._lm_cut_position_ready(-3033))
        app._cut_piece_reset()
        self.assertFalse(app._lm_cut_position_ready(-3033))
        app._LM_CUT_CONFIRM.update(
            {"valid": True, "move_id": 9, "target_puu": -3033, "actual_puu": -3033}
        )
        app._cut_paths_invalidate()
        self.assertFalse(app._lm_cut_position_ready(-3033))

    def test_cut_reply_rejects_other_position_and_out_of_tolerance(self):
        sent_ok = {
            "last_payload": {"op": "lmguide_move", "move_id": 4, "puu": -200},
            "replies": [
                '{"op":"lmguide_move","ok":true,"move_id":4,"puu":-200,"actual_puu":-200}'
            ],
        }
        ok, _msg = app._lm_cut_reply_confirmed(sent_ok, -200, STEPS)
        self.assertTrue(ok)

        sent_other = {
            "last_payload": {"op": "lmguide_move", "move_id": 5, "puu": -200},
            "replies": [
                '{"op":"lmguide_move","ok":true,"move_id":5,"puu":-240,"actual_puu":-240}'
            ],
        }
        ok, _msg = app._lm_cut_reply_confirmed(sent_other, -200, STEPS)
        self.assertFalse(ok)

        tol = app._lm_tol_puu(STEPS)
        sent_far = {
            "last_payload": {"op": "lmguide_move", "move_id": 6, "puu": -200},
            "replies": [
                '{"op":"lmguide_move","ok":true,"move_id":6,"puu":-200,"actual_puu":%d}'
                % (-200 - tol - 2)
            ],
        }
        ok, _msg = app._lm_cut_reply_confirmed(sent_far, -200, STEPS)
        self.assertFalse(ok)

        sent_late = {
            "last_payload": {"op": "lmguide_move", "move_id": 9, "puu": -200},
            "replies": [
                '{"op":"lmguide_move","ok":true,"move_id":8,"puu":-200,"actual_puu":-200}'
            ],
        }
        ok, _msg = app._lm_cut_reply_confirmed(sent_late, -200, STEPS)
        self.assertFalse(ok)

    def test_uncertain_cut_is_not_repeatable_state(self):
        app._cut_piece_reset()
        app._side_cut_mark("R", "uncertain")
        self.assertEqual(app._side_cut_state("R"), "uncertain")
        self.assertTrue(app._piece_has_cut_progress())
        app._side_cut_mark("R", "done")
        self.assertEqual(app._side_cut_state("R"), "done")
        app._cut_piece_reset()
        self.assertFalse(app._piece_has_cut_progress())

    def test_formula_matches_existing_convention(self):
        item = cfg(dual=0.5, comp_r=2.0, comp_l=1.8)
        base = abs(LENGTH) - 55.0
        self.assertAlmostEqual(item["base_mm"], base, places=6)
        self.assertAlmostEqual(item["r_mm"], app._snap_lm_mm(base + 0.5 + 2.0), places=6)
        self.assertAlmostEqual(item["l_mm"], app._snap_lm_mm(base + 0.5 + 1.8), places=6)
        self.assertEqual(item["steps_per_mm"], STEPS)
        self.assertTrue(math.isfinite(item["r_puu"]))


class CutPathPreloadTests(unittest.TestCase):
    def setUp(self):
        self._lot = dict(app._LOT)
        self._paths = dict(app._CUT_PATHS)
        self._piece = dict(app._CUT_PIECE)
        self._pending = app._CUT_PENDING
        self._orig_send = app._cycle_motion_send
        self._orig_write = app._prod_write
        self.calls = []
        app._prod_write = lambda *_a, **_k: None
        app._cut_paths_invalidate()
        app._cut_piece_reset()
        app._LOT["active"] = True
        app._LOT["length_mm"] = LENGTH
        app._LOT["cut_cfg"] = cfg(dual=0.5, comp_r=2.0, comp_l=1.8)

    def tearDown(self):
        app._cycle_motion_send = self._orig_send
        app._prod_write = self._orig_write
        app._LOT.clear()
        app._LOT.update(self._lot)
        app._CUT_PATHS.clear()
        app._CUT_PATHS.update(self._paths)
        app._CUT_PIECE.clear()
        app._CUT_PIECE.update(self._piece)
        app._CUT_PENDING = self._pending

    def _install(self, handler):
        def fake(payload, timeout_s=2.0, inject=None, on_line=None):
            self.calls.append(dict(payload))
            return handler(payload)

        app._cycle_motion_send = fake

    def _cfg_ok(self, payload, wrote=True):
        return {
            "sent": True,
            "last_payload": payload,
            "replies": [
                '{"op":"lmguide_cut_cfg","ok":true,"r_read":%d,"l_read":%d,"wrote":%s,"modbus_writes":%d}'
                % (
                    int(payload["r_puu"]),
                    int(payload["l_puu"]),
                    "true" if wrote else "false",
                    3 if wrote else 0,
                )
            ],
        }

    def test_initial_configuration_writes_both_paths(self):
        self._install(lambda payload: self._cfg_ok(payload))
        frozen = app._LOT["cut_cfg"]
        ok, err = app._ensure_cut_paths(frozen)
        self.assertTrue(ok, err)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0]["op"], "lmguide_cut_cfg")
        self.assertEqual(self.calls[0]["r_puu"], frozen["r_puu"])
        self.assertEqual(self.calls[0]["l_puu"], frozen["l_puu"])
        self.assertTrue(app._CUT_PATHS["valid"])
        self.assertEqual(app._cut_path_for_side("R"), 1)
        self.assertEqual(app._cut_path_for_side("L"), 3)

    def test_valid_paths_are_not_rewritten(self):
        self._install(lambda payload: self._cfg_ok(payload))
        frozen = app._LOT["cut_cfg"]
        self.assertTrue(app._ensure_cut_paths(frozen)[0])
        for _ in range(100):
            self.assertTrue(app._ensure_cut_paths(frozen)[0])
        self.assertEqual(len(self.calls), 1)
        for _ in range(1000):
            self.assertTrue(app._ensure_cut_paths(frozen)[0])
        self.assertEqual(len(self.calls), 1)

    def test_write_failure_does_not_mark_paths_ready(self):
        def fail(payload):
            return {
                "sent": True,
                "last_payload": payload,
                "replies": ['{"op":"lmguide_cut_cfg","ok":false,"r_read":0,"l_read":0}'],
            }

        self._install(fail)
        ok, err = app._ensure_cut_paths(app._LOT["cut_cfg"])
        self.assertFalse(ok)
        self.assertTrue(err)
        self.assertFalse(app._CUT_PATHS["valid"])

    def test_bad_readback_does_not_mark_paths_ready(self):
        def bad(payload):
            return {
                "sent": True,
                "last_payload": payload,
                "replies": [
                    '{"op":"lmguide_cut_cfg","ok":true,"r_read":1,"l_read":2,"wrote":true}'
                ],
            }

        self._install(bad)
        ok, _err = app._ensure_cut_paths(app._LOT["cut_cfg"])
        self.assertFalse(ok)
        self.assertFalse(app._CUT_PATHS["valid"])

    def test_cut_move_triggers_side_path(self):
        frozen = app._LOT["cut_cfg"]
        app._CUT_PATHS.update(
            {"valid": True, "r_puu": frozen["r_puu"], "l_puu": frozen["l_puu"]}
        )

        def move(payload):
            if payload.get("op") == "lmguide_cut_cfg":
                return self._cfg_ok(payload, wrote=False)
            return {
                "sent": True,
                "last_payload": payload,
                "replies": [
                    '{"op":"lmguide_move","ok":true,"move_id":%d,"puu":%d,"actual_puu":%d,"cut_path":%d,"modbus_writes":1}'
                    % (
                        int(payload["move_id"]),
                        int(payload["puu"]),
                        int(payload["puu"]),
                        int(payload.get("cut_path") or 0),
                    )
                ],
            }

        self._install(move)
        sent_r = app._cycle_move_lm_send(
            frozen["r_mm"], for_cut=True, puu=frozen["r_puu"], cut_side="R"
        )
        sent_l = app._cycle_move_lm_send(
            frozen["l_mm"], for_cut=True, puu=frozen["l_puu"], cut_side="L"
        )
        moves = [c for c in self.calls if c.get("op") == "lmguide_move"]
        self.assertEqual([m["cut_path"] for m in moves], [1, 3])
        self.assertEqual([m["puu"] for m in moves], [frozen["r_puu"], frozen["l_puu"]])
        self.assertFalse(any(c.get("op") == "lmguide_cut_cfg" for c in self.calls))
        ok, _msg = app._lm_cut_reply_confirmed(
            sent_r, frozen["r_puu"], float(frozen["steps_per_mm"])
        )
        self.assertTrue(ok)
        ok, _msg = app._lm_cut_reply_confirmed(
            sent_l, frozen["l_puu"], float(frozen["steps_per_mm"])
        )
        self.assertTrue(ok)

    def test_wrong_path_reply_is_rejected(self):
        frozen = app._LOT["cut_cfg"]
        sent = {
            "last_payload": {
                "op": "lmguide_move",
                "move_id": 4,
                "puu": frozen["r_puu"],
                "cut_path": 1,
            },
            "replies": [
                '{"op":"lmguide_move","ok":true,"move_id":4,"puu":%d,"actual_puu":%d,"cut_path":3}'
                % (frozen["r_puu"], frozen["r_puu"])
            ],
        }
        ok, _msg = app._lm_cut_reply_confirmed(
            sent, frozen["r_puu"], float(frozen["steps_per_mm"])
        )
        self.assertFalse(ok)

    def test_invalid_paths_reload_once_before_cut(self):
        frozen = app._LOT["cut_cfg"]
        app._CUT_PATHS.update(
            {"valid": True, "r_puu": frozen["r_puu"], "l_puu": frozen["l_puu"]}
        )
        state = {"moves": 0}

        def move(payload):
            if payload.get("op") == "lmguide_cut_cfg":
                return self._cfg_ok(payload)
            state["moves"] += 1
            if state["moves"] == 1:
                return {
                    "sent": True,
                    "last_payload": payload,
                    "replies": [
                        '{"op":"lmguide_move","ok":false,"move_id":%d,"puu":%d,"error":"cut_paths","cut_path":1}'
                        % (int(payload["move_id"]), int(payload["puu"]))
                    ],
                }
            return {
                "sent": True,
                "last_payload": payload,
                "replies": [
                    '{"op":"lmguide_move","ok":true,"move_id":%d,"puu":%d,"actual_puu":%d,"cut_path":1}'
                    % (int(payload["move_id"]), int(payload["puu"]), int(payload["puu"]))
                ],
            }

        self._install(move)
        sent = app._cycle_move_lm_send(
            frozen["r_mm"], for_cut=True, puu=frozen["r_puu"], cut_side="R"
        )
        ops = [c["op"] for c in self.calls]
        self.assertEqual(ops, ["lmguide_move", "lmguide_cut_cfg", "lmguide_move"])
        ok, _msg = app._lm_cut_reply_confirmed(
            sent, frozen["r_puu"], float(frozen["steps_per_mm"])
        )
        self.assertTrue(ok)

    def test_single_side_plans_keep_reserved_positions(self):
        frozen = cfg(dual=0.5, comp_r=0.2, comp_l=0.9)
        only_r = app._plan_from_frozen(frozen, "R")
        only_l = app._plan_from_frozen(frozen, "L")
        self.assertEqual(only_r["first_puu"], frozen["r_puu"])
        self.assertEqual(only_l["first_puu"], frozen["l_puu"])
        self.assertEqual(app._cut_path_for_side(only_r["first_side"]), 1)
        self.assertEqual(app._cut_path_for_side(only_l["first_side"]), 3)

    def test_resume_without_change_keeps_plan_until_paths_checked(self):
        frozen = app._LOT["cut_cfg"]
        before = (frozen["r_puu"], frozen["l_puu"])
        app._CUT_PENDING = None
        ok, err = app._apply_pending_cut_comp_on_resume()
        self.assertTrue(ok, err)
        self.assertEqual(
            (app._LOT["cut_cfg"]["r_puu"], app._LOT["cut_cfg"]["l_puu"]), before
        )

    def test_compensation_change_waits_if_piece_already_cut(self):
        app._side_cut_mark("R", "done")
        app._CUT_PENDING = {
            "cut_comp_dual_mm": 0.5,
            "cut_comp_r_mm": 2.4,
            "cut_comp_l_mm": 1.8,
        }
        old = app._LOT["cut_cfg"]["r_puu"]
        ok, err = app._apply_pending_cut_comp_on_resume()
        self.assertTrue(ok, err)
        self.assertTrue(app._CUT_PIECE.get("apply_after"))
        self.assertEqual(app._LOT["cut_cfg"]["r_puu"], old)
        app._apply_deferred_cut_comp()
        self.assertNotEqual(app._LOT["cut_cfg"]["r_puu"], old)
        self.assertFalse(app._CUT_PATHS["valid"])

    def test_compensation_change_before_cut_updates_plan(self):
        app._CUT_PENDING = {
            "cut_comp_dual_mm": 0.5,
            "cut_comp_r_mm": 2.4,
            "cut_comp_l_mm": 1.8,
        }
        old = app._LOT["cut_cfg"]["r_puu"]
        ok, err = app._apply_pending_cut_comp_on_resume()
        self.assertTrue(ok, err)
        self.assertNotEqual(app._LOT["cut_cfg"]["r_puu"], old)
        self.assertFalse(app._CUT_PATHS["valid"])

    def test_manual_cut_move_blocked_while_lot_active(self):
        tune = app._load_motion_tune()
        with self.assertRaises(ValueError):
            app._build_motion_lines("lmguide_move", tune, {"mm": 10, "for_cut": True})

    def test_manual_travel_move_stays_available(self):
        tune = app._load_motion_tune()
        _tune, lines = app._build_motion_lines(
            "lmguide_move", tune, {"mm": 10, "for_cut": False}
        )
        self.assertTrue(lines)
        self.assertIn("lmguide_move", lines[0])

    def test_physical_order_uses_smaller_displacement(self):
        plan = app._plan_from_frozen(cfg(comp_r=1.0, comp_l=0.2), "LR")
        self.assertLess(abs(plan["first_puu"]), abs(plan["second_puu"]))
        self.assertEqual(plan["first_side"], "L")

    def test_material_loss_does_not_change_side_positions(self):
        frozen = cfg(dual=0.5, comp_r=2.0, comp_l=1.8)
        both = app._plan_from_frozen(frozen, "LR")
        one = app._plan_from_frozen(frozen, "L")
        self.assertEqual(one["first_puu"], both["l_puu"])
        self.assertEqual(one["r_puu"], both["r_puu"])
        app._lm_confirm_invalidate()
        self.assertFalse(app._lm_cut_position_ready(both["l_puu"]))


if __name__ == "__main__":
    unittest.main()
