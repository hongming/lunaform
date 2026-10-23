"""Inspect and clear only the two application-owned preview cache directories."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path


CACHE_NAMES = (".dem_cropper_cache", ".stl_preview_cache")


@dataclass(frozen=True)
class CacheSummary:
    paths: tuple[Path, ...]
    file_count: int
    size_bytes: int


def cache_paths_for_sources(sources: list[Path | None]) -> tuple[Path, ...]:
    paths: list[Path] = []
    for source in sources:
        if source is None:
            continue
        parent = source.expanduser().resolve().parent
        for name in CACHE_NAMES:
            candidate = parent / name
            if candidate not in paths:
                paths.append(candidate)
    return tuple(paths)


def summarize_caches(paths: tuple[Path, ...]) -> CacheSummary:
    count = 0
    size = 0
    for root in paths:
        if not root.is_dir():
            continue
        for item in root.rglob("*"):
            if item.is_file():
                try:
                    size += item.stat().st_size
                    count += 1
                except OSError:
                    pass
    return CacheSummary(paths, count, size)


def clear_caches(paths: tuple[Path, ...]) -> CacheSummary:
    allowed = [path for path in paths if path.name in CACHE_NAMES]
    for path in allowed:
        if path.is_dir():
            shutil.rmtree(path)
    return summarize_caches(tuple(allowed))


def format_bytes(value: int) -> str:
    amount = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if amount < 1024 or unit == "TB":
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TB"
