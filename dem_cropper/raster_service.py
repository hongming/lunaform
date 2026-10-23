"""Large-raster-safe preview and GeoTIFF crop operations."""

from __future__ import annotations

import math
import os
import shutil
import uuid
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import Resampling
from rasterio.crs import CRS
from rasterio.transform import from_origin
from rasterio.warp import reproject
from rasterio.windows import Window

from .cache import (
    atomic_write_json,
    cache_paths,
    cache_signature,
    default_cache_root,
    load_valid_cache,
)
from .terrain_basemap import hillshade, RENDERER_VERSION
from affine import Affine
from .models import CropWindow, DemMetadata, ExportResult, LocalSquareSpec, LocalRegionSpec, PreviewResult

ProgressCallback = Callable[[float, str], None]
CancelCheck = Callable[[], bool]
GDAL_CACHE_BYTES = 128 * 1024 * 1024


class OperationCancelled(RuntimeError):
    """Raised when a background raster operation is cancelled safely."""


def inspect_dem(path: str | os.PathLike[str]) -> DemMetadata:
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"DEM file not found: {source}")
    stat = source.stat()
    with rasterio.open(source) as dataset:
        return DemMetadata(
            path=source,
            width=dataset.width,
            height=dataset.height,
            count=dataset.count,
            dtypes=tuple(dataset.dtypes),
            nodata=dataset.nodata,
            crs_wkt=dataset.crs.to_wkt() if dataset.crs else None,
            transform=tuple(dataset.transform),
            bounds=tuple(dataset.bounds),
            pixel_width=math.hypot(dataset.transform.a, dataset.transform.d),
            pixel_height=math.hypot(dataset.transform.b, dataset.transform.e),
            file_size=stat.st_size,
            modified_ns=stat.st_mtime_ns,
        )


def _emit(callback: ProgressCallback | None, value: float, message: str) -> None:
    if callback is not None:
        callback(max(0.0, min(1.0, value)), message)


def _check_cancelled(cancel_check: CancelCheck | None) -> None:
    if cancel_check is not None and cancel_check():
        raise OperationCancelled("Operation cancelled")


def _preview_uint8(
    values: np.ma.MaskedArray,
    lower_percentile: float,
    upper_percentile: float,
) -> tuple[np.ndarray, float, float]:
    valid = values.compressed()
    if valid.size == 0:
        raise ValueError("DEM preview contains no valid elevation pixels")
    low, high = np.percentile(valid, [lower_percentile, upper_percentile])
    low = float(low)
    high = float(high)
    if not math.isfinite(low) or not math.isfinite(high):
        raise ValueError("DEM preview elevation range is not finite")
    if high <= low:
        high = low + 1.0
    raw = values.filled(low).astype(np.float32, copy=False)
    scaled = np.clip((raw - low) / (high - low), 0.0, 1.0)
    image = np.rint(scaled * 254.0 + 1.0).astype(np.uint8)
    image[np.ma.getmaskarray(values)] = 0
    return image, low, high


