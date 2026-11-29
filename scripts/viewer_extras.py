"""Patch viewer/index.html (built by the skill's build_viewer.py) with a live relief (vertical exaggeration) slider.
Heights above the base are rescaled: y = B + (y0 - B) * k / K0, the 3 mm base stays put.
Also drapes the print's own colour map (out/labels.npz) over the surface as a texture, so colour borders on screen are the
print's smooth borders instead of following the lighter viewer triangles.
Usage: uv run -q --with numpy --with pillow python scripts/viewer_extras.py viewer/index.html [built_exag=2] [base_mm=3]"""
import sys, os, json, io, base64, numpy as np
from PIL import Image
p = sys.argv[1]; K0 = float(sys.argv[2]) if len(sys.argv) > 2 else 2.0; B = float(sys.argv[3]) if len(sys.argv) > 3 else 3.0
s = open(p).read()
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
cfg = json.load(open(os.path.join(root, 'viewer', 'viewer.json')))
NAMES = ['rock', 'forest', 'subalpine', 'snow', 'water']
col = {pt['stl'][4:-4]: pt['color'] for pt in cfg['parts'] if pt['stl'].startswith('top_')}
PAL = np.array([[int(col[n][i:i + 2], 16) for i in (1, 3, 5)] for n in NAMES], np.uint8)
L = np.load(os.path.join(root, 'out', 'labels.npz'))['L']
img = Image.fromarray(PAL[L]).resize((4096, 4096), Image.LANCZOS)    # antialiased borders
buf = io.BytesIO(); img.save(buf, 'JPEG', quality=90); TEX = 'data:image/jpeg;base64,' + base64.b64encode(buf.getvalue()).decode()
hud = f'''<label class="ctl" id="reliefCtl">Relief <input id="exag" type="range" min="1" max="5" step="0.1" value="{K0}" aria-label="Vertical exaggeration"> <output id="exagV" style="font-family:var(--f-mono);min-width:7.5em">{K0:.1f}x</output></label>
<!--PICK_HUD-->'''
js = f'''
// ---- relief slider (terrain): rescale heights above the base, recompute normals
const RB = {B}, RK0 = {K0}; let reliefMeshes = [], surfMeshes = [], nAcc = null, reliefK = RK0, reliefPending = false, reliefTop0 = 0;
function initRelief(root) {{
  root.traverse(o => {{ if (o.isMesh) {{ const a = o.geometry.attributes.position; o.userData.y0 = Float32Array.from({{ length: a.count }}, (_, i) => a.getY(i)); reliefMeshes.push(o); }} }});
  // smooth shading: one shared normal per (x, z) across all surface pieces, so colour borders show no seams
  const grp = Object.fromEntries(PARTS.map(p => [p.node, p.group])), ids = new Map();
  surfMeshes = reliefMeshes.filter(o => grp[o.userData.part] === 'Surface');
  for (const o of surfMeshes) {{
    const a = o.geometry.attributes.position, gid = new Int32Array(a.count);
    for (let i = 0; i < a.count; i++) {{ const k = Math.round(a.getX(i) * 400) * 1e6 + Math.round(a.getZ(i) * 400); let v = ids.get(k); if (v === undefined) {{ v = ids.size; ids.set(k, v); }} gid[i] = v; }}
    o.userData.gid = gid; o.material.flatShading = false; o.material.needsUpdate = true;
  }}
  nAcc = new Float32Array(ids.size * 3); smoothNormals();
  // colour texture = the print's own label map; UV from plan position (north = image top)
  const tex = new THREE.TextureLoader().load(document.getElementById('ctex').textContent.trim(), () => apply());
  tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = renderer.capabilities.getMaxAnisotropy();
  const x0 = bbox.min.x, wx = bbox.max.x - bbox.min.x, y0c = -bbox.max.z, wy = bbox.max.z - bbox.min.z;
  for (const o of surfMeshes) {{
    const a = o.geometry.attributes.position, uv = new Float32Array(a.count * 2);
    for (let i = 0; i < a.count; i++) {{ uv[i * 2] = (a.getX(i) - x0) / wx; uv[i * 2 + 1] = (-a.getZ(i) - y0c) / wy; }}
    o.geometry.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
    o.material.map = tex; o.userData.base = new THREE.Color(1, 1, 1); o.material.needsUpdate = true;
  }}
  reliefTop0 = bbox.max.y;
  const el = document.getElementById('exag'), out = document.getElementById('exagV');
  const show = () => {{ const h = RB + (reliefTop0 - RB) * reliefK / RK0; out.textContent = reliefK.toFixed(1) + 'x, ' + h.toFixed(1) + ' mm'; }};
  el.addEventListener('input', () => {{ reliefK = +el.value; show(); if (!reliefPending) {{ reliefPending = true; requestAnimationFrame(applyRelief); }} }});
  show();
}}
function smoothNormals() {{
  nAcc.fill(0); const A = new THREE.Vector3(), B = new THREE.Vector3(), C = new THREE.Vector3();
  for (const o of surfMeshes) {{
    const g = o.geometry, a = g.attributes.position, ix = g.index ? g.index.array : null, gid = o.userData.gid, n = ix ? ix.length : a.count;
    for (let t = 0; t < n; t += 3) {{
      const i0 = ix ? ix[t] : t, i1 = ix ? ix[t + 1] : t + 1, i2 = ix ? ix[t + 2] : t + 2;
      A.fromBufferAttribute(a, i0); B.fromBufferAttribute(a, i1).sub(A); C.fromBufferAttribute(a, i2).sub(A); B.cross(C);   // area-weighted
      if (B.y < 0) B.negate();
      for (const i of [i0, i1, i2]) {{ const q = gid[i] * 3; nAcc[q] += B.x; nAcc[q + 1] += B.y; nAcc[q + 2] += B.z; }}
    }}
  }}
  for (const o of surfMeshes) {{
    const a = o.geometry.attributes.position, gid = o.userData.gid, nr = new Float32Array(a.count * 3);
    for (let i = 0; i < a.count; i++) {{ const q = gid[i] * 3, x = nAcc[q], y = nAcc[q + 1], z = nAcc[q + 2], l = Math.hypot(x, y, z) || 1; nr[i * 3] = x / l; nr[i * 3 + 1] = y / l; nr[i * 3 + 2] = z / l; }}
    o.geometry.setAttribute('normal', new THREE.BufferAttribute(nr, 3));
  }}
}}
function applyRelief() {{
  reliefPending = false; const f = reliefK / RK0;
  for (const o of reliefMeshes) {{
    const a = o.geometry.attributes.position, y0 = o.userData.y0;
    for (let i = 0; i < a.count; i++) {{ const y = y0[i]; a.setY(i, y > RB ? RB + (y - RB) * f : y); }}
    a.needsUpdate = true; if (!surfMeshes.includes(o)) o.geometry.computeVertexNormals(); o.geometry.computeBoundingBox(); o.geometry.computeBoundingSphere();
  }}
  smoothNormals();
  bbox.max.y = RB + (reliefTop0 - RB) * f;
  const sz = bbox.getSize(new THREE.Vector3());
  document.getElementById('size').textContent = `${{sz.x.toFixed(1)}} wide × ${{sz.z.toFixed(1)}} deep × ${{sz.y.toFixed(1)}} high (mm, as shown)`;
  apply();
}}
const GLB ='''
assert '<!--PICK_HUD-->' in s and 'const GLB =' in s and 'buildChips(); apply();' in s
s = s + f'\n<script type="text/plain" id="ctex">{TEX}</script>\n'
s = s.replace('<!--PICK_HUD-->', hud, 1).replace('const GLB =', js, 1).replace('buildChips(); apply();', 'buildChips(); apply(); initRelief(root);', 1)
open(p, 'w').write(s); print('relief slider + colour texture added', p, f'{len(TEX)/1e6:.1f} MB texture')
