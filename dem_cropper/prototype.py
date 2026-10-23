"""Command-line prototype for phase A core-data validation."""

from __future__ import annotations

import argparse
import json

from .models import CropWindow
from .raster_service import create_or_load_preview, crop_geotiff, inspect_dem


def _progress(value: float, message: str) -> None:
    print(f"[{value * 100:6.2f}%] {message}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Lunar DEM Cropper data prototype")
    subparsers = parser.add_subparsers(dest="command", required=True)

    info = subparsers.add_parser("info", help="Print DEM metadata")
    info.add_argument("source")

    preview = subparsers.add_parser("preview", help="Create or reuse preview cache")
    preview.add_argument("source")
    preview.add_argument("--width", type=int, default=3600)
    preview.add_argument("--height", type=int, default=1800)
    preview.add_argument("--force", action="store_true")

    crop = subparsers.add_parser("crop", help="Crop an integer pixel window")
    crop.add_argument("source")
    crop.add_argument("output")
    crop.add_argument("col", type=int)
    crop.add_argument("row", type=int)
    crop.add_argument("width", type=int)
    crop.add_argument("height", type=int)
    crop.add_argument("--overwrite", action="store_true")

    args = parser.parse_args()
    if args.command == "info":
        print(json.dumps(inspect_dem(args.source).to_json(), ensure_ascii=False, indent=2))
    elif args.command == "preview":
        result = create_or_load_preview(
            args.source,
            preview_width=args.width,
            preview_height=args.height,
            force=args.force,
            progress=_progress,
        )
        print(
            json.dumps(
                {
                    "image_path": str(result.image_path),
                    "metadata_path": str(result.metadata_path),
                    "cache_hit": result.cache_hit,
                    "stretch": [result.stretch_min, result.stretch_max],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    elif args.command == "crop":
        result = crop_geotiff(
            args.source,
            args.output,
            CropWindow(args.col, args.row, args.width, args.height),
            overwrite=args.overwrite,
            progress=_progress,
        )
        print(json.dumps(result.__dict__, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