def create_or_load_preview(
    path: str | os.PathLike[str],
    *,
    preview_width: int = 3600,
    preview_height: int = 1800,
    lower_percentile: float = 1.0,
    upper_percentile: float = 99.0,
    cache_root: str | os.PathLike[str] | None = None,
    force: bool = False,
    progress: ProgressCallback | None = None,
    cancel_check: CancelCheck | None = None,
) -> PreviewResult:
    if preview_width <= 0 or preview_height <= 0:
        raise ValueError("Preview dimensions must be positive")
    if not 0.0 <= lower_percentile < upper_percentile <= 100.0:
        raise ValueError("Preview percentiles must satisfy 0 <= lower < upper <= 100")

    _emit(progress, 0.0, "Reading DEM metadata")
    _check_cancelled(cancel_check)
    dem = inspect_dem(path)
    root = (
        Path(cache_root).expanduser().resolve()
        if cache_root is not None
        else default_cache_root(dem.path)
    )
    signature = cache_signature(
        dem,
        preview_width,
        preview_height,
        lower_percentile,
        upper_percentile,
    )
    signature["terrain_renderer"] = RENDERER_VERSION
    image_path, metadata_path = cache_paths(root, signature)
    terrain_path = image_path.with_name("terrain.png")
    if not force:
        _check_cancelled(cancel_check)
        cached = load_valid_cache(image_path, metadata_path, signature)
        terrain_valid = False
        try:
            with Image.open(terrain_path) as terrain:
                terrain.load()
                terrain_valid = terrain.size == (preview_width, preview_height)
        except (OSError, ValueError):
            pass
        if cached is not None and terrain_valid:
            _emit(progress, 1.0, "Loaded cached preview")
            return PreviewResult(
                image_path=image_path,
                metadata_path=metadata_path,
                width=preview_width,
                height=preview_height,
                stretch_min=float(cached["stretch_min"]),
                stretch_max=float(cached["stretch_max"]),
                cache_hit=True,
                dem=dem,
                terrain_path=terrain_path,
            )

    _emit(progress, 0.1, "Extracting downsampled preview")
    with rasterio.Env(GDAL_CACHEMAX=GDAL_CACHE_BYTES):
        with rasterio.open(dem.path) as dataset:
            preview = dataset.read(
                1,
                out_shape=(preview_height, preview_width),
                masked=True,
                resampling=Resampling.bilinear,
            )
    _check_cancelled(cancel_check)
    _emit(progress, 0.65, "Stretching preview elevations")
    image, stretch_min, stretch_max = _preview_uint8(
        preview, lower_percentile, upper_percentile
    )
    _check_cancelled(cancel_check)

    terrain = hillshade(preview, Affine(*dem.transform[:6]) *
        Affine.scale(dem.width / preview_width, dem.height / preview_height),
        CRS.from_wkt(dem.crs_wkt) if dem.crs_wkt else None)
    image_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_image = image_path.with_name(
        f".{image_path.stem}.{uuid.uuid4().hex}.tmp.png"
    )
    try:
        _emit(progress, 0.8, "Writing preview cache")
        Image.fromarray(image, mode="L").save(temporary_image, format="PNG")
        os.replace(temporary_image, image_path)
        Image.fromarray(terrain).save(temporary_image, format="PNG")
        os.replace(temporary_image, terrain_path)
    finally:
        temporary_image.unlink(missing_ok=True)

    document: dict[str, Any] = {
        "signature": signature,
        "dem": dem.to_json(),
        "stretch_min": stretch_min,
        "stretch_max": stretch_max,
        "nodata_display_value": 0,
        "valid_display_range": [1, 255],
    }
    atomic_write_json(metadata_path, document)
    _emit(progress, 1.0, "Preview cache ready")
    return PreviewResult(
        image_path=image_path,
        metadata_path=metadata_path,
        width=preview_width,
        height=preview_height,
        stretch_min=stretch_min,
        stretch_max=stretch_max,
        cache_hit=False,
        dem=dem,
        terrain_path=terrain_path,
    )


def _normalize_window(window: CropWindow, width: int, height: int) -> CropWindow:
    if window.width <= 0 or window.height <= 0:
        raise ValueError("Crop width and height must be positive")
    left = max(0, int(window.col_off))
    top = max(0, int(window.row_off))
    right = min(width, int(window.col_off) + int(window.width))
    bottom = min(height, int(window.row_off) + int(window.height))
    if right <= left or bottom <= top:
        raise ValueError("Crop window does not intersect the DEM")
    return CropWindow(left, top, right - left, bottom - top)


def _estimated_uncompressed_bytes(dataset: rasterio.io.DatasetReader, window: CropWindow) -> int:
    bytes_per_pixel = sum(np.dtype(dtype).itemsize for dtype in dataset.dtypes)
    return window.width * window.height * bytes_per_pixel


