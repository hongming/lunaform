"""Small immutable data models shared by the raster and future GUI layers."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class DemMetadata:
    path: Path
    width: int
    height: int
    count: int
    dtypes: tuple[str, ...]
    nodata: float | int | None
    crs_wkt: str | None
    transform: tuple[float, ...]
    bounds: tuple[float, float, float, float]
    pixel_width: float
    pixel_height: float
    file_size: int
    modified_ns: int

    def to_json(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "width": self.width,
            "height": self.height,
            "count": self.count,
            "dtypes": list(self.dtypes),
            "nodata": self.nodata,
            "crs_wkt": self.crs_wkt,
            "transform": list(self.transform),
            "bounds": list(self.bounds),
            "pixel_width": self.pixel_width,
            "pixel_height": self.pixel_height,
            "file_size": self.file_size,
            "modified_ns": self.modified_ns,
        }


@dataclass(frozen=True)
class CropWindow:
    col_off: int
    row_off: int
    width: int
    height: int


@dataclass(frozen=True)
class PreviewResult:
    image_path: Path
    metadata_path: Path
    width: int
    height: int
    stretch_min: float
    stretch_max: float
    cache_hit: bool
    dem: DemMetadata
    terrain_path: Path | None = None


@dataclass(frozen=True)
class ExportResult:
    output_path: Path
    width: int
    height: int
    bytes_written: int
    transform: tuple[float, ...]
    crs_wkt: str | None
    nodata: float | int | None


@dataclass(frozen=True)
class LocalSquareSpec:
    center_longitude: float
    center_latitude: float
    side_metres: float
    pixel_size_metres: float


@dataclass(frozen=True)
class LocalRegionSpec:
    center_longitude: float
    center_latitude: float
    width_metres: float
    height_metres: float
    pixel_size_metres: float
    shape: str = "square"
    rotation_deg: float = 0.0
