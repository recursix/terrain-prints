"""Rewrite a 3MF's project_settings.config into the layout Bambu Studio's GUI saves for a 2-nozzle printer (X2D/H2D).
The Studio CLI round trip leaves it in single-filament shape: filament_map / filament_nozzle_map / filament_volume_map with
1 entry, filament_ids copied from one preset, 1 value per filament where the GUI stores 1 per extruder variant (x4), a
1-nozzle flush table. Local Studio slices that fine, but MakerWorld's re-slice rejects it ("Unsupported file format").
Values come from the system filament presets; per-filament changes listed in different_settings_to_system are kept.
Also: wipe_tower_x/y are per plate. With 1 entry, plates 2.. fall back to x 15, outside the aux nozzle's reach (x >= 20.5),
and the slice fails with "Found G-code in unprintable area of multi-extruder printers". The builders centre parts in
x 20.5..256, so the tower goes at the left edge of that window (WIPE_TOWER).
Usage: gui_layout.py IN.3mf [OUT.3mf] [--slice]   (default: in place; --slice = headless slice of every plate, as MakerWorld does)"""
import sys, os, re, json, zipfile, shutil, tempfile, subprocess, importlib.util
spec = importlib.util.spec_from_file_location('p3', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'plates_to_3mf.py'))
p3 = importlib.util.module_from_spec(spec); spec.loader.exec_module(p3)

# stored once per (filament x extruder variant) by the GUI (from a Studio 2.07 X2D project)
VARIANT_KEYS = """filament_adaptive_volumetric_speed filament_bridge_speed filament_cooling_before_tower filament_deretraction_speed
filament_dev_ams_drying_temperature filament_dev_ams_drying_time filament_enable_overhang_speed filament_flow_ratio filament_flush_temp
filament_flush_volumetric_speed filament_long_retractions_when_cut filament_max_volumetric_speed filament_overhang_1_4_speed
filament_overhang_2_4_speed filament_overhang_3_4_speed filament_overhang_4_4_speed filament_overhang_totally_speed
filament_pre_cooling_temperature filament_pre_cooling_temperature_nc filament_preheat_temperature_delta filament_ramming_travel_time
filament_ramming_travel_time_nc filament_ramming_volumetric_speed filament_ramming_volumetric_speed_nc filament_retract_before_wipe
filament_retract_length_nc filament_retract_restart_extra filament_retract_when_changing_layer filament_retraction_distances_when_cut
filament_retraction_length filament_retraction_minimum_travel filament_retraction_speed filament_wipe filament_wipe_distance filament_z_hop
filament_z_hop_types long_retractions_when_ec nozzle_temperature nozzle_temperature_initial_layer override_process_overhang_speed
retraction_distances_when_ec slow_down_min_speed volumetric_speed_coefficients""".split()
# stored once per filament
FILAMENT_KEYS = """default_filament_colour enable_overhang_bridge_fan enable_pressure_advance filament_change_length_nc
first_x_layer_part_fan_speed ironing_fan_speed overhang_threshold_participating_cooling pre_start_fan_time pressure_advance""".split()
# stored once per (filament x 2): drying limitation pairs
PAIR_KEYS = ['filament_dev_ams_drying_ams_limitations']
NOZZLES = 2
WIPE_TOWER = (os.environ.get('DT_WIPE_X', '25'), os.environ.get('DT_WIPE_Y', '150'))   # with both nozzles in use the tower brim must stay >= 20.5: DT_WIPE_X=32

def fix(ps, n_plates=1):
    names = ps['filament_settings_id']; n = len(names)
    pre = [p3.flatten('filament', nm) for nm in names]
    variants = p3.flatten('machine', ps['printer_settings_id'])['printer_extruder_variant']; nv = len(variants)
    custom = [set(filter(None, (ps.get('different_settings_to_system') or [''] * (n + 2))[s + 1].split(';'))) for s in range(n)]
    def cur(k, s, width=1):
        v = ps.get(k) or []
        return v[s * width] if len(v) >= n * width else (v[0] if v else None)
    out = dict(ps)
    for k in VARIANT_KEYS:
        col = []
        for s in range(n):
            pv = pre[s].get(k)
            if k in custom[s] or pv is None: col += [cur(k, s)] * nv
            else: col += (pv * nv)[:nv] if len(pv) == 1 else list(pv)[:nv] + [pv[-1]] * (nv - len(pv))
        out[k] = col
    out['filament_extruder_variant'] = list(variants) * n
    out['filament_self_index'] = [str(s + 1) for s in range(n) for _ in range(nv)]
    for k in FILAMENT_KEYS:
        out[k] = [cur(k, s) if k in custom[s] or k not in pre[s] else pre[s][k][0] for s in range(n)]
    for k in PAIR_KEYS:
        out[k] = [x for s in range(n) for x in ((pre[s].get(k) or [cur(k, s)]) * 2)[:2]]
    out['filament_ids'] = [pre[s]['filament_id'] if isinstance(pre[s]['filament_id'], str) else pre[s]['filament_id'][0] for s in range(n)]
    # DT_FILAMENT_MAP='1,2,1,1' pins each filament to a nozzle (1 = left/main, 2 = right/aux) in Manual mode. Without it the
    # project keeps 'Auto For Flush' and Studio may move a colour to the nozzle that only has the external spool (wolf, 2026-11-14)
    fm = os.environ.get('DT_FILAMENT_MAP')
    out['filament_map'] = fm.split(',') if fm else ['1'] * n
    if fm: out['filament_map_mode'] = 'Manual'
    out['filament_nozzle_map'] = ['0'] * n
    out['filament_volume_map'] = ['0'] * n
    out['filament_multi_colour'] = list(ps['filament_colour'])
    out['filament_colour_type'] = ['2'] * n
    out['extruder_ams_count'] = ['1#0|4#1', '1#0|4#0']
    out['extruder_nozzle_stats'] = ['Standard#1'] * NOZZLES
    for k in ('flush_multiplier', 'flush_multiplier_fast'):
        out[k] = (list(ps.get(k) or ['1']) * NOZZLES)[:NOZZLES]
    m = ps['flush_volumes_matrix']
    k = round(len(m) ** 0.5)
    if k * k == len(m) and k > n: m = [m[r * k + c] for r in range(n) for c in range(n)]   # template table for more filaments: top-left n x n
    if len(m) == n * n: out['flush_volumes_matrix'] = list(m) * NOZZLES
    out['flush_volumes_vector'] = (list(ps.get('flush_volumes_vector') or ['140', '140']) * n)[:2 * n]
    out['wipe_tower_x'] = [WIPE_TOWER[0]] * n_plates; out['wipe_tower_y'] = [WIPE_TOWER[1]] * n_plates
    for k in ('filament_map_2', 'compatible_printers_condition'): out.pop(k, None)
    return out