def crop_geotiff(
    source_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    window: CropWindow,
    *,
    overwrite: bool = False,
    chunk_size: int = 1024,
    progress: ProgressCallback | None = None,
    cancel_check: CancelCheck | None = None,
) -> ExportResult:
    source = Path(source_path).expanduser().resolve()
    target = Path(output_path).expanduser().resolve()
    if source == target:
        raise ValueError("Output path must not overwrite the source DEM")
    if target.exists() and not overwrite:
        raise FileExistsError(f"Output already exists: {target}")
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.stem}.{uuid.uuid4().hex}.part.tif")

    try:
        _check_cancelled(cancel_check)
        with rasterio.Env(GDAL_CACHEMAX=GDAL_CACHE_BYTES), rasterio.open(source) as src:
            selected = _normalize_window(window, src.width, src.height)
            required = _estimated_uncompressed_bytes(src, selected)
            available = shutil.disk_usage(target.parent).free
            if available < required + 16 * 1024 * 1024:
                raise OSError(
                    f"Insufficient disk space: need at least {required} bytes, "
                    f"have {available} bytes"
                )

            src_window = Window(
                selected.col_off,
                selected.row_off,
                selected.width,
                selected.height,
            )
            output_transform = src.window_transform(src_window)
            profile = src.profile.copy()
            profile.update(
                driver="GTiff",
                width=selected.width,
                height=selected.height,
                transform=output_transform,
                tiled=True,
                blockxsize=256,
                blockysize=256,
                compress="deflate",
                predictor=2,
                bigtiff="IF_SAFER",
            )

            total_pixels = selected.width * selected.height
            completed_pixels = 0
            _emit(progress, 0.0, "Starting GeoTIFF export")
            with rasterio.open(temporary, "w", **profile) as dst:
                dst.update_tags(**src.tags())
                for band in range(1, src.count + 1):
                    dst.update_tags(band, **src.tags(band))
                    if src.descriptions[band - 1]:
                        dst.set_band_description(band, src.descriptions[band - 1])
                    if src.units[band - 1]:
                        dst.set_band_unit(band, src.units[band - 1])

                for row in range(0, selected.height, chunk_size):
                    _check_cancelled(cancel_check)
                    rows = min(chunk_size, selected.height - row)
                    for col in range(0, selected.width, chunk_size):
                        _check_cancelled(cancel_check)
                        cols = min(chunk_size, selected.width - col)
                        read_window = Window(
                            selected.col_off + col,
                            selected.row_off + row,
                            cols,
                            rows,
                        )
                        write_window = Window(col, row, cols, rows)
                        dst.write(src.read(window=read_window), window=write_window)
                        completed_pixels += cols * rows
                        _emit(
                            progress,
                            completed_pixels / total_pixels,
                            "Writing GeoTIFF",
                        )
        # Validate the complete temporary GeoTIFF before it is allowed to replace
        # an existing destination. A verification failure therefore preserves both
        # the source DEM and any previous output file.
        _check_cancelled(cancel_check)
        result = verify_export(temporary, source, selected)
        _check_cancelled(cancel_check)
        os.replace(temporary, target)
        result = replace(
            result,
            output_path=target,
            bytes_written=target.stat().st_size,
        )
        _emit(progress, 1.0, "GeoTIFF export verified")
        return result
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def verify_export(
    output_path: str | os.PathLike[str],
    source_path: str | os.PathLike[str],
    source_window: CropWindow,
) -> ExportResult:
    target = Path(output_path).expanduser().resolve()
    source = Path(source_path).expanduser().resolve()
    with rasterio.open(source) as src:
        selected = _normalize_window(source_window, src.width, src.height)
        expected_transform = src.window_transform(
            Window(
                selected.col_off,
                selected.row_off,
                selected.width,
                selected.height,
            )
        )
        expected_crs = src.crs
        expected_nodata = src.nodata
        expected_dtypes = src.dtypes
        expected_count = src.count
    with rasterio.open(target) as dst:
        failures: list[str] = []
        if (dst.width, dst.height) != (selected.width, selected.height):
            failures.append("dimensions")
        if dst.count != expected_count:
            failures.append("band count")
        if dst.dtypes != expected_dtypes:
            failures.append("data types")
        if dst.crs != expected_crs:
            failures.append("CRS")
        if dst.nodata != expected_nodata:
            failures.append("NoData")
        if not dst.transform.almost_equals(expected_transform):
            failures.append("transform")
        if failures:
            raise ValueError(
                "Export verification failed: " + ", ".join(failures)
            )
        return ExportResult(
            output_path=target,
            width=dst.width,
            height=dst.height,
            bytes_written=target.stat().st_size,
            transform=tuple(dst.transform),
            crs_wkt=dst.crs.to_wkt() if dst.crs else None,
            nodata=dst.nodata,
        )


