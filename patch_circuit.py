#!/usr/bin/env python3
"""
patch_circuit.py
Replace a placeholder transistor model with our Sentaurus-based subcircuit.

Works on:
  .asc  — LTspice schematic (auto-exports netlist first via LTspice -netlist)
  .net  — LTspice exported netlist
  .cir  — plain SPICE netlist

Handles two cases:
  M-element MOSFET:  M<name> D G S B <model> → X<name> D G S <subckt>
                     Removes .model line, adds .lib
  X-element subckt:  X<name> node... <model> [;comment] → replaces model name only
                     Replaces .lib <old-lib> with .lib <new-lib>

Usage:
  # M-element (MOSFET placeholder):
  python patch_circuit.py --input circuit.cir --model pGaN_HEMT --lib gan_hemt_full.lib

  # X-element (subcircuit placeholder like boost converter):
  python patch_circuit.py --input boost.net --model SCT4018KE --lib gan_hemt_full.lib \\
                          --replace-lib sct4018ke_ltspice.lib --subckt pGaN_HEMT

  # Also fix relative .lib paths (so patched .cir runs from any dir):
  python patch_circuit.py --input boost.net --model SCT4018KE --lib gan_hemt_full.lib \\
                          --replace-lib sct4018ke_ltspice.lib --subckt pGaN_HEMT --fix-libs
"""
import sys
sys.stdout.reconfigure(encoding="utf-8")

import argparse
import os
import re
import subprocess

LTSPICE = r"C:\Program Files\ADI\LTspice\LTspice.exe"


def export_netlist(asc_path):
    net_path = asc_path.replace(".asc", ".net")
    result = subprocess.run([LTSPICE, "-netlist", asc_path],
                            capture_output=True, timeout=30)
    if not os.path.exists(net_path):
        sys.exit(f"ERROR: LTspice netlist export failed (rc={result.returncode})\n"
                 f"Expected: {net_path}")
    print(f"[netlist] Exported: {net_path}")
    return net_path


def patch(lines, model_name, subckt_name, lib_path,
          replace_lib=None, fix_libs=False, circuit_dir=None):
    """
    Process lines of a SPICE netlist.
    Returns (patched_lines, report_dict).

    replace_lib: basename of the .lib file to swap out (X-element mode)
    fix_libs:    make all other relative .lib paths absolute
    circuit_dir: directory of the original circuit (for fixing relative paths)
    """
    report = {"replaced": [], "removed": [], "lib_added": False, "libs_fixed": []}
    out = []

    # ── Pattern 1: M-element MOSFET (4 nodes: D G S B) ──────────────────────
    m_pat = re.compile(
        r'^(M\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+\S+\s+' + re.escape(model_name) + r'\b(.*)',
        re.IGNORECASE
    )
    model_dot_pat = re.compile(
        r'^\s*\.model\s+' + re.escape(model_name) + r'\s+(?:NMOS|PMOS|NPN|PNP)\b.*',
        re.IGNORECASE
    )

    # ── Pattern 2: X-element subcircuit  (X§NAME or XNAME) ──────────────────
    # Matches:  X[§]<inst> <nodes...> <subckt_name> [;comment]
    # The subckt_name is the last word before optional ;
    x_pat = re.compile(
        r'^(X(?:§\S+|\S+))\s+((?:\S+\s+)*?)' + re.escape(model_name) + r'(\s*(?:;.*)?)$',
        re.IGNORECASE
    )

    # ── Pattern 3: .lib line replacement ─────────────────────────────────────
    # Matches .lib [flags] <filename>  where basename matches replace_lib
    def is_target_lib(line):
        if replace_lib is None:
            return False
        # .lib [SS|other_flag] <path>
        m = re.match(r'^\s*\.lib\s+(?:\S+\s+)?(\S+)\s*$', line, re.IGNORECASE)
        if not m:
            return False
        return os.path.basename(m.group(1)).lower() == replace_lib.lower()

    lib_inserted = not (replace_lib is None)  # for M-mode, we insert at .model removal
    if replace_lib is None:
        lib_inserted = False  # M-mode: insert when .model line is found

    for line in lines:
        stripped = line.rstrip()

        # ── M-mode: remove .model line, insert .lib ──────────────────────────
        if model_dot_pat.match(line):
            if not lib_inserted:
                out.append(f".lib {lib_path}\n")
                lib_inserted = True
                report["lib_added"] = True
            report["removed"].append(stripped)
            continue

        # ── M-mode: replace M element ─────────────────────────────────────────
        mm = m_pat.match(line)
        if mm:
            inst, drain, gate, source, rest = mm.groups()
            x_name = "X" + inst[1:]
            new_line = f"{x_name} {drain} {gate} {source} {subckt_name}{rest}\n"
            out.append(new_line)
            report["replaced"].append((stripped, new_line.rstrip()))
            continue

        # ── X-mode: replace X element subckt name ────────────────────────────
        xm = x_pat.match(line)
        if xm:
            inst, nodes, tail = xm.groups()
            new_line = f"{inst} {nodes}{subckt_name}{tail}\n"
            out.append(new_line)
            report["replaced"].append((stripped, new_line.rstrip()))
            continue

        # ── X-mode: swap .lib for old transistor lib ──────────────────────────
        if is_target_lib(line):
            out.append(f".lib {lib_path}\n")
            report["lib_added"] = True
            report["removed"].append(stripped)
            continue

        # ── Fix other relative .lib paths ─────────────────────────────────────
        if fix_libs and circuit_dir:
            lib_m = re.match(r'^(\s*\.lib)\s+(.+?)\s*$', line, re.IGNORECASE)
            if lib_m:
                prefix, rest = lib_m.groups()
                # Treat entire rest as filename if it exists as-is (handles spaces in names)
                # e.g.  "SS PWM-1H.lib"  is a single filename with a space
                if not os.path.isabs(rest) and os.path.exists(os.path.join(circuit_dir, rest)):
                    abs_fname = os.path.normpath(os.path.join(circuit_dir, rest))
                    new_line = f"{prefix} {abs_fname}\n"
                    out.append(new_line)
                    report["libs_fixed"].append((stripped, new_line.rstrip()))
                    continue
                # Fallback: single token with no spaces
                parts = rest.split()
                if len(parts) == 1 and not os.path.isabs(parts[0]):
                    abs_fname = os.path.normpath(os.path.join(circuit_dir, parts[0]))
                    new_line = f"{prefix} {abs_fname}\n"
                    out.append(new_line)
                    report["libs_fixed"].append((stripped, new_line.rstrip()))
                    continue

        out.append(line)

    return out, report


