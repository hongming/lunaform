[中文](README.md) | **English**

# LunarForm · 月面模型

<img src="assets/app-icon-1024.png" alt="LunarForm app icon" width="120">

**Turn real lunar terrain data into 3D-printable models**

**把真实的月球地形数据，变成可以拿在手中的模型**

LunarForm is a macOS app for exploring real lunar elevation data. Find a crater, mountain range, or mare, choose the area you want, set the model size and relief height, and generate an STL ready for 3D printing. Terrain processing and modeling run locally on your Mac.

**3.0.0 Preview 31 · Build 47** | Apple silicon (M-series) | macOS 14 or later | English and Simplified Chinese

**[Download for macOS](https://github.com/hongming/lunarform/releases/download/v3.0.0-preview31/LunarForm_3.0.0_Preview31_arm64.dmg)** · [All releases](https://github.com/hongming/lunarform/releases) · [Copernicus sample DEM · 1.4 MB](docs/examples/copernicus.tif) · [Finished STL · 19 MB](docs/examples/copernicus.stl) · [Quick start](#quick-start) · [Report an issue](https://github.com/hongming/lunarform/issues)

## Lunar models in print

| Framed lunar relief | Test prints |
| :---: | :---: |
| <img src="docs/photos/2026-08-17-lunar-model.jpg" alt="A square lunar relief in a wooden frame" width="390"> | <img src="docs/photos/2026-08-04-lunar-prints.jpg" alt="Gray lunar terrain tiles on a wooden table, several with raised yellow logos in one corner" width="390"> |
| August 17, 2026 | August 4, 2026 |

**December 27, 2026 · Night Whisper Star Party**

Back in August, I wrote on WeChat about hoping to bring a batch of lunar prints to a star party. Four months later, I got to share a few with fellow amateur astronomers. Everyone loved them.

We usually look at the Moon through a telescope. This time, we could hold a little piece of it in our hands.

## Quick start

1. **Install LunarForm.** [Download the Preview 31 DMG](https://github.com/hongming/lunarform/releases/download/v3.0.0-preview31/LunarForm_3.0.0_Preview31_arm64.dmg), open it, and drag LunarForm into **Applications**. Launch it from there. No Python installation is needed.
2. **Open a small sample.** Open [Copernicus sample DEM · 1.4 MB](docs/examples/copernicus.tif) via **Download raw file** on GitHub, then open the downloaded file in LunarForm. The crater sits near the center, so you can skip the 8 GB global map for now.
3. **Make your first model.** Draw a square around the crater, keep the default design settings and generate the model. In **Preview & Save**, click **Save STL Files…**. [Continue to slicing and printing](#5-slice-and-print).

**Just want to try slicing?** [Download the finished Copernicus STL (19 MB)](docs/examples/copernicus.stl) using **Download raw file**. It includes a raised logo and measures 208.5 mm across. Check your build plate size before printing. Its parameters and checks are listed [below](#the-model-in-this-example).

<details>
<summary>Verify the Preview 31 installer</summary>

This checksum applies only to the Apple-notarized `LunarForm_3.0.0_Preview31_arm64.dmg` (about 170 MB).

Open Terminal, type `shasum -a 256` followed by a space, then drag the DMG into the Terminal window and press Return. The first string in the output should match this SHA-256 checksum exactly.

```text
62550f0d76d42fd35e70518ce5c5153d5c20e0c67688baa8099d2bab1183d64e
```

If it differs, skip installation and download the DMG again from the project's Releases page.

</details>

## Why LunarForm?

If you shrink a crater nearly 100 km across to fit in your palm, can you still feel the rim?

I started with QGIS and DEMto3D. I wanted an easier way to frame a region, adjust the size and relief, and blend my logo into the terrain. I hadn’t seen an update to DEMto3D in a while, so I wondered if AI coding tools could help me build something that fit the way I worked.

Over several rounds of test prints, a Python script grew into a standalone Mac app. Now I can select a patch of the Moon and see the model change as I adjust the settings.

<details>
<summary>From script to standalone app · Two WeChat Moments posts from August 2026, translated from Chinese</summary>

### August 4 · Lunar terrain prints made with the early script

> I finished my little tool for turning lunar DEMs into 3D-printable models. I only started because DEMto3D hadn’t been updated in a long time and I thought I’d give it a try myself. It grew into a whole workflow that runs independently of QGIS, blends logos into the terrain automatically, and even makes circular models. Going from a DEM file to a piece of the Moon I can actually hold in my hand has been half the fun.

### August 16 · A standalone Mac app

<img src="docs/screenshots/2026-08-16-early-app.jpg" alt="Early Mac app showing a square selection on the lunar map and its dimensions on the right" width="760">

*The app was still called Lunar Terrain Model Generator. The four steps across the top are still in use today.*

> After a few evenings of tinkering, I finally turned the whole process into a standalone app. Now I can pick a patch of the Moon, adjust the size and logo, preview the model, and send it straight to Bambu Studio to prepare for printing. It’s so much simpler. I can’t wait for this fall’s star party. A whole batch of lunar terrain models is on its way! 🌕🛰️🖨️

</details>

## Exploring the Moon: labels and search

Enable **Show landform labels** in the selection view to overlay lunar place names and true outlines of maria, mountain ranges, rilles, and other features on the terrain map.

![LunarForm lunar map with Chinese labels, landform outlines, and a selection around Copernicus crater](docs/screenshots/2026-12-31-landform-labels-zh.png)

*The blue square frames Copernicus crater. In the sidebar, you can adjust label density, filter features by type, or search by name. Chinese interface shown.*

- **Search in English or Chinese.** Enter a full name, a prefix, or another name for the same feature—try “Copernicus”, “哥白尼”, “Mare Imbrium”, or “雨海”. Click a result and the map centers on it and highlights the target.
- **See where features extend.** Hover over a label to see the name, type, diameter, and lunar coordinates.
- **Choose how much to show.** Switch between **Compact**, **Standard**, and **Detailed**, filter by landform class, or hide and abbreviate satellite craters. LunarForm remembers your choices.

**Labels and outlines appear only on the map.** They stay off your printed model and out of any GeoTIFF you export to keep the selected elevation data.

## Selection shapes and rotation

![Left to right: square, rectangle, circle, regular hexagon, and a rotated square](docs/screenshots/selection-shapes-overview-en.png)

| Shape | How to use it |
| --- | --- |
| Square | Center a crater and leave room for the surrounding terrain on all sides. |
| Rectangle | Follow a mountain range or a winding rille. Set the aspect ratio to 2 for a region twice as wide as it is tall. |
| Circle | Frame a crater along its rim. Model width is the diameter. |
| Regular hexagon | Make a set of tiles that fit together. Width is the distance between opposite parallel sides. |

All four shapes rotate. Enter an angle or drag the gold handle to change the orientation; a rotated square is still a square. Rotating a circle keeps the same area selected and changes the orientation of the terrain on the model.

## Make a model of Copernicus crater

### 1. Select

With the sample open, zoom out enough to see the rim. On the global map, enable **Show landform labels**, search for **Copernicus** or **哥白尼**, and click the result. The map centers on the crater and highlights it.

Zoom in and fit a circular selection around the rim. To include nearby craters, switch to a square or rectangle and enlarge the selection. For a set of adjoining tiles, try a regular hexagon.

Open **Details** to review the main landforms in your selection.

### 2. Design

Set the finished width, then adjust the relief height and base thickness. If the rim looks too subtle, raise the relief height a little. You can also add a PNG logo.

### 3. Generate

Review your settings and generate the model. LunarForm checks the dimensions and verifies that the surface is watertight, then opens the preview.

### 4. Preview & Save

Rotate the model to inspect the rim and base from the side. **Click “Save STL Files…” and choose a destination** to keep the generated model.

### 5. Slice and print

For a first print, open the STL in Bambu Studio or your preferred slicer. Choose your printer, nozzle, and material, and place the flat base on the build plate. Slice it, then inspect the first layer and crater rim before sending the job.

#### Printing a lunar tile on edge

On August 4, 2026, I made a batch of prints with my early script. Even the raised yellow logos came through. Look closely at the front tile in the batch photo above and you can see layer lines running around the crater.

After I shared these photos on WeChat Moments, my friend and fellow amateur astronomer **Vark** left a comment suggesting I print the tiles on edge. I tried it on a small sample that very evening. When I put it next to the original, the difference was striking. The layer lines across the lunar plain had all but disappeared.

<img src="docs/photos/lunar-print-orientation-comparison.jpg" alt="Two lunar prints side by side, with visible layer lines on the left and a smoother sample on the right" width="520">

*On the left is the original tile. On the right is the small sample I printed on edge that evening.*

I printed the framed relief at the top of this page on edge, too. You can see the smoother surface in the August 17 photo. Thanks, Vark!

**October 23, 2026 · Printing upright** — Here’s how I positioned another tile on its edge. The Bambu Lab printer was 92% of the way through the job.

![A lunar terrain model printing upright inside a Bambu Lab printer](docs/photos/2026-10-23-bambu-print.jpg)

### The model in this example

**Worked example · October 20, 2026.** The [sample DEM](docs/examples/copernicus.tif) covers about 155 km on each side in 1,312 × 1,312 elevation samples. It was cropped from the USGS LRO LOLA global DEM (March 2014, 118 m). The matching [finished STL](docs/examples/copernicus.stl) is included too.

| Copernicus model | Recorded result |
| --- | --- |
| Finished dimensions | 208.5 × 208.5 × 16 mm |
| Relief and base | 15 mm relief on a 1 mm base |
| Model | 404,392 triangles, including a logo that follows the terrain |
| Geometry checks | Watertight, positive volume, dimensions verified |

These figures come from a saved build report. Changing the selection, logo, mesh quality, or software version can change the result. The dated photos at the top document separate prints.

## Elevation data and scale

LunarForm needs a digital elevation model (DEM), a map that records terrain height at each location. An ordinary photo of the Moon has no height information and cannot replace one. To explore beyond the sample, download the [USGS LRO LOLA global lunar DEM at 118 m resolution](https://astrogeology.usgs.gov/search/map/moon_lro_lola_dem_118m), also linked from LunarForm’s welcome window. Choose the GeoTIFF (about 8 GB) and open the `.tif` in LunarForm; keep it for later projects.

- **118 m is sample spacing, not measurement accuracy.** Display and model generation resample the elevations, and final detail also depends on mesh quality and print settings.
- **Models may be vertically exaggerated.** Relief height is independent, so changing it changes the ratio between horizontal and vertical scale.

## Logo file requirements

A logo is optional. Click **Choose Logo PNG…** in **Design**, then adjust its position, size, and angle. LunarForm traces the outline and raises it from the surface; color and brightness do not change the relief height. **An opaque design with clean edges on a transparent background gives the most predictable results.**

<details>
<summary>PNG preparation, common issues, and the interchangeable insert</summary>

| Check | Recommendation |
| --- | --- |
| Format | Use PNG. Export JPEG, SVG, or other artwork as a transparent PNG first. |
| Background and edges | Leave a small transparent margin. Remove shadows, glows, and feathered edges because partly transparent pixels can become part of the shape. |
| Resolution | There is no fixed pixel requirement. Start with a sharp 512–2048 px image and check the final size in millimeters in the preview. |
| Fine lines and holes | Interior cutouts are supported. The default filter may remove fragments or holes smaller than 20 square pixels. Avoid broken lines, stray pixels, and connections only one pixel wide. |
| Placement | Keep the entire logo and insert inside the model. Allow extra clearance near circular and hexagonal edges. If the logo floats above the surface, move it, shrink it, or try **Follow terrain**. |

**Why does my logo appear as a solid rectangle?** If the PNG has an alpha channel but every pixel is opaque, LunarForm traces the entire image. Remove the background and export again. Painting it white leaves it opaque. For RGB or grayscale PNGs without an alpha channel, LunarForm estimates the background from the top-left pixel.

**Want to print the logo separately?** Enable **Create interchangeable Logo module (pocket + insert)** to leave a recess in the base model. Keep the matching file ending in `_logo_insert.stl`. Zoom in on the sliced layers to check that your nozzle can reproduce fine lines and small holes.

</details>

## Common questions

**How do I get back to the map download link?**

Choose **About → Show Welcome Window…** to reopen the download link.

**Why does the model look rough while I rotate it?**

LunarForm temporarily reduces detail to keep rotation smooth. More detail returns when you stop. Click **Full-resolution Preview** to inspect the current view at full detail. The saved STL retains its full resolution.

## How LunarForm works

LunarForm builds and checks an STL model from your selection. Your slicer then converts the STL into instructions for your printer.

```mermaid
flowchart TD
    A["LRO / LOLA lunar elevation data (GeoTIFF)"] --> B["Browse the map, search, and select a region"]
    B --> C["Local stereographic projection and resampling"]
    C --> D["Set size, relief height, and base thickness"]
    D --> E["Build terrain surface, side walls, and base"]
    E --> F["Check size, watertightness, and volume"]
    F --> G["STL file"]
    G --> H["Slicing software and 3D printing"]
```

## Engineering notes and design choices

<details>
<summary>Loading large maps, projecting terrain, building reliefs, and checking STL files</summary>

| Problem | How LunarForm handles it |
| --- | --- |
| The global elevation map is about 8 GB with over 4.2 billion samples (92,160 × 46,080) | It renders an overview first; when you zoom, it reads only the current view from the original TIFF at 1, 2, 4…× subsampling, caps each detail image at 1,536 pixels per side, and keeps the four most recent views. Display shading never affects exported elevations. |
| Cropping in latitude and longitude changes the shape of features | It reprojects the source elevations once into a rotated local grid using a stereographic projection centered on the selection. All four shapes are defined in model millimeters. |
| A crater rim can disappear at tabletop scale | Horizontal size and relief height are independent. Elevations are normalized and mapped to the requested relief height, so the vertical scale usually differs from the horizontal scale (vertical exaggeration). |
| Circle and hexagon selections still need to become closed solids | It builds a terrain surface with side walls and a base, then intersects circles and hexagons with their footprint outlines. An optional logo relief is joined with a Boolean union. |
| Keeping a 3D preview responsive while rotating | During a drag, it shows a vertex-clustered mesh of about 10,000 triangles; after you stop, about 45,000. **Full-resolution Preview** renders every original triangle for the current view. Saved STLs always keep full detail. |
| Turning a PNG logo into relief that follows the terrain | It extracts contours by alpha threshold (or estimates the background from the top-left pixel without an alpha channel), keeps interior holes, drops fragments under 20 square pixels, simplifies the polygons, and extrudes them. A pocket-and-insert option is also available. |
| Checking that the result is a usable solid | After writing the STL, it re-merges coincident vertices and checks watertightness, positive volume, and planar dimensions. Passing means the geometry is closed, not that every printer or material will print it cleanly. |

Some trade-offs: a local projection reduces scale distortion inside the selection but does not remove projection error across the Moon. Relief height makes small elevation differences visible and touchable, so vertical scale usually differs from horizontal scale. The simplified preview affects the screen only; saved STLs keep full detail.

### Why I dropped the hollow design

I tried hollowing out the model while generating the STL to make the prints lighter. After testing the design, I dropped it.

LunarForm now builds a closed mesh from the terrain, side walls, and base. The slicer determines what goes inside. With the same STL, I can try different wall thicknesses, infill patterns, and densities in Bambu Studio or another slicer without rebuilding the model.

Source files: [local projection and export](dem_cropper/raster_service.py) · [map detail](dem_cropper/terrain_basemap.py) · [3D preview](dem_cropper/stl_viewer.py) · [terrain mesh and logo](dem_to_hollow_stl_v7.py) · [STL checks](dem_cropper/stl_validation.py)

</details>

## Project milestones

| 2026 (UTC+8) | Milestone |
| --- | --- |
| April | Organized lunar elevation data and wrote the first DEM-to-STL scripts. |
| May | Extracted PNG outlines to create standalone 3D logos. |
| July | Improved smoothing and adaptive meshes, fitted logos to the terrain, and added batch processing. |
| August 4 | Generated and printed a batch of lunar models with a script that ran independently of QGIS. |
| August 12–16 | Built a standalone Mac app for selection, design, generation, and preview. Shared the early interface on August 16. |
| August 17 | Photographed the framed lunar relief shown above. |
| October 19–21 | Modeled Sinus Iridum, Copernicus, and Mare Tranquillitatis. Copernicus became the starter example. |
| October 22–23 | Added three selection shapes and rotation, named the app LunarForm, and completed signing and Apple notarization. |
| December 27 | Shared lunar prints with fellow observers at the Night Whisper Star Party. |
| December 30 | Used Tsukikage data to add landform labels, bilingual search, and selection summaries. |
| December 31 | Released [Preview 30](https://github.com/hongming/lunarform/releases/tag/v3.0.0-preview30) with a notarized installer, sample files, and documentation in Chinese and English. |
| December 31 | Unified the English brand as LunarForm and released [Preview 31](https://github.com/hongming/lunarform/releases/tag/v3.0.0-preview31). |

## Special thanks to Tsukikage

The annotated map in [Tsukikage by 10deg](https://github.com/10deg/tsukikage) inspired this feature. Thank you, 10deg, for compiling and sharing **10,466 lunar landform records**, feature outlines, and the V5.1 crater label center calibration table. These data let you find the same feature in English or Chinese and help align crater markers with visible rims.

The underlying names come from the International Astronomical Union’s Gazetteer of Planetary Nomenclature, maintained by the US Geological Survey. Your DEM supplies the terrain elevations.

On December 30, 2026, I used AI coding tools to integrate these data into LunarForm for map labels, name searches, and lists of features inside a selection.

[Dataset inventory (Chinese)](dem_cropper/lunar_data/README.md) · [Tsukikage MIT license](dem_cropper/lunar_data/LICENSE-Tsukikage.txt) · [Third-party notices](THIRD_PARTY_NOTICES.md)

## About this project

I’m Hongming Chu, an amateur astronomer.

I set the direction for LunarForm, define what it needs to do, make test prints, and sign off on each release. OpenAI Codex and Claude Code write most of the code and handle much of the technical implementation.

And yes, I pay the Apple Developer Program membership fee every year, too. 🙂

[StellarTalk](https://www.stellartalk.space) · [GitHub](https://github.com/hongming)

[Share a print or report an issue](https://github.com/hongming/lunarform/issues), or email [hongming@gmail.com](mailto:hongming@gmail.com). [Development guide and release history](DEVELOPMENT.md) · [Preview 31 release notes (Chinese)](RELEASE_PREVIEW_31.md)
