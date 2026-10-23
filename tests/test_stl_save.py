import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dem_cropper.app import LunarDemCropperApp


class StlSaveTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name).resolve()
        self.source = root / "generated" / "terrain.stl"
        self.source.parent.mkdir()
        self.source.write_bytes(b"terrain mesh")
        self.target = root / "saved" / "moon.stl"
        self.target.parent.mkdir()
        self.app = SimpleNamespace(
            language="zh",
            stl_tab=SimpleNamespace(
                generated_stl=self.source, preferences={}, _save_preferences=Mock(),
            ),
        )
        self.dialog = self.start_patch("filedialog.asksaveasfilename", return_value=str(self.target))
        self.confirm = self.start_patch("messagebox.askyesno", return_value=False)
        self.error = self.start_patch("messagebox.showerror")
        self.find_bambu = self.start_patch("find_bambu_studio")
        self.launch = self.start_patch("subprocess.Popen")
        self.reveal = self.start_patch("subprocess.run")

    def start_patch(self, name, **kwargs):
        patcher = patch(f"dem_cropper.app.{name}", **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_save_single_stl_without_opening_another_app(self):
        LunarDemCropperApp._save_generated_stl(self.app)
        self.assertEqual(self.target.read_bytes(), self.source.read_bytes())
        self.app.stl_tab._save_preferences.assert_called_once_with(last_output_dir=str(self.target.parent))
        self.find_bambu.assert_not_called()
        self.launch.assert_not_called()
        self.reveal.assert_not_called()
        self.error.assert_not_called()

    def test_save_modular_model_copies_both_parts_using_chosen_name(self):
        insert = self.source.with_name("terrain_logo_insert.stl")
        insert.write_bytes(b"badge mesh")
        self.source.with_suffix(".json").write_text('{"validated": true}')
        LunarDemCropperApp._save_generated_stl(self.app)
        saved_insert = self.target.with_name("moon_logo_insert.stl")
        self.assertEqual(self.target.read_bytes(), b"terrain mesh")
        self.assertEqual(saved_insert.read_bytes(), b"badge mesh")
        self.assertEqual(self.target.with_suffix(".json").read_text(), '{"validated": true}')
        message = self.confirm.call_args.args[1]
        self.assertIn(str(self.target), message)
        self.assertIn(str(saved_insert), message)
        self.launch.assert_not_called()
        self.error.assert_not_called()

    def test_cancel_does_not_save_or_open_anything(self):
        self.dialog.return_value = ""
        LunarDemCropperApp._save_generated_stl(self.app)
        self.assertFalse(self.target.exists())
        self.app.stl_tab._save_preferences.assert_not_called()
        self.confirm.assert_not_called()
        self.launch.assert_not_called()

    def test_bambu_action_still_opens_both_saved_parts(self):
        self.source.with_name("terrain_logo_insert.stl").write_bytes(b"badge mesh")
        self.find_bambu.return_value = Path("/Applications/BambuStudio.app")
        LunarDemCropperApp._save_generated_stl(self.app, open_bambu=True)
        self.launch.assert_called_once_with([
            "open", "-a", "/Applications/BambuStudio.app", str(self.target),
            str(self.target.with_name("moon_logo_insert.stl")),
        ])
        self.confirm.assert_not_called()


if __name__ == "__main__":
    unittest.main()
