import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image, ImageDraw
from rasterio.transform import from_origin

import dem_to_hollow_stl_v7 as v7
from dem_cropper.stl_job import StlJob, v7_config
from dem_cropper.stl_preview import (
    compose_preview,
    logo_position_for_anchor,
    logo_rotation_from_pointer,
    logo_width_from_pointer,
    prepare_terrain_preview,
    preview_variant_path,
    relief_to_top_view,
    rotate_logo_for_preview,
)
from dem_cropper.stl_validation import validate_stl


class StlIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.dem = self.root / "dem.tif"
        y, x = np.mgrid[-1:1:80j, -1:1:80j]
        data = (1200 * np.exp(-(x * x + y * y) * 7)).astype(np.int16)
        with rasterio.open(
            self.dem,
            "w",
            driver="GTiff",
            width=80,
            height=80,
            count=1,
            dtype="int16",
            crs="+proj=stere +lat_0=0 +lon_0=0 +R=1737400 +units=m",
            transform=from_origin(-4000, 4000, 100, 100),
            nodata=-32768,
        ) as dst:
            dst.write(data, 1)
        self.logo = self.root / "logo.png"
        image = Image.new("RGBA", (100, 60), (0, 0, 0, 0))
        ImageDraw.Draw(image).ellipse((10, 5, 90, 55), fill=(255, 255, 255, 255))
        image.save(self.logo)

    def tearDown(self):
        self.temporary.cleanup()

    def job(self, **updates):
        values = dict(
            input_dem=str(self.dem),
            output_stl=str(self.root / "out.stl"),
            model_size_mm=40,
            relief_height_mm=5,
            logo_png=str(self.logo),
            logo_width_mm=8,
            logo_x_mm=5,
            logo_y_mm=6,
            logo_rotation_deg=15,
            logo_raise_height_mm=0.5,
            logo_follow_terrain=False,
        )
        values.update(updates)
        return StlJob(**values)

    def test_nonfinite_dimensions_are_rejected_before_worker_launch(self):
        for field in ("model_size_mm", "relief_height_mm", "base_thickness_mm", "logo_rotation_deg"):
            for value in (float("nan"), float("inf"), -float("inf")):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(ValueError):
                        self.job(**{field: value}).validate()

    def test_mvp_job_maps_to_v7_config(self):
        config = v7_config(self.job())
        self.assertEqual(config["length_mm"], 40)
        self.assertEqual(config["width_mm"], 40)
        self.assertFalse(config["force_fit_size"])
        self.assertEqual(config["target_relief_height_mm"], 5)
        self.assertEqual(config["profile"], "balanced")
        self.assertEqual(config["base_thickness_mm"], 1.0)
        self.assertEqual(config["nozzle_diameter_mm"], 0.4)
        self.assertFalse(config["write_3mf"])
        self.assertEqual(config["logo_left_mm"], 5)
        self.assertEqual(config["logo_top_mm"], 6)

    def test_logo_left_top_placement(self):
        section = v7.shapely_to_cross_section(v7.logo_shape_from_png(v7_config(self.job())))
        geometry = {"offset_x": 0, "offset_y": 0, "model_width_mm": 40, "model_height_mm": 40}
        _, bounds = v7.place_logo_cross_section(section, v7_config(self.job()), geometry)
        self.assertAlmostEqual(bounds[0], 5, places=5)
        self.assertAlmostEqual(40 - bounds[3], 6, places=5)

    def test_zero_zero_logo_touches_top_left(self):
        job = self.job(logo_x_mm=0, logo_y_mm=0)
        section = v7.shapely_to_cross_section(v7.logo_shape_from_png(v7_config(job)))
        geometry = {"offset_x": 0, "offset_y": 0, "model_width_mm": 40, "model_height_mm": 40}
        _, bounds = v7.place_logo_cross_section(section, v7_config(job), geometry)
        self.assertAlmostEqual(bounds[0], 0, places=5)
        self.assertAlmostEqual(bounds[3], 40, places=5)

    def test_terrain_and_logo_preview(self):
        terrain = prepare_terrain_preview(self.job(), self.root / "cache")
        combined = compose_preview(self.job(), terrain, self.root / "combined.jpg")
        self.assertTrue(terrain.is_file())
        self.assertTrue(combined.is_file())
        with Image.open(combined) as image:
            self.assertGreater(image.width, 20)
            self.assertGreater(image.height, 20)

    def test_logo_outside_preview_is_rejected(self):
        terrain = prepare_terrain_preview(self.job(), self.root / "cache")
        with self.assertRaisesRegex(ValueError, "outside"):
            compose_preview(
                self.job(logo_x_mm=35, logo_width_mm=20),
                terrain,
                self.root / "bad.jpg",
            )

    def test_corrupt_logo_png_is_rejected(self):
        corrupt = self.root / "corrupt.png"
        corrupt.write_bytes(b"not a png")
        terrain = prepare_terrain_preview(self.job(), self.root / "cache")
        with self.assertRaises(Exception):
            compose_preview(self.job(logo_png=str(corrupt)), terrain, self.root / "bad-logo.jpg")

    def test_preview_uses_stl_top_view_orientation(self):
        relief = np.array([[1, 2, 3], [4, 5, 6]])
        np.testing.assert_array_equal(
            relief_to_top_view(relief),
            np.array([[4, 5, 6], [1, 2, 3]]),
        )

    def test_logo_parameter_changes_have_distinct_preview_files(self):
        terrain = prepare_terrain_preview(self.job(), self.root / "cache")
        original = preview_variant_path(self.job(), terrain)
        moved = preview_variant_path(self.job(logo_x_mm=12), terrain)
        rotated = preview_variant_path(self.job(logo_rotation_deg=45), terrain)
        raised = preview_variant_path(self.job(logo_raise_height_mm=1.2), terrain)
        self.assertEqual(len({original, moved, rotated, raised}), 4)

    def test_preview_positive_rotation_matches_v7_counter_clockwise(self):
        # An asymmetric mark to the right of center must move above center after
        # a positive 90° rotation, exactly like v7's Cartesian rotation.
        image = Image.new("RGBA", (40, 40), (0, 0, 0, 0))
        ImageDraw.Draw(image).rectangle((29, 17, 35, 23), fill="white")
        rotated = rotate_logo_for_preview(image, 90)
        alpha = np.asarray(rotated.getchannel("A"))
        ys, _xs = np.nonzero(alpha > 128)
        self.assertLess(float(np.mean(ys)), rotated.height / 2)

    def test_generated_stl_validation_summary(self):
        mesh = v7.trimesh.creation.box(extents=(40, 40, 6))
        path = self.root / "valid.stl"
        mesh.export(path)
        result = validate_stl(path, 40)
        self.assertTrue(result["valid"])
        self.assertTrue(result["watertight"])
        self.assertEqual(result["dimensions_mm"], [40.0, 40.0, 6.0])

    def test_diagonally_touching_logo_pixels_export_watertight(self):
        # Two filled regions share one contour point. Their extrusion used
        # to have a four-face edge after STL merges coincident vertices.
        image = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rectangle((10, 10, 45, 45), fill="white")
        draw.rectangle((45, 45, 80, 80), fill="white")
        image.save(self.logo)
        config = v7_config(self.job())
        shape = v7.logo_shape_from_png(config)
        solid = v7.shapely_to_cross_section(shape).extrude(5)
        path = self.root / "touching-logo.stl"
        v7.write_manifold_stl(str(path), solid)
        mesh = v7.trimesh.load_mesh(path, process=True)
        self.assertTrue(mesh.is_watertight)
        self.assertTrue(mesh.is_winding_consistent)
        self.assertGreater(mesh.volume, 0)

    def test_manifold_export_removes_edges_collapsed_by_stl_precision(self):
        box = v7.trimesh.creation.box(extents=(40, 40, 6))
        vertices = np.asarray(box.vertices)
        # Two vertices differ in float64 but coincide in STL float32.
        vertices = np.vstack((vertices, vertices[0] + (1e-8, 0, 0)))
        faces = np.vstack((box.faces, [0, len(vertices) - 1, 1]))
        solid = Mock()
        solid.status.return_value = v7.manifold.Error.NoError
        solid.is_empty.return_value = False
        solid.to_mesh.return_value = SimpleNamespace(
            vert_properties=vertices, tri_verts=faces
        )
        path = self.root / "float32.stl"
        count = v7.write_manifold_stl(str(path), solid)
        self.assertEqual(count, len(box.faces))
        self.assertTrue(validate_stl(path, 40)["valid"])

    def test_print_settings_validation(self):
        with self.assertRaisesRegex(ValueError, "quality"):
            self.job(mesh_quality="ultra").validate()
        with self.assertRaisesRegex(ValueError, "Base"):
            self.job(base_thickness_mm=0).validate()

    def test_logo_anchor_positions_use_rotated_bounds(self):
        self.assertEqual(logo_position_for_anchor(40, (8, 10), "left_top"), (0, 0))
        self.assertEqual(logo_position_for_anchor(40, (8, 10), "center_middle"), (16, 15))
        self.assertEqual(logo_position_for_anchor(40, (8, 10), "right_bottom"), (32, 30))

    def test_direct_logo_resize_converts_canvas_distance_to_model_width(self):
        self.assertEqual(logo_width_from_pointer(300, 100, 800, 200), 50)
        self.assertEqual(logo_width_from_pointer(101, 100, 800, 200), 2)

    def test_direct_logo_rotation_uses_top_as_zero(self):
        self.assertAlmostEqual(logo_rotation_from_pointer(100, 20, 100, 100), 0)
        self.assertAlmostEqual(logo_rotation_from_pointer(20, 100, 100, 100), 90)
        self.assertAlmostEqual(logo_rotation_from_pointer(180, 100, 100, 100), -90)


if __name__ == "__main__":
    unittest.main()
