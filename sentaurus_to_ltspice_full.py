#!/usr/bin/env python3
"""
sentaurus_to_ltspice_full.py
Full pGaN HEMT LTspice subcircuit from Sentaurus TCAD output.

Supported data types (all optional except at least one current sweep):
  1. Id vs Vds at multiple Vgs  --idvd-dir  (2-col VDS,ID per VGS file)
  2. Id vs Vgs at multiple Vds  --idvg-dir  (2-col VGS,ID per VDS file)
  3. Ig vs Vgs                  --ig-csv    (2-col VGS,IG)
  4. CGS/CGD/CDS vs bias        --cgs-csv / --cgd-csv / --cds-csv
  5. Qoss vs Vds                --qoss-csv  (2-col VDS,QOSS in C)
  6. Rds,on                     --rds-on N  (mOhm) or extracted from IdVd
  7. Breakdown / leakage        --bv-csv    (2-col VDS,ILEAK)

Usage:
  python sentaurus_to_ltspice_full.py --idvg-dir 123
  python sentaurus_to_ltspice_full.py --idvg-dir 123 --cgs-csv caps/cgs.csv --rds-on 120
"""

import argparse, os, re, sys
import numpy as np

# ── Analytical fallback parameters ────────────────────────────────────────────
# Edit these to match your specific device before running without cap/diode CSVs.
DEFAULTS = {
    'RG':       1.5,       # Ohm  — gate resistance
    'VTH':      1.2,       # V    — threshold (used in CGS sigmoid)
    'CGS_ON':   300e-12,   # F    — CGS above threshold
    'CGS_OFF':  80e-12,    # F    — CGS below threshold
    'DCGS':     0.3,       # V    — CGS tanh transition width
    'CGD0':     25e-12,    # F    — CGD at VGD=0
    'VGD_BI':   15.0,      # V    — CGD junction built-in voltage
    'CGD_M':    0.5,       #      — CGD grading coefficient
    'CDS0':     60e-12,    # F    — CDS at VDS=0
    'VDS_BI':   20.0,      # V    — CDS junction built-in voltage
    'CDS_M':    0.5,       #      — CDS grading coefficient
    'DIODE_IS': 1e-9,      # A    — body diode saturation current
    'DIODE_N':  2.0,       #      — ideality factor
    'DIODE_RS': 0.05,      # Ohm  — body diode series resistance
    'DIODE_TT': 100e-9,    # s    — transit time (soft recovery)
}

# =============================================================================
# Core data utilities (smooth_log / load verbatim from test3)
# =============================================================================

def load(path):
    """Read a 2-column CSV (header on row 1), return Nx2 float array."""
    rows = []
    with open(path) as f:
        next(f)
        for line in f:
            p = line.strip().split(',')
            if len(p) == 2:
                try:
                    rows.append((float(p[0]), float(p[1])))
                except ValueError:
                    pass
    if not rows:
        raise ValueError(f'No data parsed from {path}')
    return np.array(rows)

def _trapz(y, x):
    """np.trapz was renamed np.trapezoid in NumPy 2.0."""
    return float(np.sum((y[1:] + y[:-1]) * np.diff(x) / 2))

def smooth_log(arr):
    """Interpolate over zero/negative outliers in log space.
    Subthreshold current is exponential — a clamped-negative sim point
    leaves a zero spike that creates a kink in gm."""
    ids = arr[:, 1].copy()
    with np.errstate(invalid='ignore', divide='ignore'):
        log_ids = np.where(ids > 0, np.log(ids), np.nan)
    nan_mask = np.isnan(log_ids)
    if nan_mask.any() and (~nan_mask).any():
        x = arr[:, 0]
        log_ids[nan_mask] = np.interp(x[nan_mask], x[~nan_mask], log_ids[~nan_mask])
    arr[:, 1] = np.where(np.isfinite(log_ids), np.exp(log_ids), 0.0)
    return arr