def check(ps):
    """Every per-filament list has the length the GUI writes. Returns a list of problems."""
    n = len(ps['filament_settings_id']); nv = len(ps['filament_extruder_variant']) // n; bad = []
    for k in VARIANT_KEYS + ['filament_extruder_variant', 'filament_self_index']:
        if len(ps.get(k) or []) != n * nv: bad.append(f'{k}: {len(ps.get(k) or [])} != {n * nv}')
    for k in FILAMENT_KEYS + ['filament_ids', 'filament_map', 'filament_nozzle_map', 'filament_volume_map', 'filament_colour',
                              'filament_type', 'filament_multi_colour', 'filament_colour_type']:
        if len(ps.get(k) or []) != n: bad.append(f'{k}: {len(ps.get(k) or [])} != {n}')
    if len(ps.get('flush_volumes_matrix') or []) != NOZZLES * n * n: bad.append('flush_volumes_matrix')
    if len(set(ps['filament_ids'])) == 1 and len(set(ps['filament_settings_id'])) > 1: bad.append('filament_ids all identical')
    return bad

def slice_check(path):
    """Slice every plate headless. Returns (ok, message, per-plate summary)."""
    out = tempfile.mkdtemp(prefix='slice_')
    try:
        subprocess.run([p3.BS, '--slice', '0', '--outputdir', out, os.path.abspath(path)], capture_output=True, text=True)
        try: r = json.load(open(f'{out}/result.json'))
        except Exception: return False, 'no result.json', []
        plates = [(p['id'], round(p['total_predication'] / 3600, 2), round(sum(f['total_used_g'] for f in p['filaments']), 1)) for p in r.get('sliced_plates', [])]
        return r.get('return_code') == 0, f"{r.get('error_string')} (plate {r.get('plate_index')}, code {r.get('return_code')})", plates
    finally:
        shutil.rmtree(out, ignore_errors=True)

def apply(src, dst=None):
    dst = dst or src
    zin = zipfile.ZipFile(src)
    n_plates = len(re.findall(r'<plate>', zin.read('Metadata/model_settings.config').decode()))
    ps = fix(json.loads(zin.read('Metadata/project_settings.config')), n_plates)
    bad = check(ps)
    if bad: sys.exit('layout check failed: ' + '; '.join(bad))
    fd, tmp = tempfile.mkstemp(suffix='.3mf'); os.close(fd)
    ms = zin.read('Metadata/model_settings.config').decode()
    fm = os.environ.get('DT_FILAMENT_MAP')
    if fm:   # Studio slices with the PER-PLATE mode/maps (model_settings.config), not the project ones
        maps = ' '.join(fm.split(','))
        ms = re.sub(r'\s*<metadata key="filament_maps" value="[^"]*"/>', '', ms)
        ms = re.sub(r'<metadata key="filament_map_mode" value="[^"]*"/>',
                    f'<metadata key="filament_map_mode" value="Manual"/>\n    <metadata key="filament_maps" value="{maps}"/>', ms)
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as zo:
        for it in zin.infolist():
            data = json.dumps(ps, indent=4) if it.filename == 'Metadata/project_settings.config' else (ms if it.filename == 'Metadata/model_settings.config' else zin.read(it.filename))
            zo.writestr(it, data)
    zin.close(); shutil.move(tmp, dst)
    print('GUI layout OK:', dst, ps['filament_ids'])

if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if a != '--slice']
    apply(*args)
    if '--slice' in sys.argv:
        ok, msg, plates = slice_check(args[-1])
        for pid, h, g in plates: print(f'  plate {pid}: {h} h, {g} g')
        print('SLICE:', 'OK' if ok else 'FAILED ' + msg)
        sys.exit(0 if ok else 1)
