#!/usr/bin/env python3
import sys
sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
"""
main.py — Unified pGaN HEMT TCAD → LTspice pipeline

Runs the full workflow end-to-end:

  [0] Sentaurus TCAD simulation on MIT remote   (optional: --run-sim)
  [1] Sentaurus CSV → LTspice .lib subcircuit
  [2] Patch boost converter netlist
  [3] Patch .asc schematic                      (optional: --patch-schematic)
  [4] Install pGaN_HEMT symbol in LTspice       (optional: --install-symbol)
  [5] Validate model with 5-test suite
  [6] Measure boost converter efficiency

Usage examples:
  python main.py                          # use pre-existing 123/ Sentaurus data
  python main.py --run-sim                # run fresh Sentaurus TCAD (MIT remote)
  python main.py --run-sim --full         # full-quality physics (slow)
  python main.py --idvg-dir 123           # explicit data directory
  python main.py --skip-tests --no-plot   # skip validation, suppress plots
"""

import argparse
import csv
import os
import re
import shutil
import subprocess
from pathlib import Path

# ── Paths ─────────────────────────────────────────────────────────────────────
HERE           = Path(__file__).parent
SENTAURUS_DIR  = HERE / "123"                     # pre-existing Sentaurus CSVs
RESULTS_DIR    = HERE / "results"                 # Sentaurus simulation output
PREPARED_DIR   = RESULTS_DIR / "prepared"         # adapter output for ltspice step

LIB_FILE       = HERE / "gan_hemt_full.lib"
CIRCUIT_IN     = HERE / "boost_original.net"
CIRCUIT_OUT    = HERE / "boost_patched.cir"
SCHEMATIC_IN   = HERE / "boost_original.asc"

SCRIPTS = {
    "sentaurus":  HERE / "Sentaurus" / "run_hemt_simulation.py",
    "to_ltspice": HERE / "sentaurus_to_ltspice_full.py",
    "patch_cir":  HERE / "patch_circuit.py",
    "patch_asc":  HERE / "patch_schematic.py",
    "install":    HERE / "install_symbol.py",
    "tests":      HERE / "run_tests.py",
    "efficiency": HERE / "measure_efficiency.py",
}

# LTspice exe — may differ from ivank's path on another machine.
# Override with --ltspice or set LTSPICE_EXE environment variable.
_DEFAULT_LTSPICE = r"C:\Program Files\ADI\LTspice\LTspice.exe"


# ── Subprocess helper ─────────────────────────────────────────────────────────

def _run(cmd, desc="", check=True):
    """Run a subprocess, stream output, optionally hard-exit on failure."""
    print(f"\n{'─' * 60}")
    if desc:
        print(f"  {desc}")
    print(f"  $ {' '.join(str(c) for c in cmd)}")
    print(f"{'─' * 60}")
    result = subprocess.run(cmd)
    if check and result.returncode != 0:
        sys.exit(f"\nERROR: command exited {result.returncode}")
    return result


def _py(*args, **kwargs):
    return _run([sys.executable] + [str(a) for a in args], **kwargs)


# ── CSV helpers ───────────────────────────────────────────────────────────────

def _read_csv(path: Path):
    with open(path, newline="") as f:
        reader = csv.reader(f)
        headers = next(reader)
        rows = [r for r in reader if r]
    return headers, rows


def _write_2col(path: Path, h0: str, h1: str, data):
    with open(path, "w", newline="") as f:
        f.write(f"{h0},{h1}\n")
        for r in data:
            f.write(f"{r[0]},{r[1]}\n")


# ── Data preparation (adapts Sentaurus output to sentaurus_to_ltspice format) ──