def interp2d(data, key_list, x, key):
    """Bilinear interpolation: 1-D in x for a fixed key, clamped at edges."""
    if key <= key_list[0]:
        d = data[key_list[0]]
        return float(np.interp(x, d[:, 0], d[:, 1]))
    if key >= key_list[-1]:
        d = data[key_list[-1]]
        return float(np.interp(x, d[:, 0], d[:, 1]))
    for i in range(len(key_list) - 1):
        lo, hi = key_list[i], key_list[i + 1]
        if lo <= key <= hi:
            t = (key - lo) / (hi - lo)
            y_lo = np.interp(x, data[lo][:, 0], data[lo][:, 1])
            y_hi = np.interp(x, data[hi][:, 0], data[hi][:, 1])
            return float(y_lo + t * (y_hi - y_lo))

# =============================================================================
# File loading
# =============================================================================

_TRAIL_NUM = re.compile(r'([+-]?[0-9]+(?:\.[0-9]+)?)$')

def _extract_bias(fname):
    """Extract trailing numeric value from filename stem (e.g. idvg_0.4 -> 0.4)."""
    stem = os.path.splitext(os.path.basename(fname))[0]
    for part in reversed(re.split(r'[_\-]', stem)):
        m = _TRAIL_NUM.fullmatch(part)
        if m:
            return float(m.group(1))
    raise ValueError(f'Cannot extract bias value from: {fname}')

def load_sweep_dir(dirpath, axis_label):
    """
    Load all CSVs from dirpath.
    Returns (raw_dict, smooth_dict) keyed by extracted bias value.
    """
    raw, smooth = {}, {}
    csv_files = sorted(f for f in os.listdir(dirpath) if f.lower().endswith('.csv'))
    if not csv_files:
        sys.exit(f'ERROR: no CSV files found in {dirpath}')
    for fname in csv_files:
        try:
            val = _extract_bias(fname)
        except ValueError as e:
            print(f'  [SKIP] {e}')
            continue
        path = os.path.join(dirpath, fname)
        try:
            arr = load(path)
        except ValueError as e:
            print(f'  [SKIP] {fname}: {e}')
            continue
        raw[val] = arr.copy()
        smooth[val] = smooth_log(arr.copy())
        print(f'  [{axis_label}={val:.6g}V]  {len(arr)} pts  '
              f'I=[{smooth[val][:,1].min():.3e}, {smooth[val][:,1].max():.3e}] A')
    if not smooth:
        sys.exit(f'ERROR: no valid CSVs loaded from {dirpath}')
    return raw, smooth

def load_cap_csv(path):
    """Load a capacitance CSV, keep as-is (no log smoothing — caps are monotone)."""
    arr = load(path)
    # Clamp to positive (capacitance must be > 0)
    arr[:, 1] = np.maximum(arr[:, 1], 0.0)
    return arr

# =============================================================================
# Rds,on extraction from IdVd
# =============================================================================

def extract_rds_on(data_idvd, vgs_list):
    """
    Linear fit of VDS vs ID in the first 5 % of the VDS range
    at the highest available VGS. Returns Rds in Ohm.
    """
    vgs = max(vgs_list)
    arr = data_idvd[vgs][data_idvd[vgs][:, 0].argsort()]  # sort by VDS
    vds_max = arr[:, 0].max()
    mask = arr[:, 0] <= max(vds_max * 0.05, arr[0, 0] * 3)
    if mask.sum() < 2:
        mask[:3] = True
    vds_pts = arr[mask, 0]
    id_pts  = arr[mask, 1]
    id_pts  = np.where(id_pts > 0, id_pts, 1e-30)
    # Force-through-origin least squares: Rds = sum(VDS*ID)/sum(ID^2)
    rds = float(np.dot(vds_pts, id_pts) / np.dot(id_pts, id_pts))
    return rds

# =============================================================================
# LTspice emitter helpers
# =============================================================================

def _pairs(arr, x_fmt='.6g', y_fmt='.6e'):
    """Format Nx2 array as comma-separated LTspice TABLE pairs."""
    return ', '.join(f'{r[0]:{x_fmt}},{r[1]:{y_fmt}}' for r in arr)

def _build_ifchain(key_list, node_map, x_node):
    """
    Build nested if() expression for the outer-axis interpolation.
    x_node: string like 'd,s' or 'GI,S' used in V(x_node).
    """
    expr = f'V({node_map[key_list[-1]]})'
    for i in range(len(key_list) - 2, -1, -1):
        lo, hi = key_list[i], key_list[i + 1]
        dv = hi - lo
        seg = (f'V({node_map[lo]})'
               f'+(V({node_map[hi]})-V({node_map[lo]}))*(V({x_node})-{lo:.6g})/{dv:.6g}')
        expr = f'if(V({x_node})<={hi:.6g},{seg},{expr})'
    expr = f'if(V({x_node})<={key_list[0]:.6g},V({node_map[key_list[0]]}),{expr})'
    return expr

