import tempfile
import unittest
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

from dem_cropper import CropWindow
from validate_dem_cropper_real import ValidationCase, validate_case


class ValidationHarnessTests(unittest.TestCase):
    def test_validation_case_checks_pixels_metadata_and_v7_reader(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.tif"
            output = root / "validation"
            data = np.arange(80 * 100, dtype=np.int16).reshape(80, 100)
            with rasterio.open(
                source,
                "w",
                driver="GTiff",
                width=100,
                height=80,
                count=1,
                dtype="int16",
                nodata=-32768,
                crs="EPSG:3857",
                transform=from_origin(1000, 2000, 10, 10),
            ) as dst:
                dst.write(data, 1)
            output.mkdir()
            report = validate_case(
                source,
                output,
                ValidationCase("synthetic", CropWindow(7, 9, 50, 40)),
            )
        self.assertTrue(report["pixels"]["hashes_equal"])
        self.assertTrue(report["profile"]["crs_equal"])
        self.assertTrue(report["profile"]["nodata_equal"])
        self.assertTrue(report["profile"]["tiled"])
        self.assertEqual(report["profile"]["compression"], "deflate")
        self.assertTrue(report["v7_reader"]["compatible"])


if __name__ == "__main__":
    unittest.main()
