#!/usr/bin/env python3
import sys
sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
"""
main_emulator.py — Fast pGaN HEMT emulator -> LTspice pipeline

Identical flow to main.py but replaces the Sentaurus TCAD step (SSH to MIT)
with the local pgan_hemt_emulator.py.  Runs in seconds instead of hours.

Pipeline:
  [0] pGaN HEMT emulator  ->  emulator_data/ CSVs
  [1] sentaurus_to_ltspice_full.py  ->  gan_hemt_full_emulator.lib
  [2] patch_circuit.py    ->  boost_patched_emulator.cir
  [3] patch_schematic.py  ->  boost_original_pgan.asc        (--patch-schematic)
  [4] install_symbol.py                                       (--install-symbol)
  [5] run_tests.py        ->  validation results
  [6] measure_efficiency.py  ->  Pin, Pout, Efficiency

Usage examples:
  python main_emulator.py                       # baseline geometry
  python main_emulator.py --W-mm 2.0            # 2 mm wide device
  python main_emulator.py --best-of 300         # random search, pick best geometry
  python main_emulator.py --Lgd-um 6 --t-pgan-nm 80
  python main_emulator.py --skip-tests --no-plot
"""

import argparse
import os
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np

# ── Paths ─────────────────────────────────────────────────────────────────────
HERE         = Path(__file__).parent
EMULATOR_DIR = HERE / "emulator_data"         # CSVs written by the emulator step

LIB_FILE     = HERE / "gan_hemt_full_emulator.lib"
CIRCUIT_IN   = HERE / "boost_original.net"
CIRCUIT_OUT  = HERE / "boost_patched_emulator.cir"
SCHEMATIC_IN = HERE / "boost_original.asc"

SCRIPTS = {
    "to_ltspice": HERE / "sentaurus_to_ltspice_full.py",
    "patch_cir":  HERE / "patch_circuit.py",
    "patch_asc":  HERE / "patch_schematic.py",
    "install":    HERE / "install_symbol.py",
    "tests":      HERE / "run_tests.py",
    "efficiency": HERE / "measure_efficiency.py",
}

_DEFAULT_LTSPICE = r"C:\Program Files\ADI\LTspice\LTspice.exe"


# ── Subprocess helper ─────────────────────────────────────────────────────────

def _run(cmd, desc="", check=True):
    print(f"\n{'─' * 60}")
    if desc:
        print(f"  {desc}")
    print(f"  $ {' '.join(str(c) for c in cmd)}")
    print(f"{'─' * 60}")
    result = subprocess.run(cmd)
    if check and result.returncode != 0:
        sys.exit(f"\nERROR: command exited {result.returncode}")
    return result


# ── CSV helpers ───────────────────────────────────────────────────────────────

def _write_2col(path: Path, h0: str, h1: str, rows):
    with open(path, "w", newline="") as f:
        f.write(f"{h0},{h1}\n")
        for a, b in rows:
            f.write(f"{float(a):.8g},{float(b):.8g}\n")


# ── Emulator step: run and convert output to 2-col CSVs ──────────────────────

