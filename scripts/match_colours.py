"""Match each terrain class to the nearest Bambu PLA colours (CIE Lab, deltaE 2000) from Bambu Studio's colour list."""
import json, os, sys, numpy as np
F = os.path.expanduser('~/Library/Application Support/BambuStudio/system/BBL/filament/filaments_color_codes.json')
db = [x for x in json.load(open(F))['data'] if x['fila_type'] in ('PLA Basic', 'PLA Matte', 'PLA Wood', 'PLA Marble', 'PLA Lite') and len(x['fila_color']) == 1]
def lab(h):
    c = np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)]) / 255
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    xyz = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]]) @ c / [0.95047, 1, 1.08883]
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.array([116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])])
def de2000(a, b):
    L1, a1, b1 = a; L2, a2, b2 = b; C1, C2 = np.hypot(a1, b1), np.hypot(a2, b2); Cb = (C1 + C2) / 2
    G = 0.5 * (1 - np.sqrt(Cb ** 7 / (Cb ** 7 + 25 ** 7))); a1p, a2p = a1 * (1 + G), a2 * (1 + G)
    C1p, C2p = np.hypot(a1p, b1), np.hypot(a2p, b2); h1, h2 = np.degrees(np.arctan2(b1, a1p)) % 360, np.degrees(np.arctan2(b2, a2p)) % 360
    dL, dC = L2 - L1, C2p - C1p; dh = h2 - h1; dh = dh - 360 if dh > 180 else dh + 360 if dh < -180 else dh
    dH = 2 * np.sqrt(C1p * C2p) * np.sin(np.radians(dh / 2)); Lb, Cbp = (L1 + L2) / 2, (C1p + C2p) / 2
    hb = (h1 + h2) / 2 + (180 if abs(h1 - h2) > 180 else 0)
    T = 1 - 0.17 * np.cos(np.radians(hb - 30)) + 0.24 * np.cos(np.radians(2 * hb)) + 0.32 * np.cos(np.radians(3 * hb + 6)) - 0.2 * np.cos(np.radians(4 * hb - 63))
    SL = 1 + 0.015 * (Lb - 50) ** 2 / np.sqrt(20 + (Lb - 50) ** 2); SC = 1 + 0.045 * Cbp; SH = 1 + 0.015 * Cbp * T
    RT = -2 * np.sqrt(Cbp ** 7 / (Cbp ** 7 + 25 ** 7)) * np.sin(np.radians(60 * np.exp(-((hb - 275) / 25) ** 2)))
    return float(np.sqrt((dL / SL) ** 2 + (dC / SC) ** 2 + (dH / SH) ** 2 + RT * (dC / SC) * (dH / SH)))
targets = json.loads(sys.argv[1])
for name, h in targets.items():
    r = sorted(((de2000(lab(h), lab(x['fila_color'][0][:7])), x) for x in db), key=lambda t: t[0])[:4]
    print(f'{name:10s} {h}: ' + '; '.join(f"{x['fila_type']} {x['fila_color_name']['en']} {x['fila_color'][0][:7]} dE{d:.0f}" for d, x in r))
