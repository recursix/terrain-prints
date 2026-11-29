"""Lake Louise terrain, v2: native-resolution DEM, 5 colour classes painted per face, adaptive mesh.

uv run -q --with rasterio --with numpy --with scipy --with pillow --with pyfqmr --with trimesh --with rtree python scripts/build.py [--exag 2]
Defaults = Lake Louise / Wapta Icefield. DEM tiles in dem/ must cover the square in one row of 1-degree tiles (west longitudes).
Outputs: out/lake_louise.stl (one colour), out/lake_louise_5c.npz (V, F, L for painted_3mf.py), viewer/*.stl, out/preview.png
Labels (= filament k+1): 0 rock (also walls + bottom), 1 forest, 2 subalpine, 3 snow/ice, 4 water.
"""
import argparse, glob, json, os, numpy as np, rasterio, pyfqmr, trimesh
from scipy import ndimage
from PIL import Image

ap = argparse.ArgumentParser()
ap.add_argument('--lat', type=float, default=51.45)
ap.add_argument('--lon', type=float, default=-116.27)
ap.add_argument('--km', type=float, default=54.0)
ap.add_argument('--size', type=float, default=200.0)
ap.add_argument('--exag', type=float, default=2.0)
ap.add_argument('--base', type=float, default=3.0)
ap.add_argument('--cell', type=float, default=0.0625)    # 2x finer than the 30 m DEM: bicubic spline in between (smooth, no facets)
ap.add_argument('--keep', type=float, default=0.20)      # print mesh triangle fraction kept after simplification
ap.add_argument('--vkeep', type=float, default=0.016)     # viewer mesh fraction (whole surface)
ap.add_argument('--tree', type=float, default=2200.0)
ap.add_argument('--minarea', type=float, default=1.5)    # mm^2, smaller colour islands are absorbed by their neighbours
ap.add_argument('--z', type=int, default=13)             # imagery zoom
a = ap.parse_args()
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
out = os.path.join(root, 'out'); vdir = os.path.join(root, 'viewer')
os.makedirs(out, exist_ok=True); os.makedirs(vdir, exist_ok=True)
NAMES = ['rock', 'forest', 'subalpine', 'snow', 'water']
PAL = np.array([[176, 160, 136], [47, 82, 51], [125, 154, 78], [244, 245, 247], [58, 166, 185]], float)

# ---------- DEM
tiles = sorted(glob.glob(os.path.join(root, 'dem', '*.tif')), key=lambda p: -float(p.split('_W')[1][:3]))
arrs, tfs = [], []
for p in tiles:
    with rasterio.open(p) as r: arrs.append(r.read(1).astype(np.float32)); tfs.append(r.transform)
dem = np.hstack(arrs); t = tfs[0]
lon0, dlon, lat0, dlat = t.c, t.a, t.f, t.e
R = 6371008.8; k = np.pi / 180; mlat = R * k; mlon = R * k * np.cos(a.lat * k)
src_m = abs(dlat) * mlat
m_per_mm = a.km * 1000 / a.size
n = int(round(a.size / a.cell)) + 1
s = np.linspace(-a.km * 500, a.km * 500, n); sc = (s[:-1] + s[1:]) / 2
def rc_of(xs):
    X, Y = np.meshgrid(xs, -xs)
    lon = a.lon + X / mlon; lat = a.lat + Y / mlat
    return np.stack([(lat - lat0) / dlat - 0.5, (lon - lon0) / dlon - 0.5])
rcv, rcc = rc_of(s), rc_of(sc)                                  # vertices, cell centres
sig = max(0.0, 0.5 * (a.km * 1000 / (n - 1)) / src_m - 0.3)
demf = ndimage.gaussian_filter(dem, sig) if sig > 0.05 else dem
hv = ndimage.map_coordinates(demf, rcv, order=3, mode='nearest')
hmin, hmax = float(hv.min()), float(hv.max())
zv = a.base + (hv - hmin) * a.exag / m_per_mm

