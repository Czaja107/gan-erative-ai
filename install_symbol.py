#!/usr/bin/env python3
"""
install_symbol.py
Install pGaN_HEMT as a native LTspice component.

After running this:
  - Open LTspice schematic editor
  - Press 'P' to place component
  - Search for "pgan_hemt"
  - Drag onto schematic, set W parameter for device width
"""
import sys, os, shutil

LTSPICE_LIB = os.path.expandvars(r"%LOCALAPPDATA%\LTspice\lib")
SYM_DIR     = os.path.join(LTSPICE_LIB, "sym")
SUB_DIR     = os.path.join(LTSPICE_LIB, "sub")

HERE = os.path.dirname(os.path.abspath(__file__))

FILES = {
    os.path.join(HERE, "pgan_hemt.asy"):      os.path.join(SYM_DIR, "pgan_hemt.asy"),
    os.path.join(HERE, "gan_hemt_full.lib"):  os.path.join(SUB_DIR, "pgan_hemt.lib"),
}

def main():
    for src, dst in FILES.items():
        if not os.path.exists(src):
            sys.exit(f"ERROR: source not found: {src}")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        print(f"  {os.path.basename(src):25s}  ->  {dst}")

    print("\nDone. Restart LTspice, press P, search 'pgan_hemt'.")

if __name__ == "__main__":
    main()
