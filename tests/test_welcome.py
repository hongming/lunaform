import unittest

from dem_cropper.i18n import tr
from dem_cropper.welcome import DEM_PRODUCT_URL


class WelcomeWindowTests(unittest.TestCase):
    def test_recommended_dem_uses_official_usgs_product_page(self):
        self.assertEqual(DEM_PRODUCT_URL, "https://astrogeology.usgs.gov/search/map/moon_lro_lola_dem_118m")

    def test_primary_and_secondary_actions_are_explicit(self):
        self.assertEqual(tr("zh", "open_dem_welcome"), "打开 DEM 开始")
        self.assertEqual(tr("zh", "start_using"), "进入主界面")
        self.assertEqual(tr("en", "open_dem_welcome"), "Open DEM to Start")

    def test_vertical_flow_copy_does_not_repeat_step_numbers(self):
        for language in ("zh", "en"):
            for index in range(1, 5):
                self.assertFalse(tr(language, f"welcome_step_{index}").startswith(str(index)))


if __name__ == "__main__":
    unittest.main()
