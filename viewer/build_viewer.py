"""build_viewer.py: interactive 3D preview page (three.js, GLB embedded) from STL parts.

Usage:  uv run --with trimesh --with numpy python viewer/build_viewer.py viewer.json
Open the written HTML in a browser (three.js from a CDN, meshes embedded).

viewer.json (paths relative to the json file):
{
  "title": "Camera case", "subtitle": "one line: what it is + how to use the page",
  "out": "viewer/index.html",
  "up": "z",                      # CAD up axis (OpenSCAD = z); converted to three.js y-up
  "rotate": [90, 0, 0],           # optional extra CAD-frame rotation (deg, x then y then z) to show the
                                  # object as it is used, e.g. a wall mount modelled lying on its back
  "parts": [
    {"name": "Case", "stl": "case.stl", "color": "#D9A21B", "group": "Printed",
     "note": "what it is, how it prints/assembles", "mat": "PLA, 0.20 mm",
     "explode": [0, 0, 30]}       # optional, mm in CAD frame at slider = 1
  ],
  "facts":  [["Hole spacing", "42.2 mm"]],   # optional key/value table
  "checks": ["Back face flat", "..."]        # optional 'checked before printing' list
}
Groups named "Context" (wall, board, screws, phone...) start see-through-able and are excluded from the size readout.
"""
import json, math, sys, base64, os, numpy as np, trimesh
from trimesh.visual.material import PBRMaterial

cfg_path = sys.argv[1]; base = os.path.dirname(os.path.abspath(cfg_path))
cfg = json.load(open(cfg_path))
rx, ry, rz = [math.radians(a) for a in cfg.get('rotate', [0, 0, 0])]
T = trimesh.transformations
U = T.concatenate_matrices(T.rotation_matrix(rz, [0, 0, 1]), T.rotation_matrix(ry, [0, 1, 0]), T.rotation_matrix(rx, [1, 0, 0]))
Y = T.rotation_matrix(math.radians(-90), [1, 0, 0]) if cfg.get('up', 'z') == 'z' else np.eye(4)
R = Y @ U   # user rotation in the CAD frame, then CAD z-up -> three.js y-up
def yup(v): return [float(x) for x in (R[:3, :3] @ np.asarray(v, float))]

scene = trimesh.Scene(); meta = []
for i, p in enumerate(cfg['parts']):
    m = trimesh.load(os.path.join(base, p['stl']), force='mesh'); m.apply_transform(R); m.merge_vertices()
    col = p.get('color', '#B0B4B8'); r, g, b = [int(col[k:k + 2], 16)/255 for k in (1, 3, 5)]
    lin = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4   # glTF baseColorFactor is linear; hex is sRGB
    r, g, b = lin(r), lin(g), lin(b)
    m.visual = trimesh.visual.TextureVisuals(material=PBRMaterial(baseColorFactor=[r, g, b, 1.0], metallicFactor=0.0, roughnessFactor=0.65))
    node = f'p{i:02d}'; scene.add_geometry(m, node_name=node, geom_name=node)
    meta.append(dict(node=node, name=p['name'], col=col, group=p.get('group', 'Parts'), note=p.get('note', ''),
                     mat=p.get('mat', ''), ex=yup(p.get('explode', [0, 0, 0])), tris=len(m.faces)))
glb = scene.export(file_type='glb')
tpl = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'template.html')).read()
if 'lights' in cfg:   # optional [hemisphere, sun, fill] intensities (defaults 1.6, 2.2, 0.8 wash out saturated multi-colour models)
    h, su, fi = cfg['lights']
    tpl = tpl.replace('HemisphereLight(0xffffff, 0x6b7480, 1.6)', f'HemisphereLight(0xffffff, 0x6b7480, {h})')
    tpl = tpl.replace('DirectionalLight(0xffffff, 2.2)', f'DirectionalLight(0xffffff, {su})').replace('DirectionalLight(0xffffff, 0.8)', f'DirectionalLight(0xffffff, {fi})')
esc = lambda s: s.replace('&', '&amp;').replace('<', '&lt;')
facts = ''.join(f'<tr><td>{esc(k)}</td><td>{esc(v)}</td></tr>' for k, v in cfg.get('facts', []))
checks = ''.join(f'<li>{esc(c)}</li>' for c in cfg.get('checks', []))
out = (tpl.replace('__TITLE__', esc(cfg['title'])).replace('__SUB__', esc(cfg.get('subtitle', '')))
          .replace('__FACTS__', facts).replace('__CHECKS__', checks)
          .replace('__GLB__', base64.b64encode(glb).decode()).replace('__PARTS__', json.dumps(meta, ensure_ascii=False)))
op = os.path.join(base, cfg.get('out', 'viewer/index.html')); os.makedirs(os.path.dirname(op), exist_ok=True)
open(op, 'w').write(out)
print(f'{len(meta)} parts, {sum(m["tris"] for m in meta)} tris, glb {len(glb)/1e6:.2f} MB -> {op} ({len(out)/1e6:.2f} MB)')
