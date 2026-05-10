#!/usr/bin/env python3
"""
measure_efficiency.py
Run a patched circuit, extract Pin/Pout/Efficiency, plot waveforms.

Usage:
  python measure_efficiency.py --circuit "path/to/circuit_patched.cir"
  python measure_efficiency.py --circuit circuit.cir --vin VIN --vout VOUT --iin "I(V1)" --iout "I(RLOAD)" --tstart 60u --tend 80u
"""
import sys
sys.stdout.reconfigure(encoding="utf-8")

import argparse
import os
import re
import subprocess
import time

import numpy as np
import matplotlib
matplotlib.use("TkAgg")
import matplotlib.pyplot as plt
from PyLTSpice import RawRead

LTSPICE = r"C:\Program Files\ADI\LTspice\LTspice.exe"


# ── Run LTspice ───────────────────────────────────────────────────────────────
def run(cir_path, timeout=180):
    raw = cir_path.replace(".cir", ".raw")
    cir_mtime = os.path.getmtime(cir_path)
    raw_mtime = os.path.getmtime(raw) if os.path.exists(raw) else 0
    if raw_mtime > cir_mtime:
        print("[cache] .raw up to date")
        return raw
    print(f"[LTspice] Running {os.path.basename(cir_path)} ...")
    t0 = time.time()
    r = subprocess.run([LTSPICE, "-b", cir_path], capture_output=True, timeout=timeout)
    print(f"         done in {time.time()-t0:.1f}s  rc={r.returncode}")
    if r.returncode != 0:
        _dump_log(cir_path)
        sys.exit("LTspice failed")
    return raw


def _dump_log(cir_path):
    log = cir_path.replace(".cir", ".log")
    if os.path.exists(log):
        try:
            txt = open(log, encoding="utf-16-le", errors="replace").read()
        except Exception:
            txt = open(log, errors="replace").read()
        print(txt[-800:])


# ── Parse .meas results from log ─────────────────────────────────────────────
def parse_meas(log_path):
    """Extract .meas scalar results from LTspice log file."""
    results = {}
    if not os.path.exists(log_path):
        return results
    try:
        txt = open(log_path, encoding="utf-16-le", errors="replace").read()
    except Exception:
        txt = open(log_path, errors="replace").read()

    # LTspice log format: "pin: AVG(...)=0.0354 FROM ..."
    # Also handles plain "name=value" format
    for m in re.finditer(r'^(\w+):\s+\S+.*?=([\-\+\d\.eE]+)', txt, re.MULTILINE):
        try:
            results[m.group(1).lower()] = float(m.group(2))
        except ValueError:
            pass
    # Also match PARAM results: "eff: 100*Pout/Pin=48.66"
    for m in re.finditer(r'^(\w+):\s+[\w\*\./\+\-]+=([\-\+\d\.eE]+)', txt, re.MULTILINE):
        try:
            results[m.group(1).lower()] = float(m.group(2))
        except ValueError:
            pass
    return results


# ── Efficiency from waveforms ─────────────────────────────────────────────────
def parse_si(s):
    """Parse time string like '60u', '40n', '1m' → float seconds."""
    mul = {'f': 1e-15, 'p': 1e-12, 'n': 1e-9, 'u': 1e-6,
           'm': 1e-3, 'k': 1e3, 'M': 1e6, 'G': 1e9}
    s = s.strip()
    if s[-1] in mul:
        return float(s[:-1]) * mul[s[-1]]
    return float(s)


def _trapz(y, x):
    return float(np.sum((y[1:] + y[:-1]) * np.diff(x) / 2))


