"""Display detail must not change source pixels or selection coordinates."""
import os
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np
import rasterio
from affine import Affine
from PIL import Image
from rasterio.transform import from_origin
import pytest

from dem_cropper.raster_service import create_or_load_preview
from dem_cropper.terrain_basemap import hillshade, detail_request, read_detail, MAX_DETAIL_EDGE


@pytest.fixture
def terrain(tmp_path):
    y, x = np.mgrid[:512, :1024]
    data = (800 * np.sin(x / 7) * np.cos(y / 9)).astype('float32')
    path = tmp_path / 'terrain.tif'
    with rasterio.open(path, 'w', driver='GTiff', width=1024, height=512,
                       count=1, dtype='float32', crs='EPSG:3857',
                       transform=from_origin(0, 5120, 10, 10), nodata=-9999) as dst:
        dst.write(data, 1)
    preview = create_or_load_preview(path, preview_width=128, preview_height=64,
                                     cache_root=tmp_path / 'cache')
    return preview, data


def test_shade_flat_nodata_and_light_direction():
    transform = from_origin(0, 0, 10, 10)
    flat = np.full((20, 20), 500, dtype='float32')
    reference = hillshade(flat, transform)
    masked = np.ma.array(flat, mask=False)
    masked.mask[10, 10] = True
    shaded = hillshade(masked, transform)
    assert shaded[10, 10] == 0
    assert np.array_equal(shaded[~masked.mask], reference[~masked.mask])
    slope = np.tile(np.arange(20, dtype='float32'), (20, 1)) * 5
    assert hillshade(slope, transform)[10, 10] > hillshade(-slope, transform)[10, 10]
    assert hillshade(np.ones((1, 1)), transform).shape == (1, 1)


def test_detail_is_native_and_source_unchanged(terrain):
    preview, data = terrain
    req = detail_request(preview, (20, 10, 60, 40), (640, 480))
    assert req.level == 1
    image, bounds = read_detail(preview, req, 'terrain')
    native = hillshade(data, Affine(*preview.dem.transform[:6]), rasterio.crs.CRS.from_epsg(3857))
    left, top, right, bottom = [round(v*8) for v in bounds]
    np.testing.assert_array_equal(np.asarray(image), native[top:bottom, left:right])
    with rasterio.open(preview.dem.path) as src:
        np.testing.assert_array_equal(src.read(1), data)
    assert image.width > (bounds[2]-bounds[0])


def test_detail_bounds_and_sampling_levels(terrain):
    preview, _ = terrain
    assert detail_request(preview, (0, 0, 128, 64), (128, 64)) is None
    levels = []
    for screen in ((256, 128), (512, 256), (1024, 512), (20000, 20000)):
        req = detail_request(preview, (0, 0, 128, 64), screen)
        levels.append(req.level)
        image, bounds = read_detail(preview, req, 'gray')
        assert max(image.size) <= MAX_DETAIL_EDGE
        assert bounds == (0, 0, 128, 64)
    assert levels == [4, 2, 1, 1]
    assert detail_request(preview, (-100, -100, -50, -50), (500, 500)) is None


def test_cache_validates_both_styles(terrain):
    preview, _ = terrain
    options = dict(preview_width=128, preview_height=64, cache_root=preview.image_path.parent.parent)
    assert create_or_load_preview(preview.dem.path, **options).cache_hit
    preview.terrain_path.write_bytes(b'broken')
    regenerated = create_or_load_preview(preview.dem.path, **options)
    assert not regenerated.cache_hit
    with Image.open(regenerated.terrain_path) as image:
        assert image.size == (128, 64)


@pytest.mark.skipif(os.environ.get('RUN_GUI_TESTS') != '1', reason='requires desktop')
def test_canvas_preserves_selection_and_rejects_stale_detail(terrain):
    import tkinter as tk
    from dem_cropper.canvas_view import DemCanvas
    from dem_cropper.coordinates import ImageSelection
    preview, _ = terrain
    root = tk.Tk()
    root.geometry('640x400')
    canvas = DemCanvas(root)
    canvas.pack(fill='both', expand=True)
    root.update()
    started, release = threading.Event(), threading.Event()
    original_read = read_detail
    def slow_read(*args):
        started.set()
        release.wait(3)
        return original_read(*args)
    def spin(predicate, seconds=4):
        deadline = time.monotonic()+seconds
        while not predicate() and time.monotonic() < deadline:
            root.update()
            time.sleep(.01)
        assert predicate()
    try:
        with patch('dem_cropper.canvas_view.read_detail', side_effect=slow_read):
            canvas.set_basemap(preview)
            canvas.selection = ImageSelection(20, 10, 60, 40)
            selection = canvas.selection
            view = canvas.viewport
            spin(started.is_set)
            canvas.set_basemap_style('gray')
            assert canvas.selection == selection
            assert canvas.viewport == view
            release.set()
            spin(lambda: not canvas._detail_busy and canvas._detail_timer is None and canvas._detail is not None)
            assert all(key[0] == 'gray' for key in canvas._detail_cache)
            assert canvas.selection == selection
            assert canvas.viewport == view
            canvas.clear_basemap()
            assert canvas._detail is None
            assert not canvas._detail_cache
    finally:
        release.set()
        root.destroy()


@pytest.mark.skipif(os.environ.get('RUN_GUI_TESTS') != '1', reason='requires desktop')
def test_trackpad_pan_tool_preserves_selection_and_resets_space(tmp_path):
    import tkinter as tk
    from types import SimpleNamespace
    from dem_cropper.canvas_view import DemCanvas
    from dem_cropper.coordinates import ImageSelection
    root = tk.Tk()
    root.geometry('640x400')
    canvas = DemCanvas(root)
    canvas.pack(fill='both', expand=True)
    path = tmp_path / 'map.png'
    Image.new('L', (1000, 500), 150).save(path)
    try:
        root.update()
        canvas.set_image(path)
        root.update()
        canvas.viewport = canvas.viewport.zoom_at(320, 200, 4)
        canvas._render()
        selection = ImageSelection(400, 200, 500, 250)
        canvas.selection = selection
        before = canvas.viewport
        canvas.set_pan_mode(True)
        canvas.event_generate('<ButtonPress-1>', x=320, y=200)
        canvas.event_generate('<B1-Motion>', x=365, y=230)
        canvas.event_generate('<ButtonRelease-1>', x=365, y=230)
        assert canvas.viewport.offset_x == before.offset_x + 45
        assert canvas.viewport.offset_y == before.offset_y + 30
        assert canvas.selection == selection
        assert canvas.viewport.scale == before.scale
        canvas.set_pan_mode(False)
        canvas.event_generate('<ButtonPress-1>', x=100, y=100)
        canvas.event_generate('<B1-Motion>', x=180, y=160)
        canvas.event_generate('<ButtonRelease-1>', x=180, y=160)
        assert canvas.selection != selection
        before = canvas.viewport
        canvas._on_space_press(SimpleNamespace())
        canvas.event_generate('<ButtonPress-1>', x=320, y=200)
        canvas.event_generate('<B1-Motion>', x=340, y=200)
        assert canvas.viewport.offset_x == before.offset_x + 20
        canvas._on_focus_out(SimpleNamespace())
        assert not canvas._space_down
        assert canvas._pan_origin is None
        before = canvas.viewport
        canvas.set_pan_mode(True)
        canvas.set_interaction_enabled(False)
        canvas.event_generate('<ButtonPress-1>', x=320, y=200)
        canvas.event_generate('<B1-Motion>', x=360, y=240)
        assert canvas.viewport == before
    finally:
        root.destroy()
