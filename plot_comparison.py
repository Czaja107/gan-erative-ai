#!/usr/bin/env python3
"""
plot_comparison.py
Overlay LTspice simulation output vs Sentaurus CSV ground truth.
Runs LTspice if .raw is stale, then plots both on the same axes.

Usage:
  python plot_comparison.py          # Test 1: IdVg (transfer curves)
  python plot_comparison.py --test 2 # Test 2: IdVd (output curves)
"""
import sys
sys.stdout.reconfigure(encoding="utf-8")

import argparse
import os
import subprocess
import time

import numpy as np
import matplotlib
matplotlib.use("TkAgg")
import matplotlib.pyplot as plt
from PyLTSpice import RawRead

LTSPICE       = r"C:\Program Files\ADI\LTspice\LTspice.exe"
WORK_DIR      = os.path.dirname(os.path.abspath(__file__))
SENTAURUS_DIR = os.path.join(WORK_DIR, "123")

_VDS_FILES = {
    0.1: "10nm_idvg_0.1.csv", 0.4: "10nm_idvg_0.4.csv",
    0.7: "10nm_idvg_0.7.csv", 1.0: "10nm_idvg_1.csv",
    2.0: "10nm_idvg_2.csv",   3.0: "10nm_idvg_3.csv",
    4.0: "10nm_idvg_4.csv",   5.0: "10nm_idvg_5.csv",
    6.0: "10nm_idvg_6.csv",   7.0: "10nm_idvg_7.csv",
}

def load_csv(path, smooth=False):
    rows = []
    with open(path) as f:
        next(f)
        for line in f:
            p = line.strip().split(",")
            if len(p) == 2:
                try: rows.append((float(p[0]), float(p[1])))
                except ValueError: pass
    arr = np.array(rows)
    if smooth:
        arr = smooth_log(arr)
    return arr

def smooth_log(arr):
    """Same smoothing applied by sentaurus_to_ltspice_full.py."""
    ids = arr[:, 1].copy()
    with np.errstate(invalid='ignore', divide='ignore'):
        log_ids = np.where(ids > 0, np.log(ids), np.nan)
    nan_mask = np.isnan(log_ids)
    if nan_mask.any() and (~nan_mask).any():
        x = arr[:, 0]
        log_ids[nan_mask] = np.interp(x[nan_mask], x[~nan_mask], log_ids[~nan_mask])
    arr[:, 1] = np.where(np.isfinite(log_ids), np.exp(log_ids), 0.0)
    return arr

def run_if_needed(cir_path):
    raw_path = cir_path.replace(".cir", ".raw")
    cir_mtime = os.path.getmtime(cir_path)
    lib_path  = os.path.join(WORK_DIR, "gan_hemt_full.lib")
    lib_mtime = os.path.getmtime(lib_path) if os.path.exists(lib_path) else 0
    raw_mtime = os.path.getmtime(raw_path) if os.path.exists(raw_path) else 0

    if raw_mtime > max(cir_mtime, lib_mtime):
        print(f"[cache] .raw is up to date, skipping LTspice run")
        return raw_path

    print(f"[run] LTspice -b {os.path.basename(cir_path)} ...")
    t0 = time.time()
    r = subprocess.run([LTSPICE, "-b", cir_path], capture_output=True, timeout=120)
    print(f"      done in {time.time()-t0:.1f}s  (rc={r.returncode})")
    return raw_path


