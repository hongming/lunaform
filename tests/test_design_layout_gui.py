"""Native layout regression checks. Run with RUN_GUI_TESTS=1 on a desktop."""

import os
from pathlib import Path
import tkinter as tk
import unittest
from unittest.mock import patch


@unittest.skipUnless(os.environ.get("RUN_GUI_TESTS") == "1", "requires a desktop session")
class DesignLayoutTests(unittest.TestCase):
    @staticmethod
    def settle(app):
        # CTkTabview completes page changes after 100 ms.
        settled = tk.BooleanVar(master=app)
        app.after(150, lambda: settled.set(True))
        app.wait_variable(settled)
        app.update()

    def test_back_navigation_keeps_actions_visible_with_long_results(self):
        from dem_cropper.app import LunarDemCropperApp
        from dem_cropper.preferences import DEFAULTS

        for language in ("zh", "en"):
            with patch("dem_cropper.app.load_preferences", return_value={
                **DEFAULTS, "language": language, "show_welcome": False,
            }):
                app = LunarDemCropperApp(initial_source=Path("/nonexistent-layout-test.tif"))
            try:
                app.minsize(1, 1)
                self.settle(app)
                tab = app.stl_tab
                # Include the extra Logo controls visible in the reported case.
                tab.logo_position_area.grid()
                tab.status.configure(text="生成完成：/private/var/folders/" + "long-path/" * 30 + "月面模型.stl\n" + "验证：通过\n" * 12)
                for width, height in ((1450, 958), (1392, 778), (1232, 678), (1000, 650), (976, 578)):
                    with self.subTest(language=language, size=(width, height)):
                        app.geometry(f"{width}x{height}")
                        app._show_step(2)
                        self.settle(app)
                        app._go_back()
                        self.settle(app)
                        self.assertEqual(app.current_step, 1)
                        for button in (tab.preview_button, tab.review_button, app.back_button):
                            self.assertTrue(button.winfo_viewable(), button.cget("text"))
                            self.assertGreaterEqual(button.winfo_rooty(), app.winfo_rooty())
                            self.assertLessEqual(
                                button.winfo_rooty() + button.winfo_height(),
                                app.winfo_rooty() + app.winfo_height(),
                            )
                            self.assertLessEqual(
                                button.winfo_rootx() + button.winfo_width(),
                                app.winfo_rootx() + app.winfo_width(),
                            )
                        viewport = tab.preview_canvas.master
                        self.assertLessEqual(tab.preview_canvas.winfo_height(), viewport.winfo_height())
                        self.assertLessEqual(tab.preview_canvas.winfo_width(), viewport.winfo_width())
                        scroll = tab.parameter_panel._parent_canvas
                        self.assertLess(scroll.yview()[1] - scroll.yview()[0], 1)
                        scroll.yview_moveto(1)
                        app.update()
                        self.assertAlmostEqual(scroll.yview()[1], 1, places=2)
            finally:
                app.destroy()


if __name__ == "__main__":
    unittest.main()
