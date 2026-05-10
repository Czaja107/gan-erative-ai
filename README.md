# Sentaurus TCAD → LTspice Pipeline

Converts Sentaurus TCAD simulation output into a calibrated LTspice subcircuit,
drops it into a real boost converter circuit, and extracts efficiency.

## Pipeline Overview

```
Sentaurus CSVs  →  sentaurus_to_ltspice_full.py  →  gan_hemt_full.lib
                                                          ↓
boost_original.net  →  patch_circuit.py  →  boost_patched.cir
boost_original.asc  →  patch_schematic.py  →  boost_pgan.asc
                                                          ↓
                        measure_efficiency.py  →  Eff, Vout, Pin, Pout
```

## Quick Start

```bash
# 1. Generate LTspice model from Sentaurus CSVs
python sentaurus_to_ltspice_full.py --idvg-dir 123 --output gan_hemt_full.lib

# 2. Patch the circuit (netlist)
python patch_circuit.py \
  --input boost_original.net \
  --model SCT4018KE --lib gan_hemt_full.lib \
  --subckt pGaN_HEMT --replace-lib sct4018ke_ltspice.lib \
  --fix-libs --add-meas --tstart 9m --tend 10m \
  --out boost_patched.cir

# 3. Run simulation + extract efficiency
python measure_efficiency.py \
  --circuit boost_patched.cir \
  --vin "V(in)" --vout "V(out)" --iin "I(V1)" --iout "I(R3)" \
  --tstart 9m --tend 10m

# 4. (Optional) Patch schematic for visual inspection in LTspice
python patch_schematic.py \
  --input boost_original.asc \
  --old-sym sct4018ke --new-sym pgan_hemt \
  --spiceline "W=1000" --out boost_pgan.asc

# 5. (Optional) Install pGaN_HEMT as native LTspice component
python install_symbol.py
```

## Results (current run)

| Parameter | Value |
|-----------|-------|
| Vin       | 1.5 V |
| Vout      | 4.80 V (target 4.8 V) |
| Iout      | 120 mA (target 120 mA) |
| Efficiency | **79.85 %** |
| Device     | pGaN_HEMT W=1000 |
| fsw        | 250 kHz |

## Scripts

| Script | What it does |
|--------|-------------|
| `sentaurus_to_ltspice_full.py` | Reads Sentaurus CSVs, builds full `.SUBCKT` with 2D drain current table, capacitances, body diode, gate leakage |
| `patch_circuit.py` | Swaps a transistor model in any `.net`/`.cir` netlist (handles both M-element MOSFETs and X-element subcircuits) |
| `patch_schematic.py` | Swaps a symbol in a `.asc` LTspice schematic |
| `measure_efficiency.py` | Runs LTspice in batch mode, parses waveforms, computes Pin/Pout/Eff, plots full timescale + zoomed switching cycles |
| `install_symbol.py` | Copies `pgan_hemt.asy` and `gan_hemt_full.lib` into LTspice's library so the component appears in the picker |
| `plot_comparison.py` | Visual comparison: LTspice model vs raw Sentaurus data vs smoothed data |
| `run_tests.py` | Autonomous test suite — 5 device-level tests (IdVg, IdVd, body diode, transient, Rds,on) |

## Model Details (`gan_hemt_full.lib`)

- **Subcircuit**: `pGaN_HEMT D G S PARAMS: W=1`
- **W parameter**: device width multiplier — scales drain current only (not capacitances)
  - W=1 → raw Sentaurus slice (~1 µm width, µA-scale current)
  - W=1000 → ~1 mm device, suitable for 120 mA load
- **2D current table**: 10 VDS slices (0.1–7 V) × ~160 VGS points each
- **Capacitances**: analytical fallbacks (CGS/CGD/CDS) — replace with `--cgs-csv` etc.
- **Body diode**: IS=1nA, N=2, RS=50mΩ
- **Linear extrapolation**: ID → 0 as VDS → 0 (prevents clamp artifact at turn-on)

## Sentaurus Data (`123/`)

10 IdVg CSV files, one per VDS bias point:

| File | VDS |
|------|-----|
| `10nm_idvg_0.1.csv` | 0.1 V |
| `10nm_idvg_0.4.csv` | 0.4 V |
| ... | ... |
| `10nm_idvg_7.csv` | 7.0 V |

Format: 2-column CSV with header row — `VGS (V), ID (A)`.

## Autolab (closed-loop automation)

See `autolab/` — orchestrator that:
1. Launches Sentaurus on MIT remote (eecscad01.mit.edu via plink)
2. Pulls CSVs back, runs this pipeline
3. Passes results to autoresearch software
4. Receives new TCAD parameters, loops

## LTspice Path

```
C:\Users\ivank\AppData\Local\Programs\ADI\LTspice\LTspice.exe
```
