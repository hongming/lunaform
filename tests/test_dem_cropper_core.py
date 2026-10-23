import json
import shutil
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.transform import from_origin
from rasterio.windows import Window

from dem_cropper import (
    CropWindow,
    LocalSquareSpec,
    create_or_load_preview,
    crop_geotiff,
    export_local_square,
    inspect_dem,
)
from dem_cropper.raster_service import OperationCancelled


class DemCropperCoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.source = self.root / "源月球DEM.tif"
        self.data = np.arange(40 * 60, dtype=np.int16).reshape(40, 60)
        self.data[0, 0] = -32768
        transform = from_origin(1000.0, 2000.0, 118.45, 118.45)
        with rasterio.open(
            self.source,
            "w",
            driver="GTiff",
            width=60,
            height=40,
            count=1,
            dtype="int16",
            crs="EPSG:3857",
            transform=transform,
            nodata=-32768,
        ) as dst:
            dst.write(self.data, 1)
            dst.update_tags(Source="unit-test")
            dst.set_band_description(1, "Elevation")
            dst.set_band_unit(1, "metre")

    def tearDown(self):
        self.temporary.cleanup()

    def test_inspect_dem_reports_source_metadata(self):
        metadata = inspect_dem(self.source)
        self.assertEqual((metadata.width, metadata.height), (60, 40))
        self.assertEqual(metadata.dtypes, ("int16",))
        self.assertEqual(metadata.nodata, -32768)
        self.assertAlmostEqual(metadata.pixel_width, 118.45)

    def test_preview_is_cached_and_has_expected_dimensions(self):
        cache = self.root / "cache"
        first = create_or_load_preview(
            self.source,
            preview_width=30,
            preview_height=20,
            cache_root=cache,
        )
        second = create_or_load_preview(
            self.source,
            preview_width=30,
            preview_height=20,
            cache_root=cache,
        )
        self.assertFalse(first.cache_hit)
        self.assertTrue(second.cache_hit)
        with Image.open(first.image_path) as image:
            self.assertEqual(image.size, (30, 20))
        document = json.loads(first.metadata_path.read_text(encoding="utf-8"))
        self.assertEqual(document["dem"]["width"], 60)

    def test_corrupt_preview_is_regenerated(self):
        cache = self.root / "cache"
        first = create_or_load_preview(
            self.source,
            preview_width=30,
            preview_height=20,
            cache_root=cache,
        )
        first.image_path.write_bytes(b"not-a-png")
        rebuilt = create_or_load_preview(
            self.source,
            preview_width=30,
            preview_height=20,
            cache_root=cache,
        )
        self.assertFalse(rebuilt.cache_hit)
        with Image.open(rebuilt.image_path) as image:
            self.assertEqual(image.size, (30, 20))

    def test_all_nodata_preview_is_rejected(self):
        nodata_source = self.root / "all_nodata.tif"
        with rasterio.open(self.source) as source:
            profile = source.profile
        with rasterio.open(nodata_source, "w", **profile) as output:
            output.write(np.full((40, 60), -32768, dtype=np.int16), 1)
        with self.assertRaisesRegex(ValueError, "no valid elevation"):
            create_or_load_preview(
                nodata_source, preview_width=30, preview_height=20,
                cache_root=self.root / "nodata-cache",
            )

    def test_crop_preserves_pixels_and_spatial_metadata(self):
        output = self.root / "crop.tif"
        selected = CropWindow(7, 9, 21, 17)
        result = crop_geotiff(self.source, output, selected, chunk_size=8)
        self.assertEqual((result.width, result.height), (21, 17))
        with rasterio.open(self.source) as src, rasterio.open(output) as dst:
            expected = src.read(1, window=Window(7, 9, 21, 17))
            np.testing.assert_array_equal(dst.read(1), expected)
            self.assertEqual(dst.crs, src.crs)
            self.assertEqual(dst.nodata, src.nodata)
            self.assertTrue(
                dst.transform.almost_equals(
                    src.window_transform(Window(7, 9, 21, 17))
                )
            )
            self.assertEqual(dst.tags().get("Source"), "unit-test")
            self.assertEqual(dst.descriptions[0], "Elevation")
            self.assertEqual(dst.units[0], "metre")

    def test_crop_clips_window_to_source_extent(self):
        output = self.root / "edge.tif"
        result = crop_geotiff(
            self.source,
            output,
            CropWindow(-5, -4, 12, 10),
        )
        self.assertEqual((result.width, result.height), (7, 6))
        with rasterio.open(output) as dst:
            np.testing.assert_array_equal(dst.read(1), self.data[:6, :7])

    def test_crop_never_overwrites_source_or_existing_output_by_default(self):
        with self.assertRaisesRegex(ValueError, "source DEM"):
            crop_geotiff(self.source, self.source, CropWindow(0, 0, 5, 5))
        output = self.root / "existing.tif"
        output.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            crop_geotiff(self.source, output, CropWindow(0, 0, 5, 5))
        self.assertEqual(output.read_bytes(), b"keep")

    def test_overwrite_replaces_existing_output_only_after_success(self):
        output = self.root / "replace.tif"
        output.write_bytes(b"previous-output")
        result = crop_geotiff(
            self.source,
            output,
            CropWindow(2, 3, 10, 11),
            overwrite=True,
        )
        self.assertEqual(result.output_path, output.resolve())
        with rasterio.open(output) as dst:
            np.testing.assert_array_equal(dst.read(1), self.data[3:14, 2:12])

    def test_cancelled_export_removes_temporary_file_and_preserves_target(self):
        output = self.root / "cancelled.tif"
        output.write_bytes(b"previous-output")
        checks = 0

        def cancelled():
            nonlocal checks
            checks += 1
            return checks >= 3

        with self.assertRaises(OperationCancelled):
            crop_geotiff(
                self.source,
                output,
                CropWindow(0, 0, 60, 40),
                overwrite=True,
                chunk_size=8,
                cancel_check=cancelled,
            )
        self.assertEqual(output.read_bytes(), b"previous-output")
        self.assertEqual(list(self.root.glob(".*.part.tif")), [])

    def test_insufficient_disk_space_does_not_create_output(self):
        output = self.root / "no-space.tif"
        with mock.patch(
            "dem_cropper.raster_service.shutil.disk_usage",
            return_value=shutil._ntuple_diskusage(total=1, used=1, free=0),
        ):
            with self.assertRaisesRegex(OSError, "Insufficient disk space"):
                crop_geotiff(self.source, output, CropWindow(0, 0, 20, 20))
        self.assertFalse(output.exists())

    def test_local_square_export_has_square_metre_pixels(self):
        lunar = self.root / "lunar.tif"
        lunar_crs = (
            "+proj=eqc +lat_ts=0 +lat_0=0 +lon_0=0 "
            "+R=1737400 +units=m +no_defs"
        )
        with rasterio.open(
            lunar,
            "w",
            driver="GTiff",
            width=60,
            height=40,
            count=1,
            dtype="int16",
            crs=lunar_crs,
            transform=from_origin(-3000, 2000, 100, 100),
            nodata=-32768,
        ) as dst:
            dst.write(self.data, 1)
        output = self.root / "local_square.tif"
        result = export_local_square(
            lunar,
            output,
            LocalSquareSpec(0.0, 0.0, 1000.0, 100.0),
        )
        self.assertEqual((result.width, result.height), (10, 10))
        with rasterio.open(output) as dst:
            self.assertAlmostEqual(abs(dst.transform.a), 100.0)
            self.assertAlmostEqual(abs(dst.transform.e), 100.0)
            self.assertEqual(dst.tags()["DEM_CROPPER_MODE"], "local_true_square")


if __name__ == "__main__":
    unittest.main()
