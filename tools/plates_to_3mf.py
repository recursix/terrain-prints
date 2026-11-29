#!/usr/bin/env python3
"""Build a MULTI-PLATE Bambu Studio project (.3mf) from plate STLs.

Each --plate is "Label=file.stl"; the STL may contain several disjoint parts (a pieces + pins layout
exported from OpenSCAD). Every disjoint part becomes its own object on that plate, centred on the bed.
Plates are laid out in Studio's own plate grid, project settings (printer/process/filament/bed) are
embedded, and the final file is round-tripped through Bambu Studio's CLI so Studio writes it itself.

  plates_to_3mf.py OUT.3mf --plate "1 lanes=p1.stl" --plate "2 bands=p2.stl" [--pieces-dir DIR]
                   [--printer "Bambu Lab X2D 0.4 nozzle"] [--process "0.20mm Standard @BBL X2D"]
                   [--filament "Bambu PETG Basic @BBL X2D 0.4 nozzle"] [--bed "Textured PEI Plate"]

--pieces-dir: optional folder of single-piece STLs; parts are named by matching size + volume
(otherwise parts are called <plate label>_<n>). Exit code 1 if a plate part leaves the bed or overlaps.
See SKILL.md ("Multi-plate 3MF projects") for the format notes this relies on.
"""
import argparse, glob, json, math, os, re, shutil, struct, subprocess, sys, tempfile, zipfile, itertools
from xml.sax.saxutils import escape

BS = '/Applications/BambuStudio.app/Contents/MacOS/BambuStudio'
SYS = os.path.expanduser('~/Library/Application Support/BambuStudio/system/BBL')
NS = ('xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021" '
      'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" requiredextensions="p"')

# ---------------------------------------------------------------- STL / mesh helpers
def load_stl(path):
    raw = open(path, 'rb').read()
    if raw[:5] == b'solid' and b'facet' in raw[:400]:
        vs = re.findall(rb'vertex\s+(\S+)\s+(\S+)\s+(\S+)', raw)
        pts = [(float(x), float(y), float(z)) for x, y, z in vs]
    else:  # binary STL
        n = struct.unpack('<I', raw[80:84])[0]; pts = []
        for i in range(n):
            o = 84 + 50 * i
            v = struct.unpack('<12f', raw[o:o + 48])
            pts += [v[3:6], v[6:9], v[9:12]]
    ids, verts, tris = {}, [], []
    for i in range(0, len(pts), 3):
        t = []
        for p in pts[i:i + 3]:
            k = (round(p[0], 4), round(p[1], 4), round(p[2], 4))
            if k not in ids: ids[k] = len(verts); verts.append(k)
            t.append(ids[k])
        tris.append(tuple(t))
    return verts, tris

def components(verts, tris):
    par = list(range(len(verts)))
    def f(x):
        while par[x] != x: par[x] = par[par[x]]; x = par[x]
        return x
    for a, b, c in tris: par[f(a)] = f(b); par[f(b)] = f(c)
    groups = {}
    for t in tris: groups.setdefault(f(t[0]), []).append(t)
    out = []
    for ts in groups.values():
        used = sorted({v for t in ts for v in t}); remap = {v: i for i, v in enumerate(used)}
        out.append(([verts[v] for v in used], [tuple(remap[v] for v in t) for t in ts]))
    return out

def volume(vv, tt):
    v = 0
    for a, b, c in tt:
        A, B, C = vv[a], vv[b], vv[c]
        v += (A[0]*(B[1]*C[2]-B[2]*C[1]) - A[1]*(B[0]*C[2]-B[2]*C[0]) + A[2]*(B[0]*C[1]-B[1]*C[0])) / 6
    return v

def bbox(vv):
    xs = [p[0] for p in vv]; ys = [p[1] for p in vv]; zs = [p[2] for p in vv]
    return min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)

# ---------------------------------------------------------------- Bambu profiles (flatten `inherits`)
_by = {}
def _index():
    if _by: return
    for d in ('machine', 'process', 'filament'):
        for f in glob.glob(f'{SYS}/{d}/*.json'):
            try: j = json.load(open(f))
            except Exception: continue
            if 'name' in j: _by[(d, j['name'])] = j
