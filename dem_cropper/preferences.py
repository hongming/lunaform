"""Small, non-sensitive user preference store for STL controls."""

from __future__ import annotations

import json
import os
from pathlib import Path


DEFAULTS: dict[str, object] = {
    "language": "zh",
    "show_welcome": True,
    "lunar_labels_enabled": True,
    "lunar_label_density": "standard",
    "lunar_label_classes": [
        "crater", "basin", "mare", "seas", "mons", "linear", "special",
    ],
    "lunar_label_satellites": True,
    "lunar_label_satellite_short": False,
    "model_size_mm": 200.0,
    "relief_height_mm": 15.0,
    "mesh_quality": "balanced",
    "base_thickness_mm": 1.0,
    "nozzle_diameter_mm": 0.4,
    "logo_width_mm": 16.0,
    "logo_x_mm": 0.0,
    "logo_y_mm": 0.0,
    "logo_rotation_deg": 0.0,
    "logo_raise_height_mm": 0.5,
    "logo_follow_terrain": False,
    "logo_modular": False,
    "logo_insert_thickness_mm": 2.0,
    "logo_insert_clearance_mm": 0.25,
    "logo_pocket_depth_mm": 2.5,
    "logo_magnet_holes": False,
    "last_input_dir": "",
    "last_output_dir": "",
    "last_logo_dir": "",
}


def default_preferences_path() -> Path:
    return Path.home() / "Library" / "Application Support" / "Lunar DEM Cropper" / "preferences.json"


def load_preferences(path: Path | None = None) -> dict[str, object]:
    target = path or default_preferences_path()
    try:
        loaded = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return dict(DEFAULTS)
    values = {**DEFAULTS, **{key: value for key, value in loaded.items() if key in DEFAULTS}}
    # Migrate the first experimental modular-Logo defaults to the production
    # fit recommended for FDM expansion and glue clearance.
    if values.get("logo_insert_clearance_mm") == 0.2:
        values["logo_insert_clearance_mm"] = 0.25
    if values.get("logo_pocket_depth_mm") == 1.0:
        values["logo_pocket_depth_mm"] = 2.5
    return values


def save_preferences(values: dict[str, object], path: Path | None = None) -> Path:
    target = path or default_preferences_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(f".tmp-{os.getpid()}")
    payload = {key: values.get(key, default) for key, default in DEFAULTS.items()}
    temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, target)
    return target
