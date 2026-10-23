"""Cached 2D terrain and Logo preview for the STL MVP."""

from __future__ import annotations

import hashlib
import json
import math
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance

from .stl_job import StlJob, v7_config


PREVIEW_MIN_SIDE_PX = 800
PREVIEW_CACHE_VERSION = 4
_TERRAIN_CACHE_LOCK = threading.Lock()


def relief_to_top_view(relief: np.ndarray) -> np.ndarray:
    """Map STL rows (Y increasing upward) to image rows (downward)."""
    return np.flipud(np.asarray(relief))


def _cache_key(job: StlJob) -> str:
    source = Path(job.input_dem).resolve().stat()
    visible = {
        "input": str(Path(job.input_dem).resolve()),
        "size": source.st_size,
        "mtime": source.st_mtime_ns,
        "model": job.model_size_mm,
        "height": job.height_mm,
        "footprint": job.footprint,
        "north": job.selection_rotation_deg,
        "relief": job.relief_height_mm,
        "quality": job.mesh_quality,
        "preview_version": PREVIEW_CACHE_VERSION,
    }
    return hashlib.sha256(json.dumps(visible, sort_keys=True).encode()).hexdigest()[:20]


def prepare_terrain_preview(job: StlJob, cache_root: Path) -> Path:
    import dem_to_hollow_stl_v7 as v7

    config = v7_config(job)
    directory = cache_root / _cache_key(job)
    output = directory / "terrain.png"
    with _TERRAIN_CACHE_LOCK:
        if output.is_file():
            return output
        directory.mkdir(parents=True, exist_ok=True)
        config["use_logo"] = False
        # Request at least an 800 px model preview whenever the source DEM contains
        # enough samples. output_geometry still caps this at the source resolution.
        requested_pitch = float(job.model_size_mm) / float(PREVIEW_MIN_SIDE_PX - 1)
        dem, geometry = v7.prepare_dem_at_pitch(config, requested_pitch_mm=requested_pitch)
        from .selection_shapes import inside
        yy, xx = np.mgrid[:dem.shape[0], :dem.shape[1]]
        valid = inside(job.footprint, xx, yy, dem.shape[1]-1, dem.shape[0]-1)
        low = float(np.min(dem[valid]))
        span = float(np.max(dem[valid]) - low)
        if span <= 0:
            raise ValueError("DEM is flat")
        relief = np.clip((dem - low) / span, 0, 1) * float(job.relief_height_mm)
        # STL row 0 is model Y=0 (the lower edge). Image row 0 is displayed at the
        # upper edge, so a top-view preview must reverse rows. X already agrees.
        display_relief = relief_to_top_view(relief)
        v7.write_hillshade_preview(
            output,
            display_relief,
            geometry["pitch_x_mm"],
            geometry["pitch_y_mm"],
        )
    return output


def preview_variant_path(job: StlJob, terrain_path: Path) -> Path:
    """Return an immutable output path for one exact Logo configuration."""
    logo_identity = None
    if job.logo_png:
        logo_path = Path(job.logo_png).resolve()
        stat = logo_path.stat()
        logo_identity = (str(logo_path), stat.st_size, stat.st_mtime_ns)
    visible = {
        "logo": logo_identity,
        "width": job.logo_width_mm,
        "x": job.logo_x_mm,
        "y": job.logo_y_mm,
        "rotation": job.logo_rotation_deg,
        "raise": job.logo_raise_height_mm,
        "follow": job.logo_follow_terrain,
        "modular": job.logo_modular,
    }
    digest = hashlib.sha256(json.dumps(visible, sort_keys=True).encode()).hexdigest()[:16]
    return terrain_path.parent / f"combined-{digest}.jpg"


def _logo_rgba(path: Path) -> Image.Image:
    image = Image.open(path).convert("RGBA")
    if image.getextrema()[3] == (255, 255):
        corner = image.getpixel((0, 0))[:3]
        pixels = np.asarray(image).copy()
        difference = np.linalg.norm(pixels[:, :, :3].astype(float) - corner, axis=2)
        pixels[:, :, 3] = np.where(difference > 30, 230, 0).astype(np.uint8)
        image = Image.fromarray(pixels, "RGBA")
    return image