def emulator_to_csvs(result: dict, out_dir: Path) -> dict:
    """
    Convert pGaNHEMTEmulator.evaluate() output into the 2-column CSV files
    that sentaurus_to_ltspice_full.py expects.

    CSV files written:
      idvg/idvg_<vds>.csv   — VGS, ID  (one per VDS slice)
      idvd/idvd_<vgs>.csv   — VDS, ID  (one per VGS slice)
      cgs.csv               — VGS, CGS in F   (synthesised from sigmoid model)
      cgd.csv               — VGD, CGD in F   (VGD = -VDS at off-state)
      cds.csv               — VDS, CDS in F
      qoss.csv              — VDS, Qoss in C  (cumulative integral of Coss)
      bv.csv                — VDS, ILEAK in A
    """
    idvg_dir = out_dir / "idvg"
    idvd_dir = out_dir / "idvd"
    idvg_dir.mkdir(parents=True, exist_ok=True)
    idvd_dir.mkdir(parents=True, exist_ok=True)

    curves  = result["curves"]
    metrics = result["device_metrics"]

    # ── IdVg curves (one CSV per VDS) ─────────────────────────────────────────
    for key, curve in curves["Id_Vg"].items():
        m = re.search(r"=([\d.]+)V", key)
        vds_val = float(m.group(1)) if m else 0.0
        fname = f"idvg_{vds_val:.4g}.csv"
        _write_2col(idvg_dir / fname, "VGS (V)", "ID (A)",
                    zip(curve["Vgs_V"], curve["Id_A"]))

    # ── IdVd curves (one CSV per VGS) ─────────────────────────────────────────
    for key, curve in curves["Id_Vd"].items():
        m = re.search(r"=([-\d.]+)V", key)
        vgs_val = float(m.group(1)) if m else 0.0
        fname = f"idvd_{vgs_val:.4g}.csv"
        _write_2col(idvd_dir / fname, "VDS (V)", "ID (A)",
                    zip(curve["Vds_V"], curve["Id_A"]))

    vth    = metrics["Vth_V"]
    cgs0_F = metrics["Cgs_0V_pF"] * 1e-12
    cgd0_F = metrics["Cgd_0V_pF"] * 1e-12
    cds0_F = metrics["Cds_0V_pF"] * 1e-12
    ioff   = metrics["Ioff_A"]
    vbr    = metrics["Vbr_V"]

    # Reconstruct the Vds axis used for CV curves from the emulator's first CV slice
    first_cv = next(iter(curves["CV"].values()))
    vds_cv = first_cv["Vds_V"]

    # ── CGS vs VGS ────────────────────────────────────────────────────────────
    # Synthesised over the full VGS sweep range using the same sigmoid that the
    # emulator uses internally for the inversion factor.
    vgs_arr = np.arange(-2.0, 7.05, 0.05)
    inversion = 0.75 + 0.25 / (1.0 + np.exp(-(vgs_arr - vth) / 0.25))
    cgs_F = cgs0_F * inversion
    _write_2col(out_dir / "cgs.csv", "VGS (V)", "CGS (F)",
                zip(vgs_arr, cgs_F))

    # ── CGD vs VGD ────────────────────────────────────────────────────────────
    # At off-state (Vgs = 0): VGD = Vg - Vd = -Vds.
    # sentaurus_to_ltspice uses table(V(GI,D), ...) where V(GI,D) = VGD.
    # Reverse the Vds axis so VGD values are ascending (table requires sorted input).
    cgd_F    = cgd0_F / (1.0 + vds_cv / 12.0) ** 0.55
    vgd_arr  = -vds_cv                     # VGD = -VDS  (negative values)
    sort_idx = np.argsort(vgd_arr)
    _write_2col(out_dir / "cgd.csv", "VGD (V)", "CGD (F)",
                zip(vgd_arr[sort_idx], cgd_F[sort_idx]))

    # ── CDS vs VDS ────────────────────────────────────────────────────────────
    cds_F = cds0_F / (1.0 + vds_cv / 18.0) ** 0.45
    _write_2col(out_dir / "cds.csv", "VDS (V)", "CDS (F)",
                zip(vds_cv, cds_F))

    # ── Qoss vs VDS (cumulative integral of Coss = Cgd + Cds) ────────────────
    coss_F = cgd_F + cds_F
    qoss_C = np.zeros_like(vds_cv)
    qoss_C[1:] = np.cumsum((coss_F[1:] + coss_F[:-1]) * np.diff(vds_cv) / 2.0)
    _write_2col(out_dir / "qoss.csv", "VDS (V)", "QOSS (C)",
                zip(vds_cv, qoss_C))

    # ── Breakdown / leakage vs VDS (off-state Vgs = 0) ───────────────────────
    id_bv = ioff * np.ones_like(vds_cv)
    above = vds_cv >= 0.75 * vbr
    exponent = np.clip((vds_cv[above] - 0.85 * vbr) / 10.0, None, 50.0)
    id_bv[above] += ioff * np.exp(exponent)
    _write_2col(out_dir / "bv.csv", "VDS (V)", "ILEAK (A)",
                zip(vds_cv, id_bv))

    rds_on_mohm = metrics["Ron_ohm"] * 1e3   # Ohm -> mOhm

    print(f"\n  Emulator CSVs written to: {out_dir}")
    print(f"  IdVg slices : {len(curves['Id_Vg'])}")
    print(f"  IdVd slices : {len(curves['Id_Vd'])}")
    print(f"  Vth = {vth:.3f} V   Ron = {metrics['Ron_ohm']*1e3:.1f} mOhm"
          f"   Vbr = {vbr:.0f} V")
    print(f"  Cgs0 = {metrics['Cgs_0V_pF']:.2f} pF   "
          f"Cgd0 = {metrics['Cgd_0V_pF']:.2f} pF   "
          f"Cds0 = {metrics['Cds_0V_pF']:.2f} pF")

    return {
        "idvg_dir":    idvg_dir,
        "idvd_dir":    idvd_dir,
        "cgs_csv":     out_dir / "cgs.csv",
        "cgd_csv":     out_dir / "cgd.csv",
        "cds_csv":     out_dir / "cds.csv",
        "qoss_csv":    out_dir / "qoss.csv",
        "bv_csv":      out_dir / "bv.csv",
        "rds_on_mohm": rds_on_mohm,
    }