# ---------- classes on cell centres
gy, gx = np.gradient(dem, src_m, abs(dlon) * mlon)
slope = np.degrees(np.arctan(np.hypot(gx, gy)))
flat = (ndimage.maximum_filter(dem, 5) - ndimage.minimum_filter(dem, 5)) < 1.6
lab, nl = ndimage.label(flat); sizes = ndimage.sum(flat, lab, np.arange(1, nl + 1))
flatlake = np.isin(lab, np.nonzero(sizes >= 25)[0] + 1).astype(np.float32)
im = np.load(os.path.join(root, 'imagery', f'mosaic_z{a.z}.npz')); rgb = im['rgb'].astype(np.float32) / 255; zz = int(im['z'])
def imagery(rc):
    lat = lat0 + (rc[0] + 0.5) * dlat; lon = lon0 + (rc[1] + 0.5) * dlon; nn = 256 * 2 ** zz
    x = (lon + 180) / 360 * nn - im['px0'] - 0.5
    y = (1 - np.arcsinh(np.tan(np.radians(lat))) / np.pi) / 2 * nn - im['py0'] - 0.5
    return np.stack([ndimage.map_coordinates(rgb[..., c], [y, x], order=1, mode='nearest') for c in range(3)], -1)
sat = imagery(rcc); r, g, b = sat[..., 0], sat[..., 1], sat[..., 2]
h = ndimage.map_coordinates(dem, rcc, order=1, mode='nearest')
sl = ndimage.map_coordinates(slope, rcc, order=1, mode='nearest')
lake = ndimage.map_coordinates(flatlake, rcc, order=1, mode='nearest') > 0.5
v = sat.max(-1); sa = (v - sat.min(-1)) / (v + 1e-6)
snow = ((v > 0.62) & (sa < 0.22)) | ((v > 0.5) & (sa < 0.15) & (h > 2400))
water = (lake & (sl < 6)) | ((b > r + 0.04) & (g > r + 0.02) & (sl < 4) & (v < 0.6))
veg = (g >= r - 0.01) & ~snow & (h < a.tree + 250)
forest = veg & (v < 0.2) & (h < a.tree - 150)
L = np.zeros(h.shape, np.int8); L[veg] = 2; L[forest] = 1; L[snow] = 3; L[water] = 4
# majority filter (0.6 mm window), then absorb islands smaller than minarea into the nearest other label
sgc = 0.15 / a.cell   # soft vote over ~0.15 mm: smooth, rounded colour borders
oh = np.stack([ndimage.gaussian_filter((L == c).astype(np.float32), sgc) for c in range(5)]); L = oh.argmax(0).astype(np.int8); del oh
mincells = a.minarea / a.cell ** 2
for _ in range(2):
    bad = np.zeros(L.shape, bool)
    for c in range(5):
        m = L == c; lb, nb = ndimage.label(m)
        if nb: bad |= np.isin(lb, np.nonzero(ndimage.sum(m, lb, np.arange(1, nb + 1)) < mincells)[0] + 1)
    if not bad.any(): break
    idx = ndimage.distance_transform_edt(bad, return_distances=False, return_indices=True)
    L = L[idx[0], idx[1]]
pct = {nm: round(float(np.mean(L == c)) * 100, 1) for c, nm in enumerate(NAMES)}
zq = np.stack([zv[:-1, :-1], zv[1:, :-1], zv[:-1, 1:], zv[1:, 1:]])
np.savez_compressed(os.path.join(out, 'labels.npz'), L=L.astype(np.int8), cell=a.cell, size=a.size, base=a.base, exag=a.exag,
                    m_per_mm=m_per_mm, hmin=hmin, zcmin=zq.min(0).astype(np.float32), zcmax=zq.max(0).astype(np.float32),
                    lat=a.lat, lon=a.lon, km=a.km)   # cell labels + cell z range (mm), row 0 = north

