"""MVP STL job configuration and conversion to the proven v7 pipeline."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class StlJob:
    input_dem: str
    output_stl: str
    model_size_mm: float = 200.0
    model_height_mm: float | None = None
    footprint: str = "square"
    selection_rotation_deg: float = 0.0
    center_longitude: float | None = None
    center_latitude: float | None = None
    relief_height_mm: float = 15.0
    mesh_quality: str = "balanced"
    base_thickness_mm: float = 1.0
    nozzle_diameter_mm: float = 0.4
    logo_png: str | None = None
    logo_width_mm: float = 16.0
    # Distance from the rotated Logo bounds to the model's left/top edges.
    logo_x_mm: float = 0.0
    logo_y_mm: float = 0.0
    logo_rotation_deg: float = 0.0
    logo_raise_height_mm: float = 0.5
    logo_follow_terrain: bool = False
    # Optional interchangeable Logo insert. Disabled keeps the legacy union path.
    logo_modular: bool = False
    logo_insert_thickness_mm: float = 2.0
    logo_insert_clearance_mm: float = 0.25
    logo_pocket_depth_mm: float = 2.5
    logo_magnet_holes: bool = False

    @property
    def height_mm(self) -> float:
        if self.model_height_mm is not None:
            return self.model_height_mm
        return self.model_size_mm*2/math.sqrt(3) if self.footprint == "hexagon" else self.model_size_mm

    def validate(self) -> None:
        for name, value in asdict(self).items():
            if isinstance(value, (int, float)) and not math.isfinite(value):
                raise ValueError(f"{name} must be finite")
        if not Path(self.input_dem).is_file():
            raise FileNotFoundError(f"DEM not found: {self.input_dem}")
        from .selection_shapes import SHAPES
        if self.footprint not in SHAPES or self.height_mm <= 0:
            raise ValueError("Invalid footprint or model height")
        expected_aspect = math.sqrt(3)/2 if self.footprint == "hexagon" else 1.0
        if self.footprint != "rectangle" and not math.isclose(self.model_size_mm/self.height_mm, expected_aspect, rel_tol=1e-6):
            raise ValueError("模型形状必须保持等比例；圆形和正六边形不可拉伸。 / Footprint proportions must be preserved")
        if self.model_size_mm <= 0 or self.relief_height_mm <= 0:
            raise ValueError("Model size and relief height must be positive")
        if self.mesh_quality not in {"balanced", "fine"}:
            raise ValueError("Mesh quality must be balanced or fine")
        if self.base_thickness_mm <= 0:
            raise ValueError("Base thickness must be positive")
        if not 0.1 <= self.nozzle_diameter_mm <= 2.0:
            raise ValueError("Nozzle diameter must be between 0.1 and 2.0 mm")
        if self.logo_png:
            if not Path(self.logo_png).is_file():
                raise FileNotFoundError(f"Logo not found: {self.logo_png}")
            if self.logo_width_mm <= 0 or self.logo_raise_height_mm <= 0:
                raise ValueError("Logo width and raise height must be positive")
            if not 0 <= self.logo_x_mm <= self.model_size_mm:
                raise ValueError("Logo X must be between 0 and the model size")
            if not 0 <= self.logo_y_mm <= self.height_mm:
                raise ValueError("Logo Y must be between 0 and the model size")
            if self.logo_insert_thickness_mm <= 0:
                raise ValueError("Logo insert thickness must be positive")
            if self.logo_insert_clearance_mm < 0:
                raise ValueError("Logo insert clearance must not be negative")
            if self.logo_pocket_depth_mm <= 0:
                raise ValueError("Logo pocket depth must be positive")
            if self.footprint in {"circle", "hexagon"}:
                from .stl_preview import validate_logo_footprint
                validate_logo_footprint(self)

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, value: dict[str, Any]) -> "StlJob":
        # Read pre-2.0 preview jobs without crashing; their center values cannot
        # preserve the new edge-distance semantics, so use them as X/Y values.
        value = dict(value)
        if "logo_x_mm" not in value and "logo_center_x_mm" in value:
            value["logo_x_mm"] = value.pop("logo_center_x_mm")
        if "logo_y_mm" not in value and "logo_center_y_mm" in value:
            value["logo_y_mm"] = value.pop("logo_center_y_mm")
        return cls(**value)


def v7_config(job: StlJob) -> dict[str, Any]:
    import dem_to_hollow_stl_v7 as v7

    job.validate()
    config = dict(v7.CONFIG)
    config.update(
        input_tif=str(Path(job.input_dem).resolve()),
        output_stl=str(Path(job.output_stl).resolve()),
        output_dir=str(Path(job.output_stl).resolve().parent),
        output_3mf=None,
        write_3mf=False,
        batch_recursive=False,
        profile=job.mesh_quality,
        length_mm=float(job.model_size_mm),
        width_mm=float(job.height_mm),
        force_fit_size=job.model_height_mm is not None or job.footprint in {"circle", "hexagon"},
        footprint=job.footprint,
        z_mode="target_height",
        relief_height_mode="manual",
        target_relief_height_mm=float(job.relief_height_mm),
        base_thickness_mm=float(job.base_thickness_mm),
        nozzle_diameter_mm=float(job.nozzle_diameter_mm),
        validation_mode=False,
        research_mode=False,
        use_logo=bool(job.logo_png),
    )
    if job.logo_png:
        config.update(
            logo_png=str(Path(job.logo_png).resolve()),
            logo_graphic_width_mm=float(job.logo_width_mm),
            logo_left_mm=float(job.logo_x_mm),
            logo_top_mm=float(job.logo_y_mm),
            logo_rotation_deg=float(job.logo_rotation_deg),
            logo_raise_height_mm=float(job.logo_raise_height_mm),
            logo_follow_terrain=bool(job.logo_follow_terrain),
            logo_modular=bool(job.logo_modular),
            logo_insert_thickness_mm=float(job.logo_insert_thickness_mm),
            logo_insert_clearance_mm=float(job.logo_insert_clearance_mm),
            logo_pocket_depth_mm=float(job.logo_pocket_depth_mm),
            logo_magnet_holes=bool(job.logo_magnet_holes),
        )
    return v7.resolved_config(config)
