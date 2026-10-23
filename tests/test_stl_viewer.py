import unittest

import numpy as np
import trimesh

from dem_cropper.stl_viewer import CAMERA_DISTANCE, display_faces, project_vertices, render_mesh_image


class StlViewerTests(unittest.TestCase):
    def test_perspective_makes_near_equal_length_edges_larger(self):
        vertices = np.array([
            [[-0.5, 0, 0.5], [0.5, 0, 0.5]],
            [[-0.5, 0, -0.5], [0.5, 0, -0.5]],
        ])
        pixels = project_vertices(vertices, 800, 600, 0.8, 0, 0)
        lengths = pixels[:, 1, 0] - pixels[:, 0, 0]
        self.assertGreater(lengths[0], lengths[1])
        self.assertAlmostEqual(
            lengths[0] / lengths[1],
            (CAMERA_DISTANCE + 0.5) / (CAMERA_DISTANCE - 0.5),
        )

    def test_tilted_square_has_wider_near_edge(self):
        # Negative pitch places the lower edge closer to the camera.
        vertices = np.array([
            [[-0.5, -0.5, 0], [0.5, -0.5, 0]],
            [[-0.5, 0.5, 0], [0.5, 0.5, 0]],
        ])
        angle = np.radians(-55)
        rx = np.array([[1, 0, 0], [0, np.cos(angle), -np.sin(angle)],
                       [0, np.sin(angle), np.cos(angle)]])
        pixels = project_vertices(vertices @ rx.T, 800, 600, 0.84, 0, 0)
        self.assertGreater(np.ptp(pixels[0, :, 0]), np.ptp(pixels[1, :, 0]))

    def test_pan_translates_perspective_without_changing_size(self):
        vertices = np.array([[-0.4, 0.2, 0.5], [0.4, -0.2, -0.5]])
        base = project_vertices(vertices, 800, 600, 0.84, 0, 0)
        moved = project_vertices(vertices, 800, 600, 0.84, 30, -20)
        np.testing.assert_allclose(moved - base, [[30, -20], [30, -20]])

    def test_small_mesh_keeps_all_faces(self):
        mesh = trimesh.creation.box()
        self.assertEqual(len(display_faces(mesh)), len(mesh.faces))

    def test_large_mesh_is_simplified_for_display_only(self):
        mesh = trimesh.creation.icosphere(subdivisions=4)
        sampled = display_faces(mesh, limit=500)
        self.assertEqual(sampled.shape[1:], (3, 3))
        self.assertLessEqual(len(sampled), 500)
        self.assertGreater(len(mesh.faces), len(sampled))

    def test_simplified_mesh_has_shared_vertices_instead_of_isolated_faces(self):
        mesh = trimesh.creation.icosphere(subdivisions=4)
        triangles = display_faces(mesh, limit=700)
        unique = len({tuple(point.round(6)) for point in triangles.reshape(-1, 3)})
        self.assertLess(unique, len(triangles) * 2)

    def test_full_renderer_returns_requested_image_without_tk(self):
        triangles = np.asarray(trimesh.creation.box().triangles, dtype=np.float32)
        image = render_mesh_image(triangles, 320, 240, -55, -35, 0.8, 0, 0)
        self.assertEqual(image.size, (320, 240))


if __name__ == "__main__":
    unittest.main()
