"""Tests for the Tsukikage-derived lunar landform label overlay."""

from __future__ import annotations

from pathlib import Path

import pytest

from dem_cropper.coordinates import Viewport
from dem_cropper.lunar_labels import (
    FEATURE_CLASSES,
    class_label,
    feature_class,
    feature_full_name,
    features_in_selection,
    label_text,
    layout_labels,
    load_catalogue,
    load_outline_index,
    normalise_classes,
    normalise_density,
    project_features,
    project_outlines,
    search_catalogue,
)
from dem_cropper.coordinates import ImageSelection
from dem_cropper.raster_service import inspect_dem

ROOT = Path("/Users/stellartalk/Documents/dem2stl")
GLOBAL_DEM = ROOT / "Lunar_LRO_LOLA_Global_LDEM_118m_Mar2014.tif"
LOCAL_DEM = ROOT / "02｜哥白尼环形山.tif"


def test_catalogue_loads_with_calibrated_crater_and_chinese_name():
    features = load_catalogue()
    assert len(features) > 10_000
    copernicus = next(f for f in features if f.name_en == "Copernicus")
    assert copernicus.name_zh == "哥白尼"
    assert copernicus.calibrated
    assert copernicus.priority
    assert label_text(copernicus, "zh") == "哥白尼"
    assert label_text(copernicus, "en") == "Copernicus"


def test_english_basin_name_is_title_cased():
    features = load_catalogue()
    basin = next(f for f in features if f.name_en == "MUTUS-VLACQ IMPACT BASIN")
    assert label_text(basin, "en") == "Mutus-Vlacq Impact Basin"
    assert label_text(basin, "zh") == "穆图斯-弗拉克盆地"


def test_satellite_crater_caption_is_normalised():
    features = load_catalogue()
    satellite = next(f for f in features if f.name_en == "Copernicus A")
    assert label_text(satellite, "zh") == "哥白尼 A"
    assert label_text(satellite, "en") == "Copernicus A"


@pytest.mark.skipif(not GLOBAL_DEM.is_file(), reason="global LOLA DEM is not present")
def test_global_dem_projection_matches_known_position():
    dem = inspect_dem(GLOBAL_DEM)
    features = load_catalogue()
    projected = project_features(features, dem, 3600, 1800)
    assert len(projected) > 8_000
    copernicus = next(p for p in projected if p.feature.name_en == "Copernicus")
    # -20.09°, 9.65° on a 2:1 3600×1800 equirectangular preview.
    assert copernicus.x == pytest.approx(1599.1, abs=3.0)
    assert copernicus.y == pytest.approx(803.5, abs=3.0)
    assert copernicus.rx > 10 and copernicus.ry > 10


@pytest.mark.skipif(not LOCAL_DEM.is_file(), reason="local Copernicus DEM is not present")
def test_local_stereographic_dem_projection():
    dem = inspect_dem(LOCAL_DEM)
    features = load_catalogue()
    preview_w, preview_h = 3600, 1800
    projected = project_features(features, dem, preview_w, preview_h)
    assert projected, "the local tile should contain at least Copernicus"
    copernicus = next(p for p in projected if p.feature.name_en == "Copernicus")
    assert 0 <= copernicus.x <= preview_w
    assert 0 <= copernicus.y <= preview_h
    assert copernicus.rx > 0 and copernicus.ry > 0


@pytest.mark.skipif(not GLOBAL_DEM.is_file(), reason="global LOLA DEM is not present")
def test_layout_places_non_overlapping_labels_inside_canvas():
    dem = inspect_dem(GLOBAL_DEM)
    projected = project_features(load_catalogue(), dem, 3600, 1800)
    viewport = Viewport.fitted(3600, 1800, 1000, 600)
    placements = layout_labels(projected, viewport, 1000, 600, language="zh")
    assert 0 < len(placements) <= 64
    assert any(p.feature.name_en == "Copernicus" for p in placements)
    for placement in placements:
        left, top, right, bottom = placement.box
        assert 0 <= left < right <= 1000
        assert 0 <= top < bottom <= 600
    for i, first in enumerate(placements):
        for second in placements[i + 1:]:
            a, b = first.box, second.box
            overlap = not (
                a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1]
            )
            assert not overlap, (first.text, second.text)


