"""Recovery element and confirmed material are distinct from unknown readings."""
import unittest
from unittest.mock import patch

import app as hmi


class MaterialSelectorTests(unittest.TestCase):
    @staticmethod
    def reading(r, l):
        return {"enc_R": {"material": r}, "enc_L": {"material": l}}

    def test_unknown_is_not_reported_as_no_material(self):
        for response in (None, self.reading(True, None), self.reading(True, 1)):
            with self.subTest(response=response), patch.object(hmi, "_motion_status_get", return_value=response):
                ok, message = hmi._material_sides_validate_want("LR")
                self.assertFalse(ok)
                self.assertIn("Sin lectura actual", message)
        with patch.object(hmi, "_motion_status_get", return_value=self.reading(True, False)):
            self.assertEqual(hmi._material_sides_validate_want("LR"), (False, "Falta material en el lado izquierdo (L)."))

    def test_selection_is_preserved_until_live_retry_succeeds(self):
        rec = {"active": True, "kind": "material", "step": "seleccionar", "selected_sides": "LR"}
        with patch.object(hmi, "_recovery_get", return_value=rec), patch.object(
            hmi, "_recovery_set"
        ) as set_rec, patch.object(
            hmi, "_motion_status_get", side_effect=[self.reading(True, None), self.reading(True, True)]
        ):
            self.assertFalse(hmi._recovery_material_select_sides({"sides": "LR"})[0])
            set_rec.assert_not_called()
            self.assertTrue(hmi._recovery_material_select_sides({"sides": "LR"})[0])
            self.assertEqual(set_rec.call_args.kwargs["selected_sides"], "LR")

    def test_malformed_selection_does_not_default_to_a_side(self):
        with patch.object(hmi, "_recovery_get", return_value={
            "active": True, "kind": "material", "step": "seleccionar", "selected_sides": "LR",
        }), patch.object(hmi, "_motion_status_get") as sensor:
            self.assertFalse(hmi._recovery_material_select_sides({"sides": "invalid"})[0])
            sensor.assert_not_called()


if __name__ == "__main__":
    unittest.main()
