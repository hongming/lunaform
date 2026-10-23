import unittest

from dem_cropper.window_layout import safe_window_geometry


class WindowLayoutTests(unittest.TestCase):
    def test_large_screen_uses_preferred_size_and_dock_clearance(self):
        width, height, x, y = safe_window_geometry(1920, 1080)
        self.assertEqual((width, height), (1450, 958))
        self.assertEqual(y, 32)
        self.assertGreaterEqual(1080 - (y + height), 90)
        self.assertEqual(x, 235)

    def test_laptop_screen_shrinks_window_above_dock(self):
        width, height, x, y = safe_window_geometry(1440, 900)
        self.assertEqual(width, 1392)
        self.assertEqual(height, 778)
        self.assertGreaterEqual(900 - (y + height), 90)

    def test_small_screen_never_extends_below_safe_area(self):
        width, height, _x, y = safe_window_geometry(1024, 700)
        self.assertEqual(width, 976)
        self.assertEqual(height, 578)
        self.assertLessEqual(y + height, 700 - 90)


if __name__ == "__main__":
    unittest.main()
