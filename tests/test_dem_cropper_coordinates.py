import unittest

from dem_cropper.coordinates import (
    ImageSelection,
    Viewport,
    move_selection,
    resize_selection,
    constrain_real_square,
    selection_from_screen,
    selection_to_source_window,
)


class ViewportTests(unittest.TestCase):
    def test_fit_centers_image(self):
        view = Viewport.fitted(3600, 1800, 1000, 700)
        self.assertAlmostEqual(view.scale, 1000 / 3600)
        self.assertAlmostEqual(view.offset_x, 0.0)
        self.assertAlmostEqual(view.offset_y, 100.0)

    def test_screen_image_round_trip(self):
        view = Viewport.fitted(3600, 1800, 1200, 700)
        for point in [(0, 0), (1800, 900), (3599.25, 1700.5)]:
            screen = view.image_to_screen(*point)
            restored = view.screen_to_image(*screen)
            self.assertAlmostEqual(restored[0], point[0])
            self.assertAlmostEqual(restored[1], point[1])

    def test_zoom_keeps_pointer_anchor_stable(self):
        view = Viewport.fitted(3600, 1800, 1200, 700)
        anchor_before = view.screen_to_image(320, 240)
        zoomed = view.zoom_at(320, 240, 2.0)
        anchor_after = zoomed.screen_to_image(320, 240)
        self.assertAlmostEqual(anchor_before[0], anchor_after[0])
        self.assertAlmostEqual(anchor_before[1], anchor_after[1])

    def test_pan_is_constrained_to_image_edges(self):
        view = Viewport.fitted(3600, 1800, 1200, 700).zoom_at(600, 350, 2)
        far = view.pan(100000, 100000)
        self.assertLessEqual(far.offset_x, 0)
        self.assertLessEqual(far.offset_y, 0)
        opposite = view.pan(-100000, -100000)
        self.assertGreaterEqual(
            opposite.offset_x,
            opposite.canvas_width - opposite.image_width * opposite.scale,
        )


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.view = Viewport.fitted(3600, 1800, 1200, 600)

    def test_reverse_drag_gives_normalized_rectangle(self):
        selection = selection_from_screen(self.view, 900, 500, 300, 100)
        self.assertIsNotNone(selection)
        self.assertLess(selection.left, selection.right)
        self.assertLess(selection.top, selection.bottom)

    def test_square_constraint_uses_shorter_drag_axis(self):
        selection = selection_from_screen(
            self.view, 300, 100, 900, 400, square=True
        )
        self.assertIsNotNone(selection)
        self.assertAlmostEqual(selection.width, selection.height)

    def test_selection_is_clamped_to_image(self):
        selection = selection_from_screen(self.view, -500, -500, 3000, 2000)
        self.assertEqual(selection, ImageSelection(0, 0, 3600, 1800))

    def test_preview_selection_maps_outward_to_source_pixels(self):
        selection = ImageSelection(10.2, 20.4, 100.1, 200.01)
        window = selection_to_source_window(
            selection,
            preview_width=3600,
            preview_height=1800,
            source_width=92160,
            source_height=46080,
        )
        self.assertEqual(window.col_off, 261)
        self.assertEqual(window.row_off, 522)
        self.assertEqual(window.width, 2302)
        self.assertEqual(window.height, 4599)

    def test_mapping_is_independent_of_viewport_zoom_and_pan(self):
        original = selection_from_screen(self.view, 100, 80, 500, 300)
        zoomed = self.view.zoom_at(600, 300, 3).pan(-50, 20)
        start = zoomed.image_to_screen(original.left, original.top)
        end = zoomed.image_to_screen(original.right, original.bottom)
        recreated = selection_from_screen(zoomed, *start, *end)
        self.assertEqual(original, recreated)

    def test_move_preserves_size_and_stops_at_boundary(self):
        original = ImageSelection(100, 200, 500, 700)
        moved = move_selection(original, -1000, 5000, 3600, 1800)
        self.assertEqual(moved, ImageSelection(0, 1300, 400, 1800))
        self.assertEqual((moved.width, moved.height), (400, 500))

    def test_corner_resize_changes_both_axes(self):
        original = ImageSelection(100, 200, 500, 700)
        resized = resize_selection(original, "se", 800, 1000, 3600, 1800)
        self.assertEqual(resized, ImageSelection(100, 200, 800, 1000))

    def test_edge_resize_changes_one_axis(self):
        original = ImageSelection(100, 200, 500, 700)
        resized = resize_selection(original, "e", 900, 50, 3600, 1800)
        self.assertEqual(resized, ImageSelection(100, 200, 900, 700))

    def test_square_corner_resize_respects_image_boundary(self):
        original = ImageSelection(100, 100, 400, 400)
        resized = resize_selection(
            original, "nw", -100, -500, 3600, 1800, square=True
        )
        self.assertEqual(resized, ImageSelection(0, 0, 400, 400))

    def test_resize_enforces_minimum_size(self):
        original = ImageSelection(100, 200, 500, 700)
        resized = resize_selection(
            original, "w", 600, 0, 3600, 1800, minimum_size=2
        )
        self.assertEqual(resized.left, 498)

    def test_real_square_is_wider_at_sixty_degrees(self):
        selection = ImageSelection(1500, 200, 2100, 400)
        corrected = constrain_real_square(selection, 3600, 1800)
        self.assertAlmostEqual(corrected.height, 200)
        self.assertAlmostEqual(corrected.width, 400, places=5)


if __name__ == "__main__":
    unittest.main()
