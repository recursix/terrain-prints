"""clean.npz (V, F, per-face labels 0..4) -> Bambu Studio project 3MF with per-triangle filament painting.
Filament k+1 = label k. Unpainted triangles use the object's filament (1)."""
import sys, json, os, tempfile, zipfile, re
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tools'))
import plates_to_3mf as P

out = sys.argv[1]
# each further arg: name=path.npz@xmin,ymin  (bbox min corner on the 256 mm bed)
SPECS = []
for a in sys.argv[2:]:
    nm, rest = a.split('=', 1); pth, pos, *pl = rest.split('@'); SPECS.append((nm, pth, [float(v) for v in pos.split(',')], int(pl[0]) - 1 if pl else 0))
PLATE_NAMES = ['Lake Louise', 'Plate 2', 'Plate 3', 'Plate 4']
NAMES = ['Rock + base: PLA Wood Classic Birch', 'Forest: PLA Basic Mistletoe Green', 'Subalpine: PLA Matte Apple Green', 'Snow: PLA Matte Ivory White', 'Lakes: PLA Basic Turquoise']
COLS = ['#918669', '#3F8E43', '#C2E189', '#FFFFFF', '#00B1B7']
# PrusaSlicer/Bambu TriangleSelector code for a whole (unsplit) triangle painted with filament n
CODE = {1: '4', 2: '8', 3: '0C', 4: '1C', 5: '2C', 6: '3C'}

objs = []
NPL = max(s[3] for s in SPECS) + 1; COLS_G = int(round(NPL ** 0.5)); COLS_G += NPL ** 0.5 > COLS_G
for nm, pth, (x, y), pl in SPECS:
    d = np.load(pth); V, F, L = d['V'], d['F'], d['L']
    V = V - [0, 0, V[:, 2].min()]
    lo, hi = V.min(0), V.max(0); half = (hi - lo) / 2
    objs.append(dict(name=nm, verts=V - (lo + half), tris=F, L=L, half=half, t=[x + (pl % COLS_G) * 256 * 1.2, y - (pl // COLS_G) * 256 * 1.2, 0], plate=pl))   # stored centred on bbox

tmp = tempfile.mkdtemp()
# per-slot filament presets / colours: env DT_FILS='name1;name2;...' and DT_COLS='#hex;...' (5 each); default all PLA Basic
FILS = os.environ.get('DT_FILS', 'Bambu PLA Wood @BBL X2D 0.4 nozzle;Bambu PLA Basic @BBL X2D 0.4 nozzle;Bambu PLA Matte @BBL X2D 0.4 nozzle;Bambu PLA Matte @BBL X2D 0.4 nozzle;Bambu PLA Basic @BBL X2D 0.4 nozzle').split(';')
if 'DT_COLS' in os.environ: COLS = os.environ['DT_COLS'].split(';')
for kind, name, fn in (('machine', 'Bambu Lab X2D 0.4 nozzle', 'machine.json'), ('process', os.environ.get('DT_PROCESS', '0.20mm Standard @BBL X2D'), 'process.json')):
    json.dump(P.flatten(kind, name), open(f'{tmp}/{fn}', 'w'))
import shutil
fils = []
for k in range(5):
    fj = P.flatten('filament', FILS[k]); fj['filament_colour'] = [COLS[k]]
    json.dump(fj, open(f'{tmp}/filament{k+1}.json', 'w')); fils.append(f'{tmp}/filament{k+1}.json')
# tiny reference cube for the settings export
import trimesh
trimesh.creation.box((10, 10, 10)).export(f'{tmp}/cube.stl')
os.makedirs(f'{tmp}/ref', exist_ok=True)
rc, log = P.run([P.BS, '--arrange', '1', '--curr-bed-type', 'Textured PEI Plate', '--load-settings', f'{tmp}/machine.json;{tmp}/process.json',
                 '--load-filaments', ';'.join(fils), '--export-3mf', 'ref.3mf', '--outputdir', f'{tmp}/ref', f'{tmp}/cube.stl'])
if rc != 0: sys.exit(f'reference export failed {rc} {log[-5:]}')
z = zipfile.ZipFile(f'{tmp}/ref/ref.3mf')
ps = json.loads(z.read('Metadata/project_settings.config')); si = z.read('Metadata/slice_info.config').decode()
print('reference filaments:', len(ps.get('filament_colour', [])))
ps['filament_colour'] = COLS
if 'DT_TOWER_W' in os.environ: ps['prime_tower_width'] = os.environ['DT_TOWER_W']
if 'DT_SEG_WIDTH' in os.environ: ps['mmu_segmented_region_max_width'] = os.environ['DT_SEG_WIDTH']   # paint depth into the solid (0 = all the way)
assert len(ps['filament_colour']) == 5, 'need 5 filaments in reference'
project_settings = json.dumps(ps, indent=4)

# write the raw project with paint_color on triangles
P.write_raw(objs, PLATE_NAMES[:NPL], project_settings, si, out + '.raw.3mf')
# inject paint_color: rewrite the object mesh triangles
zin = zipfile.ZipFile(out + '.raw.3mf'); files = {n: zin.read(n) for n in zin.namelist()}
for k, o in enumerate(objs, 1):
    tri_lines = [f'     <triangle v1="{a}" v2="{b}" v3="{c}"' + (f' paint_color="{CODE[l + 1]}"' if l != 0 else '') + '/>' for (a, b, c), l in zip(o['tris'], o['L'])]
    vert_lines = [f'     <vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>' for x, y, z in o['verts']]
    m = files[f'3D/Objects/object_{k}.model'].decode()
    head = m[:m.index('    <vertices>')]
    files[f'3D/Objects/object_{k}.model'] = (head + '    <vertices>\n' + '\n'.join(vert_lines) + '\n    </vertices>\n    <triangles>\n' + '\n'.join(tri_lines)
                                          + '\n    </triangles>\n   </mesh>\n  </object>\n </resources>\n <build/>\n</model>').encode()
# filament names per slot in model_settings (object default filament 1)
with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zo:
    for n, b in files.items(): zo.writestr(n, b)
os.remove(out + '.raw.3mf')
print('wrote', out, os.path.getsize(out) // 1e6, 'MB')
for o in objs:
    print(f"  {o['name']}: {len(o['tris'])} triangles, size {(2 * o['half']).round(1)}, bed min corner {o['t'][:2]}")
    for k, n in enumerate(NAMES):
        if (o['L'] == k).any(): print(f'    filament {k+1}: {n:20s} {np.mean(o["L"] == k) * 100:5.1f}%')