# ---------- dense mesh
xs = np.arange(n) * a.cell
X, Y = np.meshgrid(xs, xs[::-1])
Vtop = np.stack([X, Y, zv], -1).reshape(-1, 3)
i = np.arange(n - 1); I, J = np.meshgrid(i, i, indexing='ij')
v00 = I * n + J; v01 = v00 + 1; v10 = v00 + n; v11 = v10 + 1
Ftop = np.concatenate([np.stack([v00, v10, v11], -1).reshape(-1, 3), np.stack([v00, v11, v01], -1).reshape(-1, 3)])
Ltop = np.concatenate([L.reshape(-1), L.reshape(-1)])

def walls_bottom():
    loop = np.array([(n - 1) * n + j for j in range(n)] + [ii * n + n - 1 for ii in range(n - 2, -1, -1)] +
                    [j for j in range(n - 2, -1, -1)] + [ii * n for ii in range(1, n - 1)])
    P = Vtop[loop]; B = P.copy(); B[:, 2] = 0
    m = len(loop); V = np.concatenate([P, B, [[xs[-1] / 2, xs[-1] / 2, 0]]])
    t_ = np.arange(m); t2 = np.roll(t_, -1); b_ = t_ + m; b2 = t2 + m
    F = np.concatenate([np.stack([t_, b_, b2], -1), np.stack([t_, b2, t2], -1), np.stack([np.full(m, 2 * m), b2, b_], -1)])
    return V, F

def simplify(V, F, keep):
    used = np.unique(F); remap = np.full(len(V), -1); remap[used] = np.arange(len(used))
    Vs, Fs = V[used], remap[F]
    if len(Fs) < 50: return Vs, Fs
    sm = pyfqmr.Simplify(); sm.setMesh(Vs.astype(np.float64), Fs.astype(np.int32))
    sm.simplify_mesh(target_count=max(20, int(len(Fs) * keep)), aggressiveness=6, preserve_border=True, verbose=False)
    Vo, Fo, _ = sm.getMesh(); return Vo, Fo

def merge(parts):
    """parts: list of (V, F, label). Weld identical coordinates (borders were preserved exactly)."""
    Va = np.concatenate([p[0] for p in parts]); off = np.cumsum([0] + [len(p[0]) for p in parts[:-1]])
    Fa = np.concatenate([p[1] + o for p, o in zip(parts, off)]); La = np.concatenate([np.full(len(p[1]), p[2]) for p in parts])
    key = np.round(Va / 1e-4).astype(np.int64)
    uq, inv = np.unique(key, axis=0, return_inverse=True); inv = inv.reshape(-1)
    Vm = np.zeros((len(uq), 3)); Vm[inv] = Va
    Fm = inv[Fa]; ok = (Fm[:, 0] != Fm[:, 1]) & (Fm[:, 1] != Fm[:, 2]) & (Fm[:, 0] != Fm[:, 2])
    Fm, La = Fm[ok], La[ok]
    # the simplifier occasionally leaves a folded sliver: the same triangle twice with opposite winding -> drop both
    _, inv2, cnt = np.unique(np.sort(Fm, 1), axis=0, return_inverse=True, return_counts=True)
    keep = cnt[inv2.reshape(-1)] == 1; Fm, La = Fm[keep], La[keep]
    used = np.unique(Fm); rm = np.full(len(Vm), -1); rm[used] = np.arange(len(used))
    return Vm[used], rm[Fm], La

def write_stl(path, V, F):
    tri = V[F].astype(np.float32); nr = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    nr /= np.linalg.norm(nr, axis=1, keepdims=True) + 1e-12
    rec = np.zeros(len(F), dtype=[('n', '<f4', 3), ('v', '<f4', (3, 3)), ('a', '<u2')]); rec['n'] = nr; rec['v'] = tri
    with open(path, 'wb') as f: f.write(b'terrain'.ljust(80, b' ')); f.write(np.uint32(len(F)).tobytes()); f.write(rec.tobytes())

