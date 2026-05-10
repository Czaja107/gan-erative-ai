#!/usr/bin/env python3
"""
run_tests.py — Autonomous LTspice tester for pGaN HEMT model

Runs all 5 tests headlessly, validates against Sentaurus CSVs, reports pass/fail.

Usage:
  python run_tests.py              # run all, show plots
  python run_tests.py --no-plot   # CI mode, no windows
  python run_tests.py --test 2    # single test
"""

import sys
sys.stdout.reconfigure(encoding="utf-8")   # fix Cyrillic path in error messages

import argparse
import os
import subprocess
import time

import numpy as np

# ── Paths ─────────────────────────────────────────────────────────────────────
LTSPICE       = r"C:\Program Files\ADI\LTspice\LTspice.exe"
WORK_DIR      = os.path.dirname(os.path.abspath(__file__))
SENTAURUS_DIR = os.path.join(WORK_DIR, "123")

# ── Test definitions ──────────────────────────────────────────────────────────
TESTS = {
    1: {
        "name":     "IdVg transfer curves",
        "cir":      "test1_idvg.cir",
        "x_var":    "VGS",
        "trace":    "Ix(x1:d)",
        "steps":    [0.1, 0.4, 0.7, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0],  # VDS values
        "validate": "sentaurus_idvg",
    },
    2: {
        "name":     "IdVd output curves",
        "cir":      "test2_idvd.cir",
        "x_var":    "VDS",
        "trace":    "Ix(x1:d)",
        "steps":    [0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0],  # VGS values
        "validate": "monotone_sat",
    },
    3: {
        "name":     "Body diode",
        "cir":      "test3_body_diode.cir",
        "x_var":    "VDS",
        "trace":    "Ix(x1:s)",
        "validate": "diode_turn_on",
    },
    4: {
        "name":     "Transient gate drive",
        "cir":      "test4_transient.cir",
        "x_var":    "time",
        "trace":    "Ix(x1:d)",
        "trace2":   "V(gate)",
        "validate": "on_off_ratio",
    },
    5: {
        "name":     "Rds,on",
        "cir":      "test5_rdson.cir",
        "x_var":    "VDS",
        "trace":    "Ix(x1:d)",
        "validate": "rdson_range",
    },
}

# ── Report accumulator ────────────────────────────────────────────────────────
_results = []

def log(label, status, detail=""):
    colors = {"PASS": "\033[92m", "FAIL": "\033[91m", "WARN": "\033[93m"}
    c = colors.get(status, "")
    end = "\033[0m" if c else ""
    msg = f"  {c}[{status}]{end}  {label}"
    if detail:
        msg += f"  —  {detail}"
    print(msg)
    _results.append((label, status, detail))

# ── LTspice runner ────────────────────────────────────────────────────────────
def run_ltspice(cir_path, timeout=120):
    t0 = time.time()
    r = subprocess.run([LTSPICE, "-b", cir_path],
                       capture_output=True, timeout=timeout)
    return r.returncode, time.time() - t0, r.stderr

# ── .raw parser (uses PyLTSpice) ─────────────────────────────────────────────
def parse_raw(raw_path):
    from PyLTSpice import RawRead
    return RawRead(raw_path)

def get_xy(raw, x_var, trace, step=0):
    x = raw.get_trace(x_var).get_wave(step)   # x-axis is also a trace
    y = raw.get_trace(trace).get_wave(step)
    return np.asarray(x, dtype=float), np.asarray(y, dtype=float)

# ── Sentaurus CSV loader ──────────────────────────────────────────────────────
_VDS_FILES = {
    0.1: "10nm_idvg_0.1.csv", 0.4: "10nm_idvg_0.4.csv",
    0.7: "10nm_idvg_0.7.csv", 1.0: "10nm_idvg_1.csv",
    2.0: "10nm_idvg_2.csv",   3.0: "10nm_idvg_3.csv",
    4.0: "10nm_idvg_4.csv",   5.0: "10nm_idvg_5.csv",
    6.0: "10nm_idvg_6.csv",   7.0: "10nm_idvg_7.csv",
}

def load_sentaurus_idvg(vds):
    fname = _VDS_FILES.get(vds)
    if not fname:
        return None
    rows = []
    with open(os.path.join(SENTAURUS_DIR, fname)) as f:
        next(f)
        for line in f:
            p = line.strip().split(",")
            if len(p) == 2:
                try: rows.append((float(p[0]), float(p[1])))
                except ValueError: pass
    return np.array(rows) if rows else None

