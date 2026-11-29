"""Fetch Sentinel-2 cloudless (EOX, s2cloudless 2020) web-mercator tiles covering the region -> imagery/mosaic.npz.
Imagery: Sentinel-2 cloudless by EOX IT Services GmbH (contains modified Copernicus Sentinel data 2020)."""
import math, os, sys, io, urllib.request, numpy as np
from PIL import Image

z = int(sys.argv[1]) if len(sys.argv) > 1 else 13
lat = float(os.environ.get('LAT', 51.45)); lon = float(os.environ.get('LON', -116.27))
km = float(os.environ.get('KM', 54.0)) + 4                                                     # a little larger than the model square
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
d = os.path.join(root, 'imagery', 'tiles'); os.makedirs(d, exist_ok=True)
def px(la, lo):
    n = 256 * 2 ** z; x = (lo + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(la))) / math.pi) / 2 * n
    return x, y
dla = km / 2 / 111.2; dlo = km / 2 / (111.32 * math.cos(math.radians(lat)))
x0, y0 = px(lat + dla, lon - dlo); x1, y1 = px(lat - dla, lon + dlo)
tx = range(int(x0 // 256), int(x1 // 256) + 1); ty = range(int(y0 // 256), int(y1 // 256) + 1)
mos = np.zeros((len(ty) * 256, len(tx) * 256, 3), np.uint8)
for j, y in enumerate(ty):
    for i, x in enumerate(tx):
        f = os.path.join(d, f'{z}_{x}_{y}.jpg')
        if not os.path.exists(f):
            url = f'https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2020_3857/default/GoogleMapsCompatible/{z}/{y}/{x}.jpg'
            req = urllib.request.Request(url, headers={'User-Agent': 'terrain-model-script'})
            open(f, 'wb').write(urllib.request.urlopen(req, timeout=30).read())
        mos[j*256:(j+1)*256, i*256:(i+1)*256] = np.asarray(Image.open(f).convert('RGB'))
np.savez_compressed(os.path.join(root, 'imagery', f'mosaic_z{z}.npz'), rgb=mos, z=z, px0=tx[0] * 256, py0=ty[0] * 256)
print(len(tx) * len(ty), 'tiles', mos.shape)
