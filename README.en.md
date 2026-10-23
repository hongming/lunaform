[中文](README.md) | **English**

# LunaForm · 月面模型

<img src="assets/app-icon-1024.png" alt="LunaForm icon" width="120">

**Turn real lunar terrain data into 3D-printable models**

LunaForm is a macOS desktop app for turning real lunar elevation data into printable terrain models. Open a lunar DEM, select a region, adjust its footprint and orientation, and generate a closed STL with a base and side walls. The app supports Simplified Chinese and English.

> Current version: **3.0.0 Preview 29 · Build 45**. Release builds target **Apple Silicon (M-series), macOS 14 or later**. Intel Macs, Windows, and Linux have not been validated.

[Download](https://github.com/hongming/lunaform/releases) · [Report an issue](https://github.com/hongming/lunaform/issues) · [Contributing (Chinese)](CONTRIBUTING.md) · [MIT License](LICENSE)

## Features

![Square, rectangle, circle, and hexagon selections with rotation](docs/screenshots/selection-shapes-overview-en.png)

- Local terrain shading and elevation grayscale basemaps, with higher-resolution detail loaded for the current view as you zoom in.
- Square, adjustable-aspect-ratio rectangle, circle, and regular hexagon selections.
- Clockwise angle entry, a draggable gold rotation handle, ±90° controls, and a north-up reset. Exports record the region's center, physical dimensions, and orientation.
- Local-projection cropping that preserves horizontal proportions. Adjustable model width, relief height, base thickness, and mesh quality.
- Optional PNG Logo relief with positioning, scaling, rotation, flat-top or terrain-following surfaces, and replaceable Logo inserts.
- Local STL generation with checks for watertightness, dimensions, and positive volume; 3D preview, saving, and export to slicing software.

Terrain, Logo, and STL processing happens locally. The app does not upload those files. Downloading a DEM opens an external website; developer signing and Apple notarization require an internet connection.

## Installation and basic workflow

End users do not need Python:

1. Download `LunaForm_…_arm64.dmg` from [GitHub Releases](https://github.com/hongming/lunaform/releases). Use the accompanying `.sha256` file to verify the download if needed.
2. Open the DMG, drag `月面模型.app` into Applications, and launch it. Its English display name is LunaForm.
3. **Select lunar terrain:** open a GeoTIFF DEM with lunar georeferencing, then choose the region and footprint. For a rectangle, enter width divided by height. Adjust its orientation through 0–360°.
4. **Design the model:** set the finished width, relief height, base thickness, and other parameters. Circle width means diameter; hexagon width means distance across opposite sides. Model height follows the selection's aspect ratio. Add a Logo if desired.
5. **Generate the model:** review the parameters, generate the STL locally, and wait for geometry validation.
6. **Preview and save:** inspect the 3D result and explicitly save the STL. Open it in Bambu Studio or another slicer when ready to print.

Generated results initially live in a temporary working directory. **A successful generation still needs to be saved.** If replaceable Logo mode is enabled, keep the accompanying `_logo_insert.stl` as well. Parameters and validation results are saved with the model in a JSON report.

Release notes identify whether an installer has completed Developer ID signing and Apple notarization. Default source builds use a local test signature and are not equivalent to a notarized Release installer. macOS may still show its normal confirmation when opening a downloaded app for the first time.

### Mouse and trackpad controls

| Action | Method |
|---|---|
| Zoom the map | Mouse wheel or two-finger trackpad scrolling |
| Pan the map | Choose **Pan**, then click and drag with the trackpad or left mouse button; right-drag also works |
| Temporarily pan | With the canvas focused, hold Space and drag |
| Create or adjust a selection | Switch to **Select** and drag; drag inside the outline to move it, or drag a white handle to resize |
| Adjust orientation | Drag the gold rotation handle, or enter a clockwise angle and press Return |

Rotation is measured from **local lunar north at the selection's center**. Rotating a circle keeps its coverage area and changes the terrain's orientation within the finished model. The design preview shows a north arrow, and direction parameters are saved in the report. The arrow is not automatically engraved into the physical model.

## Lunar DEM data

The app needs an **elevation GeoTIFF**. An ordinary lunar photograph cannot produce a model with real terrain heights. DEM files are not included in the source repository or the app.

The welcome screen links to the [USGS LRO LOLA global 118 m DEM](https://astrogeology.usgs.gov/search/map/moon_lro_lola_dem_118m), whose global file is approximately 8 GB. A smaller DEM with correct lunar georeferencing can also be used. Check the dataset version, units, projection, and provider's usage terms before use.

Global datasets first get a cached overview; zooming loads local detail. If a selection contains missing elevations or extends beyond the dataset's coverage, move or reduce the selection rather than treating missing values as real terrain.

Horizontal proportions are preserved, while **the relief-height setting determines vertical exaggeration**. Rotation and local projection have defined direction conventions and areas of applicability; large lunar regions cannot be treated as entirely distortion-free flat maps. The screen preview is for inspection; the exported STL defines the final geometry.

## Logo file requirements

A Logo is optional. The app imports a **2D PNG outline**, not a grayscale height map derived from image brightness.

| Item | Requirement or recommendation |
|---|---|
| Format | PNG, preferably RGBA with a transparent background. Convert JPEG, SVG, or other formats first |
| Transparency | Keep the graphic opaque and the background transparent; a white background alone is not transparency |
| Outline | Use a clean, solid-color silhouette with clear edges. Color does not determine relief height |
| Opaque PNGs | RGB/grayscale images without alpha use the top-left pixel to infer the background. An RGBA image with fully opaque alpha is treated as a solid rectangle |
| Resolution | There is no fixed pixel-size requirement. A clear 512–2048 px source is a useful starting point; avoid jagged edges and excessive contour detail |
| Padding | Leave a small transparent margin, without large unused areas. Check the final millimeter dimensions in the preview |
| Small fragments and thin lines | Fragments or holes below the default contour-area threshold of 20 px² may be filtered out. Printable line thickness depends on model size, nozzle, and slicer settings |
| Holes | Internal holes are supported. Avoid broken edges, single-pixel contacts, and excessive noise |
| Placement | Both the Logo and the entire replaceable insert must fit within the model footprint. Circle and hexagon checks use a conservative bounding box and may require extra clearance near edges |
| Connection to the model | A graphic floating above the terrain or disconnected from the body may fail to form a valid solid. Resize, reposition, or try terrain-following mode |

For transparent PNGs, the alpha channel determines the outline, including partially transparent pixels. Shadows, soft edges, and glow can become part of the extracted shape. Export a clean graphic without those effects. Check oversized graphics and fine details in the preview, slicer, and a test print.

The geometry of flat-top, terrain-following, and replaceable Logo modes is explained in the [Logo guide (Chinese)](docs/LOGO.md). Make sure you have permission to use and distribute any imported graphic.

## Run from source

The validated environment is macOS arm64 with **CPython 3.13**. Python must include Tkinter. Run `python3.13 -m tkinter` first to check that a window appears. If `_tkinter` is missing, install a Python distribution with Tk support before proceeding.

```sh
git clone https://github.com/hongming/lunaform.git
cd lunaform
python3.13 -m venv .venv-gui
source .venv-gui/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-macos-py313.lock
python run_dem_cropper.py
```

`requirements-macos-py313.lock` pins the validated runtime, test, and build dependencies for reproducibility. To manage dependency upgrades yourself, use `python -m pip install -r requirements-dev.txt` instead. To run only the GUI, install `requirements-gui.txt`.

### Try it without downloading a real DEM

With the environment activated, generate the development fixtures:

```sh
python tools/create_demo_assets.py
python run_dem_cropper.py
```

Open `sample_data/synthetic_terrain.tif` in the app, and optionally import `sample_data/demo_logo.png`. **This DEM is mathematically generated synthetic terrain, not real lunar data. It is only for development and functional checks.** Generated fixtures are ignored by Git.

### Tests and local builds

```sh
python -m pytest tests -q
# Include native GUI regressions in a macOS desktop session:
RUN_GUI_TESTS=1 python -m pytest tests -q
# Build locally without a developer certificate:
./build_macos_app.sh
```

The app is written to `dist/月面模型.app`. Public distribution requires your own Developer ID Application certificate and Apple notarization credentials; see the [release and signing guide (Chinese)](docs/RELEASING.md). Certificates and passwords are not included in this repository.

## Project layout

```text
dem_cropper/                    GUI, selections, DEM processing, tasks, previews, STL validation
run_dem_cropper.py              App and isolated STL worker entry point
dem_to_hollow_stl_v7.py         Terrain mesh and Logo geometry core
assets/                        Icons and macOS display-name localization
tests/                         Core, geometry, state, and native GUI regressions
tools/create_demo_assets.py     Synthetic DEM and transparent PNG fixture generator
macos_build.py                 Project-local PyInstaller launcher with timestamp retries
build_macos_app.sh              Local macOS app build
release_macos.sh                Developer ID signing, Apple notarization, DMG distribution
licenses/                      Upstream license texts from the validated environment
```

The core script also supports batch processing; see the [CLI guide (Chinese)](docs/CLI.md). Its configuration is independent of the GUI. Logo processing is disabled by default; review `CONFIG` input paths, output paths, and dimensions before using your own data.

## GitHub Releases and source distribution

**Do not commit App or DMG bundles to the source repository.** `.gitignore` excludes build outputs, virtual environments, DEMs, models, caches, and certificates. Developers can build from source; end users download installers from Releases.

For a release, upload the signed and notarized `LunaForm_…_arm64.dmg` and its matching `.dmg.sha256` file. Include changes, system requirements, signing status, and known issues in the release notes. If distributing an `.app` separately, wrap it in a ZIP that preserves macOS metadata rather than committing the app directory to Git.

## License and third-party components

LunaForm's source code is licensed under the **[MIT License](LICENSE)**, with its existing copyright notice preserved. This license does not replace the licenses for dependencies, lunar datasets, or user-provided Logos.

Major dependencies include CustomTkinter, Pillow, NumPy, Rasterio/GDAL, OpenCV, Shapely/GEOS, Trimesh, and Manifold3D. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for license summaries, project links, and validated versions, and [licenses/](licenses/README.md) for upstream license-text snapshots. GEOS, binary wheels, and other bundled components retain their own terms. Preserve the applicable notices when distributing your own binaries.

## Contact and contributions

- Developer: Hongming Chu / 褚红明
- Email: [hongming@gmail.com](mailto:hongming@gmail.com)
- Bugs and suggestions: [GitHub Issues](https://github.com/hongming/lunaform/issues)
- Contribution process: [CONTRIBUTING.md (Chinese)](CONTRIBUTING.md)

When reporting an issue, include the app version, macOS version and chip, reproduction steps, and relevant logs. Remove personal paths, credentials, and private assets before sharing them.
