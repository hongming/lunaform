"""Lunar landform labels for the DEM selection canvas.

The catalogue, the calibrated crater display centres (V5.1) and the selection
rules are borrowed from Tsukikage (MIT License; see ``lunar_data/README.md``
and ``lunar_data/LICENSE-Tsukikage.txt``).  This module is UI-independent: it
loads the catalogue, projects it into a DEM preview's pixel space using the
DEM's own CRS, and lays out non-overlapping labels for a viewport.  The Tk
Canvas drawing lives in :mod:`dem_cropper.canvas_view`.

Only display is affected; nothing here enters the exported GeoTIFF or STL.
"""

from __future__ import annotations

import csv
import json
import math
import os
import re
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np

from .coordinates import Viewport
from .models import DemMetadata

#: Mean lunar radius used by the geodetic DEMs shipped for the Moon.
MOON_RADIUS_KM = 1737.4
KM_PER_DEGREE = math.pi * MOON_RADIUS_KM / 180.0
_LUNAR_GEOGRAPHIC_PROJ4 = "+proj=longlat +R=1737400 +no_defs"

NOMENCLATURE_FILE = "lunar_nomenclature.csv"
META_FILE = "lunar_nomenclature_meta.csv"
CRATER_LABELS_FILE = "crater_labels_v5_1.csv"
PRIORITY_FILE = "priority_features.csv"
LUNAR100_FILE = "lunar100.csv"
OUTLINES_FILE = "moon_outlines.geojson"

#: Default label budget for one canvas; roughly a chart's worth of names.
DEFAULT_MAX_LABELS = 64

#: The categories a user can switch on and off in the sidebar.  Mirrors
#: Tsukikage's 1.8.3 taxonomy so both tools name and colour landforms alike.
FEATURE_CLASSES: tuple[str, ...] = (
    "crater", "basin", "mare", "seas", "mons", "linear", "special",
)
DEFAULT_CLASSES: frozenset[str] = frozenset(FEATURE_CLASSES)
CLASS_LABELS: dict[str, tuple[str, str]] = {
    "crater": ("环形坑", "Crater"),
    "basin": ("撞击盆地", "Impact basin"),
    "mare": ("月海", "Mare"),
    "seas": ("月湖·月湾", "Lakes & bays"),
    "mons": ("山脉·海角", "Mountains"),
    "linear": ("月溪·山脊", "Rilles & ridges"),
    "special": ("着陆点与特殊", "Sites & special"),
}
CLASS_COLORS: dict[str, str] = {
    "crater": "#8fbfff",
    "basin": "#e6b566",
    "mare": "#86b3a8",
    "seas": "#8fc6cc",
    "mons": "#dcc98a",
    "linear": "#e09a9a",
    "special": "#e9a86b",
}
_CLASS_BY_KIND = {
    "Crater": "crater",
    "Basin": "basin",
    "Mare": "mare", "Oceanus": "mare", "Planitia": "mare",
    "Lacus": "seas", "Sinus": "seas", "Palus": "seas",
    "Mons": "mons", "Promontorium": "mons",
    "Rima": "linear", "Vallis": "linear", "Catena": "linear",
    "Dorsum": "linear", "Rupes": "linear",
    "Statio": "special", "Albedo Feature": "special", "Dome": "special",
    "Pit": "special", "Pyroclastic": "special", "IMP": "special",
    "Impact": "special",
}
#: Fair-share families.  Statio entries share the "other" group on purpose:
#: the Virtual Moon Atlas adds 150 historical sites, many duplicating an IAU
#: crater or valley (MOUNT MARYLIN beside Mount Marilyn), so they must not be
#: given the same protected quota as maria and craters.
_FAMILY_ORDER = ("seas", "craters", "other")

_SATELLITE_SUFFIX = re.compile(r"^.+\s[A-Z]{1,2}$")
_NAME_KINDS = {
    "mare": "Mare", "oceanus": "Oceanus", "lacus": "Lacus", "sinus": "Sinus",
    "palus": "Palus", "rima": "Rima", "rimae": "Rima", "vallis": "Vallis",
    "mons": "Mons", "montes": "Mons", "dorsum": "Dorsum", "dorsa": "Dorsum",
    "rupes": "Rupes", "catena": "Catena", "promontorium": "Promontorium",
    "statio": "Statio", "planitia": "Planitia", "pit": "Pit", "basin": "Basin",
}
_AREA_KINDS = frozenset({"Mare", "Oceanus", "Planitia", "Lacus", "Sinus", "Palus"})
_CRATERISH_KINDS = frozenset({"Crater", "Basin"})

#: Rank bonus by family; craters are the baseline.  Keeps maria and large
#: named structures ahead of ordinary craters of similar apparent size.
_KIND_BONUS = {
    "Mare": 2.6, "Oceanus": 2.6, "Planitia": 2.4, "Basin": 2.0,
    "Lacus": 2.2, "Sinus": 2.2, "Palus": 2.2,
    "Mons": 1.8, "Vallis": 1.6, "Rima": 1.4, "Catena": 1.2,
    "Dorsum": 1.2, "Rupes": 1.2, "Promontorium": 1.4,
    "Crater": 0.0, "Dome": -0.4, "Pit": -0.4, "Impact": -0.2,
    "Statio": 1.6,
}