@pytest.mark.skipif(not GLOBAL_DEM.is_file(), reason="global LOLA DEM is not present")
def test_zoom_shows_more_smaller_craters():
    dem = inspect_dem(GLOBAL_DEM)
    projected = project_features(load_catalogue(), dem, 3600, 1800)
    fit = Viewport.fitted(3600, 1800, 1000, 600)
    zoomed = fit.zoom_at(450, 280, 8.0)
    fit_labels = layout_labels(projected, fit, 1000, 600)
    zoom_labels = layout_labels(projected, zoomed, 1000, 600)
    assert zoom_labels
    fit_names = {p.feature.name_en for p in fit_labels}
    zoom_names = {p.feature.name_en for p in zoom_labels}
    assert zoom_names != fit_names

def test_feature_classes_cover_every_catalogue_row():
    features = load_catalogue()
    classes = {feature_class(feature) for feature in features}
    assert classes == set(FEATURE_CLASSES)
    sample = {feature.kind: feature_class(feature) for feature in features}
    assert sample["Crater"] == "crater"
    assert sample["Basin"] == "basin"
    assert sample["Mare"] == "mare"
    assert sample["Mons"] == "mons"
    assert sample["Statio"] == "special"


def test_label_preference_normalisation_falls_back_safely():
    assert normalise_density("detailed") == "detailed"
    assert normalise_density("huge") == "standard"
    assert normalise_classes(["crater", "nonsense"]) == {"crater"}
    assert normalise_classes([]) == set()
    assert normalise_classes(None) == set(FEATURE_CLASSES)


@pytest.mark.skipif(not GLOBAL_DEM.is_file(), reason="global LOLA DEM is not present")
def test_class_filter_and_density_presets():
    dem = inspect_dem(GLOBAL_DEM)
    projected = project_features(load_catalogue(), dem, 3600, 1800)
    viewport = Viewport.fitted(3600, 1800, 1000, 600)
    counts = {}
    for density, budget in (("compact", 32), ("standard", 64), ("detailed", 128)):
        placements = layout_labels(
            projected, viewport, 1000, 600, language="zh", density=density)
        assert 0 < len(placements) <= budget
        counts[density] = len(placements)
    assert counts["compact"] < counts["standard"] < counts["detailed"]

    empty = layout_labels(
        projected, viewport, 1000, 600, language="zh", classes=set())
    assert empty == []
    craters = layout_labels(
        projected, viewport, 1000, 600, language="zh", classes={"crater"})
    assert craters
    assert all(feature_class(p.feature) == "crater" for p in craters)
    basins = layout_labels(
        projected, viewport, 1000, 600, language="zh", classes={"basin"})
    assert basins
    assert all(feature_class(p.feature) == "basin" for p in basins)


@pytest.mark.skipif(not GLOBAL_DEM.is_file(), reason="global LOLA DEM is not present")
def test_layout_is_deterministic_and_keeps_rare_families_when_zoomed():
    dem = inspect_dem(GLOBAL_DEM)
    projected = project_features(load_catalogue(), dem, 3600, 1800)
    fit = Viewport.fitted(3600, 1800, 1000, 600)
    zoomed = fit.zoom_at(444, 273, 8.0)
    first = layout_labels(projected, zoomed, 1000, 600, language="zh")
    second = layout_labels(projected, zoomed, 1000, 600, language="zh")
    assert [(p.feature.name_en, p.tx, p.ty) for p in first] == [
        (p.feature.name_en, p.tx, p.ty) for p in second
    ]
    classes = {feature_class(p.feature) for p in first}
    # Around Copernicus the fair-share budget keeps mountains and rilles
    # visible beside the many craters of the zoomed view.
    assert {"crater", "mons", "linear"} <= classes