def plot_test1():
    """IdVg: LTspice (solid) vs Sentaurus CSV (dashed) for all 10 VDS slices."""
    cir = os.path.join(WORK_DIR, "test1_idvg.cir")
    raw_path = run_if_needed(cir)
    raw = RawRead(raw_path)
    steps = list(raw.get_steps())

    vds_list = [0.1, 0.4, 0.7, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]
    colors   = plt.cm.viridis(np.linspace(0, 1, len(vds_list)))

    fig, (ax_log, ax_lin) = plt.subplots(1, 2, figsize=(14, 5))
    fig.suptitle("Test 1 — IdVg: LTspice vs Sentaurus\n"
                 "solid = LTspice    dashed = smoothed input (what model contains)    dotted = raw Sentaurus",
                 fontsize=11)

    for step, vds, color in zip(steps, vds_list, colors):
        vgs = raw.get_trace("VGS").get_wave(step)
        id_ = raw.get_trace("Ix(x1:d)").get_wave(step)
        path = os.path.join(SENTAURUS_DIR, _VDS_FILES[vds])
        ref_raw    = load_csv(path, smooth=False)   # original Sentaurus
        ref_smooth = load_csv(path, smooth=True)    # what actually went into model

        label = f"VDS={vds}V"

        # Log scale
        ax_log.semilogy(vgs, np.abs(id_), color=color, lw=2, label=label)
        # smoothed ref = what model contains (should overlap exactly with LTspice)
        ax_log.semilogy(ref_smooth[:, 0], np.abs(ref_smooth[:, 1]), "--",
                        color=color, lw=1.5, alpha=0.8)
        # raw ref = true Sentaurus (shows the smoothing gap)
        ax_log.semilogy(ref_raw[:, 0], np.abs(ref_raw[:, 1]), ":",
                        color=color, lw=1, alpha=0.4)

        # Linear scale (smoothing doesn't matter here)
        ax_lin.plot(vgs, np.abs(id_) * 1e3, color=color, lw=2, label=label)
        ax_lin.plot(ref_smooth[:, 0], np.abs(ref_smooth[:, 1]) * 1e3, "--",
                    color=color, lw=1, alpha=0.7)

    for ax, ylabel, title in [
        (ax_log, "ID (A)",  "Log scale — subthreshold + saturation"),
        (ax_lin, "ID (mA)", "Linear scale — ON-state"),
    ]:
        ax.set_xlabel("VGS (V)")
        ax.set_ylabel(ylabel)
        ax.set_title(title)
        ax.legend(fontsize=7, ncol=2)
        ax.grid(True, which="both", alpha=0.3)
        ax.axvline(0, ls=":", color="gray", alpha=0.5)

    plt.tight_layout()


def plot_test2():
    """IdVd: LTspice output curves (no Sentaurus reference — derived from IdVg data)."""
    cir = os.path.join(WORK_DIR, "test2_idvd.cir")
    raw_path = run_if_needed(cir)
    raw = RawRead(raw_path)
    steps = list(raw.get_steps())

    vgs_list = [0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0]
    colors   = plt.cm.plasma(np.linspace(0.2, 0.9, len(vgs_list)))

    # Also overlay Sentaurus IdVg data re-plotted as IdVd reference
    # For each VGS value, read across all VDS slices from Sentaurus
    ref_vds  = sorted(_VDS_FILES.keys())
    ref_idvd = {}   # ref_idvd[vgs] = (vds_arr, id_arr)
    for vgs_target in vgs_list:
        vds_pts, id_pts = [], []
        for vds in ref_vds:
            ref = load_csv(os.path.join(SENTAURUS_DIR, _VDS_FILES[vds]))
            id_at_vgs = np.interp(vgs_target, ref[:, 0], ref[:, 1])
            vds_pts.append(vds)
            id_pts.append(id_at_vgs)
        ref_idvd[vgs_target] = (np.array(vds_pts), np.array(id_pts))

    fig, ax = plt.subplots(figsize=(9, 5))
    fig.suptitle("Test 2 — IdVd output curves\n"
                 "solid = LTspice    circles = Sentaurus cross-section",
                 fontsize=12)

    for step, vgs, color in zip(steps, vgs_list, colors):
        vds = raw.get_trace("VDS").get_wave(step)
        id_ = raw.get_trace("Ix(x1:d)").get_wave(step)

        ax.plot(vds, np.abs(id_) * 1e3, color=color, lw=2, label=f"VGS={vgs}V")

        # Sentaurus reference points (cross-sections from IdVg)
        rv, ri = ref_idvd[vgs]
        ax.plot(rv, ri * 1e3, "o", color=color, ms=5, alpha=0.8)

    ax.set_xlabel("VDS (V)")
    ax.set_ylabel("ID (mA)")
    ax.set_title("solid = LTspice continuous sweep    circles = Sentaurus data points")
    ax.legend(fontsize=8)
    ax.grid(True, alpha=0.3)
    plt.tight_layout()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", type=int, choices=[1, 2], default=1)
    args = ap.parse_args()

    if args.test == 1:
        plot_test1()
    else:
        plot_test2()

    plt.show()


if __name__ == "__main__":
    main()
