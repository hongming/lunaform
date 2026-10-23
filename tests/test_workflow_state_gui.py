"""Cross-page lifecycle regressions; RUN_GUI_TESTS=1 requires a desktop."""
import os
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock, patch
from dem_cropper.app import LunarDemCropperApp
from dem_cropper.preferences import DEFAULTS

@unittest.skipUnless(os.environ.get('RUN_GUI_TESTS') == '1', 'requires a desktop')
class WorkflowStateTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.dem = self.root / 'terrain.tif'
        import numpy as np
        import rasterio
        from rasterio.transform import from_origin
        with rasterio.open(self.dem, 'w', driver='GTiff', width=8, height=8, count=1,
                dtype='int16', transform=from_origin(-400,400,100,100),
                crs='+proj=stere +lat_0=0 +lon_0=0 +R=1737400 +units=m') as dst:
            dst.write(np.arange(64,dtype='int16').reshape(8,8),1)
        self.patches = [
            patch('dem_cropper.app.load_preferences', return_value={**DEFAULTS, 'show_welcome':False}),
            patch('dem_cropper.stl_tab.load_preferences', return_value=dict(DEFAULTS)),
            patch('dem_cropper.stl_tab.save_preferences'),
            patch('dem_cropper.stl_tab.threading.Thread'),
            patch('dem_cropper.stl_tab.subprocess.Popen'),
        ]
        self.mocks = [p.start() for p in self.patches]
        self.process = self.mocks[-1].return_value
        self.process.poll.return_value = None
        self.app = LunarDemCropperApp(initial_source=self.root / 'missing.tif')
        self.app.update()
        self.tab = self.app.stl_tab
        self.tab.input_dem = self.dem
        self.tab.before_generate = Mock(return_value=True)
        self.app.stl_viewer.load = Mock()
        self.app._show_step(2)
        self.app.update()

    def tearDown(self):
        self.app.destroy()
        for p in reversed(self.patches): p.stop()

    def start(self):
        self.tab.generate_stl()
        self.assertTrue(self.tab.is_generating)
        return self.tab._generation_id

    def deliver(self, kind, payload, task_id=None):
        self.tab._messages.put((kind, (task_id or self.tab._generation_id, payload)))
        self.tab._drain_messages()

    def old_result(self):
        path = self.root / 'old.stl'
        path.write_bytes(b'old')
        self.tab.generated_stl = path
        self.tab.result_job = self.tab.current_job(path)
        return path

    def test_busy_cannot_restart_or_leave_generation(self):
        self.start()
        self.app._go_back(); self.app._show_step(1); self.app._refresh_review()
        self.tab.generate_stl()
        self.assertEqual(self.app.current_step, 2)
        self.assertEqual(self.app.review_generate.cget('state'), 'disabled')
        self.assertTrue(self.app.review_cancel.winfo_manager())
        self.mocks[-1].assert_called_once()
        self.assertEqual(self.tab.size_entry.cget('state'), 'disabled')

    def test_abnormal_exit_restores_retry_and_preserves_result(self):
        old = self.old_result(); self.start(); self.deliver('stl_exit', 7)
        self.assertEqual(self.tab.generation_state, 'failed')
        self.assertIn('7', self.app.review_log.cget('text'))
        self.assertEqual(self.app.review_generate.cget('state'), 'normal')
        self.assertEqual(self.tab.generated_stl, old)

    def test_cancel_waits_for_exit_and_is_not_failure(self):
        task = self.start(); self.tab.cancel_generation(); self.tab.generate_stl()
        self.assertEqual(self.tab.generation_state, 'cancelling')
        self.process.terminate.assert_called_once(); self.mocks[-1].assert_called_once()
        self.deliver('stl_exit', -15, task)
        self.assertEqual(self.tab.generation_state, 'cancelled')
        self.assertIn('取消', self.app.review_log.cget('text'))
        self.assertEqual(self.app.review_generate.cget('state'), 'normal')

    def test_publish_only_after_success_and_ignore_old_messages(self):
        old = self.old_result(); task = self.start()
        output = Path(self.tab._active_job.output_stl); output.write_bytes(b'new mesh')
        self.deliver('stl', {'type':'result', 'output':str(output)})
        self.assertEqual(self.tab.generated_stl, old)
        self.deliver('stl_exit', 0, 'obsolete-task'); self.assertTrue(self.tab.is_generating)
        self.deliver('stl_exit', 0, task)
        self.assertEqual(self.tab.generated_stl, output.resolve())
        self.assertTrue(self.tab.result_is_current)
        self.assertTrue(self.tab.has_unsaved_result)
        self.assertEqual(self.app.current_step, 3)

    def test_zero_exit_without_result_is_failure(self):
        self.start(); self.deliver('stl_exit', 0)
        self.assertEqual(self.tab.generation_state, 'failed')
        self.assertEqual(self.app.review_generate.cget('state'), 'normal')

    def test_launch_failure_unlocks_controls(self):
        self.mocks[-1].side_effect = OSError('launch failed'); self.tab.generate_stl()
        self.assertFalse(self.tab.is_generating)
        self.assertEqual(self.tab.size_entry.cget('state'), 'normal')
        self.assertIn('launch failed', self.app.review_log.cget('text'))

    def test_preview_preserves_result_and_edits_mark_it_stale(self):
        old = self.old_result(); self.tab.apply_preview()
        self.assertEqual(self.tab.generated_stl, old); self.assertTrue(self.tab.result_is_current)
        self.tab._set_entry(self.tab.size_entry, '150'); self.tab.apply_preview()
        self.assertEqual(self.tab.generated_stl, old); self.assertFalse(self.tab.result_is_current)
        self.assertIn('上次', self.app.result_notice.cget('text'))

    def test_invalid_input_blocks_generation_with_inline_error(self):
        for value in ('-10', 'nan', 'inf', 'hello'):
            with self.subTest(value=value):
                self.tab._set_entry(self.tab.size_entry, value)
                self.app._refresh_review(); self.tab.generate_stl()
                self.assertEqual(self.app.review_generate.cget('state'), 'disabled')
                self.assertTrue(self.tab.size_entry._error_label.cget('text'))
                self.mocks[-1].assert_not_called()

    def test_old_preview_cannot_replace_invalid_new_input(self):
        self.tab._preview_request = 1; self.tab._set_entry(self.tab.size_entry, '-1'); self.tab.apply_preview()
        self.tab._messages.put(('preview', (1, Path('/old'), Path('/old')))); self.tab._drain_messages()
        self.assertFalse(hasattr(self.tab, 'combined_preview'))

    def test_close_respects_unsaved_save_dialog_cancellation(self):
        self.old_result()
        with patch('dem_cropper.app.messagebox.askyesnocancel', return_value=True), patch.object(self.app, '_save_generated_stl', return_value=False), patch.object(self.app, 'destroy') as destroy:
            self.app._on_close(); destroy.assert_not_called()

    def test_close_busy_can_be_declined(self):
        self.start()
        with patch('dem_cropper.app.messagebox.askyesno', return_value=False), patch.object(self.app, 'destroy') as destroy:
            self.app._on_close(); destroy.assert_not_called(); self.process.terminate.assert_not_called()

    def test_return_to_same_result_keeps_viewer(self):
        self.old_result(); self.app._show_step(3); self.app._show_step(2); self.app._show_step(3)
        self.app.stl_viewer.load.assert_called_once()

    def test_small_window_keeps_crop_actions_and_long_review_accessible(self):
        self.app.minsize(1,1); self.app.geometry('976x578')
        for label in (self.app.pixel_value, self.app.bounds_value, self.app.size_value, self.app.output_value):
            label.configure(text='123456.00 × 123456.00\n123456.00 × 123456.00')
        self.app.crop_details.grid(); self.app._show_step(0); self.app.update()
        self.assert_inside(self.app.export_button)
        self.app.review_log.configure(text='long-result\n'*80)
        self.app._show_step(2); self.app.update()
        self.assert_inside(self.app.review_generate); self.assert_inside(self.app.back_button)

    def assert_inside(self, widget):
        self.assertTrue(widget.winfo_viewable())
        self.assertLessEqual(widget.winfo_rooty()+widget.winfo_height(), self.app.winfo_rooty()+self.app.winfo_height())
        self.assertLessEqual(widget.winfo_rootx()+widget.winfo_width(), self.app.winfo_rootx()+self.app.winfo_width())

    def test_rapid_navigation_does_not_hide_current_page(self):
        for step in (1, 2, 0, 2, 1): self.app._show_step(step)
        settled=tk.BooleanVar(self.app)
        self.app.after(150, lambda: settled.set(True)); self.app.wait_variable(settled)
        self.assertTrue(self.tab.review_button.winfo_viewable())