def rms_error_pct(x_sim, y_sim, ref, x_lo=1.0, x_hi=2.0):
    """RMS % error vs reference in the ON-state region [x_lo, x_hi]."""
    mask = (ref[:, 0] >= x_lo) & (ref[:, 0] <= x_hi)
    if mask.sum() < 3:
        return None
    xr, yr = ref[mask, 0], np.abs(ref[mask, 1])
    ys = np.abs(np.interp(xr, x_sim, y_sim))
    valid = yr > yr.max() * 0.01
    if valid.sum() < 3:
        return None
    return float(np.sqrt(np.mean(((ys[valid] - yr[valid]) / yr[valid]) ** 2)) * 100)

# ── Per-test validators ───────────────────────────────────────────────────────
def validate_test1(l, ax, cfg):
    steps = list(l.get_steps())
    n_steps = max(len(steps), 1)
    vds_list = cfg["steps"]

    for step in range(min(n_steps, len(vds_list))):
        vds = vds_list[step]
        try:
            x, y = get_xy(l, cfg["x_var"], cfg["trace"], step)
        except Exception as e:
            log(f"VDS={vds}V parse", "FAIL", str(e))
            continue

        ref = load_sentaurus_idvg(vds)
        if ref is not None:
            err = rms_error_pct(x, y, ref)
            status = "PASS" if err is not None and err < 5 else \
                     "WARN" if err is not None and err < 15 else "FAIL"
            detail = f"RMS err = {err:.1f}%" if err is not None else "no overlap"
        else:
            status, detail = "INFO", "no reference"

        log(f"VDS={vds}V  ID_max={np.abs(y).max():.3e}A", status, detail)

        if ax is not None:
            ax.semilogy(x, np.abs(y), label=f"{vds}V")
            if ref is not None:
                ax.semilogy(ref[:, 0], np.abs(ref[:, 1]), "--", alpha=0.4)

    if ax is not None:
        ax.set(xlabel="VGS (V)", ylabel="ID (A)", title="Test 1: IdVg")
        ax.legend(fontsize=6); ax.grid(True, which="both", alpha=0.3)


def validate_test2(l, ax, cfg):
    steps = list(l.get_steps())
    n_steps = max(len(steps), 1)
    vgs_list = cfg["steps"]
    sat_currents = []

    for step in range(min(n_steps, len(vgs_list))):
        vgs = vgs_list[step]
        try:
            x, y = get_xy(l, cfg["x_var"], cfg["trace"], step)
        except Exception as e:
            log(f"VGS={vgs}V parse", "FAIL", str(e)); continue

        mask_sat = x > x.max() * 0.5
        i_sat = float(np.abs(y[mask_sat]).mean()) if mask_sat.any() else 0.0
        sat_currents.append(i_sat)
        i_lin = float(np.abs(np.interp(0.5, x, y)))
        linear_ok = i_sat > i_lin * 2

        log(f"VGS={vgs}V  I_sat={i_sat*1e3:.2f}mA",
            "PASS" if linear_ok else "WARN",
            "linear->sat OK" if linear_ok else "no clear saturation")

        if ax is not None:
            ax.plot(x, np.abs(y) * 1e3, label=f"VGS={vgs}V")

    ordered = all(sat_currents[i] <= sat_currents[i+1]
                  for i in range(len(sat_currents)-1))
    log("VGS ordering monotone", "PASS" if ordered else "WARN")

    if ax is not None:
        ax.set(xlabel="VDS (V)", ylabel="ID (mA)", title="Test 2: IdVd")
        ax.legend(fontsize=6); ax.grid(True, alpha=0.3)


def validate_test3(l, ax, cfg):
    try:
        x, y = get_xy(l, cfg["x_var"], cfg["trace"], 0)
    except Exception as e:
        log("Body diode parse", "FAIL", str(e)); return

    threshold = 1e-4
    cond = np.abs(y) > threshold
    if cond.any():
        vds_on = float(x[cond][0])
        ok = -2.8 <= vds_on <= -1.5
        log(f"Turn-on at VDS={vds_on:.2f}V (VSD={-vds_on:.2f}V)",
            "PASS" if ok else "WARN",
            f"expected VSD 1.5-2.8V")
    else:
        log("Body diode conduction", "FAIL", f"no current > {threshold:.0e}A")

    if ax is not None:
        ax.semilogy(x, np.abs(y) + 1e-15, color="orange")
        ax.axvline(-2.0, ls="--", alpha=0.4)
        ax.set(xlabel="VDS (V)", ylabel="|Is| (A)", title="Test 3: Body diode")
        ax.grid(True, which="both", alpha=0.3)


