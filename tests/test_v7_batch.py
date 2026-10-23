import tempfile
import unittest
from pathlib import Path

import numpy as np

import dem_to_hollow_stl_v7 as v7


class BatchDiscoveryTests(unittest.TestCase):
    def test_directory_discovers_tif_and_tiff_in_natural_order(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "10.十号.tif").touch()
            (root / "2.二号.TIFF").touch()
            (root / "ignore.png").touch()
            found = v7.discover_input_tifs(root, recursive=False)
            self.assertEqual(
                [path.name for path in found],
                ["2.二号.TIFF", "10.十号.tif"],
            )

    def test_non_recursive_mode_ignores_subdirectories(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            nested = root / "nested"
            nested.mkdir()
            (root / "top.tif").touch()
            (nested / "inside.tif").touch()
            self.assertEqual(
                len(v7.discover_input_tifs(root, recursive=False)), 1
            )
            self.assertEqual(
                len(v7.discover_input_tifs(root, recursive=True)), 2
            )


class BatchNamingTests(unittest.TestCase):
    def test_automatic_output_name_preserves_dem_stem(self):
        config = {
            "output_dir": "output_v7",
            "length_mm": 158.0,
            "width_mm": 100.5,
        }
        output = v7.automatic_output_stl(
            Path("moon/5.克拉维斯环形山群.tif"), config
        )
        self.assertEqual(
            output.as_posix(),
            "output_v7/5.克拉维斯环形山群_158x100.5_print_aware.stl",
        )


class VisualHeightRecommendationTests(unittest.TestCase):
    def test_crater_is_recommended_higher_than_gentle_plain(self):
        size = 121
        axis = np.linspace(0.0, 1.0, size, dtype=np.float32)
        gentle_plain = np.tile(axis, (size, 1))

        yy, xx = np.mgrid[
            -1:1:complex(size),
            -1:1:complex(size),
        ]
        radius = np.hypot(xx, yy)
        crater = np.clip(
            1.0
            - np.exp(-((radius - 0.48) / 0.055) ** 2) * 0.8
            - np.exp(-(radius / 0.16) ** 2) * 0.25,
            0.0,
            1.0,
        ).astype(np.float32)

        config = v7.resolved_config(v7.CONFIG)
        gentle = v7.recommend_relief_heights(
            gentle_plain, 1.3, 1.3, 2.0, config
        )
        featured = v7.recommend_relief_heights(
            crater, 1.3, 1.3, 2.0, config
        )
        self.assertLess(gentle["visual_mm"], featured["visual_mm"])
        self.assertGreater(
            featured["visual_analysis"]["scores"]["edges"],
            gentle["visual_analysis"]["scores"]["edges"],
        )

    def test_visual_recommendation_obeys_height_range_and_step(self):
        config = v7.resolved_config(v7.CONFIG)
        relief = np.zeros((41, 41), dtype=np.float32)
        relief[15:26, 15:26] = 1.0
        result = v7.recommend_relief_heights(
            relief, 1.0, 1.0, 1.0, config
        )
        height = result["visual_mm"]
        self.assertGreaterEqual(height, config["minimum_relief_height_mm"])
        self.assertLessEqual(height, config["maximum_relief_height_mm"])
        steps = (
            height - config["minimum_relief_height_mm"]
        ) / config["relief_height_search_step_mm"]
        self.assertAlmostEqual(steps, round(steps), places=6)


if __name__ == "__main__":
    unittest.main()
