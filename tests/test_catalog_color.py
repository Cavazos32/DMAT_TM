"""The catalog color is presentation-only and optional for a future API."""
import re
import unittest
import app as hmi


class CatalogColorTests(unittest.TestCase):
    def test_get_modelos_exposes_ten_demo_colors(self):
        response = hmi.app.test_client().get("/api/modelos")
        self.assertEqual(response.status_code, 200)
        records = response.json["modelos"]
        self.assertEqual(len(records), 181)
        colors = {r["color"] for r in records}
        self.assertEqual(len(colors), 10)
        self.assertTrue(all(isinstance(c, str) and re.fullmatch(r"#[0-9A-F]{6}", c) for c in colors))

    def test_legacy_and_malformed_color_use_visual_default(self):
        record = {"item": "TEST", "desc": "WIP", "longitud": 410}
        self.assertEqual(hmi._normalize_modelo_entry(record), {
            "modelo": "TEST", "desc": "WIP", "longitud_mm": 410.0, "color": None
        })
        self.assertIsNone(hmi._normalize_modelo_entry({**record, "color": "red"})["color"])
        self.assertEqual(hmi._normalize_modelo_entry({**record, "color": " #aabbcc "})["color"], "#AABBCC")


if __name__ == "__main__":
    unittest.main()