def flatten(kind, name):
    _index(); j = _by[(kind, name)]
    base = flatten(kind, j['inherits']) if j.get('inherits') else {}
    out = dict(base); out.update(j); out.pop('inherits', None)
    return out

def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    log = [l for l in (r.stdout + r.stderr).splitlines() if '[trace]' not in l and l.strip()]
    return r.returncode, log

def reference_settings(tmp, printer, process, filament, bed):
    """Have Bambu Studio export a tiny project so we can lift its project_settings.config."""
    for kind, name, fn in (('machine', printer, 'machine.json'), ('process', process, 'process.json'), ('filament', filament, 'filament.json')):
        json.dump(flatten(kind, name), open(f'{tmp}/{fn}', 'w'))
    cube = 'solid c\n' + ''.join(
        f' facet normal 0 0 0\n  outer loop\n' + ''.join(f'   vertex {x} {y} {z}\n' for x, y, z in tri) + '  endloop\n endfacet\n'
        for tri in [((0,0,0),(10,10,0),(10,0,0)),((0,0,0),(0,10,0),(10,10,0)),((0,0,10),(10,0,10),(10,10,10)),((0,0,10),(10,10,10),(0,10,10)),
                    ((0,0,0),(10,0,0),(10,0,10)),((0,0,0),(10,0,10),(0,0,10)),((10,0,0),(10,10,0),(10,10,10)),((10,0,0),(10,10,10),(10,0,10)),
                    ((10,10,0),(0,10,0),(0,10,10)),((10,10,0),(0,10,10),(10,10,10)),((0,10,0),(0,0,0),(0,0,10)),((0,10,0),(0,0,10),(0,10,10))]) + 'endsolid c\n'
    open(f'{tmp}/cube.stl', 'w').write(cube)
    os.makedirs(f'{tmp}/ref', exist_ok=True)
    rc, log = run([BS, '--arrange', '1', '--curr-bed-type', bed, '--load-settings', f'{tmp}/machine.json;{tmp}/process.json',
                   '--load-filaments', f'{tmp}/filament.json', '--export-3mf', 'ref.3mf', '--outputdir', f'{tmp}/ref', f'{tmp}/cube.stl'])
    if rc != 0 or not os.path.exists(f'{tmp}/ref/ref.3mf'): sys.exit(f'reference export failed: {rc} {log[-3:]}')
    z = zipfile.ZipFile(f'{tmp}/ref/ref.3mf')
    return z.read('Metadata/project_settings.config').decode(), z.read('Metadata/slice_info.config').decode()

# ---------------------------------------------------------------- gather objects per plate
def piece_table(pieces_dir):
    table = []
    for f in sorted(glob.glob(f'{pieces_dir}/*.stl')):
        nm = re.sub(r'^\d+_', '', os.path.basename(f)[:-4])
        if nm == 'pins': continue
        v, t = load_stl(f); b = bbox(v); table.append((nm, b[3]-b[0], b[4]-b[1], volume(v, t)))
    return table

def gather(plates, pieces_dir, bed_w, bed_d):
    table = piece_table(pieces_dir) if pieces_dir else []
    n = len(plates); cols = int(round(math.sqrt(n)))
    if math.sqrt(n) > cols: cols += 1            # Studio's plate grid: sqrt(n) rounded up
    objs = []
    for pi, (label, path) in enumerate(plates):
        v, t = load_stl(path); comps = components(v, t); allb = [bbox(c[0]) for c in comps]
        pw = max(b[3] for b in allb) - min(b[0] for b in allb); ph = max(b[4] for b in allb) - min(b[1] for b in allb)
        cx = (bed_w - pw) / 2 - min(b[0] for b in allb); cy = (bed_d - ph) / 2 - min(b[1] for b in allb)   # centre on the bed
        row, col = divmod(pi, cols); ox = col * bed_w * 1.2; oy = -row * bed_d * 1.2   # plate origin: 20% gap, rows go -Y
        counts = {}
        for k, ((vv, tt), b) in enumerate(zip(comps, allb), 1):
            w, h, d = b[3]-b[0], b[4]-b[1], b[5]-b[2]; name = None
            if table:
                cv = volume(vv, tt); best = None
                for nm, pw_, ph_, pv in table:
                    if (abs(w-pw_) < 0.3 and abs(h-ph_) < 0.3) or (abs(w-ph_) < 0.3 and abs(h-pw_) < 0.3):
                        e = abs(cv - pv)
                        if best is None or e < best[0]: best = (e, nm)
                if best and best[0] < 0.03 * max(cv, 1): name = best[1]
                elif sorted([w, h, d])[1] <= 5.3 and 29.7 <= sorted([w, h, d])[2] <= 30.3: name = 'pin'   # 5 mm dowel, any orientation
            if not name: name = f'{label}_{k}'
            counts[name] = counts.get(name, 0) + 1
            if name == 'pin': name = f'pin_{counts[name]}'
            cen = ((b[0]+b[3])/2, (b[1]+b[4])/2, (b[2]+b[5])/2)   # mesh is stored centred on its own bbox
            objs.append(dict(name=name, verts=[(p[0]-cen[0], p[1]-cen[1], p[2]-cen[2]) for p in vv], tris=tt, plate=pi,
                             half=(w/2, h/2, d/2), t=(ox + cx + b[0], oy + cy + b[1], -b[2])))
    return objs

