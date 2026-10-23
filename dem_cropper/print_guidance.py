"""Small, slicer-neutral recommendations for lunar relief models."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .stl_job import StlJob


@dataclass(frozen=True)
class PrintGuidance:
    layer_height: str
    infill: str = "5–10%"
    supports: bool = False
    caution: str | None = None


def guidance_for(job: StlJob) -> PrintGuidance:
    """Return conservative starting points; the slicer remains authoritative."""
    nozzle = job.nozzle_diameter_mm
    if nozzle <= 0.25:
        layer = "0.08–0.12 mm"
    elif nozzle <= 0.45:
        layer = "0.12–0.16 mm" if job.mesh_quality == "fine" else "0.16–0.20 mm"
    else:
        layer = "0.20–0.28 mm"

    caution = None
    if job.model_size_mm >= 180 and job.base_thickness_mm < 1.2:
        caution = "large_thin_base"
    elif job.logo_png and job.logo_raise_height_mm < nozzle * 0.5:
        caution = "small_logo_relief"
    return PrintGuidance(layer_height=layer, caution=caution)


def find_bambu_studio(candidates: tuple[Path, ...] | None = None) -> Path | None:
    """Locate the standard macOS Bambu Studio application bundle."""
    paths = candidates or (
        Path("/Applications/BambuStudio.app"),
        Path.home() / "Applications/BambuStudio.app",
    )
    return next((path for path in paths if path.is_dir()), None)