def test_outline_index_excludes_craters_and_projects_major_landforms():
    catalogue = load_catalogue()
    index = load_outline_index()
    assert len(index) > 300
    mare = next(f for f in catalogue if f.name_en == "Mare Imbrium")
    assert mare.feature_id in index
    assert index[mare.feature_id].closed
    copernicus = next(f for f in catalogue if f.name_en == "Copernicus")
    assert copernicus.feature_id not in index
    if not GLOBAL_DEM.is_file():
        return
    dem = inspect_dem(GLOBAL_DEM)
    projected = project_outlines(catalogue, dem, 3600, 1800)
    assert mare.feature_id in projected
    points = [point for path in projected[mare.feature_id].paths for point in path]
    assert points
    assert all(-10 <= x <= 3610 and -10 <= y <= 1810 for x, y in points)
    vallis = next(f for f in catalogue if f.name_en == "Vallis Schröteri")
    assert vallis.feature_id in projected
    assert projected[vallis.feature_id].closed is False


def test_search_prefers_prefix_and_formats_full_names():
    assert search_catalogue("哥白尼")[0].name_en == "Copernicus"
    assert search_catalogue("Copernicus")[0].name_en == "Copernicus"
    assert search_catalogue("雨海")[0].name_en == "Mare Imbrium"
    assert search_catalogue("Mare Imbrium")[0].name_en == "Mare Imbrium"
    copernicus = next(f for f in load_catalogue() if f.name_en == "Copernicus")
    assert feature_full_name(copernicus, "zh") == "哥白尼（Copernicus）"
    assert feature_full_name(copernicus, "en") == "Copernicus"
    assert class_label(copernicus, "zh") == "环形坑"
    assert class_label(copernicus, "en") == "Crater"


@pytest.mark.skipif(not GLOBAL_DEM.is_file(), reason="global LOLA DEM is not present")
def test_selection_features_include_copernicus_and_ignore_empty_area():
    dem = inspect_dem(GLOBAL_DEM)
    projected = project_features(load_catalogue(), dem, 3600, 1800)
    selection = ImageSelection(1599 - 60, 803 - 45, 1599 + 60, 803 + 45)
    result = features_in_selection(projected, selection, limit=6)
    assert result.total > 0
    assert sum(count for _, count in result.class_counts) == result.total
    assert any(feature.name_en == "Copernicus" for feature in result.features)
    assert dict(result.class_counts).get("crater", 0) >= 1
    outside = features_in_selection(
        projected, ImageSelection(-1500, -1500, -1400, -1400))
    assert outside.total == 0 and outside.features == ()


@pytest.mark.skipif(not GLOBAL_DEM.is_file(), reason="global LOLA DEM is not present")
def test_satellite_options_and_forced_search_target():
    dem = inspect_dem(GLOBAL_DEM)
    projected = project_features(load_catalogue(), dem, 3600, 1800)
    fit = Viewport.fitted(3600, 1800, 1000, 600)
    zoomed = fit.zoom_at(444, 273, 8.0)
    detailed = layout_labels(projected, zoomed, 1000, 600, density="detailed")
    assert any(p.feature.satellite for p in detailed)
    without = layout_labels(
        projected, zoomed, 1000, 600, density="detailed", satellites=False)
    assert not any(p.feature.satellite for p in without)
    assert len(without) < len(detailed)
    short = layout_labels(
        projected, zoomed, 1000, 600, density="detailed", satellite_short=True)
    short_texts = [p.text for p in short if p.feature.satellite]
    assert short_texts
    assert all(text.isalpha() and text.isupper() and 1 <= len(text) <= 2
               for text in short_texts)

    copernicus = next(f for f in load_catalogue() if f.name_en == "Copernicus")
    forced = layout_labels(
        projected, fit, 1000, 600, classes=set(),
        force_features=[copernicus],
    )
    assert len(forced) == 1
    assert forced[0].feature.name_en == "Copernicus"
    assert forced[0].forced