# =============================================================================
# Main
# =============================================================================

def main():
    ap = argparse.ArgumentParser(
        description='Sentaurus TCAD -> LTspice full pGaN HEMT subcircuit')
    # Current data
    ap.add_argument('--idvg-dir', metavar='DIR',
                    help='IdVg CSVs: 2-col VGS,ID per VDS file')
    ap.add_argument('--idvd-dir', metavar='DIR',
                    help='IdVd CSVs: 2-col VDS,ID per VGS file')
    # Optional scalar datasets
    ap.add_argument('--ig-csv',   metavar='FILE', help='Ig vs VGS (2-col VGS,IG)')
    ap.add_argument('--cgs-csv',  metavar='FILE', help='CGS vs VGS (2-col VGS,CGS in F)')
    ap.add_argument('--cgd-csv',  metavar='FILE', help='CGD vs VGD (2-col VGD,CGD in F)')
    ap.add_argument('--cds-csv',  metavar='FILE', help='CDS vs VDS (2-col VDS,CDS in F)')
    ap.add_argument('--qoss-csv', metavar='FILE', help='Qoss vs VDS (2-col VDS,QOSS in C)')
    ap.add_argument('--bv-csv',   metavar='FILE', help='Breakdown: 2-col VDS,ILEAK')
    # Overrides
    ap.add_argument('--rds-on',   type=float, metavar='mOhm',
                    help='Override Rds,on in mOhm (else extracted from --idvd-dir)')
    ap.add_argument('--subckt',   default='pGaN_HEMT', metavar='NAME')
    ap.add_argument('--output',   default='gan_hemt_full.lib', metavar='FILE')
    args = ap.parse_args()

    if not args.idvg_dir and not args.idvd_dir:
        ap.error('Provide at least --idvg-dir or --idvd-dir')

    p   = DEFAULTS
    out = []

    # ------------------------------------------------------------------
    # 1-2. Load current data
    # ------------------------------------------------------------------
    raw_idvg, data_idvg = {}, {}
    raw_idvd, data_idvd = {}, {}

    if args.idvg_dir:
        print('\n--- IdVg (fixed VDS slices) ---')
        raw_idvg, data_idvg = load_sweep_dir(args.idvg_dir, 'VDS')

    if args.idvd_dir:
        print('\n--- IdVd (fixed VGS slices) ---')
        raw_idvd, data_idvd = load_sweep_dir(args.idvd_dir, 'VGS')

    # Choose primary axis for the 2D table
    if data_idvg:
        # Primary: VDS slices (IdVg) — best for subthreshold + saturation
        prim_raw   = raw_idvg
        prim_data  = data_idvg
        key_list   = sorted(data_idvg)   # VDS values
        outer_node = 'd,s'               # V(d,s) = VDS in if-chain
        inner_expr = 'V(GI,S)'           # VGS inside each TABLE()
        axis_label = 'VDS'
    else:
        # Primary: VGS slices (IdVd) — transposed
        prim_raw   = raw_idvd
        prim_data  = data_idvd
        key_list   = sorted(data_idvd)   # VGS values
        outer_node = 'GI,S'             # V(GI,S) = VGS in if-chain
        inner_expr = 'V(d,s)'           # VDS inside each TABLE()
        axis_label = 'VGS'

    node_map = {v: f'_t{i:03d}' for i, v in enumerate(key_list)}

    # ------------------------------------------------------------------
    # 6. Rds,on
    # ------------------------------------------------------------------
    rds_on = None
    if args.rds_on is not None:
        rds_on = args.rds_on * 1e-3
        print(f'\n[RDS_ON] User override: {rds_on*1e3:.2f} mOhm')
    elif data_idvd:
        vgs_list = sorted(data_idvd)
        rds_on = extract_rds_on(data_idvd, vgs_list)
        print(f'\n[RDS_ON] Extracted from IdVd @ VGS={max(vgs_list):.4g}V: '
              f'{rds_on*1e3:.2f} mOhm')

    drain_int = 'DI' if rds_on else 'D'

    # ------------------------------------------------------------------
    # 3. Gate leakage
    # ------------------------------------------------------------------
    ig_arr = None
    if args.ig_csv:
        ig_arr = smooth_log(load(args.ig_csv).copy())
        print(f'\n[IG] Loaded {len(ig_arr)} pts from {args.ig_csv}')

    # ------------------------------------------------------------------
    # 4. Capacitances
    # ------------------------------------------------------------------
    cgs_arr = load_cap_csv(args.cgs_csv) if args.cgs_csv else None
    cgd_arr = load_cap_csv(args.cgd_csv) if args.cgd_csv else None
    cds_arr = load_cap_csv(args.cds_csv) if args.cds_csv else None
    if cgs_arr is not None: print(f'\n[CGS] Loaded {len(cgs_arr)} pts')
    if cgd_arr is not None: print(f'\n[CGD] Loaded {len(cgd_arr)} pts')
    if cds_arr is not None: print(f'\n[CDS] Loaded {len(cds_arr)} pts')

    # ------------------------------------------------------------------
    # 5. Qoss
    # ------------------------------------------------------------------
    qoss_arr = None
    if args.qoss_csv:
        qoss_arr = load(args.qoss_csv)
        print(f'\n[QOSS] Loaded {len(qoss_arr)} pts from {args.qoss_csv}')

    # ------------------------------------------------------------------
    # 7. Breakdown / leakage
    # ------------------------------------------------------------------
    bv_arr = None
    if args.bv_csv:
        bv_arr = smooth_log(load(args.bv_csv).copy())
        print(f'\n[BV] Loaded {len(bv_arr)} pts from {args.bv_csv}')

    # ==================================================================
    # Build .lib
    # ==================================================================
    print('\n--- Building .lib ---')

    # -- Header ---------------------------------------------------------
    sources = ((['IdVg'] if data_idvg else []) +
               (['IdVd'] if data_idvd else []) +
               (['Ig']   if ig_arr   is not None else []) +
               (['CGS']  if cgs_arr  is not None else []) +
               (['CGD']  if cgd_arr  is not None else []) +
               (['CDS']  if cds_arr  is not None else []) +
               (['Qoss'] if qoss_arr is not None else []) +
               (['BV']   if bv_arr   is not None else []))

    out.append(f'* pGaN HEMT full model — sentaurus_to_ltspice_full.py')
    out.append(f'* {axis_label} slices: {[f"{v:.4g}" for v in key_list]}')
    out.append(f'* Data: {", ".join(sources)}')
    out.append(f'* Analytical fallbacks: '
               f'{"CGS " if cgs_arr is None else ""}'
               f'{"CGD " if cgd_arr is None else ""}'
               f'{"CDS " if cds_arr is None else ""}'
               f'{"Ig"   if ig_arr  is None else ""}')
    out.append('')

    # -- .SUBCKT + PARAMS -----------------------------------------------
    out.append(f'.SUBCKT {args.subckt} D G S PARAMS:')
    out.append(f'+ W=1')           # device width multiplier (scales ID, not caps)
    out.append(f'+ RG={p["RG"]}')
    if cgs_arr is None:
        out.append(f'+ VTH={p["VTH"]}'
                   f' CGS_ON={p["CGS_ON"]:.3e}'
                   f' CGS_OFF={p["CGS_OFF"]:.3e}'
                   f' DCGS={p["DCGS"]}')
    if cgd_arr is None:
        out.append(f'+ CGD0={p["CGD0"]:.3e}'
                   f' VGD_BI={p["VGD_BI"]}'
                   f' CGD_M={p["CGD_M"]}')
    if cds_arr is None:
        out.append(f'+ CDS0={p["CDS0"]:.3e}'
                   f' VDS_BI={p["VDS_BI"]}'
                   f' CDS_M={p["CDS_M"]}')
    out.append('')

    # -- Gate resistance ------------------------------------------------
    out.append('* (1) Gate resistance')
    out.append('R_G G GI {RG}')
    out.append('')

    # -- Rds,on ---------------------------------------------------------
    if rds_on:
        out.append('* (6) Drain series resistance  Rds,on')
        out.append(f'R_DS D DI {rds_on:.6f}')
        out.append('')

    # -- DC drain current -----------------------------------------------
    out.append(f'* (1+2) DC drain current  2D table ({axis_label} slices)')
    for key in key_list:
        arr   = prim_data[key]
        pairs = _pairs(arr, x_fmt='.4f', y_fmt='.6e')
        out.append(f'E_{node_map[key][1:]} {node_map[key]} 0'
                   f' VALUE={{table({inner_expr}, {pairs})}}')
    out.append('')
    expr = _build_ifchain(key_list, node_map, outer_node)
    # For VDS-outer mode: add linear extrapolation below vds_min so ID→0 at VDS→0,
    # and clamp to 0 for negative VDS (body diode handles that path).
    # Capacitances are NOT scaled by W — analytical fallbacks represent the full device.
    if outer_node == 'd,s':
        vds_min = key_list[0]
        first_n = node_map[key_list[0]]
        old_head = f'if(V({outer_node})<={vds_min:.6g},V({first_n}),'
        new_head = (f'if(V({outer_node})<=0,0,'
                    f'if(V({outer_node})<={vds_min:.6g},'
                    f'V({first_n})*max(0,V({outer_node}))/{vds_min:.6g},')
        expr = expr.replace(old_head, new_head, 1) + ')'
    out.append(f'B_id {drain_int} S I={{W*({expr})}}')
    out.append('')

    # -- Gate leakage ---------------------------------------------------
    out.append('* (3) Gate leakage')
    if ig_arr is not None:
        out.append(f'B_ig GI S I={{W*table(V(GI,S), {_pairs(ig_arr)})}}')
    else:
        out.append('B_ig GI S I={0}')
    out.append('')

    # -- Capacitances ---------------------------------------------------
    out.append('* (4) Voltage-dependent capacitances   I = C(V) * ddt(V)')
    out.append('B_cgs GI S  I={CGS_func(V(GI,S)) * ddt(V(GI,S))}')
    out.append('B_cgd GI D  I={CGD_func(V(GI,D)) * ddt(V(GI,D))}')
    out.append('B_cds D  S  I={CDS_func(V(D,S))  * ddt(V(D,S))}')
    out.append('')

    # -- Breakdown / leakage --------------------------------------------
    if bv_arr is not None:
        out.append('* (7) Off-state leakage / breakdown')
        out.append(f'B_leak D S I={{W*table(V(D,S), {_pairs(bv_arr)})}}')
        out.append('')

    # -- Body diode -----------------------------------------------------
    out.append('* Body diode  (reverse conduction S->D)')
    out.append('D_body S D pGaN_body')
    out.append(f'.model pGaN_body D('
               f'IS={p["DIODE_IS"]:.2e}'
               f' N={p["DIODE_N"]}'
               f' RS={p["DIODE_RS"]}'
               f' TT={p["DIODE_TT"]:.2e}'
               f' CJO=0 VJ=2.5)')
    out.append('')

    # -- .func definitions ----------------------------------------------
    out.append('* Capacitance functions')
    if cgs_arr is not None:
        out.append(f'.func CGS_func(vgs) = table(vgs, {_pairs(cgs_arr)})')
    else:
        out.append('.func CGS_func(vgs) = '
                   'CGS_OFF+(CGS_ON-CGS_OFF)*(0.5+0.5*tanh((vgs-VTH)/DCGS))')

    if cgd_arr is not None:
        out.append(f'.func CGD_func(vgd) = table(vgd, {_pairs(cgd_arr)})')
    else:
        out.append('.func CGD_func(vgd) = '
                   'CGD0/pow(max(0.01,1+max(0,-vgd)/VGD_BI),CGD_M)')

    if cds_arr is not None:
        out.append(f'.func CDS_func(vds) = table(vds, {_pairs(cds_arr)})')
    else:
        out.append('.func CDS_func(vds) = '
                   'CDS0/pow(max(0.01,1+max(0, vds)/VDS_BI),CDS_M)')

    if qoss_arr is not None:
        out.append(f'.func Eoss_func(vds) = table(vds, {_pairs(qoss_arr)})')

    out.append('')
    out.append(f'.ENDS {args.subckt}')

    # -- Write ----------------------------------------------------------
    with open(args.output, 'w') as f:
        f.write('\n'.join(out) + '\n')
    print(f'\n[WRITE] {args.output}  ({len(out)} lines)')

    # ==================================================================
    # Verify
    # ==================================================================
    print('\n--- Verify ---')
    lib = '\n'.join(out)

    required = [
        ('R_G',     'R_G G GI'),
        ('B_id',    'B_id '),
        ('B_ig',    'B_ig '),
        ('B_cgs',   'B_cgs '),
        ('B_cgd',   'B_cgd '),
        ('B_cds',   'B_cds '),
        ('D_body',  'D_body S D'),
        ('.model',  '.model pGaN_body'),
    ]
    if rds_on:
        required.insert(1, ('R_DS', 'R_DS D DI'))
    if bv_arr is not None:
        required.append(('B_leak', 'B_leak '))

    all_ok = True
    for label, token in required:
        ok = token in lib
        print(f'  {label:8s}  {"OK" if ok else "MISSING"}')
        if not ok:
            all_ok = False

    # Kink check
    print('')
    for key in key_list:
        arr    = prim_data[key]
        zeros  = int((arr[:, 1] == 0).sum())
        nans   = int(np.isnan(arr[:, 1]).sum())
        status = 'OK' if zeros == 0 and nans == 0 else 'WARN'
        print(f'  [{axis_label}={key:.4g}V]  zeros={zeros}  NaNs={nans}  {status}')

    # DC spot-check: raw vs smoothed at grid corners
    if len(key_list) >= 2:
        print('')
        x0  = float(prim_raw[key_list[0]][:, 0].min())
        x1  = float(prim_raw[key_list[0]][:, 0].max())
        checks = [(x0, key_list[0]), (x1, key_list[0]),
                  (x0, key_list[-1]), (x1, key_list[-1])]
        if len(key_list) > 2:
            km = key_list[len(key_list) // 2]
            checks += [(x0, km), (x1, km)]
        print(f'  {"key":>8}  {"x":>8}  {"raw":>12}  {"smooth":>12}  {"err%":>8}  status')
        for x, key in checks:
            rv = interp2d(prim_raw,  key_list, x, key)
            sv = interp2d(prim_data, key_list, x, key)
            if rv is None or abs(rv) < 1e-30:
                continue
            err  = abs(sv - rv) / abs(rv) * 100
            flag = 'PASS' if err < 2.0 else 'FAIL'
            if flag == 'FAIL':
                all_ok = False
            print(f'  {key:>8.4g}  {x:>8.4f}  {rv:>12.4e}  {sv:>12.4e}  {err:>8.4f}%  {flag}')

    # Qoss / Eoss report
    if qoss_arr is not None:
        vds_max   = float(qoss_arr[:, 0].max())
        qoss_peak = float(qoss_arr[-1, 1])
        eoss      = float(_trapz(qoss_arr[:, 1], qoss_arr[:, 0]))
        print(f'\n[QOSS] VDS_max={vds_max:.1f}V  Qoss={qoss_peak*1e9:.1f}nC'
              f'  Eoss={eoss*1e6:.2f}uJ')
    else:
        # Compute from analytical CDS model for reference
        vds_max = float(max(key_list)) if axis_label == 'VDS' else p['VDS_BI'] * 3
        vg = np.linspace(0, vds_max, 500)
        cds_v = p['CDS0'] / np.power(np.maximum(0.01, 1 + vg / p['VDS_BI']), p['CDS_M'])
        qoss  = float(_trapz(cds_v, vg))
        eoss  = float(_trapz(cds_v * vg, vg))
        print(f'\n[QOSS] Analytical estimate: Qoss={qoss*1e9:.1f}nC'
              f'  Eoss={eoss*1e6:.2f}uJ  (replace with --qoss-csv for accuracy)')

    # Breakdown report
    if bv_arr is not None:
        above = bv_arr[bv_arr[:, 1] >= 1e-3, 0]
        if len(above):
            print(f'[BV]   Breakdown (>=1mA) at VDS = {above[0]:.1f} V')
        else:
            print(f'[BV]   ILEAK < 1mA across full range ({bv_arr[:,0].max():.1f}V max)')

    print(f'\n[RESULT] {"ALL PASS" if all_ok else "ISSUES DETECTED"}')
    return 0 if all_ok else 1


if __name__ == '__main__':
    sys.exit(main())