_CHAR_WIDTH = {"wide": 1.0, "digit": 0.58, "upper": 0.68, "lower": 0.55, "thin": 0.34}


@dataclass(frozen=True)
class LunarFeature:
    name_en: str
    name_zh: str
    lon: float
    lat: float
    diameter_km: float
    kind: str
    note: str
    feature_id: str
    calibrated: bool
    priority: bool
    lunar100: bool

    @property
    def satellite(self) -> bool:
        return bool(self.kind in _CRATERISH_KINDS and _SATELLITE_SUFFIX.match(self.name_en))


@dataclass(frozen=True)
class ProjectedFeature:
    feature: LunarFeature
    x: float          # preview pixel column
    y: float          # preview pixel row
    rx: float         # half-extent in preview pixels (east-west)
    ry: float         # half-extent in preview pixels (north-south)
    score: float


@dataclass(frozen=True)
class LabelPlacement:
    feature: LunarFeature
    text: str
    font_px: int
    bold: bool
    # Feature anchor and marker size in canvas pixels.
    x: float
    y: float
    rx: float
    ry: float
    # Label centre and its occupied box (canvas pixels).
    tx: float
    ty: float
    box: tuple[float, float, float, float]
    forced: bool = False


@dataclass(frozen=True)
class OutlineShape:
    """A landform's true outline in lunar lon/lat (degrees east/north)."""

    paths: tuple[tuple[tuple[float, float], ...], ...]
    closed: bool
    label_kind: str
    label_angle: float


@dataclass(frozen=True)
class ProjectedOutline:
    """One outline projected into DEM preview pixel coordinates."""

    feature: LunarFeature
    paths: tuple[tuple[tuple[float, float], ...], ...]
    closed: bool
    angle: float


@dataclass(frozen=True)
class SelectionFeatures:
    """The named landforms whose anchors fall inside a selection."""

    features: tuple[LunarFeature, ...]
    total: int
    class_counts: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class LabelDensity:
    """How many labels one screen may carry and how small they may be."""

    key: str
    max_labels: int
    diameter_factor: float


DENSITY_PRESETS: dict[str, LabelDensity] = {
    "compact": LabelDensity("compact", 32, 1.35),
    "standard": LabelDensity("standard", 64, 1.00),
    "detailed": LabelDensity("detailed", 128, 0.70),
}
DEFAULT_DENSITY = "standard"


def normalise_density(value: object) -> str:
    """Return a valid density preset key, falling back to the default."""
    key = str(value or "").strip()
    return key if key in DENSITY_PRESETS else DEFAULT_DENSITY


def normalise_classes(value: object) -> set[str]:
    """Return enabled class keys; an unknown/absent value enables all."""
    if isinstance(value, (list, tuple, set, frozenset)):
        return {str(item) for item in value if str(item) in FEATURE_CLASSES}
    return set(DEFAULT_CLASSES)


def feature_class(feature: LunarFeature) -> str:
    """The sidebar category a feature belongs to."""
    return _CLASS_BY_KIND.get(feature.kind, "special")


def _family_for(feature: LunarFeature) -> str:
    """Budget group used for fair-share selection across categories."""
    if feature.kind in _AREA_KINDS:
        return "seas"
    if feature.kind in _CRATERISH_KINDS:
        return "craters"
    return "other"


def data_dir() -> Path:
    override = os.environ.get("LUNARFORM_LUNAR_DATA_DIR")
    if override:
        return Path(override).expanduser()
    here = Path(__file__).resolve().parent / "lunar_data"
    if here.is_dir():
        return here
    frozen = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "dem_cropper" / "lunar_data"
    return frozen


def _normalise_name(text: object) -> str:
    return " ".join(str(text or "").split()).casefold()


def _fold_search(text: object) -> str:
    return " ".join(str(text or "").casefold().split())


def canonical_kind(name_en: str, kind: str) -> str:
    """Repair a catalogue row's family from its IAU name prefix when obvious."""
    name = str(name_en or "").strip()
    kind = str(kind or "Feature").strip()
    if kind == "Basin":
        return kind
    if _SATELLITE_SUFFIX.match(name):
        return kind
    return _NAME_KINDS.get(name.split(" ", 1)[0].casefold(), kind)


def display_chinese_name(feature: LunarFeature) -> str:
    """Preserve the parent brackets and only the satellite's final 坑."""
    name = feature.name_zh or ""
    if not name.startswith("[") or feature.kind not in _CRATERISH_KINDS:
        return name
    match = re.fullmatch(r"\[([^\]]+)坑\]\s*([A-Z]{1,2})坑", name.strip())
    if match and feature.name_en.rstrip().endswith(" " + match[2]):
        return f"[{match[1]}] {match[2]}坑"
    return name


def _crater_caption(text: str, name_en: str = "") -> str:
    """Normalize 坑A, A坑 and bare A/KA without changing the catalogue."""
    name = text.strip().removesuffix("坑").rstrip()
    match = re.search(r"([A-Z]{1,2})$", name)
    if not match or (name_en and not name_en.rstrip().endswith(" " + match[1])):
        return name
    letter = match.group(1)
    base = name[:match.start()].rstrip().removesuffix("坑").rstrip()
    return f"{base} {letter}" if base else name


