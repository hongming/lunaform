"""Shared footprint geometry. Rotation is clockwise from local lunar north."""
from __future__ import annotations
import math
import numpy as np
from affine import Affine
from rasterio.crs import CRS
from rasterio.warp import transform
from .models import LocalRegionSpec

SHAPES = ('square', 'rectangle', 'circle', 'hexagon')


def shape_aspect(shape, rectangle_ratio=1.5):
    if shape not in SHAPES:
        raise ValueError('Unknown selection shape')
    return rectangle_ratio if shape == 'rectangle' else math.sqrt(3)/2 if shape == 'hexagon' else 1.0


def outline(shape, width, height, samples=128):
    """Counterclockwise points in model coordinates (Y upward)."""
    if shape == 'circle':
        angles = np.linspace(0, 2*math.pi, samples, endpoint=False)
        return np.column_stack((width/2 + width/2*np.cos(angles), height/2 + height/2*np.sin(angles)))
    if shape == 'hexagon':
        return np.array([(width, height*.25), (width, height*.75), (width/2, height),
                         (0, height*.75), (0, height*.25), (width/2, 0)])
    return np.array([(0, 0), (width, 0), (width, height), (0, height)], dtype=float)


def footprint(shape, width, height):
    from shapely.geometry import Polygon
    return Polygon(outline(shape, width, height))


def inside(shape, x, y, width, height, tolerance=1e-8):
    u, v = np.asarray(x)/width, np.asarray(y)/height
    result = (u >= -tolerance) & (u <= 1+tolerance) & (v >= -tolerance) & (v <= 1+tolerance)
    if shape == 'circle':
        result &= (2*u-1)**2 + (2*v-1)**2 <= 1+tolerance
    elif shape == 'hexagon':
        result &= np.abs(v-.5) <= .5 - .5*np.abs(u-.5) + tolerance
    return result


def local_crs(spec):
    return CRS.from_proj4(f'+proj=stere +lat_0={spec.center_latitude:.12f} '
        f'+lon_0={spec.center_longitude:.12f} +k=1 +x_0=0 +y_0=0 +R=1737400 +units=m +no_defs')


def region_transform(spec, cols, rows):
    return Affine.rotation(-spec.rotation_deg) * Affine.translation(-spec.width_metres/2, spec.height_metres/2) * Affine.scale(spec.width_metres/cols, -spec.height_metres/rows)


def source_info(path):
    import rasterio
    with rasterio.open(path) as src:
        tags = src.tags()
        width = float(tags.get('WIDTH_METRES', math.hypot(src.transform.a, src.transform.d)*src.width))
        height = float(tags.get('HEIGHT_METRES', math.hypot(src.transform.b, src.transform.e)*src.height))
        if not all(math.isfinite(value) and value > 0 for value in (width,height)):
            raise ValueError('DEM physical dimensions must be finite and positive')
        shape = tags.get('SELECTION_SHAPE', 'square' if math.isclose(width,height,rel_tol=1e-6) else 'rectangle')
        if shape not in SHAPES:
            shape = 'rectangle'
        return dict(shape=shape, aspect=width/height, rotation_deg=float(tags.get('ROTATION_DEG', 0)),
                    center_longitude=tags.get('CENTER_LONGITUDE'), center_latitude=tags.get('CENTER_LATITUDE'),
                    width_metres=width, height_metres=height)


def region_from_selection(selection, preview, shape, angle, aspect):
    """Derive a local metric frame from the selected map centre and vertical extent."""
    dem = preview.dem
    affine = Affine(*dem.transform[:6])
    sx, sy = dem.width/preview.width, dem.height/preview.height
    cx, cy = (selection.left+selection.right)/2, (selection.top+selection.bottom)/2
    wx, wy = affine * (cx*sx, cy*sy)
    geographic = CRS.from_proj4('+proj=longlat +R=1737400 +no_defs')
    if not dem.crs_wkt:
        raise ValueError('DEM requires a lunar coordinate reference system')
    lon, lat = transform(dem.crs_wkt, geographic, [wx], [wy])
    seed = LocalRegionSpec(lon[0], lat[0], 1, 1, dem.pixel_height, shape, angle)
    north = affine*(cx*sx, selection.top*sy)
    south = affine*(cx*sx, selection.bottom*sy)
    x, y = transform(dem.crs_wkt, local_crs(seed), [north[0], south[0]], [north[1], south[1]])
    height = math.hypot(x[1]-x[0], y[1]-y[0])
    return LocalRegionSpec(lon[0], lat[0], height*aspect, height,
        min(math.hypot(affine.a, affine.d), math.hypot(affine.b, affine.e)), shape, angle % 360)


def map_points(spec, preview, points):
    points = np.asarray(points, dtype=float)
    c, s = math.cos(math.radians(spec.rotation_deg)), math.sin(math.radians(spec.rotation_deg))
    u, v = points[:, 0]-spec.width_metres/2, points[:, 1]-spec.height_metres/2
    x, y = transform(local_crs(spec), preview.dem.crs_wkt, (c*u+s*v).tolist(), (-s*u+c*v).tolist())
    inverse = ~Affine(*preview.dem.transform[:6])
    cols = inverse.a*np.array(x)+inverse.b*np.array(y)+inverse.c
    rows = inverse.d*np.array(x)+inverse.e*np.array(y)+inverse.f
    return np.column_stack((cols*preview.width/preview.dem.width, rows*preview.height/preview.dem.height))


def unmap_points(spec, preview, points):
    """Map overview points into the rotated model's metric frame."""
    points = np.asarray(points, dtype=float)
    affine = Affine(*preview.dem.transform[:6])
    col = points[:, 0]*preview.dem.width/preview.width
    row = points[:, 1]*preview.dem.height/preview.height
    wx = affine.a*col+affine.b*row+affine.c
    wy = affine.d*col+affine.e*row+affine.f
    x, y = transform(preview.dem.crs_wkt, local_crs(spec), wx.tolist(), wy.tolist())
    c, s = math.cos(math.radians(spec.rotation_deg)), math.sin(math.radians(spec.rotation_deg))
    return np.column_stack((c*np.array(x)-s*np.array(y)+spec.width_metres/2,
                            s*np.array(x)+c*np.array(y)+spec.height_metres/2))
