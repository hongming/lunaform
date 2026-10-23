"""Post-generation structural checks and a compact user-facing STL summary."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import trimesh


def validate_stl(path: Path, expected_side_mm: float | tuple[float, float]) -> dict[str, object]:
    # STL stores triangle vertices independently; processing merges coincident
    # vertices so watertightness reflects the actual closed surface.
    loaded = trimesh.load_mesh(path, process=True)
    if isinstance(loaded, trimesh.Scene):
        if not loaded.geometry:
            raise ValueError("Generated STL contains no geometry")
        mesh = trimesh.util.concatenate(tuple(loaded.geometry.values()))
    else:
        mesh = loaded
    dimensions = np.asarray(mesh.bounds[1] - mesh.bounds[0], dtype=float)
    watertight = bool(mesh.is_watertight)
    volume = float(mesh.volume)
    expected = np.asarray(expected_side_mm if isinstance(expected_side_mm, (tuple, list)) else (expected_side_mm, expected_side_mm), dtype=float)
    xy_tolerance = max(0.05, float(np.max(expected)) * 0.002)
    xy_ok = bool(np.all(np.abs(dimensions[:2] - expected) <= xy_tolerance))
    valid = watertight and volume > 0 and xy_ok and len(mesh.faces) > 0
    return {
        "valid": valid,
        "watertight": watertight,
        "positive_volume": volume > 0,
        "xy_size_ok": xy_ok,
        "dimensions_mm": [round(float(value), 3) for value in dimensions],
        "volume_mm3": round(volume, 3),
        "triangle_count": int(len(mesh.faces)),
    }