def validate_test4(l, ax, cfg):
    try:
        t, id_ = get_xy(l, cfg["x_var"], cfg["trace"], 0)
    except Exception as e:
        log("Transient parse", "FAIL", str(e)); return

    id_max = float(np.abs(id_).max())
    id_off = float(np.abs(id_[:max(1, len(id_)//20)]).mean())
    ratio   = id_max / (id_off + 1e-30)
    log(f"ID_max={id_max:.3e}A  on/off={ratio:.1e}",
        "PASS" if id_max > 1e-4 and ratio > 10 else "WARN")

    if ax is not None:
        ax.plot(t * 1e9, np.abs(id_) * 1e3, label="ID")
        try:
            _, vg = get_xy(l, cfg["x_var"], cfg["trace2"], 0)
            ax2 = ax.twinx()
            ax2.plot(t * 1e9, vg, color="orange", alpha=0.7, label="Vg")
            ax2.set_ylabel("Vg (V)", color="orange")
        except Exception:
            pass
        ax.set(xlabel="Time (ns)", ylabel="ID (mA)", title="Test 4: Transient")
        ax.grid(True, alpha=0.3)


def validate_test5(l, ax, cfg):
    try:
        x, y = get_xy(l, cfg["x_var"], cfg["trace"], 0)
    except Exception as e:
        log("Rds,on parse", "FAIL", str(e)); return

    lin = x <= max(x.max() * 0.05, 0.02)
    if lin.sum() < 3:
        lin[:5] = True
    vds_l, id_l = x[lin], np.abs(y[lin])
    id_l = np.where(id_l > 0, id_l, 1e-30)
    rds = float(np.dot(vds_l, id_l) / np.dot(id_l, id_l))
    log(f"Rds,on = {rds*1e3:.1f} mOhm",
        "PASS" if 1 < rds * 1e3 < 10000 else "WARN")

    if ax is not None:
        ax.plot(x * 1e3, np.abs(y) * 1e3)
        ax.plot(vds_l * 1e3, vds_l / rds * 1e3, "--r",
                label=f"Rds={rds*1e3:.0f}mΩ")
        ax.set(xlabel="VDS (mV)", ylabel="ID (mA)", title="Test 5: Rds,on")
        ax.legend(); ax.grid(True, alpha=0.3)


VALIDATORS = {1: validate_test1, 2: validate_test2, 3: validate_test3,
              4: validate_test4, 5: validate_test5}

# ── main ──────────────────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-plot", action="store_true")
    ap.add_argument("--test", type=int, choices=list(TESTS))
    args = ap.parse_args()

    if not os.path.exists(LTSPICE):
        sys.exit(f"LTspice not found: {LTSPICE}")

    try:
        from PyLTSpice import RawRead  # noqa: F401
    except ImportError:
        sys.exit("Run: pip install PyLTSpice")

    PLT = None
    if not args.no_plot:
        try:
            import matplotlib; matplotlib.use("TkAgg")
            import matplotlib.pyplot as plt
            PLT = plt
        except Exception:
            print("WARN: matplotlib unavailable, skipping plots")

    test_ids = [args.test] if args.test else sorted(TESTS)

    if PLT:
        fig, axes = PLT.subplots(1, len(test_ids), figsize=(5 * len(test_ids), 4))
        if len(test_ids) == 1:
            axes = [axes]
    else:
        axes = [None] * len(test_ids)

    print("=" * 60)
    print("  pGaN HEMT Autonomous Test Suite")
    print("=" * 60)

    for ax, tid in zip(axes, test_ids):
        cfg = TESTS[tid]
        cir  = os.path.join(WORK_DIR, cfg["cir"])
        raw  = cir.replace(".cir", ".raw")

        print(f"\n>>> Test {tid}: {cfg['name']}")

        if not os.path.exists(cir):
            log(cfg["name"], "FAIL", f".cir missing: {cir}"); continue

        rc, elapsed, stderr = run_ltspice(cir)
        if rc != 0:
            log("LTspice run", "FAIL",
                f"exit={rc} after {elapsed:.1f}s  stderr={stderr[:120]}")
            continue
        print(f"    Simulation: {elapsed:.1f}s")

        if not os.path.exists(raw):
            log(".raw present", "FAIL", raw); continue

        try:
            l = parse_raw(raw)
        except Exception as e:
            log(".raw parse", "FAIL", str(e)); continue

        steps = list(l.get_steps())
        n_steps = len(steps)
        print(f"    Traces: {l.get_trace_names()[:6]}  Steps: {n_steps}")

        VALIDATORS[tid](l, ax, cfg)

    # Summary
    print("\n" + "=" * 60)
    passed = sum(1 for _, s, _ in _results if s == "PASS")
    failed = sum(1 for _, s, _ in _results if s == "FAIL")
    warned = sum(1 for _, s, _ in _results if s == "WARN")
    print(f"  PASS {passed}   WARN {warned}   FAIL {failed}")
    print("=" * 60)

    if PLT:
        PLT.tight_layout()
        PLT.show()

    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
