#!/usr/bin/env python3
"""
patch_schematic.py
Swap a symbol in an LTspice .asc schematic file.

Usage:
  python patch_schematic.py --input circuit.asc --old-sym sct4018ke --new-sym pgan_hemt
                            --spiceline "W=1000" --out circuit_patched.asc
"""
import sys
sys.stdout.reconfigure(encoding='utf-8')
import os, re, argparse

def patch_asc(text, old_sym, new_sym, spiceline=None):
    lines  = text.splitlines(keepends=True)
    out    = []
    i      = 0
    swaps  = 0

    while i < len(lines):
        line = lines[i]
        # Match: SYMBOL <old_sym> <x> <y> <orientation>
        if re.match(rf'^\s*SYMBOL\s+{re.escape(old_sym)}\b', line, re.IGNORECASE):
            # Replace symbol name
            new_line = re.sub(re.escape(old_sym), new_sym, line, count=1, flags=re.IGNORECASE)
            out.append(new_line)
            i += 1
            swaps += 1

            # Copy WINDOW / SYMATTR block that follows
            while i < len(lines):
                l = lines[i]
                if re.match(r'^\s*(WINDOW|SYMATTR)\b', l):
                    # Drop old ModelFile reference (our .asy handles it)
                    if re.match(r'^\s*SYMATTR\s+ModelFile\b', l, re.IGNORECASE):
                        i += 1
                        continue
                    out.append(l)
                    i += 1
                else:
                    break

            # Inject SpiceLine for W parameter if requested
            if spiceline:
                out.append(f'SYMATTR SpiceLine {spiceline}\n')
        else:
            out.append(line)
            i += 1

    return ''.join(out), swaps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input',     required=True, help='Source .asc file')
    ap.add_argument('--old-sym',   required=True, help='Symbol name to replace (e.g. sct4018ke)')
    ap.add_argument('--new-sym',   required=True, help='Replacement symbol name (e.g. pgan_hemt)')
    ap.add_argument('--spiceline', default='',    help='SpiceLine params to inject (e.g. "W=1000")')
    ap.add_argument('--out',       default='',    help='Output .asc (default: <input>_patched.asc)')
    args = ap.parse_args()

    src = os.path.abspath(args.input)
    if not os.path.exists(src):
        sys.exit(f'ERROR: not found: {src}')

    dst = args.out or os.path.splitext(src)[0] + '_patched.asc'

    with open(src, encoding='utf-8', errors='replace') as f:
        text = f.read()

    patched, swaps = patch_asc(text, args.old_sym, args.new_sym,
                                spiceline=args.spiceline or None)

    if swaps == 0:
        print(f'WARN: symbol "{args.old_sym}" not found in {src}')
    else:
        print(f'Replaced {swaps} instance(s) of "{args.old_sym}" -> "{args.new_sym}"')

    with open(dst, 'w', encoding='utf-8') as f:
        f.write(patched)

    print(f'Written: {dst}')
    print(f'Open in LTspice: LTspice.exe "{dst}"')


if __name__ == '__main__':
    main()