def step_emulator(args) -> dict:
    """
    Step 0: run the emulator and save CSVs.
    Returns a data_sources dict ready for step_to_ltspice().
    """
    print("\n" + "=" * 60)
    print("  STEP 0 — pGaN HEMT emulator  (local, fast)")
    print("=" * 60)

    # Import emulator from same directory
    sys.path.insert(0, str(HERE))
    from pgan_hemt_emulator import (           # type: ignore
        PGaNHEMTEmulator, OptimizedGeometry,
        StaticGeometry, ProcessParams, SweepSettings, ConverterContext,
        objective_for_agent, random_search_demo,
    )

    # ── Build emulator with default or overridden context ────────────────────
    # Sweep settings: use more VDS slices than the emulator default for a richer
    # model — these are cheap because the emulator is purely analytic.
    sweeps = SweepSettings(
        transfer_Vds=(0.1, 0.5, 1.0, 2.0, 3.0, 5.0, 7.0),
        output_Vgs=(0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0),
        cv_Vds_max=60.0,
    )

    # Converter context: match the boost circuit parameters
    converter = ConverterContext(
        Vin_V=1.5,
        Vout_V=4.8,
        Iout_A=0.12,
        fsw_Hz=250e3,
        Vgate_drive_V=args.vg_drive,
        topology="synchronous_buck",
    )

    emulator = PGaNHEMTEmulator(sweeps=sweeps, converter=converter)

    # ── Geometry: random search or explicit args ───────────────────────────────
    if args.best_of and args.best_of > 1:
        print(f"\n  Random search over {args.best_of} geometries "
              f"(seed={args.seed}) ...")
        import numpy as _np
        rng = _np.random.default_rng(args.seed)

        best_g, best_result, best_score = None, None, -_np.inf
        for i in range(args.best_of):
            g = OptimizedGeometry(
                W_mm=float(rng.uniform(0.5, 3.0)),
                Lg_um=float(rng.uniform(0.25, 1.0)),
                Lgd_um=float(rng.uniform(2.0, 8.0)),
                field_plate_um=float(rng.uniform(0.0, 4.0)),
                t_pgan_nm=float(rng.uniform(50.0, 100.0)),
                t_algan_nm=float(rng.uniform(10.0, 22.0)),
            )
            r = emulator.evaluate(g, include_curves=False)
            score = objective_for_agent(r)
            if score > best_score:
                best_score, best_g = score, g

        # Re-evaluate best with full curves
        best_result = emulator.evaluate(best_g, include_curves=True)
        g, result = best_g, best_result
        print(f"\n  Best geometry found (score={best_score:.4f}):")
    else:
        g = OptimizedGeometry(
            W_mm=args.W_mm,
            Lg_um=args.Lg_um,
            Lgd_um=args.Lgd_um,
            field_plate_um=args.field_plate_um,
            t_pgan_nm=args.t_pgan_nm,
            t_algan_nm=args.t_algan_nm,
        )
        result = emulator.evaluate(g, include_curves=True)
        print("\n  Geometry:")

    from dataclasses import asdict
    for k, v in asdict(g).items():
        print(f"    {k:20s} = {v:.4g}")

    # Validity check
    validity = result["validity"]
    if not validity["valid_design"]:
        print("\n  WARN: design has validity issues:")
        for r in validity["reasons"]:
            print(f"    - {r}")
    else:
        print("\n  Design validity: OK")

    # Converter efficiency estimate from emulator
    conv = result["converter_metrics"]
    print(f"\n  Emulator efficiency estimate: {conv['efficiency']*100:.1f}%"
          f"  (Pout={conv['Pout_W']:.3f}W, Ploss={conv['P_total_loss_W']:.3f}W)")

    # ── Write CSVs ────────────────────────────────────────────────────────────
    if EMULATOR_DIR.exists():
        shutil.rmtree(EMULATOR_DIR)
    EMULATOR_DIR.mkdir(parents=True)

    return emulator_to_csvs(result, EMULATOR_DIR)


