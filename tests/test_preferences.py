import tempfile
import unittest
from pathlib import Path

from dem_cropper.preferences import DEFAULTS, load_preferences, save_preferences


class PreferenceTests(unittest.TestCase):
    def test_round_trip_and_unknown_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "preferences.json"
            save_preferences({**DEFAULTS, "model_size_mm": 175, "unknown": True}, path)
            loaded = load_preferences(path)
            self.assertEqual(loaded["model_size_mm"], 175)
            self.assertNotIn("unknown", loaded)

    def test_invalid_file_falls_back_to_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "preferences.json"
            path.write_text("not json")
            self.assertEqual(load_preferences(path), DEFAULTS)

    def test_welcome_is_enabled_by_default_and_persists(self):
        self.assertTrue(DEFAULTS["show_welcome"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "preferences.json"
            save_preferences({**DEFAULTS, "show_welcome": False}, path)
            self.assertFalse(load_preferences(path)["show_welcome"])


if __name__ == "__main__":
    unittest.main()