def _display_english_name(name: str) -> str:
    """Prettify shouty catalogue entries such as IMPACT BASIN names."""
    text = " ".join(str(name or "").split())
    if not text or not text.isupper():
        return text
    words: list[str] = []
    for word in text.split(" "):
        parts: list[str] = []
        for index, part in enumerate(word.split("-")):
            letters = [ch for ch in part if ch.isalpha()]
            if len(letters) <= 1:
                parts.append(part)
                continue
            buffer: list[str] = []
            capitalise = True
            for ch in part:
                if ch.isalpha():
                    buffer.append(ch.upper() if capitalise else ch.lower())
                    capitalise = False
                else:
                    buffer.append(ch)
                    if ch in "([/":
                        capitalise = True
            parts.append("".join(buffer))
        words.append("-".join(parts))
    return " ".join(words)


def label_text(
    feature: LunarFeature,
    language: str = "zh",
    *,
    satellite_short: bool = False,
) -> str:
    """What gets written on the map for one feature in the chosen language."""
    if satellite_short and feature.satellite:
        return feature.name_en.rstrip().split(" ")[-1]
    if language == "en":
        return _display_english_name(feature.name_en)
    chinese = display_chinese_name(feature)
    if feature.kind in _CRATERISH_KINDS and chinese:
        chinese = _crater_caption(chinese, feature.name_en)
    return chinese or _display_english_name(feature.name_en)


def feature_full_name(feature: LunarFeature, language: str = "zh") -> str:
    """Full identifying name for search, tooltips and summaries."""
    en = _display_english_name(feature.name_en)
    chinese = display_chinese_name(feature)
    if feature.kind in _CRATERISH_KINDS and chinese:
        chinese = _crater_caption(chinese, feature.name_en)
    if language == "en":
        return en or chinese
    if chinese and en and chinese.casefold() != en.casefold():
        return f"{chinese}（{en}）"
    return chinese or en


def class_label(feature: LunarFeature, language: str = "zh") -> str:
    chinese, english = CLASS_LABELS.get(feature_class(feature), ("其他", "Other"))
    return english if language == "en" else chinese


def format_coordinates(lon: float, lat: float) -> str:
    lat_dir = "N" if lat >= 0 else "S"
    lon_dir = "E" if lon >= 0 else "W"
    return f"{abs(lat):.2f}°{lat_dir} {abs(lon):.2f}°{lon_dir}"


def estimate_text_width(text: str, font_px: float) -> float:
    """Width of *text* in pixels at *font_px* (character-class estimate)."""
    total = 0.0
    for character in str(text):
        code = ord(character)
        if code < 0x20:
            continue
        if code >= 0x1100 and (
            code <= 0x115F
            or 0x2E80 <= code <= 0xA4CF
            or 0xAC00 <= code <= 0xD7A3
            or 0xF900 <= code <= 0xFAFF
            or 0xFE30 <= code <= 0xFE6F
            or 0xFF00 <= code <= 0xFF60
            or 0xFFE0 <= code <= 0xFFE6
        ):
            total += _CHAR_WIDTH["wide"]
        elif character.isdigit():
            total += _CHAR_WIDTH["digit"]
        elif character.isupper():
            total += _CHAR_WIDTH["upper"]
        elif character in " .,:;'\"|!i l":
            total += _CHAR_WIDTH["thin"]
        else:
            total += _CHAR_WIDTH["lower"]
    return total * float(font_px)


def _clean_note(note: str) -> str:
    parts = [part.strip() for part in str(note or "").split("·")]
    kept = []
    for part in parts:
        if "原表无尺寸" in part or part.startswith("待译名") or part.startswith("标称直径"):
            continue
        if part:
            kept.append(part)
    return " · ".join(kept)


def _read_crater_labels(path: Path) -> dict[str, tuple[float, float]]:
    centres: dict[str, tuple[float, float]] = {}
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                fid = str(row.get("feature_id") or "").strip()
                if not fid or not fid.isdecimal() or fid in centres:
                    continue
                if str(row.get("source") or "") not in ("trial", "v5"):
                    continue
                try:
                    lon, lat = float(row["label_lon"]), float(row["label_lat"])
                except (KeyError, TypeError, ValueError):
                    continue
                if -180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0:
                    centres[fid] = (lon, lat)
    except OSError:
        pass
    return centres


def _read_name_set(path: Path, key: str = "English Name") -> set[str]:
    names: set[str] = set()
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                name = _normalise_name(row.get(key))
                if name:
                    names.add(name)
    except OSError:
        pass
    return names


