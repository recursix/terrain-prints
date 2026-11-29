"""Download the source data for a region (nothing here needs an account or API key).

  python3 scripts/download_data.py [--lat 51.45] [--lon -116.27] [--km 54] [--z 13]

1. Copernicus GLO-30 DEM 1x1 degree tiles covering the square -> dem/ (AWS open data, s3://copernicus-dem-30m)
2. Sentinel-2 cloudless 2020 imagery tiles (EOX) -> imagery/mosaic_z{z}.npz, via scripts/fetch_imagery.py

The raw data is not part of this repository: see ATTRIBUTION.md for the licences."""
import argparse, math, os, subprocess, sys, urllib.request

ap = argparse.ArgumentParser()
ap.add_argument('--lat', type=float, default=51.45)
ap.add_argument('--lon', type=float, default=-116.27)
ap.add_argument('--km', type=float, default=54.0)
ap.add_argument('--z', type=int, default=13)
a = ap.parse_args()
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.makedirs(os.path.join(root, 'dem'), exist_ok=True)

dla = a.km / 2 / 111.2 + 0.01; dlo = a.km / 2 / (111.32 * math.cos(math.radians(a.lat))) + 0.01
for la in range(math.floor(a.lat - dla), math.floor(a.lat + dla) + 1):
    for lo in range(math.floor(a.lon - dlo), math.floor(a.lon + dlo) + 1):
        ns = f"{'N' if la >= 0 else 'S'}{abs(la):02d}_00"; ew = f"{'E' if lo >= 0 else 'W'}{abs(lo):03d}_00"
        name = f'Copernicus_DSM_COG_10_{ns}_{ew}_DEM'
        dst = os.path.join(root, 'dem', name + '.tif')
        if os.path.exists(dst): print('have', name); continue
        url = f'https://copernicus-dem-30m.s3.amazonaws.com/{name}/{name}.tif'
        print('get ', url); urllib.request.urlretrieve(url, dst)

env = dict(os.environ, LAT=str(a.lat), LON=str(a.lon), KM=str(a.km))
subprocess.run([sys.executable, os.path.join(root, 'scripts', 'fetch_imagery.py'), str(a.z)], check=True, env=env)
