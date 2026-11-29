# terrain-prints

Real terrain as multi-colour 3D prints. Copernicus GLO-30 elevation (30 m) gives the shape, Sentinel-2 imagery gives
the colours, and the pipeline writes a Bambu Studio project where every triangle is painted with one of five filaments.

![Lake Louise terrain print, 5 colours](img/terrain_card.jpg)

## First print: Lake Louise and the Wapta Icefield

54 x 54 km of the Canadian Rockies around Lake Louise (Banff and Yoho), centred 51.45 N, 116.27 W.

| | |
|---|---|
| Model size | 200 x 200 x 21.6 mm, north is +Y |
| Horizontal scale | 1:270,000 (1 mm = 270 m) |
| Vertical exaggeration | 2x |
| Elevation range | 1,017 to 3,523 m |
| Colours | rock + base 30%, forest 34%, subalpine 26%, snow and ice 9%, lakes 0.6% |
| Print file | `print/lake_louise_5c.3mf`, 2.5 M triangles, watertight, one body |
| Print estimate | about 27 h, about 275 g PLA at 0.16 mm (Bambu X2D, 5 colours) |

![Top view](img/terrain_g1.jpg)
![Side view across the icefield](img/terrain_g2.jpg)

### Filaments

| Slot | Class | Bambu filament | Colour |
|---|---|---|---|
| 1 | Rock, walls and base | PLA Wood Classic Birch | #918669 |
| 2 | Forest | PLA Basic Mistletoe Green | #3F8E43 |
| 3 | Subalpine meadows | PLA Matte Apple Green | #C2E189 |
| 4 | Snow and ice | PLA Matte Ivory White | #FFFFFF |
| 5 | Lakes | PLA Basic Turquoise | #00B1B7 |

The colours were picked with `scripts/match_colours.py` (CIE deltaE 2000 against Bambu Studio's filament colour list),
then reordered for contrast.

### How to print

Open `print/lake_louise_5c.3mf` in Bambu Studio. It is set up for an X2D (two nozzles): slot 1 (wood, rock + base)
on the second nozzle, slots 2 to 5 on the AMS. 0.16 mm Standard, no supports. The colours are a 1.5 mm skin over
the beige core (`mmu_segmented_region_max_width`), which keeps the number of colour changes and the purge down.
On another multi-material printer, re-assign the five filaments and re-slice.

Pause-and-swap idea: forest tops out at z 11.2 mm, so with a pause there you can turn the forest slot into a sixth colour.

## Pipeline

```
scripts/download_data.py   DEM tiles (AWS open data) + Sentinel-2 cloudless tiles (EOX), no key needed
scripts/build.py           DEM -> 0.0625 mm bicubic grid -> colour classes -> per-colour simplified, welded, watertight mesh
scripts/painted_3mf.py     mesh + labels -> Bambu Studio project with per-triangle filament paint
tools/gui_layout.py        rewrites the project settings the way the Studio GUI saves them for a 2-nozzle printer, optional headless slice
viewer/build_viewer.py     three.js preview page from the per-colour viewer meshes
scripts/viewer_extras.py   adds a live relief slider and drapes the print's own colour map on the viewer
```

`./make_lake_louise.sh` runs everything for the Lake Louise region. Requirements: Python 3, [uv](https://docs.astral.sh/uv/),
Bambu Studio (for the 3MF round trip and the slice check). `build.py` peaks around 9 GB of RAM.

How the colours are decided (`build.py`): snow = bright, low-saturation pixels (lower threshold above 2,400 m);
lakes = flat DEM patches plus blue-green pixels on gentle slopes; vegetation = green pixels below the treeline, dense dark
vegetation = forest; everything else is rock. A soft majority vote smooths the borders, and colour islands under
1.5 mm2 are merged into their neighbours so nothing is too small to print.

Mesh: 20.5 M dense triangles, simplified per colour with borders kept exactly (pyfqmr), welded back together.
`--keep 0.12` (the file in `print/`) gives 2.5 M triangles, 99% of the surface within 0.02 mm of the dense grid.
`KEEP=0.2 ./make_lake_louise.sh` builds the 4.1 M triangle version (66 MB, too big for this repo).

Other regions: `download_data.py` and `build.py` take `--lat --lon --km --size --exag`. The class thresholds
(treeline, snow) are tuned for the Rockies and will need a look elsewhere.

## Not included

Raw DEM and imagery tiles (download them), intermediate meshes and the generated viewer page (rebuilt by the script).

## Licence and data credits

Code: MIT (`LICENSE`). Models and images: CC BY-NC-SA 4.0 (`LICENSE-models.md`), because the colours are derived from the EOX Sentinel-2 cloudless 2020 mosaic (CC BY-NC-SA 4.0).
Data: Copernicus DEM GLO-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018, provided under
COPERNICUS by the European Union and ESA. Contains modified Copernicus Sentinel data 2020 (Sentinel-2 cloudless by
EOX IT Services GmbH). Full text in `ATTRIBUTION.md`.