@lru_cache(maxsize=4)
def load_catalogue(directory: str | None = None) -> tuple[LunarFeature, ...]:
    """Load the IAU gazetteer with calibrated crater centres and rankings."""
    root = Path(directory) if directory else data_dir()
    labels = _read_crater_labels(root / CRATER_LABELS_FILE)
    priorities = _read_name_set(root / PRIORITY_FILE)
    lunar100 = _read_name_set(root / LUNAR100_FILE)

    meta_ids: dict[str, str] = {}
    try:
        with (root / META_FILE).open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                name = _normalise_name(row.get("English Name"))
                fid = str(row.get("Feature ID") or "").strip()
                if name and fid and name not in meta_ids:
                    meta_ids[name] = fid
    except OSError:
        pass

    features: list[LunarFeature] = []
    try:
        with (root / NOMENCLATURE_FILE).open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                name_en = " ".join(str(row.get("English Name") or "").split())
                if not name_en:
                    continue
                try:
                    lat = float(row["Lat"])
                    lon = float(row["Lon"])
                    diameter = float(row["Diameter"])
                except (KeyError, TypeError, ValueError):
                    continue
                if not (-90.0 <= lat <= 90.0) or diameter <= 0.0:
                    continue
                lon = ((lon + 180.0) % 360.0) - 180.0
                kind = canonical_kind(name_en, row.get("Type") or "Feature")
                key = _normalise_name(name_en)
                fid = meta_ids.get(key, "")
                centre = labels.get(fid) if kind in _CRATERISH_KINDS else None
                if centre is not None:
                    display_lon, display_lat = centre
                else:
                    display_lon, display_lat = lon, lat
                features.append(LunarFeature(
                    name_en=name_en,
                    name_zh=" ".join(str(row.get("名称") or "").split()),
                    lon=display_lon,
                    lat=display_lat,
                    diameter_km=diameter,
                    kind=kind,
                    note=_clean_note(row.get("Note") or ""),
                    feature_id=fid,
                    calibrated=centre is not None,
                    priority=key in priorities,
                    lunar100=key in lunar100,
                ))
    except OSError:
        return ()
    return tuple(features)


def label_score(feature: LunarFeature) -> float:
    diameter = max(float(feature.diameter_km), 0.1)
    score = math.log10(diameter + 1.0) + _KIND_BONUS.get(feature.kind, 0.2)
    if feature.priority:
        score += 2.2
    if feature.lunar100:
        score += 1.5
    if feature.satellite:
        score -= 1.2
    return score


def _crs_scale(dem: DemMetadata, preview_width: int, preview_height: int):
    """Return ``(lon_lat_source, target_crs, rx_km_to_preview, ...)`` helpers.

    Returns a tuple ``(transform_fn, inverse_affine, mode, x_units_per_px,
    y_units_per_px, linear_factor)`` where ``mode`` is ``geographic``,
    ``equirect`` or ``local``.  Raises ``ValueError`` when the DEM has no CRS.
    """
    from rasterio.crs import CRS
    from affine import Affine

    if not dem.crs_wkt:
        raise ValueError("DEM has no CRS")
    crs = CRS.from_wkt(dem.crs_wkt)
    if crs is None:
        raise ValueError("DEM has an unreadable CRS")
    affine = Affine(*dem.transform[:6])
    col_step_x = math.hypot(affine.a, affine.d)
    col_step_y = math.hypot(affine.b, affine.e)
    if col_step_x <= 0 or col_step_y <= 0:
        raise ValueError("DEM has a singular transform")
    world_per_preview_x = col_step_x * dem.width / max(1, preview_width)
    world_per_preview_y = col_step_y * dem.height / max(1, preview_height)
    if crs.is_geographic:
        mode = "geographic"
        linear = 1.0
    else:
        proj = str(crs.to_dict().get("proj") or "").lower()
        mode = "equirect" if proj in ("eqc", "longlat") else "local"
        try:
            linear = float(crs.linear_units_factor[1]) or 1.0
        except Exception:
            linear = 1.0
    return crs, affine, mode, world_per_preview_x, world_per_preview_y, linear


def project_features(
    features: Sequence[LunarFeature],
    dem: DemMetadata,
    preview_width: int,
    preview_height: int,
) -> list[ProjectedFeature]:
    """Project features into preview pixel coordinates for one DEM."""
    if not features or preview_width <= 0 or preview_height <= 0:
        return []
    try:
        from rasterio.crs import CRS
        from rasterio.warp import transform as warp_transform
    except Exception:
        return []
    try:
        crs, affine, mode, world_x, world_y, linear = _crs_scale(
            dem, preview_width, preview_height)
        source = CRS.from_proj4(_LUNAR_GEOGRAPHIC_PROJ4)
        lons = np.array([f.lon for f in features], dtype=float)
        lats = np.array([f.lat for f in features], dtype=float)
        xs, ys = warp_transform(source, crs, lons.tolist(), lats.tolist())
        xs = np.asarray(xs, dtype=float)
        ys = np.asarray(ys, dtype=float)
    except Exception:
        return []

    inverse = ~affine
    cols = inverse.a * xs + inverse.b * ys + inverse.c
    rows = inverse.d * xs + inverse.e * ys + inverse.f
    scale_x = preview_width / dem.width
    scale_y = preview_height / dem.height
    px = cols * scale_x
    py = rows * scale_y

    if mode == "geographic":
        world_x = max(world_x, 1e-12)
        world_y = max(world_y, 1e-12)
        radians = np.deg2rad(lats)
        cos_lat = np.maximum(0.05, np.abs(np.cos(radians)))
        rx_deg = (np.array([f.diameter_km for f in features]) * 0.5 / KM_PER_DEGREE) / cos_lat
        ry_deg = np.array([f.diameter_km for f in features]) * 0.5 / KM_PER_DEGREE
        rx = rx_deg / world_x
        ry = ry_deg / world_y
    else:
        # Convert preview pixel size to metres (if the CRS uses metres).
        metres_x = max(1e-12, world_x * linear)
        metres_y = max(1e-12, world_y * linear)
        radii_m = np.array([f.diameter_km for f in features]) * 500.0
        if mode == "equirect":
            cos_lat = np.maximum(0.05, np.abs(np.cos(np.deg2rad(lats))))
            rx = (radii_m / cos_lat) / metres_x
            ry = radii_m / metres_y
        else:
            rx = radii_m / metres_x
            ry = radii_m / metres_y

    inside = (px >= 0) & (px <= preview_width) & (py >= 0) & (py <= preview_height)
    projected: list[ProjectedFeature] = []
    for index in np.nonzero(inside)[0]:
        feature = features[int(index)]
        projected.append(ProjectedFeature(
            feature=feature,
            x=float(px[index]),
            y=float(py[index]),
            rx=float(rx[index]),
            ry=float(ry[index]),
            score=label_score(feature),
        ))
    projected.sort(key=lambda item: (-item.score, item.feature.name_en))
    return projected