def prepare_results(results_dir: Path, prepared_dir: Path) -> dict:
    """
    Sentaurus simulation output uses multi-column CSVs and filename suffixes
    like Transfer_Vds0.1V.csv that sentaurus_to_ltspice_full._extract_bias()
    cannot parse.  This function adapts them into clean 2-column CSVs with
    plain numeric suffixes that the converter expects.

    File mapping:
      Transfer_Vds<vds>V.csv  (Vgs_V, Id_A, Ig_A)  → idvg/idvg_<vds>.csv  (VGS, ID)
                                                       ig.csv               (VGS, IG)
      IdVds_Vgs<vgs>V.csv    (Vds_V, Id_A)         → idvd/idvd_<vgs>.csv  (VDS, ID)
      Qoss_Eoss.csv          (Vds_V,Coss_F,Qoss_C,Eoss_J) → qoss.csv (VDS, QOSS)
      Breakdown.csv          (Vds_V, Id_A)         → bv.csv              (unchanged)
    """
    idvg_dir = prepared_dir / "idvg"
    idvd_dir = prepared_dir / "idvd"
    idvg_dir.mkdir(parents=True, exist_ok=True)
    idvd_dir.mkdir(parents=True, exist_ok=True)

    ig_written = False

    for f in sorted(results_dir.glob("Transfer_Vds*.csv")):
        m = re.search(r"([+-]?[\d.]+)V\.csv$", f.name)
        if not m:
            continue
        vds = m.group(1).lstrip("+")
        _, rows = _read_csv(f)
        _write_2col(idvg_dir / f"idvg_{vds}.csv", "VGS (V)", "ID (A)",
                    [(r[0], r[1]) for r in rows])
        if not ig_written:
            _write_2col(prepared_dir / "ig.csv", "VGS (V)", "IG (A)",
                        [(r[0], r[2]) for r in rows])
            ig_written = True

    for f in sorted(results_dir.glob("IdVds_Vgs*.csv")):
        m = re.search(r"([+-]?[\d.]+)V\.csv$", f.name)
        if not m:
            continue
        vgs = m.group(1).lstrip("+")
        shutil.copy2(f, idvd_dir / f"idvd_{vgs}.csv")

    qoss_src = results_dir / "Qoss_Eoss.csv"
    if qoss_src.exists():
        _, rows = _read_csv(qoss_src)
        # cols: Vds_V, Coss_F, Qoss_C, Eoss_J  → keep Vds_V, Qoss_C
        _write_2col(prepared_dir / "qoss.csv", "VDS (V)", "QOSS (C)",
                    [(r[0], r[2]) for r in rows])

    bv_src = results_dir / "Breakdown.csv"
    if bv_src.exists():
        shutil.copy2(bv_src, prepared_dir / "bv.csv")

    n_idvg = len(list(idvg_dir.glob("*.csv")))
    n_idvd = len(list(idvd_dir.glob("*.csv")))
    print(f"  Prepared: {n_idvg} IdVg slices, {n_idvd} IdVd slices → {prepared_dir}")

    if n_idvg < 3:
        print(f"  WARN: only {n_idvg} IdVg slice(s) — model accuracy will be limited.")
        print(f"        Re-run with --full or increase vgs_list / transfer sweep points.")

    return {
        "idvg_dir": idvg_dir if n_idvg else None,
        "idvd_dir": idvd_dir if n_idvd else None,
        "ig_csv":   prepared_dir / "ig.csv"   if (prepared_dir / "ig.csv").exists()   else None,
        "qoss_csv": prepared_dir / "qoss.csv" if (prepared_dir / "qoss.csv").exists() else None,
        "bv_csv":   prepared_dir / "bv.csv"   if (prepared_dir / "bv.csv").exists()   else None,
    }


def _load_prepared_dir(prepared_dir: Path) -> dict:
    """Build data_sources dict from a previously prepared directory."""
    idvg_dir = prepared_dir / "idvg"
    idvd_dir = prepared_dir / "idvd"
    return {
        "idvg_dir": idvg_dir if idvg_dir.exists() and any(idvg_dir.glob("*.csv")) else None,
        "idvd_dir": idvd_dir if idvd_dir.exists() and any(idvd_dir.glob("*.csv")) else None,
        "ig_csv":   prepared_dir / "ig.csv"   if (prepared_dir / "ig.csv").exists()   else None,
        "qoss_csv": prepared_dir / "qoss.csv" if (prepared_dir / "qoss.csv").exists() else None,
        "bv_csv":   prepared_dir / "bv.csv"   if (prepared_dir / "bv.csv").exists()   else None,
    }


# ── Pipeline steps ────────────────────────────────────────────────────────────

def step_sentaurus(args):
    print("\n" + "=" * 60)
    print("  STEP 0 — Sentaurus TCAD simulation  (MIT remote)")
    print("=" * 60)

    # Import run_all directly to avoid triggering argparse inside that module
    sys.path.insert(0, str(SCRIPTS["sentaurus"].parent))
    from run_hemt_simulation import run_all, _FULL_OVERRIDES  # type: ignore

    overrides = {}
    if args.full:
        overrides.update(_FULL_OVERRIDES)
    if args.tB is not None:
        overrides["tB"] = args.tB
    if args.NMg is not None:
        overrides["NMg"] = args.NMg

    run_all(overrides)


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
    if data_sources.get("ig_csv"):
        cmd += ["--ig-csv", str(data_sources["ig_csv"])]
    if data_sources.get("qoss_csv"):
        cmd += ["--qoss-csv", str(data_sources["qoss_csv"])]
    if data_sources.get("bv_csv"):
        cmd += ["--bv-csv", str(data_sources["bv_csv"])]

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
    """
    Scan a patched .cir for absolute .lib paths that don't exist on this
    machine (left over from another user's build), find the same filename
    in LTspice's local AppData lib tree, and rewrite them in-place.
    """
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
            continue  # already valid
        # Search for the same filename inside the local LTspice lib tree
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
    _py(SCRIPTS["install"], desc="install_symbol.py")


