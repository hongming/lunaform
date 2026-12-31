import tempfile
import unittest
from pathlib import Path

from dem_cropper.i18n import tr
from dem_cropper.preferences import DEFAULTS, load_preferences, save_preferences


class I18nTests(unittest.TestCase):
    def test_chinese_is_default_and_switch_labels_are_always_bilingual(self):
        self.assertEqual(DEFAULTS["language"], "zh")
        self.assertEqual(tr("zh", "app_name"), "月面模型")
        self.assertEqual(tr("en", "app_name"), "LunarForm")
        self.assertEqual(tr("zh", "chinese"), "中文")
        self.assertEqual(tr("en", "chinese"), "中文")
        self.assertEqual(tr("zh", "english"), "English")

    def test_progress_and_export_prompt_are_bilingual(self):
        self.assertIn("已导出并验证", tr("zh", "export_complete_prompt"))
        self.assertEqual(tr("zh", "preparing_terrain"), "正在准备地形")
        self.assertEqual(tr("zh", "validating_stl"), "正在验证 STL")
        self.assertEqual(tr("en", "validating_stl"), "Validating STL")
        self.assertEqual(tr("zh", "quality_balanced"), "平衡")
        self.assertEqual(tr("zh", "quality_fine"), "精细")
        self.assertEqual(tr("zh", "home"), "返回月球")
        self.assertEqual(tr("en", "home"), "Back to the Moon")
        self.assertIn("已存在", tr("zh", "replace_prompt"))
        self.assertEqual(tr("zh", "watertight"), "水密性")

    def test_language_preference_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "preferences.json"
            save_preferences({**DEFAULTS, "language": "en"}, path)
            self.assertEqual(load_preferences(path)["language"], "en")

    def test_bambu_action_is_print_focused(self):
        self.assertEqual(tr("zh", "save_open_bambu"), "在拓竹 Bambu Studio 中打印")
        self.assertEqual(tr("en", "save_open_bambu"), "Print in Bambu Studio")

    def test_about_contains_developer_and_testing_notice(self):
        for language in ("zh", "en"):
            self.assertIn("hongming@gmail.com", tr(language, "developer"))
            self.assertIn("hongming@gmail.com", tr(language, "copyright"))
            self.assertTrue(tr(language, "test_notice"))
            self.assertTrue(tr(language, "about_description"))
        self.assertEqual(tr("zh", "about_description"), "把真实的月球地形数据，变成可以拿在手中的模型")
        self.assertEqual(tr("en", "about_description"), "Turn real lunar terrain data into 3D-printable models")
        self.assertEqual(tr("zh", "development_build"), "开发版本")
        self.assertIn("Chu Hongming", tr("en", "developer"))
        self.assertEqual(tr("zh", "show_welcome_launch"), "启动时显示此欢迎页")
        self.assertEqual(tr("en", "show_welcome_again"), "Show Welcome Window…")


if __name__ == "__main__":
    unittest.main()
