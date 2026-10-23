import tempfile
import unittest
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

from dem_cropper import inspect_dem
from dem_cropper.coordinates import ImageSelection
from dem_cropper.presentation import format_bytes, summarize_selection


class PresentationTests(unittest.TestCase):
    def test_selection_summary_uses_source_pixels_and_transform(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "tiny.tif"
            with rasterio.open(
                path,
                "w",
                driver="GTiff",
                width=100,
                height=50,
                count=1,
                dtype="int16",
                transform=from_origin(1000, 2000, 10, 10),
            ) as dst:
                dst.write(np.zeros((50, 100), dtype=np.int16), 1)
            summary = summarize_selection(
                ImageSelection(10, 5, 40, 25),
                100,
                50,
                inspect_dem(path),
            )
        self.assertEqual(summary.window.col_off, 10)
        self.assertEqual(summary.window.row_off, 5)
        self.assertEqual((summary.window.width, summary.window.height), (30, 20))
        self.assertEqual(summary.projected_bounds, (1100, 1750, 1400, 1950))
        self.assertEqual(summary.uncompressed_bytes, 1200)

    def test_format_bytes(self):
        self.assertEqual(format_bytes(512), "512 B")
        self.assertEqual(format_bytes(1536), "1.5 KB")
        self.assertEqual(format_bytes(2 * 1024 * 1024), "2.0 MB")


if __name__ == "__main__":
    unittest.main()