def rotate_logo_for_preview(image: Image.Image, angle_deg: float) -> Image.Image:
    """Use the same positive-counter-clockwise convention as v7/Manifold."""
    return image.rotate(
        float(angle_deg),
        expand=True,
        resample=Image.Resampling.BICUBIC,
    )


def prepared_logo_for_preview(job: StlJob, terrain_size: tuple[int, int]) -> Image.Image:
    """Prepare the exact rotated/cropped Logo used by the composited preview."""
    if not job.logo_png:
        raise ValueError("No Logo selected")
    terrain_width, _terrain_height = terrain_size
    logo = _logo_rgba(Path(job.logo_png))
    target_width = max(1, round(terrain_width * job.logo_width_mm / job.model_size_mm))
    target_height = max(1, round(target_width * logo.height / logo.width))
    logo = logo.resize((target_width, target_height), Image.Resampling.LANCZOS)
    logo = rotate_logo_for_preview(logo, job.logo_rotation_deg)
    alpha_bounds = logo.getchannel("A").getbbox()
    if alpha_bounds is None:
        raise ValueError("Logo PNG is empty")
    return logo.crop(alpha_bounds)


def logo_preview_bounds(job: StlJob, terrain_size: tuple[int, int]) -> tuple[int, int, int, int]:
    """Return the displayed Logo bounds as left, top, right, bottom pixels."""
    logo = prepared_logo_for_preview(job, terrain_size)
    width, height = terrain_size
    x = round(width * job.logo_x_mm / job.model_size_mm)
    y = round(height * job.logo_y_mm / job.height_mm)
    return x, y, x + logo.width, y + logo.height


def logo_position_for_anchor(
    model_size_mm: float,
    logo_size_mm: tuple[float, float],
    target: str,
    model_height_mm: float | None = None,
) -> tuple[float, float]:
    """Place the rotated Logo bounds at a 3×3 top-view anchor."""
    logo_width, logo_height = logo_size_mm
    model_height_mm = model_size_mm if model_height_mm is None else model_height_mm
    horizontal, vertical = target.split("_")
    x = {"left": 0.0, "center": (model_size_mm - logo_width) / 2, "right": model_size_mm - logo_width}[horizontal]
    y = {"top": 0.0, "middle": (model_height_mm - logo_height) / 2, "bottom": model_height_mm - logo_height}[vertical]
    return max(0.0, x), max(0.0, y)


def logo_width_from_pointer(
    pointer_x: float, anchor_x: float, display_width: float, model_size_mm: float,
    *, minimum_mm: float = 2.0,
) -> float:
    """Convert horizontal canvas drag distance to a bounded Logo width."""
    if display_width <= 0 or model_size_mm <= 0:
        return minimum_mm
    return max(minimum_mm, abs(pointer_x - anchor_x) / display_width * model_size_mm)


def logo_rotation_from_pointer(
    pointer_x: float, pointer_y: float, center_x: float, center_y: float,
) -> float:
    """Return preview rotation where dragging upward from center means 0°."""
    return math.degrees(math.atan2(center_x - pointer_x, center_y - pointer_y))