def inject_meas(lines, tstart, tend):
    """Insert .meas AVG commands before .backanno/.end if not already present."""
    has_meas = any(re.match(r'^\s*\.meas\b', l, re.IGNORECASE) for l in lines)
    if has_meas:
        return lines, False

    meas_block = [
        f".meas tran Pin  AVG -I(V1)*V(IN)  FROM {tstart} TO {tend}\n",
        f".meas tran Pout AVG V(OUT)*I(R3)  FROM {tstart} TO {tend}\n",
        f".meas tran Eff  PARAM 100*Pout/Pin\n",
    ]

    out = []
    inserted = False
    for line in lines:
        if not inserted and re.match(r'^\s*\.(backanno|end)\b', line, re.IGNORECASE):
            out.extend(meas_block)
            inserted = True
        out.append(line)
    if not inserted:
        out.extend(meas_block)
    return out, True


def main():
    ap = argparse.ArgumentParser(
        description="Swap placeholder transistor for Sentaurus subcircuit")
    ap.add_argument("--input",       required=True, metavar="FILE",
                    help=".asc, .net, or .cir circuit file")
    ap.add_argument("--model",       required=True, metavar="NAME",
                    help="Model/subckt name to replace (e.g. SCT4018KE)")
    ap.add_argument("--lib",         required=True, metavar="FILE",
                    help="Path to the generated .lib file (e.g. gan_hemt_full.lib)")
    ap.add_argument("--subckt",      metavar="NAME",
                    help="Subcircuit name in the .lib (default: same as --model)")
    ap.add_argument("--replace-lib", metavar="FILE",
                    help="Basename of old .lib to swap out (X-element mode)")
    ap.add_argument("--fix-libs",    action="store_true",
                    help="Make all relative .lib paths absolute in output")
    ap.add_argument("--add-meas",    action="store_true",
                    help="Inject .meas efficiency commands if none exist")
    ap.add_argument("--tstart",      default="9m",
                    help="Start of .meas window (default: 9m)")
    ap.add_argument("--tend",        default="10m",
                    help="End of .meas window (default: 10m)")
    ap.add_argument("--out",         metavar="FILE",
                    help="Output .cir file (default: <input>_patched.cir)")
    args = ap.parse_args()

    input_path  = os.path.abspath(args.input)
    lib_path    = os.path.abspath(args.lib)
    model_name  = args.model
    subckt_name = args.subckt or model_name

    if not os.path.exists(input_path):
        sys.exit(f"ERROR: input file not found: {input_path}")
    if not os.path.exists(lib_path):
        sys.exit(f"ERROR: lib file not found: {lib_path}")

    if input_path.lower().endswith(".asc"):
        input_path = export_netlist(input_path)

    circuit_dir = os.path.dirname(input_path)

    if args.out:
        out_path = os.path.abspath(args.out)
    else:
        base = os.path.splitext(input_path)[0]
        out_path = base + "_patched.cir"

    with open(input_path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()

    patched, report = patch(
        lines, model_name, subckt_name, lib_path,
        replace_lib=args.replace_lib,
        fix_libs=args.fix_libs,
        circuit_dir=circuit_dir,
    )

    if args.add_meas:
        patched, injected = inject_meas(patched, args.tstart, args.tend)
        if injected:
            print("[meas] Injected .meas efficiency commands")

    with open(out_path, "w", encoding="utf-8") as f:
        f.writelines(patched)

    # ── Report ────────────────────────────────────────────────────────────────
    print(f"\n[patch_circuit] Input:  {input_path}")
    print(f"[patch_circuit] Output: {out_path}")

    if report["replaced"]:
        print(f"\nSubstitutions ({len(report['replaced'])}):")
        for old, new in report["replaced"]:
            print(f"  - {old}")
            print(f"  + {new}")
    else:
        print(f"\nWARN: No instance of '{model_name}' found in netlist.")

    if report["removed"]:
        print(f"\nRemoved:")
        for r in report["removed"]:
            print(f"  x {r}")

    if report["lib_added"]:
        print(f"\nAdded:  .lib {lib_path}")
    else:
        print(f"\nWARN: .lib not added — check --replace-lib or .model line.")

    if report["libs_fixed"]:
        print(f"\nFixed {len(report['libs_fixed'])} relative .lib path(s):")
        for old, new in report["libs_fixed"]:
            print(f"  ~ {new}")

    print(f"\nDone. Run in LTspice:\n  LTspice.exe -b \"{out_path}\"")
    print(f"Or measure efficiency:\n  python measure_efficiency.py --circuit \"{out_path}\" "
          f"--vin V(IN) --vout V(OUT) --iin \"I(V1)\" --iout \"I(R3)\" "
          f"--tstart {args.tstart} --tend {args.tend}")


if __name__ == "__main__":
    main()
