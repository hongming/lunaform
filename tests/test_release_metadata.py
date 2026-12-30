import unittest
from pathlib import Path

from dem_cropper.about import resource_path
from dem_cropper.version import APP_VERSION, BUILD_NUMBER


class ReleaseMetadataTests(unittest.TestCase):
    def test_version_and_notices_exist(self):
        self.assertEqual(APP_VERSION, "3.0.0 Preview 30")
        self.assertEqual(BUILD_NUMBER, "46")
        self.assertTrue(Path("assets/LunarDEMCropper.icns").is_file())
        self.assertTrue(resource_path("THIRD_PARTY_NOTICES.md").is_file())

    def test_release_script_requires_credentials(self):
        text = Path("release_macos.sh").read_text()
        self.assertIn("DEVELOPER_ID_APPLICATION", text)
        self.assertIn("notarytool submit", text)
        self.assertIn("stapler staple", text)


if __name__ == "__main__":
    unittest.main()