def _is_satellite(feature: LunarFeature) -> bool:
    return feature.satellite


def _font_for(feature: LunarFeature) -> tuple[int, bool]:
    if feature.kind in ("Mare", "Oceanus", "Planitia"):
        return 15, True
    if feature.kind in ("Basin", "Mons", "Vallis", "Lacus", "Sinus", "Palus", "Promontorium"):
        return 12, True
    if feature.priority or feature.lunar100:
        return 12, True
    if _is_satellite(feature):
        return 10, False
    return 11, False


def _minimum_diameter(feature: LunarFeature) -> float:
    if _is_satellite(feature):
        return 10.0
    if feature.kind == "Statio":
        return 2.5
    if feature.priority or feature.lunar100:
        return 3.5
    return 5.0


def _rects_overlap(a: Sequence[float], b: Sequence[float], gap: float = 2.0) -> bool:
    return not (
        a[2] + gap < b[0] or b[2] + gap < a[0]
        or a[3] + gap < b[1] or b[3] + gap < a[1]
    )


#: How many slots each non-empty family may reserve before the global score
#: fill.  This keeps mountains, rilles and other rarer families visible on
#: close views without letting them displace famous high-score craters in the
#: full-disk view (the selection is finally placed in score order).
_FAMILY_RESERVE_DIVISOR = 8