# ── Pipeline steps (mirrors main.py) ─────────────────────────────────────────

def step_to_ltspice(data_sources: dict, lib_out: Path, subckt: str):
    print("\n" + "=" * 60)
    print("  STEP 1 — Generate LTspice subcircuit (.lib)")
    print("=" * 60)

    cmd = [sys.executable, str(SCRIPTS["to_ltspice"]),
           "--output", str(lib_out),
           "--subckt", subckt]

    if data_sources.get("idvg_dir"):
        cmd += ["--idvg-dir", str(data_sources["idvg_dir"])]
    if data_sources.get("idvd_dir"):
        cmd += ["--idvd-dir", str(data_sources["idvd_dir"])]
    if data_sources.get("cgs_csv"):
        cmd += ["--cgs-csv", str(data_sources["cgs_csv"])]
    if data_sources.get("cgd_csv"):
        cmd += ["--cgd-csv", str(data_sources["cgd_csv"])]
    if data_sources.get("cds_csv"):
        cmd += ["--cds-csv", str(data_sources["cds_csv"])]
    if data_sources.get("qoss_csv"):
        cmd += ["--qoss-csv", str(data_sources["qoss_csv"])]
    if data_sources.get("bv_csv"):
        cmd += ["--bv-csv", str(data_sources["bv_csv"])]
    if data_sources.get("rds_on_mohm") is not None:
        cmd += ["--rds-on", f"{data_sources['rds_on_mohm']:.4f}"]

    _run(cmd, desc="sentaurus_to_ltspice_full.py")


def step_patch_circuit(circuit_in: Path, circuit_out: Path, lib: Path, args):
    print("\n" + "=" * 60)
    print("  STEP 2 — Patch boost converter netlist")
    print("=" * 60)

    cmd = [
        sys.executable, str(SCRIPTS["patch_cir"]),
        "--input",       str(circuit_in),
        "--model",       "SCT4018KE",
        "--lib",         str(lib),
        "--subckt",      args.subckt,
        "--replace-lib", "sct4018ke_ltspice.lib",
        "--fix-libs",
        "--add-meas",
        "--tstart",      args.tstart,
        "--tend",        args.tend,
        "--out",         str(circuit_out),
    ]
    _run(cmd, desc="patch_circuit.py")
    _fix_abs_libs(circuit_out)


