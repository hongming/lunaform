"""Display-only terrain shading and bounded, power-of-two viewport reads.

All rectangles remain in overview pixel-edge coordinates. Source elevations are
read-only; neither display exaggeration nor contrast enters the export pipeline.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import rasterio
from affine import Affine
from PIL import Image
from rasterio.enums import Resampling
from rasterio.windows import Window

from .models import PreviewResult

RENDERER_VERSION = 1
MAX_DETAIL_EDGE = 1536


def hillshade(values, transform: Affine, crs=None) -> np.ndarray:
    data = np.ma.masked_invalid(np.ma.asarray(values, dtype=np.float32))
    mask = np.ma.getmaskarray(data)
    raw = data.filled(0)
    # Replicated edges support one-pixel rasters and avoid fabricated cliffs.
    padded = np.pad(raw, 1, mode="edge")
    invalid = np.pad(mask, 1, mode="edge")
    left, right = padded[1:-1, :-2], padded[1:-1, 2:]
    up, down = padded[:-2, 1:-1], padded[2:, 1:-1]
    dc = (np.where(invalid[1:-1, 2:], raw, right) -
          np.where(invalid[1:-1, :-2], raw, left)) / 2
    dr = (np.where(invalid[2:, 1:-1], raw, down) -
          np.where(invalid[:-2, 1:-1], raw, up)) / 2
    det = transform.a * transform.e - transform.b * transform.d
    if abs(det) < 1e-15:
        raise ValueError("DEM has a singular pixel transform")
    east = (transform.e * dc - transform.d * dr) / det
    north = (-transform.b * dc + transform.a * dr) / det
    if crs:
        projection = crs.to_dict()
        radius = float(projection.get("R", projection.get("a", 1737400)))
        if crs.is_geographic or projection.get("proj") == "eqc":
            rows = np.arange(raw.shape[0], dtype=np.float32) + .5
            y = transform.f + rows * transform.e
            if crs.is_geographic:
                latitude = np.deg2rad(y)
                east /= radius * math.pi / 180
                north /= radius * math.pi / 180
            else:
                latitude = y / radius + math.radians(float(projection.get("lat_0", 0)))
                east *= math.cos(math.radians(float(projection.get("lat_ts", 0))))
            # Longitude degenerates at the poles; bound the display correction.
            east /= np.maximum(.05, np.abs(np.cos(latitude)))[:, None]
        elif crs.is_projected:
            factor = crs.linear_units_factor[1]
            east /= factor
            north /= factor
    # Fixed display-only relief enhancement; no per-window contrast pumping.
    east *= 5.0
    north *= 5.0
    norm = np.sqrt(1 + east * east + north * north)
    light = np.zeros(raw.shape, dtype=np.float32)
    for azimuth, weight in ((315, .55), (270, .15), (225, .15), (360, .15)):
        az = math.radians(azimuth)
        light += weight * np.maximum(0, (.70710678 - .70710678 *
            (east * math.sin(az) + north * math.cos(az))) / norm)
    result = np.rint(np.clip(.12 + .88 * light, 0, 1) * 254 + 1).astype(np.uint8)
    result[mask] = 0
    return result


@dataclass(frozen=True)
class DetailRequest:
    col: int
    row: int
    width: int
    height: int
    level: int


def detail_request(preview: PreviewResult, bounds, screen_size) -> DetailRequest | None:
    sx, sy = preview.dem.width / preview.width, preview.dem.height / preview.height
    left, top, right, bottom = bounds
    left, top = max(0, left * sx), max(0, top * sy)
    right, bottom = min(preview.dem.width, right * sx), min(preview.dem.height, bottom * sy)
    if right <= left or bottom <= top:
        return None
    desired = max((right-left) / max(1, screen_size[0]),
                  (bottom-top) / max(1, screen_size[1]), 1)
    level = max(1, 2 ** int(math.floor(math.log2(desired))))
    if level >= max(sx, sy):
        return None
    # Quantization stabilizes requests; halo pixels supply real gradient neighbours.
    while True:
        col = max(0, (int(left) // level - 2) * level)
        row = max(0, (int(top) // level - 2) * level)
        end_col = min(preview.dem.width, (math.ceil(right / level) + 2) * level)
        end_row = min(preview.dem.height, (math.ceil(bottom / level) + 2) * level)
        if max(math.ceil((end_col-col)/level), math.ceil((end_row-row)/level)) <= MAX_DETAIL_EDGE:
            return DetailRequest(col, row, end_col-col, end_row-row, level)
        level *= 2


def read_detail(preview: PreviewResult, request: DetailRequest, style: str):
    window = Window(request.col, request.row, request.width, request.height)
    width = math.ceil(request.width / request.level)
    height = math.ceil(request.height / request.level)
    with rasterio.Env(GDAL_CACHEMAX=64 * 1024 * 1024), rasterio.open(preview.dem.path) as src:
        values = src.read(1, window=window, out_shape=(height, width),
                          masked=True, resampling=Resampling.bilinear)
        transform = src.window_transform(window) * Affine.scale(window.width/width, window.height/height)
        if style == "terrain":
            pixels = hillshade(values, transform, src.crs)
        else:
            values = np.ma.masked_invalid(values)
            pixels = np.rint(np.clip((values.filled(preview.stretch_min) - preview.stretch_min) /
                max(1e-10, preview.stretch_max-preview.stretch_min), 0, 1) * 254 + 1).astype(np.uint8)
            pixels[np.ma.getmaskarray(values)] = 0
    # Discard the outer derivative pixel except where it is the actual DEM edge.
    x0, y0 = int(request.col > 0), int(request.row > 0)
    x1 = width - int(request.col + request.width < preview.dem.width)
    y1 = height - int(request.row + request.height < preview.dem.height)
    sx, sy = preview.width/preview.dem.width, preview.height/preview.dem.height
    bounds = ((request.col + x0*window.width/width)*sx,
              (request.row + y0*window.height/height)*sy,
              (request.col + x1*window.width/width)*sx,
              (request.row + y1*window.height/height)*sy)
    return Image.fromarray(pixels[y0:y1, x0:x1]), bounds