def layout_labels(
    projected: Sequence[ProjectedFeature],
    viewport: Viewport,
    width: float,
    height: float,
    *,
    language: str = "zh",
    density: str = DEFAULT_DENSITY,
    classes: Iterable[str] | None = None,
    max_labels: int | None = None,
    bounds: tuple[float, float, float, float] | None = None,
    satellites: bool = True,
    satellite_short: bool = False,
    force_features: Sequence[LunarFeature] | None = None,
) -> list[LabelPlacement]:
    """Choose and place non-overlapping labels for the visible viewport.

    ``classes`` limits drawing to the given category keys (all by default).
    ``density`` selects one of :data:`DENSITY_PRESETS`; ``max_labels`` can
    override only the preset's label budget.  ``bounds`` optionally restricts
    text to a rectangle (for example the map image when it is letterboxed
    inside the canvas).  ``satellites`` hides lettered satellite craters and
    ``satellite_short`` captions them with just their letter.  Features listed
    in ``force_features`` (a search target) bypass class/density/satellite
    filtering and are placed first so they always carry a label.
    """
    preset = DENSITY_PRESETS.get(density, DENSITY_PRESETS[DEFAULT_DENSITY])
    budget = preset.max_labels if max_labels is None else max_labels
    if not projected or budget <= 0 or width <= 0 or height <= 0:
        return []
    allowed = set(DEFAULT_CLASSES) if classes is None else {
        str(item) for item in classes if str(item) in FEATURE_CLASSES
    }
    if not allowed and not force_features:
        return []
    if bounds is None:
        min_x, min_y, max_x, max_y = 2.0, 2.0, width - 2.0, height - 2.0
    else:
        min_x, min_y, max_x, max_y = bounds[0] + 2.0, bounds[1] + 2.0, bounds[2] - 2.0, bounds[3] - 2.0
        if max_x <= min_x or max_y <= min_y:
            return []
    scale = viewport.scale
    margin = 24.0
    forced_ids = {id(feature) for feature in (force_features or ())}
    candidates: list[tuple] = []
    forced_indices: list[int] = []
    groups: dict[str, list[int]] = {family: [] for family in _FAMILY_ORDER}
    for item in projected:
        feature = item.feature
        forced = id(feature) in forced_ids
        if not forced:
            if feature_class(feature) not in allowed:
                continue
            if not satellites and feature.satellite:
                continue
        rx_s = item.rx * scale
        ry_s = item.ry * scale
        ax = viewport.offset_x + item.x * scale
        ay = viewport.offset_y + item.y * scale
        if ax + rx_s < -margin or ax - rx_s > width + margin:
            continue
        if ay + ry_s < -margin or ay - ry_s > height + margin:
            continue
        apparent = 2.0 * max(rx_s, ry_s)
        if not forced and apparent < _minimum_diameter(feature) * preset.diameter_factor:
            continue
        text = label_text(feature, language, satellite_short=satellite_short)
        if not text:
            continue
        font_px, bold = _font_for(feature)
        text_w = estimate_text_width(text, font_px) + 4.0
        text_h = font_px * 1.2 + 2.0
        reach_x = max(rx_s, 4.0) + text_w * 0.5 + 5.0
        reach_y = max(ry_s, 4.0) + text_h * 0.5 + 4.0
        index = len(candidates)
        candidates.append((
            feature, rx_s, ry_s, ax, ay, text, font_px, bold,
            text_w, text_h, reach_x, reach_y, forced,
        ))
        if forced:
            forced_indices.append(index)
        else:
            groups[_family_for(feature)].append(index)

    # Reserve a small share for every non-empty family, then fill the rest by
    # score.  Placement itself still walks the candidates in score order, so a
    # full-disk view keeps the same familiar labels as before fairness existed.
    reserve = max(2, budget // _FAMILY_RESERVE_DIVISOR)
    selected: set[int] = set(forced_indices)
    for family in _FAMILY_ORDER:
        selected.update(groups[family][:reserve])
    if len(selected) < budget:
        for index in range(len(candidates)):
            if len(selected) >= budget:
                break
            selected.add(index)

    # Forced targets are placed before everything else; selected candidates
    # (including every family's reserved share) come next; the rest of the
    # score order only fills slots left empty by collisions.
    forced_set = set(forced_indices)
    order = list(forced_indices)
    order.extend(index for index in range(len(candidates)) if index in selected and index not in forced_set)
    order.extend(index for index in range(len(candidates)) if index not in selected)
    occupied: list[tuple[float, float, float, float]] = []
    placements: list[LabelPlacement] = []
    for index in order:
        if len(placements) >= budget:
            break
        (
            feature, rx_s, ry_s, ax, ay, text, font_px, bold,
            text_w, text_h, reach_x, reach_y, forced,
        ) = candidates[index]
        anchors = [
            (ax, ay - reach_y),            # above
            (ax, ay + reach_y),            # below
            (ax + reach_x, ay),            # right
            (ax - reach_x, ay),            # left
            (ax, ay),                      # centred (areas prefer this)
        ]
        if feature.kind in _AREA_KINDS:
            anchors = [anchors[4], anchors[0], anchors[1], anchors[2], anchors[3]]
        chosen = None
        for tx, ty in anchors:
            box = (tx - text_w / 2, ty - text_h / 2, tx + text_w / 2, ty + text_h / 2)
            if box[0] < min_x or box[1] < min_y or box[2] > max_x or box[3] > max_y:
                continue
            if any(_rects_overlap(box, other) for other in occupied):
                continue
            if feature.kind not in _AREA_KINDS and box[0] <= ax <= box[2] and box[1] <= ay <= box[3]:
                # Keep the text off the feature's own central marker.
                continue
            chosen = (tx, ty, box)
            break
        if chosen is None:
            continue
        tx, ty, box = chosen
        occupied.append(box)
        placements.append(LabelPlacement(
            feature=feature,
            text=text,
            font_px=font_px,
            bold=bold,
            x=ax, y=ay, rx=rx_s, ry=ry_s,
            tx=tx, ty=ty, box=box,
            forced=forced,
        ))
        if len(placements) >= budget:
            break
    return placements


@lru_cache(maxsize=2)
def load_outline_index(directory: str | None = None) -> dict[str, OutlineShape]:
    """Parse the bundled GeoJSON, keeping only non-crater outlined landforms."""
    root = Path(directory) if directory else data_dir()
    by_id = {f.feature_id: f for f in load_catalogue(directory) if f.feature_id}
    try:
        raw = json.loads((root / OUTLINES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    shapes: dict[str, OutlineShape] = {}
    for record in raw.get("features", []):
        props = record.get("properties") or {}
        fid = str(props.get("id") or "").strip()
        feature = by_id.get(fid)
        if feature is None or feature.kind in _CRATERISH_KINDS:
            continue
        geometry = record.get("geometry") or {}
        kind = geometry.get("type")
        coordinates = geometry.get("coordinates")
        paths: list[tuple[tuple[float, float], ...]] = []
        closed = False
        try:
            if kind == "Polygon":
                closed = True
                for ring in coordinates:
                    paths.append(tuple((float(p[0]), float(p[1])) for p in ring))
            elif kind == "MultiPolygon":
                closed = True
                for polygon in coordinates:
                    for ring in polygon:
                        paths.append(tuple((float(p[0]), float(p[1])) for p in ring))
            elif kind == "LineString":
                paths.append(tuple((float(p[0]), float(p[1])) for p in coordinates))
            elif kind == "MultiLineString":
                for line in coordinates:
                    paths.append(tuple((float(p[0]), float(p[1])) for p in line))
            else:
                continue
        except (TypeError, ValueError, IndexError):
            continue
        paths = [path for path in paths if len(path) >= 2]
        if not paths:
            continue
        label = props.get("label") or {}
        label_kind = str(label.get("kind") or "")
        try:
            angle = float(label.get("rotation_deg") or 0.0) if label_kind in ("line", "centerline") else 0.0
        except (TypeError, ValueError):
            angle = 0.0
        shapes[fid] = OutlineShape(tuple(paths), closed, label_kind, angle)
    return shapes


def _split_path(
    coords: Sequence[tuple[float, float]], closed: bool, preview_width: float
) -> list[list[tuple[float, float]]]:
    """Split a projected path at ±180° seam jumps and only keep viable parts."""
    chunks: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []
    jump_limit = preview_width * 0.5
    for x, y in coords:
        if not (math.isfinite(x) and math.isfinite(y)):
            if len(current) >= 2:
                chunks.append(current)
            current = []
            continue
        if current and abs(x - current[-1][0]) > jump_limit:
            if len(current) >= 2:
                chunks.append(current)
            current = []
        current.append((x, y))
    if len(current) >= 2:
        chunks.append(current)
    if closed:
        if len(chunks) == 1 and chunks[0][0] != chunks[0][-1]:
            chunks[0].append(chunks[0][0])
        elif len(chunks) > 1:
            # A ring cut at the seam: keep each side as an open polyline with
            # its edge endpoints so the outline reaches the map border.
            pass
    return chunks


def _clip_ring(points: list[tuple[float, float]], xmin: float, ymin: float,
               xmax: float, ymax: float) -> list[tuple[float, float]]:
    """Sutherland-Hodgman clip of a closed ring against a rectangle."""
    def clip_edge(ring, inside, intersect):
        result = []
        if not ring:
            return result
        previous = ring[-1]
        previous_in = inside(previous)
        for current in ring:
            current_in = inside(current)
            if current_in:
                if not previous_in:
                    result.append(intersect(previous, current))
                result.append(current)
            elif previous_in:
                result.append(intersect(previous, current))
            previous, previous_in = current, current_in
        return result

    def vertical(x_edge):
        def intersect(a, b):
            dx = b[0] - a[0]
            if abs(dx) < 1e-12:
                return (x_edge, a[1])
            t = (x_edge - a[0]) / dx
            return (x_edge, a[1] + t * (b[1] - a[1]))
        return intersect

    def horizontal(y_edge):
        def intersect(a, b):
            dy = b[1] - a[1]
            if abs(dy) < 1e-12:
                return (a[0], y_edge)
            t = (y_edge - a[1]) / dy
            return (a[0] + t * (b[0] - a[0]), y_edge)
        return intersect

    ring = list(points)
    if ring and ring[0] != ring[-1]:
        ring.append(ring[0])
    ring = clip_edge(ring, lambda p: p[0] >= xmin, vertical(xmin))
    ring = clip_edge(ring, lambda p: p[0] <= xmax, vertical(xmax))
    ring = clip_edge(ring, lambda p: p[1] >= ymin, horizontal(ymin))
    ring = clip_edge(ring, lambda p: p[1] <= ymax, horizontal(ymax))
    return ring


def _clip_polyline(points: list[tuple[float, float]], xmin: float, ymin: float,
                   xmax: float, ymax: float) -> list[list[tuple[float, float]]]:
    """Liang-Barsky clip of an open polyline against a rectangle."""
    def clip_segment(a, b):
        x0, y0 = a
        x1, y1 = b
        dx, dy = x1 - x0, y1 - y0
        t0, t1 = 0.0, 1.0
        for p, q in (
            (-dx, x0 - xmin), (dx, xmax - x0),
            (-dy, y0 - ymin), (dy, ymax - y0),
        ):
            if abs(p) < 1e-12:
                if q < 0:
                    return None
                continue
            t = q / p
            if p < 0:
                if t > t1:
                    return None
                if t > t0:
                    t0 = t
            else:
                if t < t0:
                    return None
                if t < t1:
                    t1 = t
        return (
            (x0 + t0 * dx, y0 + t0 * dy),
            (x0 + t1 * dx, y0 + t1 * dy),
        )

    parts: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []
    for a, b in zip(points, points[1:]):
        clipped = clip_segment(a, b)
        if clipped is None:
            if len(current) >= 2:
                parts.append(current)
            current = []
            continue
        start, end = clipped
        if current and abs(current[-1][0] - start[0]) < 1e-6 and abs(current[-1][1] - start[1]) < 1e-6:
            current.append(end)
        else:
            if len(current) >= 2:
                parts.append(current)
            current = [start, end]
    if len(current) >= 2:
        parts.append(current)
    return parts


def project_outlines(
    features: Sequence[LunarFeature],
    dem: DemMetadata,
    preview_width: int,
    preview_height: int,
) -> dict[str, ProjectedOutline]:
    """Project the true outlines of the requested non-crater landforms."""
    if not features or preview_width <= 0 or preview_height <= 0:
        return {}
    index = load_outline_index()
    if not index:
        return {}
    try:
        from rasterio.crs import CRS
        from rasterio.warp import transform as warp_transform
        crs, affine, _mode, _wx, _wy, _linear = _crs_scale(
            dem, preview_width, preview_height)
        source = CRS.from_proj4(_LUNAR_GEOGRAPHIC_PROJ4)
    except Exception:
        return {}

    records: list[tuple[LunarFeature, OutlineShape, list[tuple[int, int]]]] = []
    lons: list[float] = []
    lats: list[float] = []
    for feature in features:
        shape = index.get(feature.feature_id)
        if shape is None:
            continue
        spans: list[tuple[int, int]] = []
        for path in shape.paths:
            start = len(lons)
            for lon, lat in path:
                if -90.0 <= lat <= 90.0 and -360.0 <= lon <= 360.0:
                    lons.append(float(lon))
                    lats.append(float(lat))
                else:
                    lons.append(float("nan"))
                    lats.append(float("nan"))
            spans.append((start, len(lons)))
        if spans:
            records.append((feature, shape, spans))
    if not records:
        return {}
    try:
        xs, ys = warp_transform(source, crs, lons, lats)
        xs = np.asarray(xs, dtype=float)
        ys = np.asarray(ys, dtype=float)
    except Exception:
        return {}
    inverse = ~affine
    cols = inverse.a * xs + inverse.b * ys + inverse.c
    rows = inverse.d * xs + inverse.e * ys + inverse.f
    px = cols * (preview_width / dem.width)
    py = rows * (preview_height / dem.height)
    margin = 8.0

    projected: dict[str, ProjectedOutline] = {}
    for feature, shape, spans in records:
        paths: list[tuple[tuple[float, float], ...]] = []
        for start, end in spans:
            coords = [(float(px[i]), float(py[i])) for i in range(start, end)]
            for chunk in _split_path(coords, shape.closed, float(preview_width)):
                if len(chunk) > 240:
                    step = max(2, len(chunk) // 200)
                    sampled = chunk[::step]
                    if sampled[-1] != chunk[-1]:
                        sampled.append(chunk[-1])
                    if shape.closed and sampled[0] != sampled[-1]:
                        sampled.append(sampled[0])
                    chunk = sampled
                min_x = min(p[0] for p in chunk)
                max_x = max(p[0] for p in chunk)
                min_y = min(p[1] for p in chunk)
                max_y = max(p[1] for p in chunk)
                if max_x < -margin or min_x > preview_width + margin:
                    continue
                if max_y < -margin or min_y > preview_height + margin:
                    continue
                clip = (-margin, -margin, preview_width + margin, preview_height + margin)
                if shape.closed and chunk[0] == chunk[-1]:
                    clipped_ring = _clip_ring(chunk, *clip)
                    if len(clipped_ring) >= 3:
                        paths.append(tuple(clipped_ring))
                else:
                    for part in _clip_polyline(chunk, *clip):
                        if len(part) >= 2:
                            paths.append(tuple(part))
        if paths:
            projected[feature.feature_id] = ProjectedOutline(
                feature=feature,
                paths=tuple(paths),
                closed=shape.closed,
                angle=shape.label_angle,
            )
    return projected


_CLASS_RANK = {
    "mare": 0, "basin": 1, "seas": 2, "mons": 3, "linear": 4,
    "crater": 5, "special": 6,
}


def features_in_selection(
    projected: Sequence[ProjectedFeature],
    selection,
    *,
    shape: str = "square",
    limit: int = 6,
    include_satellites: bool = False,
) -> SelectionFeatures:
    """Features whose anchor lies inside the selected preview rectangle/shape."""
    from .selection_shapes import inside

    if selection is None or selection.width <= 0 or selection.height <= 0:
        return SelectionFeatures((), 0, ())
    inside_mask = [False] * len(projected)
    xs = [item.x - selection.left for item in projected]
    ys = [selection.bottom - item.y for item in projected]
    flags = inside(shape, xs, ys, selection.width, selection.height)
    ranked: list[tuple[int, float, str, LunarFeature]] = []
    counts: dict[str, int] = {}
    for item, flag in zip(projected, flags):
        feature = item.feature
        if not bool(flag):
            continue
        if not include_satellites and feature.satellite:
            continue
        cls = feature_class(feature)
        counts[cls] = counts.get(cls, 0) + 1
        ranked.append((_CLASS_RANK.get(cls, 6), -item.score, feature.name_en, feature))
    ranked.sort()
    features = tuple(row[3] for row in ranked[:max(0, limit)])
    ordered_counts = tuple(sorted(
        counts.items(), key=lambda pair: (_CLASS_RANK.get(pair[0], 6), pair[0])))
    return SelectionFeatures(features, len(ranked), ordered_counts)


def search_catalogue(query: str, language: str = "zh", limit: int = 12) -> list[LunarFeature]:
    """Name search over the catalogue: prefix hits first, then importance."""
    needle = _fold_search(query)
    if not needle:
        return []
    matches: list[tuple[int, float, str, LunarFeature]] = []
    for feature in load_catalogue():
        hay_en = _fold_search(feature.name_en)
        hay_zh = _fold_search(feature.name_zh)
        if needle not in hay_en and needle not in hay_zh:
            continue
        prefix = hay_en.startswith(needle) or hay_zh.startswith(needle)
        matches.append((0 if prefix else 1, -label_score(feature), feature.name_en, feature))
    matches.sort()
    return [row[3] for row in matches[:limit]]