def compose_preview(job: StlJob, terrain_path: Path, output_path: Path) -> Path:
    terrain = Image.open(terrain_path).convert("RGBA")
    from .selection_shapes import inside
    yy, xx = np.mgrid[:terrain.height, :terrain.width]
    mask = inside(job.footprint, xx, yy, terrain.width-1, terrain.height-1)
    pixels = np.asarray(terrain).copy()
    pixels[~mask] = (23, 24, 26, 255)
    terrain = Image.fromarray(pixels)
    if not job.logo_png:
        draw_north(terrain, job.selection_rotation_deg)
        terrain.convert("RGB").save(output_path, quality=92)
        return output_path
    logo = prepared_logo_for_preview(job, terrain.size)
    if job.logo_follow_terrain:
        factor = min(1.35, 1.06 + max(0.0, job.logo_raise_height_mm) * 0.12)
        logo = ImageEnhance.Brightness(logo).enhance(factor)
    else:
        value = round(220 + 30 * min(max(job.logo_raise_height_mm, 0.0), 2.0) / 2.0)
        solid = Image.new("RGBA", logo.size, (value, value, value, 0))
        solid.putalpha(logo.getchannel("A"))
        logo = solid
    x, y, right, bottom = logo_preview_bounds(job, terrain.size)
    if x < 0 or y < 0 or right > terrain.width or bottom > terrain.height:
        raise ValueError("Logo extends outside the model preview")
    if job.logo_modular:
        # Show the real circular pocket footprint in the design/review image.
        # The radius follows the rotated Logo bounds plus the print clearance.
        clearance_px = terrain.width * 0.2 / job.model_size_mm
        diameter = max(right - x, bottom - y) + 2 * clearance_px
        cx = (x + right) / 2
        cy = (y + bottom) / 2
        pocket_box = (
            cx - diameter / 2, cy - diameter / 2,
            cx + diameter / 2, cy + diameter / 2,
        )
        draw = ImageDraw.Draw(terrain)
        draw.ellipse(pocket_box, outline=(227, 161, 75, 255), width=max(2, round(terrain.width / 500)))
    validate_logo_footprint(job, terrain.size)
    terrain.alpha_composite(logo, (x, y))
    draw_north(terrain, job.selection_rotation_deg)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    terrain.convert("RGB").save(output_path, quality=92)
    return output_path


def validate_logo_footprint(job, terrain_size=None):
    """Conservative rotated Logo bounds, and the whole replaceable insert, must fit."""
    if not job.logo_png:
        return
    from shapely.geometry import box, Point
    from .selection_shapes import footprint
    if terrain_size is None:
        terrain_size = (2000, max(2, round(2000*job.height_mm/job.model_size_mm)))
    x0, y0, x1, y1 = logo_preview_bounds(job, terrain_size)
    sx, sy = job.model_size_mm/terrain_size[0], job.height_mm/terrain_size[1]
    bounds = (x0*sx, job.height_mm-y1*sy, x1*sx, job.height_mm-y0*sy)
    occupied = box(*bounds)
    if job.logo_modular:
        occupied = Point((bounds[0]+bounds[2])/2, (bounds[1]+bounds[3])/2).buffer(
            max(bounds[2]-bounds[0], bounds[3]-bounds[1])/2+job.logo_insert_clearance_mm, quad_segs=64)
    if not footprint(job.footprint, job.model_size_mm, job.height_mm).buffer(1e-6).covers(occupied):
        raise ValueError("Logo 或嵌件超出模型轮廓，请向中心移动或缩小。 / Logo or insert extends outside the footprint")


def draw_north(image, clockwise_angle):
    """North in the rotated model frame: angle 90 means it points left."""
    draw = ImageDraw.Draw(image)
    scale = max(.35, min(image.size)/800)
    cx, cy = 45*scale, 45*scale
    theta = math.radians(clockwise_angle)
    dx, dy = -math.sin(theta)*23*scale, -math.cos(theta)*23*scale
    tip = (cx+dx, cy+dy)
    draw.line((cx, cy, *tip), fill=(23,24,26), width=max(3, round(4*scale)))
    draw.line((cx, cy, *tip), fill=(240,245,250), width=max(1, round(2*scale)))
    length = max(1, math.hypot(dx,dy))
    ux, uy = dx/length, dy/length
    draw.polygon((tip, (tip[0]-ux*9*scale-uy*4*scale, tip[1]-uy*9*scale+ux*4*scale),
                  (tip[0]-ux*9*scale+uy*4*scale, tip[1]-uy*9*scale-ux*4*scale)), fill=(100,180,255))
    draw.text((cx+5*scale, cy+7*scale), 'N', fill=(240,245,250), stroke_width=1, stroke_fill=(23,24,26))