def avg_power(t, v, i, t0, t1):
    """Average power V*I over [t0, t1]."""
    mask = (t >= t0) & (t <= t1)
    if mask.sum() < 10:
        return None
    tm, vm, im = t[mask], v[mask], i[mask]
    return _trapz(vm * im, tm) / (tm[-1] - tm[0])


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--circuit", required=True, help="Patched .cir file")
    ap.add_argument("--vin",    default="V(vin)",   help="Input voltage trace name")
    ap.add_argument("--vout",   default="V(vout)",  help="Output voltage trace name")
    ap.add_argument("--iin",    default="I(V1)",    help="Input current trace (from supply)")
    ap.add_argument("--iout",   default="I(RLOAD)", help="Output current trace (into load)")
    ap.add_argument("--tstart", default="60u",      help="Steady-state window start")
    ap.add_argument("--tend",   default="80u",      help="Steady-state window end")
    args = ap.parse_args()

    cir  = os.path.abspath(args.circuit)
    raw_path = run(cir)
    log_path = cir.replace(".cir", ".log")

    t_start = parse_si(args.tstart)
    t_end   = parse_si(args.tend)

    # Load waveforms
    raw = RawRead(raw_path)
    names = [n.lower() for n in raw.get_trace_names()]
    print(f"[traces] {raw.get_trace_names()}")

    def get(name):
        for n in raw.get_trace_names():
            if n.lower() == name.lower():
                return np.array(raw.get_trace(n).get_wave(0), dtype=float)
        return None

    t    = get("time")
    vin  = get(args.vin)
    vout = get(args.vout)
    iin  = get(args.iin)
    iout = get(args.iout)
    id_  = get("Ix(x1:d)")    # drain current of our model
    # Gate voltage: prefer actual gate node, fall back to switching node
    vg_gate = get("V(u2_g)") if get("V(u2_g)") is not None else get("V(gate)")
    vsw  = get("V(n001)")     # switching node (drain of boost switch)
    il   = get("I(L1)")       # inductor current
    vg   = vg_gate if vg_gate is not None else vsw

    if t is None:
        sys.exit("ERROR: no time axis found in .raw")

    # ── Efficiency calculation ────────────────────────────────────────────────
    print("\n" + "=" * 50)
    print("  EFFICIENCY REPORT")
    print("=" * 50)

    # From .meas log (most accurate — LTspice computed it)
    meas = parse_meas(log_path)
    if "pin" in meas and "pout" in meas:
        pin_meas  = meas["pin"]
        pout_meas = meas["pout"]
        eff_meas  = meas.get("eff", 100 * pout_meas / pin_meas if pin_meas else 0)
        print(f"  [.meas]  Pin  = {pin_meas:.4f} W")
        print(f"  [.meas]  Pout = {pout_meas:.4f} W")
        print(f"  [.meas]  Eff  = {eff_meas:.2f} %")
    else:
        print("  [.meas]  No .meas results found in log")

    # From waveforms (independent cross-check)
    if vin is not None and iin is not None:
        pin_wave = avg_power(t, vin, -iin, t_start, t_end)  # -iin: current flows out of V1
        if pin_wave is not None:
            print(f"\n  [wave]   Pin  = {pin_wave:.4f} W")
    else:
        pin_wave = None
        print("\n  [wave]   Input traces not found")

    if vout is not None and iout is not None:
        pout_wave = avg_power(t, vout, iout, t_start, t_end)
        if pout_wave is not None:
            print(f"  [wave]   Pout = {pout_wave:.4f} W")
            if pin_wave and pin_wave > 0:
                eff_wave = 100 * pout_wave / pin_wave
                print(f"  [wave]   Eff  = {eff_wave:.2f} %")
    else:
        pout_wave = None
        print("  [wave]   Output traces not found")

    # Steady-state averages
    for label, arr, unit, scale in [
        ("Vin avg",  vin,  "V",  1),
        ("Vout avg", vout, "V",  1),
        ("Iin avg",  iin,  "mA", 1e3),
        ("Iout avg", iout, "mA", 1e3),
    ]:
        if arr is not None:
            mask = (t >= t_start) & (t <= t_end)
            val = float(np.mean(np.abs(arr[mask]))) * scale if mask.any() else 0
            print(f"  {label:10s} = {val:.3f} {unit}")

    print("=" * 50)

    # ── Figure 1: Full timescale overview ────────────────────────────────────
    t_us = t * 1e6
    eff_str = f"  —  Eff = {meas['eff']:.1f}%" if "eff" in meas else ""
    title = f"Boost converter — pGaN_HEMT (Sentaurus TCAD){eff_str}"

    fig1, axes = plt.subplots(3, 1, figsize=(13, 9), sharex=True)
    fig1.suptitle(title, fontsize=12)

    # Gate voltage
    if vg_gate is not None:
        axes[0].plot(t_us, vg_gate, color="orange", lw=0.6)
        axes[0].set_ylabel("Vgate (V)")
    elif vsw is not None:
        axes[0].plot(t_us, vsw, color="orange", lw=0.6)
        axes[0].set_ylabel("Vsw / N001 (V)")
    axes[0].set_title("Gate drive (switching)")
    axes[0].grid(True, alpha=0.3)

    # Switching node + inductor current
    ax0b = axes[1].twinx()
    if vsw is not None:
        axes[1].plot(t_us, vsw, color="purple", lw=0.6, label="Vsw")
        axes[1].set_ylabel("Vsw (V)", color="purple")
    if il is not None:
        ax0b.plot(t_us, il * 1e3, color="steelblue", lw=0.6, alpha=0.8, label="IL")
        ax0b.set_ylabel("IL (mA)", color="steelblue")
    axes[1].set_title("Switching node & inductor current")
    axes[1].grid(True, alpha=0.3)

    # Output voltage
    ax2b = axes[2].twinx()
    if vout is not None:
        axes[2].plot(t_us, vout, color="green", lw=0.8, label="Vout")
        axes[2].set_ylabel("Vout (V)", color="green")
    if iout is not None:
        ax2b.plot(t_us, np.abs(iout) * 1e3, color="limegreen", lw=0.6, alpha=0.7)
        ax2b.set_ylabel("Iout (mA)", color="limegreen")
    axes[2].axvspan(t_start * 1e6, t_end * 1e6, alpha=0.12, color="green")
    axes[2].set_title("Output voltage & current")
    axes[2].set_xlabel("Time (µs)")
    axes[2].grid(True, alpha=0.3)

    plt.tight_layout()

    # ── Figure 2: Zoomed — last 10 switching cycles ───────────────────────────
    # 250kHz → T=4µs → 10 cycles = 40µs; zoom into last 40µs of sim
    t_end_us = t_us[-1]
    zoom_span = 40.0   # µs  (10 cycles at 250 kHz)
    z0, z1 = t_end_us - zoom_span, t_end_us
    zm = (t_us >= z0) & (t_us <= z1)

    n_zoom = sum(x is not None for x in [vg_gate, vsw, il, vout])
    if n_zoom > 0 and zm.sum() > 10:
        fig2, zaxes = plt.subplots(n_zoom, 1, figsize=(13, 3 * n_zoom), sharex=True)
        if n_zoom == 1:
            zaxes = [zaxes]
        fig2.suptitle(f"ZOOM — steady-state switching  ({z0:.0f}–{z1:.0f} µs)", fontsize=12)

        zi = 0
        if vg_gate is not None:
            zaxes[zi].plot(t_us[zm], vg_gate[zm], color="orange", lw=1.0)
            zaxes[zi].set_ylabel("Vgate (V)")
            zaxes[zi].set_title("Gate voltage  (should switch 0 ↔ Vg_H)")
            zaxes[zi].grid(True, alpha=0.3)
            zi += 1

        if vsw is not None:
            zaxes[zi].plot(t_us[zm], vsw[zm], color="purple", lw=1.0)
            zaxes[zi].set_ylabel("Vsw (V)")
            zaxes[zi].set_title("Switching node  (0 V when ON,  Vout when OFF)")
            zaxes[zi].grid(True, alpha=0.3)
            zi += 1

        if il is not None:
            zaxes[zi].plot(t_us[zm], il[zm] * 1e3, color="steelblue", lw=1.0)
            zaxes[zi].set_ylabel("IL (mA)")
            zaxes[zi].set_title("Inductor current  (triangular ripple = real switching)")
            zaxes[zi].grid(True, alpha=0.3)
            zi += 1

        if vout is not None:
            zaxes[zi].plot(t_us[zm], vout[zm], color="green", lw=1.0)
            zaxes[zi].set_ylabel("Vout (V)")
            zaxes[zi].set_title("Output voltage ripple")
            zaxes[zi].set_xlabel("Time (µs)")
            zaxes[zi].grid(True, alpha=0.3)

        plt.tight_layout()

    plt.show()


if __name__ == "__main__":
    main()