Vw, Fw = walls_bottom()
for tag, keep in (('print', a.keep), ('viewer', a.vkeep)):
    if tag == 'print':
        parts = [simplify(Vtop, Ftop[Ltop == c], keep) + (c,) for c in range(5)]
        Vm, Fm, Lm = merge(parts + [(Vw, Fw, 0)])
        tm = trimesh.Trimesh(Vm, Fm, process=False)
        chk = dict(watertight=bool(tm.is_watertight), winding=bool(tm.is_winding_consistent), bodies=int(tm.body_count),
                   volume_cm3=round(float(tm.volume) / 1000, 1), tris=len(Fm), dense_tris=len(Ftop) + len(Fw))
        # height error of the simplified surface vs the dense grid (vertical rays at 40k random grid points)
        rng = np.random.default_rng(0); pick = rng.choice(len(Vtop), 40000, replace=False)
        o = Vtop[pick] + [0, 0, 50]; hit, ri, _ = tm.ray.intersects_location(o, np.tile([0, 0, -1.0], (len(o), 1)), multiple_hits=False)
        err = np.abs(hit[:, 2] - Vtop[pick][ri, 2]); chk['height_err_mm'] = [round(float(np.percentile(err, 99)), 3), round(float(err.max()), 3)]
        np.savez_compressed(os.path.join(out, 'lake_louise_5c.npz'), V=Vm, F=Fm, L=Lm.astype(np.int8))
        write_stl(os.path.join(out, 'lake_louise.stl'), Vm, Fm)
    else:
        # viewer: simplify the whole surface (borders free to move), colour each triangle by the label under its centroid
        Vs, Fs = simplify(Vtop, Ftop, keep)
        cen = Vs[Fs].mean(1); jj = np.clip((cen[:, 0] / a.cell).astype(int), 0, n - 2)
        ii = np.clip(((xs[-1] - cen[:, 1]) / a.cell).astype(int), 0, n - 2); Ls_ = L[ii, jj]
        parts = [(Vs, Fs[Ls_ == c], c) for c in range(5)]
        for (Vp, Fp, c) in parts: write_stl(os.path.join(vdir, f'top_{NAMES[c]}.stl'), Vp, Fp)
        write_stl(os.path.join(vdir, 'base.stl'), Vw, Fw)
        vt = sum(len(p[1]) for p in parts)
for old in glob.glob(os.path.join(vdir, 'top_*.stl')):
    if os.path.basename(old)[4:-4] not in NAMES: os.remove(old)

# ---------- preview: classes + satellite, hillshade
st = max(1, int(round(0.375 / a.cell))); hz = zv[::st, ::st] * m_per_mm; gy2, gx2 = np.gradient(hz, a.cell * st * m_per_mm)
slp = np.arctan(np.hypot(gx2, gy2)); asp = np.arctan2(-gx2, gy2)
hs = np.clip(np.sin(np.radians(40)) * np.cos(slp) + np.cos(np.radians(40)) * np.sin(slp) * np.cos(np.radians(315) - asp), 0, 1)[:-1, :-1]
Ls = L[::st, ::st][:hs.shape[0], :hs.shape[1]]; Ss = sat[::st, ::st][:hs.shape[0], :hs.shape[1]]
img = np.hstack([PAL[Ls] * (0.35 + 0.65 * hs[..., None]), np.clip(Ss * 1.5, 0, 1) * 255 * (0.55 + 0.45 * hs[..., None])])
Image.fromarray(img.clip(0, 255).astype(np.uint8)).save(os.path.join(out, 'preview.png'))

info = dict(region=f'{a.km:.0f} x {a.km:.0f} km centred {a.lat}, {a.lon}', size_mm=a.size, exag=a.exag, scale=f'1:{m_per_mm*1000:,.0f}',
            elev_m=[round(hmin), round(hmax)], height_mm=round(float(zv.max()), 1), grid_mm=a.cell, viewer_tris=vt, colour_pct=pct, **chk)
json.dump(info, open(os.path.join(out, 'info.json'), 'w'), indent=1); print(json.dumps(info))
