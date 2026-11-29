#!/usr/bin/env bash
# Lake Louise and the Wapta Icefield: 54 x 54 km, 200 mm square, 2x relief, 5 Bambu PLA colours.
# Needs: uv (https://docs.astral.sh/uv/), Bambu Studio (for the 3MF project + slice check).
# KEEP=0.12 is the repo's 2.5 M triangle print file (38 MB); KEEP=0.2 is the 4.1 M triangle original (66 MB).
set -e
cd "$(dirname "$0")"
KEEP="${KEEP:-0.12}"
python3 scripts/download_data.py --lat 51.45 --lon -116.27 --km 54 --z 13
uv run -q --with rasterio --with numpy --with scipy --with pillow --with pyfqmr --with trimesh --with rtree \
  python scripts/build.py --lat 51.45 --lon -116.27 --km 54 --size 200 --exag 2 --keep "$KEEP"
# per-triangle painted Bambu Studio project: 0.16 mm, colour skin 1.5 mm deep, wood (rock + base) on nozzle 2
DT_PROCESS='0.16mm Standard @BBL X2D' DT_SEG_WIDTH=1.5 DT_TOWER_W=150 \
  uv run -q --with numpy --with trimesh python scripts/painted_3mf.py out/lake_louise_5c.3mf "Lake Louise=out/lake_louise_5c.npz@28,56"
DT_FILAMENT_MAP=2,1,1,1,1 DT_WIPE_X=60 DT_WIPE_Y=4 DT_TOWER_W=150 \
  uv run -q --with numpy --with trimesh python tools/gui_layout.py out/lake_louise_5c.3mf --slice
# interactive viewer (three.js page with a relief slider)
(cd viewer && uv run -q --with trimesh --with numpy python build_viewer.py viewer.json)
uv run -q --with numpy --with pillow python scripts/viewer_extras.py viewer/index.html 2 3
echo "done: out/lake_louise_5c.3mf, viewer/index.html"