def step_run_tests(args):
    print("\n" + "=" * 60)
    print("  STEP 5 — Validation test suite")
    print("=" * 60)

    cmd = [sys.executable, str(SCRIPTS["tests"])]
    if args.no_plot:
        cmd += ["--no-plot"]
    # check=False: failing tests warn but don't abort the pipeline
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


# ── LTspice path check ────────────────────────────────────────────────────────

def _check_ltspice(override: str | None):
    """
    Detect LTspice exe.  The scripts hardcode C:\\Users\\ivank\\... — warn if
    that path doesn't exist so the user knows to update it.
    """
    candidates = [
        override,
        os.environ.get("LTSPICE_EXE"),
        _DEFAULT_LTSPICE,
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\ADI\LTspice\LTspice.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\ADI\LTspice\LTspice.exe"),
    ]
    for c in candidates:
        if c and os.path.exists(c):
            if c != _DEFAULT_LTSPICE:
                print(f"\n[INFO] LTspice found at: {c}")
                print(f"       The scripts still hardcode {_DEFAULT_LTSPICE}")
                print(f"       Update the LTSPICE constant in each script, or set")
                print(f"       LTSPICE_EXE environment variable if the scripts are updated.")
            return c
    print(f"\n[WARN] LTspice not found at any known path.")
    print(f"       Scripts that need it: run_tests.py, measure_efficiency.py,")
    print(f"       plot_comparison.py, patch_circuit.py")
    print(f"       Update the LTSPICE constant at the top of each script, or")
    print(f"       set LTSPICE_EXE=<path> and update those scripts to read it.")
    return None


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser(
        description="pGaN HEMT TCAD → LTspice pipeline  (unified runner)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    # ── Sentaurus simulation ──────────────────────────────────────────────────
    sim = ap.add_argument_group("Sentaurus simulation  (step 0)")
    sim.add_argument("--run-sim", action="store_true",
                     help="Run Sentaurus TCAD on MIT remote (eecscad01.mit.edu)")
    sim.add_argument("--full", action="store_true",
                     help="Full-quality physics with --run-sim (slow)")
    sim.add_argument("--tB",  type=float, metavar="um",
                     help="AlGaN barrier thickness [µm]")
    sim.add_argument("--NMg", type=float, metavar="cm-3",
                     help="Mg doping in p-GaN gate [cm⁻³]")

    # ── Data sources (override auto-detect) ───────────────────────────────────
    data = ap.add_argument_group("Data sources  (override auto-detect)")
    data.add_argument("--idvg-dir", metavar="DIR",
                      help="Directory of 2-col IdVg CSVs (VGS, ID), one file per VDS")
    data.add_argument("--idvd-dir", metavar="DIR",
                      help="Directory of 2-col IdVd CSVs (VDS, ID), one file per VGS")
    data.add_argument("--ig-csv",   metavar="FILE", help="Gate leakage CSV (VGS, IG)")
    data.add_argument("--qoss-csv", metavar="FILE", help="Qoss CSV (VDS, QOSS in C)")
    data.add_argument("--bv-csv",   metavar="FILE", help="Breakdown CSV (VDS, ILEAK)")

    # ── Circuit / model ───────────────────────────────────────────────────────
    ckt = ap.add_argument_group("Circuit / model")
    ckt.add_argument("--circuit-in",  default=str(CIRCUIT_IN), metavar="FILE",
                     help="Input netlist (default: boost_original.net)")
    ckt.add_argument("--circuit-out", default=str(CIRCUIT_OUT), metavar="FILE",
                     help="Patched output .cir (default: boost_patched.cir)")
    ckt.add_argument("--lib-out",     default=str(LIB_FILE), metavar="FILE",
                     help="LTspice .lib output (default: gan_hemt_full.lib)")
    ckt.add_argument("--subckt",      default="pGaN_HEMT", metavar="NAME",
                     help="Subcircuit name in .lib (default: pGaN_HEMT)")
    ckt.add_argument("--width",       type=int, default=1000, metavar="W",
                     help="Device width multiplier W for schematic patch (default: 1000)")

    # ── Efficiency measurement window ─────────────────────────────────────────
    eff = ap.add_argument_group("Efficiency measurement  (step 6)")
    eff.add_argument("--tstart", default="9m",      help="Steady-state window start (default: 9m)")
    eff.add_argument("--tend",   default="10m",     help="Steady-state window end   (default: 10m)")
    eff.add_argument("--vin",    default="V(in)",   help="Input voltage trace  (default: V(in))")
    eff.add_argument("--vout",   default="V(out)",  help="Output voltage trace (default: V(out))")
    eff.add_argument("--iin",    default="I(V1)",   help="Input current trace  (default: I(V1))")
    eff.add_argument("--iout",   default="I(R3)",   help="Output current trace (default: I(R3))")

    # ── Optional steps ────────────────────────────────────────────────────────
    opt = ap.add_argument_group("Optional steps")
    opt.add_argument("--patch-schematic", action="store_true",
                     help="Patch boost_original.asc → boost_original_pgan.asc")
    opt.add_argument("--install-symbol",  action="store_true",
                     help="Copy pgan_hemt.asy + .lib into LTspice library")
    opt.add_argument("--skip-tests",      action="store_true",
                     help="Skip LTspice validation test suite (step 5)")
    opt.add_argument("--skip-efficiency", action="store_true",
                     help="Skip efficiency measurement (step 6)")
    opt.add_argument("--no-plot",         action="store_true",
                     help="Suppress all matplotlib / GUI windows")
    opt.add_argument("--ltspice",         metavar="EXE",
                     help="Path to LTspice.exe (also set LTSPICE_EXE env var)")

    args = ap.parse_args()

    circuit_in  = Path(args.circuit_in)
    circuit_out = Path(args.circuit_out)
    lib_out     = Path(args.lib_out)

    # ── Banner ────────────────────────────────────────────────────────────────
    print("\n" + "=" * 60)
    print("  pGaN HEMT TCAD -> LTspice Pipeline")
    print("=" * 60)

    _check_ltspice(args.ltspice)

    # ── Resolve data sources ──────────────────────────────────────────────────
    if args.run_sim:
        # Step 0: run simulation, then adapt output
        step_sentaurus(args)
        data_sources = prepare_results(RESULTS_DIR, PREPARED_DIR)

    elif args.idvg_dir or args.idvd_dir:
        # Explicit CLI override
        data_sources = {
            "idvg_dir": Path(args.idvg_dir) if args.idvg_dir else None,
            "idvd_dir": Path(args.idvd_dir) if args.idvd_dir else None,
            "ig_csv":   Path(args.ig_csv)   if args.ig_csv   else None,
            "qoss_csv": Path(args.qoss_csv) if args.qoss_csv else None,
            "bv_csv":   Path(args.bv_csv)   if args.bv_csv   else None,
        }

    elif any(RESULTS_DIR.glob("Transfer_Vds*.csv")):
        # New Sentaurus results already in results/ — adapt them
        print(f"\n[INFO] Found Sentaurus results in {RESULTS_DIR}, preparing data ...")
        data_sources = prepare_results(RESULTS_DIR, PREPARED_DIR)

    elif PREPARED_DIR.exists() and any(PREPARED_DIR.rglob("*.csv")):
        # Previously adapted results ready to use
        print(f"\n[INFO] Using previously prepared data from {PREPARED_DIR}")
        data_sources = _load_prepared_dir(PREPARED_DIR)

    else:
        # Fallback: pre-existing 123/ Sentaurus IdVg CSVs
        print(f"\n[INFO] Using pre-existing Sentaurus data: {SENTAURUS_DIR}")
        if not SENTAURUS_DIR.exists():
            sys.exit(f"ERROR: no data found. Run with --run-sim or supply --idvg-dir.")
        data_sources = {"idvg_dir": SENTAURUS_DIR}

    # ── Step 1: Sentaurus data → LTspice .lib ────────────────────────────────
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
            print(f"\n[WARN] Patched circuit not found, skipping efficiency: {circuit_out}")
        else:
            step_measure_efficiency(circuit_out, args)

    # ── Summary ───────────────────────────────────────────────────────────────
    print("\n" + "=" * 60)
    print("  Pipeline complete.")
    print(f"  .lib     : {lib_out}")
    print(f"  circuit  : {circuit_out}")
    if args.patch_schematic and SCHEMATIC_IN.exists():
        print(f"  schematic: {SCHEMATIC_IN.parent / (SCHEMATIC_IN.stem + '_pgan.asc')}")
    print("=" * 60)


if __name__ == "__main__":
    main()
