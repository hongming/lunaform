import unittest

from dem_cropper.themes import THEMES


def contrast_ratio(first: str, second: str) -> float:
    def luminance(color: str) -> float:
        channels = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
        linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
    bright, dark = sorted((luminance(first), luminance(second)), reverse=True)
    return (bright + 0.05) / (dark + 0.05)


class LunarThemeTests(unittest.TestCase):
    def test_primary_button_text_meets_wcag_in_both_appearances(self):
        palette = THEMES["Lunar"]
        for index in (0, 1):
            self.assertGreaterEqual(
                contrast_ratio(palette["primary"][index], palette["primary_text"][index]),
                4.5,
            )

    def test_danger_is_not_reused_as_primary(self):
        palette = THEMES["Lunar"]
        self.assertNotEqual(palette["primary"], palette["danger"])


if __name__ == "__main__":
    unittest.main()
