import unittest

from dem_cropper.workflow import show_global_progress, step_states


class WorkflowPresentationTests(unittest.TestCase):
    def test_first_step_states(self):
        self.assertEqual(step_states(0), ("current", "upcoming", "upcoming", "upcoming"))

    def test_middle_step_marks_previous_complete(self):
        self.assertEqual(step_states(1), ("completed", "current", "upcoming", "upcoming"))

    def test_final_step_marks_previous_complete(self):
        self.assertEqual(step_states(2), ("completed", "completed", "current", "upcoming"))

    def test_preview_step_marks_generation_complete(self):
        self.assertEqual(step_states(3), ("completed", "completed", "completed", "current"))

    def test_invalid_step_is_rejected(self):
        with self.assertRaises(ValueError):
            step_states(4)

    def test_global_progress_only_appears_for_active_crop_task(self):
        self.assertTrue(show_global_progress(0, True))
        self.assertFalse(show_global_progress(0, False))
        self.assertFalse(show_global_progress(1, True))
        self.assertFalse(show_global_progress(2, True))


if __name__ == "__main__":
    unittest.main()
