"""Preview cache location, identity and validation helpers."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from PIL import Image

from .models import DemMetadata

CACHE_FORMAT_VERSION = 1


def cache_signature(
    dem: DemMetadata,
    preview_width: int,
    preview_height: int,
    lower_percentile: float,
    upper_percentile: float,
) -> dict[str, Any]:
    return {
        "cache_format_version": CACHE_FORMAT_VERSION,
        "source_path": str(dem.path),
        "source_size": dem.file_size,
        "source_modified_ns": dem.modified_ns,
        "preview_width": preview_width,
        "preview_height": preview_height,
        "lower_percentile": lower_percentile,
        "upper_percentile": upper_percentile,
    }


def cache_key(signature: dict[str, Any]) -> str:
    payload = json.dumps(signature, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def default_cache_root(source_path: Path) -> Path:
    adjacent = source_path.parent / ".dem_cropper_cache"
    try:
        adjacent.mkdir(parents=True, exist_ok=True)
        probe = adjacent / ".write_test"
        with probe.open("wb"):
            pass
        probe.unlink()
        return adjacent
    except OSError:
        fallback = (
            Path.home()
            / "Library"
            / "Caches"
            / "LunarDEMCropper"
        )
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def cache_paths(cache_root: Path, signature: dict[str, Any]) -> tuple[Path, Path]:
    directory = cache_root / cache_key(signature)
    return directory / "preview.png", directory / "preview.json"


def load_valid_cache(
    image_path: Path,
    metadata_path: Path,
    expected_signature: dict[str, Any],
) -> dict[str, Any] | None:
    try:
        document = json.loads(metadata_path.read_text(encoding="utf-8"))
        if document.get("signature") != expected_signature:
            return None
        with Image.open(image_path) as image:
            image.load()
            image_size = image.size
        expected_shape = (
            expected_signature["preview_width"],
            expected_signature["preview_height"],
        )
        if image_size != expected_shape:
            return None
        if not isinstance(document.get("stretch_min"), (int, float)):
            return None
        if not isinstance(document.get("stretch_max"), (int, float)):
            return None
        return document
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None


def atomic_write_json(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(
            json.dumps(document, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
