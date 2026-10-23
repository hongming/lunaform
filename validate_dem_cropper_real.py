"""Repeatable phase-D validation against the real global lunar DEM."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import resource
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.windows import Window

from dem_cropper import CropWindow, crop_geotiff, inspect_dem

DEFAULT_SOURCE = Path("Lunar_LRO_LOLA_Global_LDEM_118m_Mar2014.tif")
DEFAULT_OUTPUT = Path("dem_cropper_validation")


@dataclass(frozen=True)
class ValidationCase:
    name: str
    window: CropWindow


CASES = (
    ValidationCase("center_small_512", CropWindow(45824, 22784, 512, 512)),
    ValidationCase("northwest_edge_1024x768", CropWindow(0, 0, 1024, 768)),
    ValidationCase("equatorial_wide_4096x1536", CropWindow(20000, 18000, 4096, 1536)),
    ValidationCase("midlatitude_tall_768x4096", CropWindow(60000, 10000, 768, 4096)),
    ValidationCase("southern_large_4096", CropWindow(40000, 30000, 4096, 4096)),
)


def _peak_rss_bytes() -> int:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # macOS reports bytes; Linux reports KiB.
    return int(value if platform.system() == "Darwin" else value * 1024)


def _compare_pixels(
    source: Path,
    output: Path,
    selected: CropWindow,
    chunk_size: int = 1024,
) -> dict[str, Any]:
    source_hash = hashlib.sha256()
    output_hash = hashlib.sha256()
    minimum: int | float | None = None
    maximum: int | float | None = None
    valid_pixels = 0
    nodata_pixels = 0
    with rasterio.open(source) as src, rasterio.open(output) as dst:
        for row in range(0, selected.height, chunk_size):
            rows = min(chunk_size, selected.height - row)
            for col in range(0, selected.width, chunk_size):
                cols = min(chunk_size, selected.width - col)
                source_data = src.read(
                    window=Window(
                        selected.col_off + col,
                        selected.row_off + row,
                        cols,
                        rows,
                    )
                )
                output_data = dst.read(window=Window(col, row, cols, rows))
                if not np.array_equal(source_data, output_data):
                    raise AssertionError(
                        f"Pixel mismatch at output block col={col}, row={row}"
                    )
                source_hash.update(source_data.tobytes(order="C"))
                output_hash.update(output_data.tobytes(order="C"))
                band = output_data[0]
                if dst.nodata is None:
                    valid = np.ones(band.shape, dtype=bool)
                else:
                    valid = band != dst.nodata
                valid_pixels += int(np.count_nonzero(valid))
                nodata_pixels += int(valid.size - np.count_nonzero(valid))
                if np.any(valid):
                    block_min = band[valid].min().item()
                    block_max = band[valid].max().item()
                    minimum = block_min if minimum is None else min(minimum, block_min)
                    maximum = block_max if maximum is None else max(maximum, block_max)
    return {
        "source_sha256": source_hash.hexdigest(),
        "output_sha256": output_hash.hexdigest(),
        "hashes_equal": source_hash.digest() == output_hash.digest(),
        "valid_pixels": valid_pixels,
        "nodata_pixels": nodata_pixels,
        "minimum_elevation": minimum,
        "maximum_elevation": maximum,
    }


def _validate_v7_reader(output: Path) -> dict[str, Any]:
    from dem_to_hollow_stl_v7 import read_and_resample_dem

    dem, metadata = read_and_resample_dem(str(output), rows=192, cols=256)
    if dem.shape != (192, 256):
        raise AssertionError(f"Unexpected v7 resampled shape: {dem.shape}")
    if not np.all(np.isfinite(dem)):
        raise AssertionError("v7 reader produced non-finite elevations")
    return {
        "compatible": True,
        "resampled_shape": list(dem.shape),
        "resampled_min": float(dem.min()),
        "resampled_max": float(dem.max()),
        "metadata": metadata,
    }


def validate_case(source: Path, output_dir: Path, case: ValidationCase) -> dict[str, Any]:
    output = output_dir / f"{case.name}.tif"
    progress_samples: list[float] = []
    started = time.perf_counter()
    result = crop_geotiff(
        source,
        output,
        case.window,
        overwrite=True,
        progress=lambda value, _message: progress_samples.append(value),
    )
    export_seconds = time.perf_counter() - started

    compare_started = time.perf_counter()
    pixels = _compare_pixels(source, output, case.window)
    comparison_seconds = time.perf_counter() - compare_started
    if not pixels["hashes_equal"]:
        raise AssertionError(f"Hash mismatch for {case.name}")

    with rasterio.open(source) as src, rasterio.open(output) as dst:
        profile = {
            "driver": dst.driver,
            "width": dst.width,
            "height": dst.height,
            "count": dst.count,
            "dtypes": list(dst.dtypes),
            "crs_equal": dst.crs == src.crs,
            "nodata_equal": dst.nodata == src.nodata,
            "transform": list(dst.transform),
            "compression": dst.compression.name if dst.compression else None,
            "tiled": bool(dst.profile.get("tiled", False)),
            "block_shapes": [list(shape) for shape in dst.block_shapes],
        }

    return {
        "name": case.name,
        "window": asdict(case.window),
        "output": str(output.resolve()),
        "output_bytes": result.bytes_written,
        "uncompressed_bytes": (
            case.window.width * case.window.height * np.dtype("int16").itemsize
        ),
        "export_seconds": export_seconds,
        "comparison_seconds": comparison_seconds,
        "progress_monotonic": all(
            first <= second
            for first, second in zip(progress_samples, progress_samples[1:])
        ),
        "progress_reached_one": bool(progress_samples and progress_samples[-1] == 1.0),
        "pixels": pixels,
        "profile": profile,
        "v7_reader": _validate_v7_reader(output),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    source = args.source.expanduser().resolve()
    output_dir = args.output_dir.expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    before = source.stat()
    metadata = inspect_dem(source)
    suite_started = time.perf_counter()
    cases: list[dict[str, Any]] = []
    for index, case in enumerate(CASES, start=1):
        print(f"[{index}/{len(CASES)}] {case.name}", flush=True)
        cases.append(validate_case(source, output_dir, case))
        print(
            f"  export={cases[-1]['export_seconds']:.3f}s "
            f"compare={cases[-1]['comparison_seconds']:.3f}s "
            f"size={cases[-1]['output_bytes'] / 1024 / 1024:.2f} MiB",
            flush=True,
        )
    after = source.stat()
    report = {
        "status": "passed",
        "source": metadata.to_json(),
        "source_unchanged": {
            "size": before.st_size == after.st_size,
            "modified_ns": before.st_mtime_ns == after.st_mtime_ns,
        },
        "case_count": len(cases),
        "cases": cases,
        "total_seconds": time.perf_counter() - suite_started,
        "peak_rss_bytes": _peak_rss_bytes(),
        "python": platform.python_version(),
        "platform": platform.platform(),
    }
    report_path = output_dir / "validation_report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"PASS: {report_path}")


if __name__ == "__main__":
    main()