# ---------------------------------------------------------------- write the raw 3MF (Bambu production-extension layout)
def write_raw(objs, plate_names, project_settings, slice_info, out):
    N = len(objs); files = {}
    files['[Content_Types].xml'] = ('<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        ' <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        ' <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
        ' <Default Extension="png" ContentType="image/png"/>\n <Default Extension="gcode" ContentType="text/x.gcode"/>\n</Types>')
    files['_rels/.rels'] = ('<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        ' <Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n</Relationships>')
    rel = ['<?xml version="1.0" encoding="UTF-8"?>', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
    rel += [f' <Relationship Target="/3D/Objects/object_{k}.model" Id="rel-{k}" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>' for k in range(1, N+1)]
    rel.append('</Relationships>'); files['3D/_rels/3dmodel.model.rels'] = '\n'.join(rel)
    for k, o in enumerate(objs, 1):   # one mesh file per object: object_k.model holds <object id=k>
        m = ['<?xml version="1.0" encoding="UTF-8"?>', f'<model unit="millimeter" xml:lang="en-US" {NS}>',
             ' <metadata name="BambuStudio:3mfVersion">1</metadata>', ' <resources>',
             f'  <object id="{k}" p:UUID="{k:04x}0000-81cb-4c03-9d28-80fed5dfa1dc" type="model">', '   <mesh>', '    <vertices>']
        m += [f'     <vertex x="{x:.7f}" y="{y:.7f}" z="{z:.7f}"/>' for x, y, z in o['verts']]
        m += ['    </vertices>', '    <triangles>'] + [f'     <triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in o['tris']]
        m += ['    </triangles>', '   </mesh>', '  </object>', ' </resources>', ' <build/>', '</model>']
        files[f'3D/Objects/object_{k}.model'] = '\n'.join(m)
    m = ['<?xml version="1.0" encoding="UTF-8"?>', f'<model unit="millimeter" xml:lang="en-US" {NS}>',
         ' <metadata name="Application">BambuStudio-02.07.01.62</metadata>', ' <metadata name="BambuStudio:3mfVersion">1</metadata>', ' <resources>']
    for k, o in enumerate(objs, 1):   # wrapper objects N+1..2N: one component = the mesh, offset by half its size
        hx, hy, hz = o['half']
        m += [f'  <object id="{N+k}" p:UUID="{k:08x}-61cb-4c03-9d28-80fed5dfa1dc" type="model">', '   <components>',
              f'    <component p:path="/3D/Objects/object_{k}.model" objectid="{k}" p:UUID="{k:04x}0000-b206-40ff-9872-83e8017abed1" transform="1 0 0 0 1 0 0 0 1 {hx:.7f} {hy:.7f} {hz:.7f}"/>',
              '   </components>', '  </object>']
    m += [' </resources>', ' <build p:UUID="2c7c17d8-22b5-4d84-8835-1976022ea369">']
    for k, o in enumerate(objs, 1):   # build item translation = world position of the object's bbox MIN corner (plate origin + local)
        tx, ty, tz = o['t']
        m.append(f'  <item objectid="{N+k}" p:UUID="{k:08x}-b1ec-4553-aec9-835e5b724bb4" transform="1 0 0 0 1 0 0 0 1 {tx:.5f} {ty:.5f} {tz:.5f}" printable="1"/>')
    m += [' </build>', '</model>']; files['3D/3dmodel.model'] = '\n'.join(m)
    c = ['<?xml version="1.0" encoding="UTF-8"?>', '<config>']
    for k, o in enumerate(objs, 1):
        hx, hy, hz = o['half']; nt = len(o['tris']); nm = escape(o['name'])
        c += [f'  <object id="{N+k}">', f'    <metadata key="name" value="{nm}"/>', '    <metadata key="extruder" value="1"/>', f'    <metadata face_count="{nt}"/>',
              '    <part id="1" subtype="normal_part">', f'      <metadata key="name" value="{nm}"/>',
              f'      <metadata key="matrix" value="1 0 0 {hx:.7f} 0 1 0 {hy:.7f} 0 0 1 {hz:.7f} 0 0 0 1"/>',
              f'      <metadata key="source_file" value="{nm}.stl"/>', '      <metadata key="source_object_id" value="0"/>', '      <metadata key="source_volume_id" value="0"/>',
              f'      <metadata key="source_offset_x" value="{hx:.7f}"/>', f'      <metadata key="source_offset_y" value="{hy:.7f}"/>', f'      <metadata key="source_offset_z" value="{hz:.7f}"/>',
              f'      <mesh_stat face_count="{nt}" edges_fixed="0" degenerate_facets="0" facets_removed="0" facets_reversed="0" backwards_edges="0"/>', '    </part>', '  </object>']
    for pi, pn in enumerate(plate_names):   # plates: an explicit object -> plate mapping
        c += ['  <plate>', f'    <metadata key="plater_id" value="{pi+1}"/>', f'    <metadata key="plater_name" value="{escape(pn)}"/>', '    <metadata key="locked" value="false"/>',
              '    <metadata key="filament_map_mode" value="Auto For Flush"/>', '    <metadata key="gcode_file" value=""/>']
        for k, o in enumerate(objs, 1):
            if o['plate'] == pi:
                c += ['    <model_instance>', f'      <metadata key="object_id" value="{N+k}"/>', '      <metadata key="instance_id" value="0"/>', f'      <metadata key="identify_id" value="{100+k}"/>', '    </model_instance>']
        c.append('  </plate>')
    c += ['  <assemble>', '  </assemble>', '</config>']
    files['Metadata/model_settings.config'] = '\n'.join(c)
    files['Metadata/project_settings.config'] = project_settings   # MUST exist or Studio segfaults (exit 139)
    files['Metadata/cut_information.xml'] = '<?xml version="1.0" encoding="utf-8"?>\n<objects>\n' + '\n'.join(f' <object id="{k}">\n  <cut_id id="0" check_sum="1" connectors_cnt="0"/>\n </object>' for k in range(1, N+1)) + '\n</objects>'
    files['Metadata/slice_info.config'] = slice_info
    files['Metadata/filament_sequence.json'] = json.dumps({f'plate_{i+1}': {"nozzle_sequence": [], "optimal_assignment": [], "sequence": []} for i in range(len(plate_names))})
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for n_, d in files.items(): z.writestr(n_, d)

# ---------------------------------------------------------------- verify a finished project
def verify(path, bed_w, bed_d, max_x):
    z = zipfile.ZipFile(path); ms = z.read('Metadata/model_settings.config').decode(); mdl = z.read('3D/3dmodel.model').decode()
    names = {m.group(1): m.group(2) for m in re.finditer(r'<object id="(\d+)">\s*<metadata key="name" value="([^"]*)"', ms)}
    comp = {m.group(1): (m.group(2), [float(x) for x in m.group(3).split()][9:12]) for m in re.finditer(r'<object id="(\d+)"[^>]*>\s*<components>\s*<component p:path="([^"]+)"[^>]*transform="([^"]+)"', mdl)}
    items = {m.group(1): [float(x) for x in m.group(2).split()][9:12] for m in re.finditer(r'<item objectid="(\d+)"[^>]*transform="([^"]+)"', mdl)}
    bb = {}
    for oid, (p, ct) in comp.items():
        vs = [(float(a), float(b), float(c)) for a, b, c in re.findall(r'<vertex x="([^"]+)" y="([^"]+)" z="([^"]+)"', z.read(p.lstrip('/')).decode())]
        t = items[oid]; w = [(v[0]+ct[0]+t[0], v[1]+ct[1]+t[1], v[2]+ct[2]+t[2]) for v in vs]
        bb[oid] = tuple(f(q[i] for q in w) for f in (min, max) for i in range(3))
    plates = [(int(re.search(r'plater_id" value="(\d+)"', b).group(1)), re.search(r'plater_name" value="([^"]*)"', b).group(1), re.findall(r'object_id" value="(\d+)"', b))
              for b in re.findall(r'<plate>(.*?)</plate>', ms, re.S)]
    n = len(plates); cols = int(round(math.sqrt(n)))
    if math.sqrt(n) > cols: cols += 1
    ok = True
    print(f'{os.path.basename(path)}: {len(names)} objects on {n} plates')
    for pid, pn, ids in plates:
        row, col = divmod(pid-1, cols); ox = col*bed_w*1.2; oy = -row*bed_d*1.2
        loc = [(names[i], bb[i][0]-ox, bb[i][1]-oy, bb[i][2], bb[i][3]-ox, bb[i][4]-oy, bb[i][5]) for i in ids]
        inside = all(b[1] >= -0.01 and b[4] <= bed_w+0.01 and b[2] >= -0.01 and b[5] <= bed_d+0.01 and abs(b[3]) < 0.01 for b in loc)
        gaps = [max(a[1]-b[4], b[1]-a[4], a[2]-b[5], b[2]-a[5]) for a, b in itertools.combinations(loc, 2)]
        overlap = any(g < 0 for g in gaps)
        w = max(b[4] for b in loc) - min(b[1] for b in loc); h = max(b[5] for b in loc) - min(b[2] for b in loc)
        warn = '  (X > aux-nozzle reach)' if w > max_x else ''
        print(f'  plate {pid} "{pn}": {len(ids)} objects, {w:.1f} x {h:.1f} mm, on bed: {"yes" if inside else "NO"}, overlaps: {"YES" if overlap else "none"}{warn}')
        ok &= inside and not overlap
    return ok

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('out'); ap.add_argument('--plate', action='append', required=True, help='"Label=file.stl" (repeat, in plate order)')
    ap.add_argument('--pieces-dir'); ap.add_argument('--printer', default='Bambu Lab X2D 0.4 nozzle')
    ap.add_argument('--process', default='0.20mm Standard @BBL X2D'); ap.add_argument('--filament', default='Bambu PETG Basic @BBL X2D 0.4 nozzle')
    ap.add_argument('--bed', default='Textured PEI Plate'); ap.add_argument('--bed-size', default='256x256'); ap.add_argument('--max-x', type=float, default=235.5)
    a = ap.parse_args()
    bed_w, bed_d = [float(x) for x in a.bed_size.lower().split('x')]
    plates = []
    for p in a.plate:
        label, path = p.split('=', 1); plates.append((label, os.path.abspath(os.path.expanduser(path))))
    tmp = tempfile.mkdtemp(prefix='plates3mf_')
    try:
        ps, si = reference_settings(tmp, a.printer, a.process, a.filament, a.bed)
        objs = gather(plates, os.path.abspath(a.pieces_dir) if a.pieces_dir else None, bed_w, bed_d)
        raw = f'{tmp}/raw.3mf'; write_raw(objs, [l for l, _ in plates], ps, si, raw)
        os.makedirs(f'{tmp}/rt', exist_ok=True)
        rc, log = run([BS, '--export-3mf', 'final.3mf', '--outputdir', f'{tmp}/rt', raw])   # Studio rewrites it: filename only, dir must exist
        if rc != 0 or not os.path.exists(f'{tmp}/rt/final.3mf'): sys.exit(f'Bambu Studio round trip failed: exit {rc} {log[-3:]}')
        out = os.path.abspath(os.path.expanduser(a.out)); os.makedirs(os.path.dirname(out), exist_ok=True)
        shutil.copy(f'{tmp}/rt/final.3mf', out)
        sys.exit(0 if verify(out, bed_w, bed_d, a.max_x) else 1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

if __name__ == '__main__':
    main()