def export_local_region(
    source_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    spec: LocalRegionSpec,
    *,
    overwrite: bool = False,
    progress: ProgressCallback | None = None,
    cancel_check: CancelCheck | None = None,
) -> ExportResult:
    """Reproject a true lunar square to a center-based local stereographic CRS."""
    source = Path(source_path).expanduser().resolve()
    target = Path(output_path).expanduser().resolve()
    if source == target:
        raise ValueError("Output path must not overwrite the source DEM")
    if target.exists() and not overwrite:
        raise FileExistsError(f"Output already exists: {target}")
    from .selection_shapes import SHAPES, local_crs, region_transform, inside
    if spec.shape not in SHAPES:
        raise ValueError("Unknown selection shape")
    if not all(math.isfinite(v) for v in (spec.width_metres, spec.height_metres, spec.pixel_size_metres,
               spec.rotation_deg, spec.center_longitude, spec.center_latitude)):
        raise ValueError("Selection parameters must be finite")
    if not -90 <= spec.center_latitude <= 90:
        raise ValueError("Latitude out of range")
    if min(spec.width_metres, spec.height_metres, spec.pixel_size_metres) <= 0:
        raise ValueError("Local square size and pixel size must be positive")
    cols = max(2, math.ceil(spec.width_metres / spec.pixel_size_metres))
    rows = max(2, math.ceil(spec.height_metres / spec.pixel_size_metres))
    destination_crs = local_crs(spec)
    destination_transform = region_transform(spec, cols, rows)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.stem}.{uuid.uuid4().hex}.part.tif")
    try:
        _check_cancelled(cancel_check)
        with rasterio.Env(GDAL_CACHEMAX=GDAL_CACHE_BYTES), rasterio.open(source) as src:
            # A source without NoData still needs an explicit destination sentinel:
            # otherwise GDAL fills out-of-coverage areas with valid-looking zeros.
            output_dtype = src.dtypes[0]
            destination_nodata = src.nodata
            if destination_nodata is None:
                source_dtype = np.dtype(output_dtype)
                output_dtype = "float64" if source_dtype.itemsize >= 4 and source_dtype.kind in "iu" or source_dtype.itemsize > 4 else "float32"
                destination_nodata = float("nan")
            required = cols * rows * np.dtype(output_dtype).itemsize * src.count
            if shutil.disk_usage(target.parent).free < required + 16 * 1024 * 1024:
                raise OSError("Insufficient disk space for local square export")
            profile = src.profile.copy()
            profile.update(
                driver="GTiff",
                dtype=output_dtype,
                nodata=destination_nodata,
                width=cols,
                height=rows,
                transform=destination_transform,
                crs=destination_crs,
                tiled=True,
                blockxsize=256,
                blockysize=256,
                compress="deflate",
                predictor=3 if np.dtype(output_dtype).kind == "f" else 2,
                bigtiff="IF_SAFER",
            )
            _emit(progress, 0.0, "Starting local projection export")
            with rasterio.open(temporary, "w", **profile) as dst:
                for band in range(1, src.count + 1):
                    _check_cancelled(cancel_check)
                    reproject(
                        source=rasterio.band(src, band),
                        destination=rasterio.band(dst, band),
                        src_transform=src.transform,
                        src_crs=src.crs,
                        src_nodata=src.nodata,
                        dst_transform=destination_transform,
                        dst_crs=destination_crs,
                        dst_nodata=destination_nodata,
                        resampling=Resampling.bilinear,
                        init_dest_nodata=True,
                    )
                    _emit(progress, band / src.count * 0.9, "Reprojecting local square")
                dst.update_tags(**src.tags())
                dst.update_tags(
                    DEM_CROPPER_MODE="local_true_square" if spec.shape == "square" and spec.rotation_deg % 360 == 0 else "local_rotated_region",
                    SELECTION_SHAPE=spec.shape,
                    ROTATION_DEG=str(spec.rotation_deg % 360),
                    WIDTH_METRES=str(spec.width_metres),
                    HEIGHT_METRES=str(spec.height_metres),
                    NORTH_CONVENTION="clockwise_from_local_north",
                    CENTER_LONGITUDE=str(spec.center_longitude),
                    CENTER_LATITUDE=str(spec.center_latitude),
                    SIDE_METRES=str(spec.width_metres),
                )
        _check_cancelled(cancel_check)
        with rasterio.open(temporary) as dst:
            if (dst.width, dst.height) != (cols, rows) or not dst.transform.almost_equals(destination_transform):
                raise ValueError("Local projection geometry verification failed")
            # Do not silently fill gaps inside the chosen footprint with invented terrain.
            for _, window in dst.block_windows(1):
                _check_cancelled(cancel_check)
                values = dst.read(1, window=window, masked=True)
                yy, xx = np.mgrid[:int(window.height), :int(window.width)]
                required_pixels = inside(spec.shape, xx+window.col_off+.5, yy+window.row_off+.5, cols, rows)
                invalid = np.ma.getmaskarray(values) | ~np.isfinite(values.filled(np.nan).astype(float) if np.issubdtype(values.dtype, np.floating) else values.data)
                if np.any(invalid & required_pixels):
                    raise ValueError("选区内含无效高程或超出 DEM 覆盖，请移动或缩小选区。 / Selection contains missing elevation data")
            result = ExportResult(
                output_path=target,
                width=dst.width,
                height=dst.height,
                bytes_written=temporary.stat().st_size,
                transform=tuple(dst.transform),
                crs_wkt=dst.crs.to_wkt() if dst.crs else None,
                nodata=dst.nodata,
            )
        os.replace(temporary, target)
        _emit(progress, 1.0, "Local square export verified")
        return replace(result, bytes_written=target.stat().st_size)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def export_local_square(source_path, output_path, spec: LocalSquareSpec, **kwargs):
    """Backward-compatible square export API."""
    return export_local_region(source_path, output_path, LocalRegionSpec(
        spec.center_longitude, spec.center_latitude, spec.side_metres,
        spec.side_metres, spec.pixel_size_metres), **kwargs)
