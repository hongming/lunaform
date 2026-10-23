"""Pure selection-summary calculations used by the GUI."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from affine import Affine
from rasterio.windows import Window, bounds
from rasterio.warp import transform

from .coordinates import ImageSelection, selection_to_source_window
from .models import CropWindow, DemMetadata


@dataclass(frozen=True)
class SelectionSummary:
    window: CropWindow
    width_km: float
    height_km: float
    projected_bounds: tuple[float, float, float, float]
    uncompressed_bytes: int
    center_longitude: float
    center_latitude: float
    true_width_km: float
    true_height_km: float


def summarize_selection(
    selection: ImageSelection,
    preview_width: int,
    preview_height: int,
    dem: DemMetadata,
) -> SelectionSummary:
    window = selection_to_source_window(
        selection,
        preview_width,
        preview_height,
        dem.width,
        dem.height,
    )
    affine = Affine(*dem.transform[:6])
    projected = bounds(
        Window(window.col_off, window.row_off, window.width, window.height),
        affine,
    )
    bytes_per_pixel = sum(np.dtype(dtype).itemsize for dtype in dem.dtypes)
    center_x = (projected[0] + projected[2]) / 2.0
    center_y = (projected[1] + projected[3]) / 2.0
    geographic = (
        f"+proj=longlat +R=1737400 +no_defs +type=crs"
    )
    if dem.crs_wkt:
        longitudes, latitudes = transform(
            dem.crs_wkt, geographic, [center_x], [center_y]
        )
        center_lon = float(longitudes[0])
        center_lat = float(latitudes[0])
    else:
        center_lon = 0.0
        center_lat = 0.0
    true_width_km = window.width * dem.pixel_width * max(
        0.0, np.cos(np.radians(center_lat))
    ) / 1000.0
    true_height_km = window.height * dem.pixel_height / 1000.0
    return SelectionSummary(
        window=window,
        width_km=window.width * dem.pixel_width / 1000.0,
        height_km=window.height * dem.pixel_height / 1000.0,
        projected_bounds=tuple(projected),
        uncompressed_bytes=window.width * window.height * bytes_per_pixel,
        center_longitude=center_lon,
        center_latitude=center_lat,
        true_width_km=true_width_km,
        true_height_km=true_height_km,
    )


def format_bytes(value: int) -> str:
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    raise AssertionError("unreachable")