def _fix_abs_libs(cir_path: Path):
    """Replace absolute .lib paths that don't exist on this machine."""
    ltspice_lib = Path(os.environ.get("LOCALAPPDATA", "")) / "LTspice" / "lib"
    if not ltspice_lib.exists():
        return

    with open(cir_path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()

    changed = []
    for i, line in enumerate(lines):
        m = re.match(r'^(\s*\.lib\s+)(.+?)\s*$', line, re.IGNORECASE)
        if not m:
            continue
        prefix, lib_path_str = m.group(1), m.group(2).strip()
        if os.path.exists(lib_path_str):
            continue
        fname = Path(lib_path_str).name
        hits = list(ltspice_lib.rglob(fname))
        if hits:
            lines[i] = f"{prefix}{hits[0]}\n"
            changed.append((lib_path_str, str(hits[0])))

    if changed:
        with open(cir_path, "w", encoding="utf-8") as f:
            f.writelines(lines)
        for old, new in changed:
            print(f"  [fix-abs-lib]  {Path(old).name}  ->  {new}")


def step_patch_schematic(asc_in: Path, args):
    print("\n" + "=" * 60)
    print("  STEP 3 — Patch .asc schematic  (optional)")
    print("=" * 60)

    out_asc = asc_in.parent / (asc_in.stem + "_pgan.asc")
    cmd = [
        sys.executable, str(SCRIPTS["patch_asc"]),
        "--input",     str(asc_in),
        "--old-sym",   "sct4018ke",
        "--new-sym",   "pgan_hemt",
        "--spiceline", f"W={args.width}",
        "--out",       str(out_asc),
    ]
    _run(cmd, desc="patch_schematic.py")


def step_install_symbol():
    print("\n" + "=" * 60)
    print("  STEP 4 — Install LTspice symbol  (optional)")
    print("=" * 60)
    _run([sys.executable, str(SCRIPTS["install"])], desc="install_symbol.py")


def step_run_tests(args):
    print("\n" + "=" * 60)
    print("  STEP 5 — Validation test suite")
    print("=" * 60)

    cmd = [sys.executable, str(SCRIPTS["tests"])]
    if args.no_plot:
        cmd += ["--no-plot"]
    _run(cmd, desc="run_tests.py", check=False)


def step_measure_efficiency(circuit: Path, args):
    print("\n" + "=" * 60)
    print("  STEP 6 — Measure boost converter efficiency")
    print("=" * 60)

    cmd = [
        sys.executable, str(SCRIPTS["efficiency"]),
        "--circuit", str(circuit),
        "--vin",     args.vin,
        "--vout",    args.vout,
        "--iin",     args.iin,
        "--iout",    args.iout,
        "--tstart",  args.tstart,
        "--tend",    args.tend,
    ]
    _run(cmd, desc="measure_efficiency.py")


def _check_ltspice():
    if not os.path.exists(_DEFAULT_LTSPICE):
        print(f"\n[WARN] LTspice not found at: {_DEFAULT_LTSPICE}")
        print(f"       Update _DEFAULT_LTSPICE in this file if needed.")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser(
        description="pGaN HEMT emulator -> LTspice pipeline  (fast, no MIT SSH)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    # ── Optimized geometry (maps directly to OptimizedGeometry dataclass) ─────
    geo = ap.add_argument_group("Device geometry  (OptimizedGeometry)")
    geo.add_argument("--W-mm",           type=float, default=1.0,
                     help="Device width [mm]  (default: 1.0)")
    geo.add_argument("--Lg-um",          type=float, default=0.5,
                     help="Gate length [um]  (default: 0.5)")
    geo.add_argument("--Lgd-um",         type=float, default=4.0,
                     help="Gate-drain spacing [um]  (default: 4.0)")
    geo.add_argument("--field-plate-um", type=float, default=1.0,
                     help="Field plate length [um]  (default: 1.0)")
    geo.add_argument("--t-pgan-nm",      type=float, default=70.0,
                     help="p-GaN gate thickness [nm]  (default: 70.0)")
    geo.add_argument("--t-algan-nm",     type=float, default=15.0,
                     help="AlGaN barrier thickness [nm]  (default: 15.0)")

    # ── Random search ─────────────────────────────────────────────────────────
    srch = ap.add_argument_group("Random search  (overrides geometry args if > 1)")
    srch.add_argument("--best-of", type=int, default=1, metavar="N",
                      help="Evaluate N random geometries, use best  (default: 1 = use args)")
    srch.add_argument("--seed",    type=int, default=42, metavar="N",
                      help="RNG seed for random search  (default: 42)")

    # ── Converter context ─────────────────────────────────────────────────────
    conv = ap.add_argument_group("Converter context")
    conv.add_argument("--vg-drive", type=float, default=6.0,
                      help="Gate drive voltage [V]  (default: 6.0)")

    # ── Circuit / model ───────────────────────────────────────────────────────
    ckt = ap.add_argument_group("Circuit / model")
    ckt.add_argument("--circuit-in",  default=str(CIRCUIT_IN), metavar="FILE",
                     help="Input netlist  (default: boost_original.net)")
    ckt.add_argument("--circuit-out", default=str(CIRCUIT_OUT), metavar="FILE",
                     help="Patched output .cir  (default: boost_patched_emulator.cir)")
    ckt.add_argument("--lib-out",     default=str(LIB_FILE), metavar="FILE",
                     help="LTspice .lib output  (default: gan_hemt_full_emulator.lib)")
    ckt.add_argument("--subckt",      default="pGaN_HEMT", metavar="NAME",
                     help="Subcircuit name in .lib  (default: pGaN_HEMT)")
    ckt.add_argument("--width",       type=int, default=1,
                     help="Device width multiplier W for schematic patch  (default: 1)")

    # ── Efficiency window ─────────────────────────────────────────────────────
    eff = ap.add_argument_group("Efficiency measurement  (step 6)")
    eff.add_argument("--tstart", default="9m",      help="Steady-state start  (default: 9m)")
    eff.add_argument("--tend",   default="10m",     help="Steady-state end    (default: 10m)")
    eff.add_argument("--vin",    default="V(in)",   help="Input voltage trace  (default: V(in))")
    eff.add_argument("--vout",   default="V(out)",  help="Output voltage trace (default: V(out))")
    eff.add_argument("--iin",    default="I(V1)",   help="Input current trace  (default: I(V1))")
    eff.add_argument("--iout",   default="I(R3)",   help="Output current trace (default: I(R3))")

    # ── Optional steps ────────────────────────────────────────────────────────
    opt = ap.add_argument_group("Optional steps")
    opt.add_argument("--patch-schematic", action="store_true",
                     help="Patch boost_original.asc -> boost_original_pgan.asc")
    opt.add_argument("--install-symbol",  action="store_true",
                     help="Copy pgan_hemt.asy + .lib into LTspice library")
    opt.add_argument("--skip-tests",      action="store_true",
                     help="Skip LTspice validation test suite  (step 5)")
    opt.add_argument("--skip-efficiency", action="store_true",
                     help="Skip efficiency measurement  (step 6)")
    opt.add_argument("--no-plot",         action="store_true",
                     help="Suppress all matplotlib / GUI windows")

    args = ap.parse_args()

    circuit_in  = Path(args.circuit_in)
    circuit_out = Path(args.circuit_out)
    lib_out     = Path(args.lib_out)

    # ── Banner ────────────────────────────────────────────────────────────────
    print("\n" + "=" * 60)
    print("  pGaN HEMT Emulator -> LTspice Pipeline  (fast mode)")
    print("=" * 60)

    _check_ltspice()

    # ── Step 0: Run emulator ──────────────────────────────────────────────────
    data_sources = step_emulator(args)

    # ── Step 1: Emulator CSVs -> LTspice .lib ────────────────────────────────
    step_to_ltspice(data_sources, lib_out, args.subckt)

    # ── Step 2: Patch circuit netlist ─────────────────────────────────────────
    if not circuit_in.exists():
        sys.exit(f"ERROR: circuit input not found: {circuit_in}")
    step_patch_circuit(circuit_in, circuit_out, lib_out, args)

    # ── Step 3: Patch schematic (optional) ────────────────────────────────────
    if args.patch_schematic:
        if SCHEMATIC_IN.exists():
            step_patch_schematic(SCHEMATIC_IN, args)
        else:
            print(f"\n[WARN] Schematic not found, skipping: {SCHEMATIC_IN}")

    # ── Step 4: Install LTspice symbol (optional) ─────────────────────────────
    if args.install_symbol:
        step_install_symbol()

    # ── Step 5: Validation tests ──────────────────────────────────────────────
    if not args.skip_tests:
        step_run_tests(args)

    # ── Step 6: Efficiency measurement ────────────────────────────────────────
    if not args.skip_efficiency:
        if not circuit_out.exists():
            print(f"\n[WARN] Patched circuit not found, skipping: {circuit_out}")
        else:
            step_measure_efficiency(circuit_out, args)

    # ── Summary ───────────────────────────────────────────────────────────────
    print("\n" + "=" * 60)
    print("  Pipeline complete.")
    print(f"  .lib     : {lib_out}")
    print(f"  circuit  : {circuit_out}")
    print(f"  data     : {EMULATOR_DIR}")
    if args.patch_schematic and SCHEMATIC_IN.exists():
        print(f"  schematic: {SCHEMATIC_IN.parent / (SCHEMATIC_IN.stem + '_pgan.asc')}")
    print("=" * 60)


if __name__ == "__main__":
    main()
