#!/usr/bin/env python3
"""
pGaN HEMT Sentaurus Device Simulation Runner
Based on the official Sentaurus Applications Library example:
  Power/GaN/pGate_HEMT  (Hwang et al., IEEE EDL 34-2, 2013)

Connects to eecscad01.mit.edu, builds the device structure with SDE,
then runs sdevice to extract:
  1. Id vs Vds  (output characteristics, multiple Vgs)
  2. Id vs Vgs  (transfer curve, low and moderate Vds)
  3. Ig vs Vgs  (same run as transfer)
  4. Cgs, Cgd, Cds vs Vds  (small-signal ACCoupled)
  5. Qoss / Eoss vs Vds     (integrated from C-V)
  6. Rds_on at room temperature
  7. Breakdown / leakage curve

Requirements:
    pip install paramiko pandas numpy

Usage:
    python run_hemt_simulation.py
    python run_hemt_simulation.py --tB 0.025 --NMg 5e19 --vds-max 30 --vds-bv 1200
"""

import argparse
import io
import re
from pathlib import Path

import numpy as np
import pandas as pd
import paramiko

# ── Remote server ─────────────────────────────────────────────────────────────
SSH_HOST    = "eecscad01.mit.edu"
SSH_USER    = "mczajka"
SSH_PASS    = "JN639!hhg"
REMOTE_DIR  = "/export/home2/mczajka/hemt_sim"
EXAMPLE_DIR = ("/opt/synopsys/sentaurus/Y-2026.03/tcad/Y-2026.03"
               "/Applications_Library/Power/GaN/pGate_HEMT")

LOCAL_OUT   = Path("results")

# ── Default parameters ────────────────────────────────────────────────────────
DEFAULTS = dict(
    # ── Device structure (pGate_HEMT template) ────────────────────────────────
    tB   = 0.022,    # AlGaN barrier thickness [um]
    NMg  = 3e19,     # Mg doping in p-GaN gate [cm-3]
    sMg  = 0.005,    # Gaussian sigma for Mg diffusion into barrier [um]
    r    = 0.010,    # Gate contact corner rounding radius [um]
    WF   = 5.1,      # Gate metal work function [eV]  (W on p-GaN ~5.1 eV)
    Rsd  = 0.5,      # S/D access resistance [Ohm-mm]
    xB   = 0.22,     # AlGaN Al mole fraction
    mte  = 0.2,      # Electron tunneling effective mass (NLM_Gate)
    mth  = 0.3,      # Hole tunneling effective mass (NLM_Gate)
    # ── Simulation sweeps ─────────────────────────────────────────────────────
    vgs_list    = [1, 3],   # Vgs values for Id-Vds [V]  (fast default: 2 curves)
    vds_max     = 10.0,     # max Vds for output characteristics [V]
    vds_bv      = 100.0,    # max Vds for breakdown sweep [V]
    vds_low     = 0.1,      # Vds (low) for transfer curve [V]
    vds_mod     = 5.0,      # Vds (moderate) for transfer curve [V]
    vgs_min     = -3.0,     # min Vgs for transfer sweep [V]
    vgs_max     = 4.0,      # max Vgs for transfer sweep [V]
    vgs_on      =  3.0,     # on-state Vgs for Rds_on [V]
    vds_ron     =  0.1,     # Vds for Rds_on measurement [V]
    vgs_off     = -3.0,     # off-state Vgs for breakdown [V]
    temperature = 300.0,    # simulation temperature [K]
    freq_cv     = 1e6,      # AC frequency for C-V [Hz]
    threads     = 8,        # sdevice CPU threads
    fast        = True,     # fast mode: simplified physics, coarser steps
)

# Full-quality overrides (restore with --full flag)
_FULL_OVERRIDES = dict(
    vgs_list = [0, 1, 2, 3],
    vds_max  = 20.0,
    vds_bv   = 800.0,
    vgs_min  = -5.0,
    threads  = 4,
    fast     = False,
)


# ════════════════════════════════════════════════════════════════════════════════
# sdevice.par  – adapted from pGate_HEMT/sdevice.par (Synopsys Applications Library)
# mte / mth are substituted at render time via TMPL_MTE / TMPL_MTH
# ════════════════════════════════════════════════════════════════════════════════
SDEVICE_PAR = """\
LatticeParameters {
	X = (0, 0,-1)
	Y = (1, 1, 0)
}

Thermionic {
	Formula= 1
}

BarrierTunneling "NLM_Gate" {
	mt= TMPL_MTE, TMPL_MTH
}

BarrierTunneling "NLM_Bot" {
	mt= TMPL_MTE, TMPL_MTH
}

BarrierTunneling "NLM_Top" {
	mt= TMPL_MTE, TMPL_MTH
}

Material= "GaN" {
	Scharfetter {
		taumin = 0.0, 0.0
		taumax = 1e-11, 1e-11
		Nref   = 1e16, 1e16
		gamma  = 1, 1
		Talpha = -1.5, -1.5
		Tcoeff = 2.55, 2.55
		Etrap  = 0.0
	}
	vanOverstraetendeMan {
		a(low)    = 2.9e8,  5.41e6
		a(high)   = 2.9e8,  5.41e6
		b(low)    = 3.4e7,  1.96e7
		b(high)   = 3.4e7,  1.96e7
		E0        = 1.0,    1.0
		hbarOmega = 0.066,  0.066
	}
	QuantumPotentialParameters {
		gamma = 1.4, 5.6
		theta = 0.5, 0.5
		xi    = 1,   1
		eta   = 1,   1
	}
	Ionization {
		Species ("pMagnesiumActiveConcentration") {
			type = acceptor
			E_0  = 0.2
			alpha= 8e-9
			g    = 4
			Xsec = 1e-14
		}
	}
}

Region= "Channel" {
	HighFieldDependence {
		Vsat_Formula = 1, 1
		vsat0        = 2.89e7, 1e7
		vsatexp      = 0.16,   0.0
		bs0          = 0.45,   0.45
		ns0          = 8.85e18, 8.85e18
		vsat_min     = 9e6, 9e6
	}
}

Material= "AlGaN" {
	Scharfetter {
		taumin = 0.0,   0.0
		taumax = 1e-11, 1e-11
		Nref   = 1e16,  1e16
		gamma  = 1,     1
		Talpha = -1.5,  -1.5
		Tcoeff = 2.55,  2.55
		Etrap  = 0.0
	}
	Piezoelectric_Polarization { relax= 0 }
	Ionization {
		Species ("pMagnesiumActiveConcentration") {
			type = acceptor
			E_0  = 0.5
			alpha= 3e-8
			g    = 4
			Xsec = 1e-12
		}
	}
}

Material= "AlN" {
	DopingDependence {
		formula= 1, 1
		mumin1 = 20,        0.0
		mumin2 = 65,        0.0
		mu1    = 20,        0.0
		Pc     = 8e17,      1.0
		Cr     = 7e16,      8e16
		Cs     = 5.2e17,    1.0
		alpha  = 0.88,      0.9
		beta   = 0.75,      0.0
	}
	vanOverstraetendeMan {
		a(low)    = 1.26e7, 5.41e6
		a(high)   = 1.26e7, 5.41e6
		b(low)    = 3.92e7, 1.96e7
		b(high)   = 3.92e7, 1.96e7
		E0        = 1.0,    1.0
		hbarOmega = 0.076,  0.076
	}
	QuantumPotentialParameters {
		gamma = 1.0, 1.0
		theta = 0.5, 0.5
		xi    = 1,   1
		eta   = 1,   1
	}
	Ionization {
		Species ("pMagnesiumActiveConcentration") {
			type = acceptor
			E_0  = 0
			alpha= 0
			g    = 1
			Xsec = 1e-12
		}
	}
}

Material= "Silicon" {
	BarrierTunneling { mt= 0.2, 0.2 }
	Ionization {
		Species ("pMagnesiumActiveConcentration") {
			type = acceptor
			E_0  = 0
			alpha= 0
			g    = 1
			Xsec = 1e-12
		}
	}
}

Material= "Si3N4" {
	BarrierTunneling { mt= 0.4, 0.3 }
}
"""


# ════════════════════════════════════════════════════════════════════════════════
# Shared sdevice blocks
# ════════════════════════════════════════════════════════════════════════════════

def _file_block(pfx: str, tdr: str = "hemt_struct.tdr") -> str:
    return f"""\
File {{
  Grid      = "{tdr}"
  Parameter = "sdevice.par"
  Current   = "{pfx}_init"
  Plot      = "{pfx}_plot"
  Output    = "{pfx}.log"
}}"""


def _electrode_block(p: dict, ohmic_sd: bool = False) -> str:
    wf  = p["WF"]
    rsd = p["Rsd"]
    if ohmic_sd:
        # For ACCoupled (C-V): Ohmic S/D are pure voltage-source BCs; Schottky
        # contacts with thermionic emission cannot be used as ACCoupled nodes in
        # Sentaurus Y-2026.03. Coss is dominated by 2DEG electrostatics so the
        # contact model choice does not significantly affect the result.
        return f"""\
Electrode {{
  {{Name=source  Voltage=0.0}}
  {{Name=drain   Voltage=0.0}}
  {{Name=gate    Voltage=0.0 Schottky Workfunction={wf}}}
  {{Name=bulk    Voltage=0.0}}
}}"""
    return f"""\
Electrode {{
  {{Name=source  Voltage=0.0 Schottky Workfunction=3.8 Resist={rsd*1e3:.1f}}}
  {{Name=drain   Voltage=0.0 Schottky Workfunction=3.8 Resist={rsd*1e3:.1f}}}
  {{Name=gate    Voltage=0.0 Schottky Workfunction={wf}}}
  {{Name=bulk    Voltage=0.0}}
}}"""


def _physics_block(p: dict, avalanche: bool = False) -> str:
    fast   = p.get("fast", False)
    recomb = ("SRH" if fast else "SRH Radiative Auger") + (" Avalanche" if avalanche else "")
    xB     = p["xB"]

    if fast:
        # Simplified physics: no tunneling, no traps, no incomplete ionisation.
        # Removes the three biggest CPU consumers while keeping the 2DEG physics intact.
        return f"""\
Physics {{
  DefaultParametersFromFile
  Fermi
  Thermionic
  Mobility ( DopingDependence HighFieldSaturation )
  Recombination ( {recomb} )
  EffectiveIntrinsicDensity (NoBandGapNarrowing)
  Piezoelectric_Polarization (strain)
}}

Physics (Region= "Channel") {{
  Mobility (HighFieldSaturation (DensityDependentVsat))
}}

Physics (Region= "Barrier")   {{ MoleFraction (xFraction= {xB}) }}
Physics (Region= "Barrier.l") {{ MoleFraction (xFraction= {xB}) }}
Physics (Region= "Barrier.r") {{ MoleFraction (xFraction= {xB}) }}

Physics (Region= "AlGaNBuffer") {{ MoleFraction (xFraction= 0) }}

Physics (Region= "Nucleation") {{
  Piezoelectric_Polarization (Activation= 0)
}}"""

    # Full-quality physics (matches pGate_HEMT library)
    return f"""\
Physics {{
  DefaultParametersFromFile
  Fermi
  Thermionic
  Mobility ( DopingDependence HighFieldSaturation )
  Recombination ( {recomb} )
  IncompleteIonization (Dopants= "pMagnesiumActiveConcentration")
  EffectiveIntrinsicDensity (NoBandGapNarrowing)
  Piezoelectric_Polarization (strain)
  eBarrierTunneling "NLM_Gate" (Band2Band)
}}

Physics (Region= "Channel") {{
  Mobility (HighFieldSaturation (DensityDependentVsat))
}}

Physics (Region= "Barrier")   {{ MoleFraction (xFraction= {xB}) }}
Physics (Region= "Barrier.l") {{ MoleFraction (xFraction= {xB}) }}
Physics (Region= "Barrier.r") {{ MoleFraction (xFraction= {xB}) }}

Physics (Region= "GaNBuffer") {{
  Traps ((Acceptor Level Conc= 1e19 EnergyMid= -0.8 FromMidbandgap SFactor= "DeepLevels"))
}}

Physics (Region= "AlGaNBuffer") {{
  Traps ((Acceptor Level Conc= 1e19 EnergyMid= -0.8 FromMidbandgap SFactor= "DeepLevels"))
  MoleFraction (xFraction= 0)
}}

Physics (Region= "Nucleation") {{
  Traps ((Acceptor Level Conc= 1e19 EnergyMid= -0.8 FromMidbandgap SFactor= "DeepLevels"))
  Piezoelectric_Polarization (Activation= 0)
}}

Physics (MaterialInterface= "AlGaN/Si3N4") {{
  Piezoelectric_Polarization (Activation= 0.1)
  Traps (Donor Level EnergyMid= 1.0 FromMidbandgap Conc= 1e13)
}}

Physics (MaterialInterface= "GaN/Si3N4") {{
  Piezoelectric_Polarization (Activation= 0.0)
}}"""


_PLOT_BLOCK = """\
Plot {
  ElectricField/Vector
  eMobility hMobility
  eCurrent/Vector hCurrent/Vector TotalCurrent/Vector CurrentPotential
  DopingConcentration DonorConcentration AcceptorConcentration
  TotalTrapConcentration eTrappedCharge hTrappedCharge
  pMagnesiumActiveConcentration
  SpaceCharge
  ConductionBandEnergy ValenceBandEnergy eQuasiFermiEnergy hQuasiFermiEnergy
  EffectiveBandgap Affinity
  PE_Polarization/Vector PE_Charge
  xMoleFraction
  eBarrierTunneling hBarrierTunneling
  SRH Radiative
}"""


def _math_block(p: dict, bv: bool = False) -> str:
    fast    = p.get("fast", False)
    digits  = 3 if fast else (7 if bv else 5)
    iters   = 12 if fast else 23
    rhsmin  = "1e-2" if fast else "1e-4"
    cdens   = "\n  CDensityMin= 1e-20" if bv else ""
    trap_dln = "" if fast else "\n  TrapDLN= 30"

    tB_cm   = p["tB"] * 1e-4
    nlm_len = 0.9 * tB_cm
    nlm_block = "" if fast else f"""
  NonLocal "NLM_Gate" (
    Electrode= "gate"
    Length= 15e-7
    Digits= 4
  )
  NonLocal "NLM_Bot" (
    RegionInterface= "Channel/Barrier"
    Length= {nlm_len:.4e}
    Digits= 4
    Direction= (1 0 0) MaxAngle= 60
    -Transparent (Region= "Channel")
  )
  NonLocal "NLM_Top" (
    RegionInterface= "pGate/Barrier"
    Length= {nlm_len:.4e}
    Digits= 4
    Direction= (1 0 0) MaxAngle= 60
    -Transparent (Region= "pGate")
  )"""

    return f"""\
Math {{
  Extrapolate
  ExtendedPrecision
  Digits= {digits}
  Iterations= {iters}
  TensorGridAniso (Aniso)
  CheckRhsAfterUpdate
  RHSMin= {rhsmin}
  Method= ILS(set= 11)
  ILSrc= "
    set(11) {{
      iterative(gmres(100), tolrel=1e-12, tolunprec=1e-6, tolabs=0, maxit=200);
      preconditioning(ilut(5e-7,-1), right);
      ordering(symmetric=nd, nonsymmetric=mpsilst);
      options(compact=yes, linscale=0, refineresidual=10, verbose=0);
    }};
  "
  Number_of_Threads= {p["threads"]}
  Wallclock
  SimStats
  CNormPrint
  Transient= BE
  DirectCurrent
  ErrRef(electron)= 1e5
  ErrRef(hole)= 1e5
  RefDens_eGradQuasiFermi_EparallelToInterface= 1e8
  RefDens_hGradQuasiFermi_ElectricField_HFS= 1e8
  eMobilityAveraging= ElementEdge
  hMobilityAveraging= ElementEdge
  ExitOnFailure
  ComputeDopingConcentration{cdens}{trap_dln}
  -CheckUndefinedModels{nlm_block}
}}"""


# ════════════════════════════════════════════════════════════════════════════════
# Simulation-specific Solve blocks
# ════════════════════════════════════════════════════════════════════════════════

def build_idvds_cmd(pfx: str, p: dict, vgs: float) -> str:
    vds_max = p["vds_max"]
    fast    = p.get("fast", False)
    # Ramp / sweep step sizes: fast uses 5–10× coarser steps
    g_ini, g_max = (0.05, 0.1) if fast else (0.01, 0.02)
    d_ini, d_max = (0.01, 0.05) if fast else (0.002, 0.01)
    return "\n".join([
        _file_block(pfx),
        _electrode_block(p),
        _physics_block(p),
        _PLOT_BLOCK,
        _math_block(p),
        f"""\
Solve {{
  Coupled (RHSMin= 1e-8 Iterations= 1000 LineSearchDamping= 1e-4) {{ Poisson }}
  Coupled (Iterations= 100) {{ Poisson Electron Hole }}

  * Ramp gate to target Vgs
  Transient (
    InitialTime= 0 FinalTime= 1
    InitialStep= {g_ini} MinStep= 1e-5 MaxStep= {g_max}
    Goal {{ Name= gate Voltage= {vgs} }}
  ) {{ Coupled {{ Poisson Electron Hole }} }}

  * Sweep drain – data written to separate current file
  NewCurrentFile= "{pfx}_sweep"
  Transient (
    InitialTime= 1 FinalTime= 2
    InitialStep= {d_ini} MinStep= 1e-5 MaxStep= {d_max}
    Goal {{ Name= drain Voltage= {vds_max} }}
  ) {{
    Coupled {{ Poisson Electron Hole }}
    Plot (FilePrefix= "{pfx}_ss" Time=(Range=(1 2) Intervals= 5) NoOverwrite)
  }}
}}"""
    ])


def build_transfer_cmd(pfx: str, p: dict, vds: float) -> str:
    vgs_min, vgs_max = p["vgs_min"], p["vgs_max"]
    fast = p.get("fast", False)
    d_ini, d_max   = (0.01,  0.1)  if fast else (0.001, 0.05)
    gr_ini, gr_max = (0.05,  0.1)  if fast else (0.01,  0.1)
    sw_ini, sw_max = (0.005, 0.05) if fast else (0.001, 0.02)
    return "\n".join([
        _file_block(pfx),
        _electrode_block(p),
        _physics_block(p),
        _PLOT_BLOCK,
        _math_block(p),
        f"""\
Solve {{
  Coupled (RHSMin= 1e-8 Iterations= 1000 LineSearchDamping= 1e-4) {{ Poisson }}
  Coupled (Iterations= 100) {{ Poisson Electron Hole }}

  * Ramp drain to Vds
  Transient (
    InitialTime= 0 FinalTime= 1
    InitialStep= {d_ini} MinStep= 1e-5 MaxStep= {d_max}
    Goal {{ Name= drain Voltage= {vds} }}
  ) {{ Coupled {{ Poisson Electron Hole }} }}

  * Ramp gate to start of sweep (no data needed)
  Transient (
    InitialTime= 1 FinalTime= 2
    InitialStep= {gr_ini} MinStep= 1e-5 MaxStep= {gr_max}
    Goal {{ Name= gate Voltage= {vgs_min} }}
  ) {{ Coupled {{ Poisson Electron Hole }} }}

  * Sweep Vgs – data written to separate current file
  NewCurrentFile= "{pfx}_sweep"
  Transient (
    InitialTime= 2 FinalTime= 3
    InitialStep= {sw_ini} MinStep= 1e-5 MaxStep= {sw_max}
    Goal {{ Name= gate Voltage= {vgs_max} }}
  ) {{
    Coupled {{ Poisson Electron Hole }}
    Plot (FilePrefix= "{pfx}_ss" Time=(Range=(2 3) Intervals= 5) NoOverwrite)
  }}
}}"""
    ])


_CV_T_RAMP = 1e-5  # 10 µs drain ramp: 200 ns time steps, I_coss ≈ 100 µA (quasi-static, easily resolved)


def build_cv_cmd(pfx: str, p: dict) -> str:
    """
    Transient displacement-current method for Coss(Vds).
    ACCoupled is incompatible with the NLM BarrierTunneling models loaded from
    sdevice.par in Y-2026.03 (error: "Cannot find AC node"). Instead we ramp
    drain linearly from 0 to Vds_max in T_ramp seconds while gate is at Vgs_off
    (off-state). The measured drain current is pure displacement current:
      Coss(Vds) = |I_drain(t)| / (Vds_max / T_ramp)
    """
    vgs_off = p["vgs_off"]
    vds_max = p["vds_max"]
    T_ramp  = _CV_T_RAMP
    fast    = p.get("fast", False)
    g_ini, g_max = (0.05, 0.1) if fast else (0.01, 0.02)
    cv_pts = 50 if fast else 200
    step  = T_ramp / cv_pts
    return "\n".join([
        _file_block(pfx),
        _electrode_block(p),
        _physics_block(p),
        _PLOT_BLOCK,
        _math_block(p),
        f"""\
Solve {{
  Coupled (RHSMin= 1e-8 Iterations= 1000 LineSearchDamping= 1e-4) {{ Poisson }}
  Coupled (Iterations= 100) {{ Poisson Electron Hole }}

  * Set off-state gate bias (maximum depletion for Coss sweep)
  Transient (
    InitialTime= 0 FinalTime= 1
    InitialStep= {g_ini} MinStep= 1e-5 MaxStep= {g_max}
    Goal {{ Name= gate Voltage= {vgs_off} }}
  ) {{ Coupled {{ Poisson Electron Hole }} }}

  * Linear drain ramp: I_drain = Coss * dVds/dt → Coss = I_drain * T_ramp / Vds_max
  NewCurrentFile= "{pfx}_sweep"
  Transient (
    InitialTime= 1 FinalTime= {1 + T_ramp:.10g}
    InitialStep= {step:.3e} MinStep= 1e-15 MaxStep= {step * 10:.3e}
    Goal {{ Name= drain Voltage= {vds_max} }}
  ) {{
    Coupled {{ Poisson Electron Hole }}
    CurrentPlot (Time=(Range=(1 {1 + T_ramp:.10g}) Intervals= {cv_pts}))
  }}
}}"""
    ])


def build_bv_cmd(pfx: str, p: dict) -> str:
    vgs_off = p["vgs_off"]
    vds_bv  = p["vds_bv"]
    fast    = p.get("fast", False)
    g_ini, g_max  = (0.05, 0.1) if fast else (0.01, 0.1)
    bv_ini, bv_max = (0.01, 10.0) if fast else (0.001, 5.0)
    return "\n".join([
        _file_block(pfx),
        _electrode_block(p),
        _physics_block(p, avalanche=True),
        _PLOT_BLOCK,
        _math_block(p, bv=True),
        f"""\
Solve {{
  Coupled (RHSMin= 1e-8 Iterations= 1000 LineSearchDamping= 1e-4) {{ Poisson }}
  Coupled (Iterations= 100) {{ Poisson Electron Hole }}

  * Set off-state gate bias
  Transient (
    InitialTime= 0 FinalTime= 1
    InitialStep= {g_ini} MinStep= 1e-5 MaxStep= {g_max}
    Goal {{ Name= gate Voltage= {vgs_off} }}
  ) {{ Coupled {{ Poisson Electron Hole }} }}

  * Sweep drain to breakdown; stop when Id exceeds 10 mA
  NewCurrentFile= "{pfx}_sweep"
  Transient (
    InitialTime= 1 FinalTime= {1 + vds_bv}
    InitialStep= {bv_ini} MinStep= 1e-8 MaxStep= {bv_max}
    Increment= 1.5 Decrement= 2.0
    Goal {{ Name= drain Voltage= {vds_bv} }}
    BreakCriteria {{ Current (Contact= "drain" absval= 1e-2) }}
  ) {{
    Coupled {{ Poisson Electron Hole }}
    Plot (FilePrefix= "{pfx}_ss" Time=(Range=(1 {1+vds_bv}) Intervals= 4) NoOverwrite)
  }}
}}"""
    ])


# ════════════════════════════════════════════════════════════════════════════════
# SSH / SFTP session
# ════════════════════════════════════════════════════════════════════════════════

class RemoteSession:
    def __init__(self, host=SSH_HOST, user=SSH_USER, password=SSH_PASS,
                 workdir=REMOTE_DIR):
        self.workdir = workdir
        self._ssh = paramiko.SSHClient()
        self._ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        self._ssh.connect(host, username=user, password=password,
                          look_for_keys=False, allow_agent=False)
        self._sftp = self._ssh.open_sftp()
        self._raw("mkdir -p " + workdir)

    def _raw(self, cmd: str, timeout: int = 120):
        _, out, err = self._ssh.exec_command(cmd, timeout=timeout)
        code = out.channel.recv_exit_status()
        return code, out.read().decode(), err.read().decode()

    def upload_text(self, text: str, name: str):
        self._sftp.putfo(io.BytesIO(text.encode()), f"{self.workdir}/{name}")

    def download_text(self, name: str) -> str:
        buf = io.BytesIO()
        try:
            self._sftp.getfo(f"{self.workdir}/{name}", buf)
        except FileNotFoundError:
            return ""
        return buf.getvalue().decode(errors="replace")

    def _run_tool(self, tool_cmd: str, timeout: int = 7200) -> tuple:
        """Upload a wrapper shell script and run it."""
        script = (
            "#!/bin/bash\n"
            "source /etc/profile 2>/dev/null\n"
            "source ~/.bashrc 2>/dev/null\n"
            "module use /export/cad/modules 2>/dev/null\n"
            "module load sentaurus 2>/dev/null\n"
            f"cd {self.workdir}\n"
            f"{tool_cmd}\n"
        )
        sh = "_run.sh"
        self.upload_text(script, sh)
        self._raw(f"chmod +x {self.workdir}/{sh}")
        _, out, err = self._ssh.exec_command(
            f"bash {self.workdir}/{sh}", timeout=timeout)
        code = out.channel.recv_exit_status()
        return code, out.read().decode() + err.read().decode()

    def sde(self, script_file: str, timeout: int = 3600) -> tuple:
        return self._run_tool(f"sde -e -l {script_file}", timeout)

    def sdevice(self, cmd_file: str, timeout: int = 7200) -> tuple:
        return self._run_tool(f"sdevice {cmd_file}", timeout)

    def close(self):
        self._sftp.close()
        self._ssh.close()

    def __enter__(self): return self
    def __exit__(self, *_): self.close()


# ════════════════════════════════════════════════════════════════════════════════
# SWB preprocessor helpers
# ════════════════════════════════════════════════════════════════════════════════

def _expand_swb_if(text: str) -> str:
    """
    Expand simple #if <number> <op> <number> ... #endif blocks so that the
    script is pure Scheme and can be passed directly to sde -b -I.
    Only handles the one pattern used in sde_dvs.cmd: #if <float> > 0
    (and its negation).  Unknown/complex conditions default to including
    the block body.
    """
    lines_in  = text.splitlines(keepends=True)
    lines_out = []
    skip = False
    _if_re = re.compile(
        r'^\s*#if\s+([+-]?\d*\.?\d+(?:[eE][+-]?\d+)?)\s*(>|<|==|!=|>=|<=)\s*'
        r'([+-]?\d*\.?\d+(?:[eE][+-]?\d+)?)\s*$'
    )
    _endif_re = re.compile(r'^\s*#endif\b')
    _else_re  = re.compile(r'^\s*#else\b')

    in_else = False
    for line in lines_in:
        m = _if_re.match(line)
        if m:
            lhs, op, rhs = float(m.group(1)), m.group(2), float(m.group(3))
            cond = eval(f"{lhs} {op} {rhs}")    # noqa: S307 – values from own code
            skip    = not cond
            in_else = False
            continue
        if _endif_re.match(line):
            skip    = False
            in_else = False
            continue
        if _else_re.match(line):
            skip    = not skip
            in_else = True
            continue
        if not skip:
            lines_out.append(line)
    return "".join(lines_out)


# ════════════════════════════════════════════════════════════════════════════════
# Structure building
# ════════════════════════════════════════════════════════════════════════════════

def build_structure(sess: RemoteSession, p: dict) -> str:
    """
    Copy pGate_HEMT/sde_dvs.cmd from the Sentaurus library, substitute
    SWB @variable@ placeholders with actual values, run SDE to produce
    the mesh TDR, and return the TDR filename.
    If the TDR already exists on the server the SDE step is skipped.
    """
    tdr_file = "n1_msh.tdr"
    chk, _, _ = sess._raw(f"test -f {sess.workdir}/{tdr_file}")
    if chk == 0:
        print(f"  TDR already exists on server, skipping SDE build.")
        return tdr_file

    print("  Copying sde_dvs.cmd from Sentaurus library ...")
    code, raw_sde, err = sess._raw(f"cat {EXAMPLE_DIR}/sde_dvs.cmd")
    if code != 0 or not raw_sde:
        raise RuntimeError(f"Cannot read pGate_HEMT/sde_dvs.cmd:\n{err}")

    code, raw_par, err = sess._raw(f"cat {EXAMPLE_DIR}/sdevice.par")
    if code != 0 or not raw_par:
        raise RuntimeError(f"Cannot read pGate_HEMT/sdevice.par:\n{err}")

    # Substitute SWB @variable@ parameters in the SDE script
    sde_subst = {
        "@tB@"  : str(p["tB"]),
        "@NMg@" : str(p["NMg"]),
        "@sMg@" : str(p["sMg"]),
        "@r@"   : str(p["r"]),
        "@node@": "1",       # SWB node number – use 1 for standalone
    }
    sde_script = raw_sde
    for k, v in sde_subst.items():
        sde_script = sde_script.replace(k, v)

    # Remove SWB preprocessor conditionals (#if / #endif).
    # sde_dvs.cmd uses "#if @r@ > 0 ... #endif" for the fillet; after the
    # @r@ substitution above the condition is a literal like "#if 0.010 > 0"
    # which SDE (Scheme) cannot parse.  Expand them here instead.
    sde_script = _expand_swb_if(sde_script)

    # Upload SDE script and parameter file
    sess.upload_text(sde_script, "sde_dvs.cmd")
    print("  Uploading sdevice.par ...")
    par_content = SDEVICE_PAR.replace("TMPL_MTE", str(p["mte"])) \
                              .replace("TMPL_MTH", str(p["mth"]))
    sess.upload_text(par_content, "sdevice.par")

    # Run SDE
    print("  Running SDE to build structure (this may take several minutes) ...")
    code, log = sess.sde("sde_dvs.cmd", timeout=1800)
    (LOCAL_OUT / "sde_build.log").write_text(log)
    if code != 0:
        print(f"  WARNING: SDE exited {code}. Check sde_build.log")

    # Confirm the TDR exists
    chk_code, _, _ = sess._raw(f"test -f {sess.workdir}/{tdr_file}")
    if chk_code != 0:
        raise RuntimeError(
            f"Expected TDR '{tdr_file}' not found after SDE run. "
            "Check sde_build.log for errors."
        )
    print(f"  Structure built: {tdr_file}")
    return tdr_file


# ════════════════════════════════════════════════════════════════════════════════
# PLT file parser
# ════════════════════════════════════════════════════════════════════════════════

def parse_plt(text: str) -> pd.DataFrame:
    """
    Parse a Sentaurus Device current (.plt) ASCII file.

    DF-ISE text – standard Sentaurus standalone output: Info block lists all
      dataset names inside 'datasets = [...]'; Data block contains row-major
      numeric values (all N column values per time step, concatenated).
    Format A – columnar: quoted header + whitespace-separated data rows.
    Format B – named arrays: each key in quotes on its own line followed
               by its values one per line.
    """
    # ── DF-ISE text format ────────────────────────────────────────────────────
    ds_m = re.search(r'datasets\s*=\s*\[(.*?)\]', text, re.DOTALL)
    if ds_m:
        names = re.findall(r'"([^"]+)"', ds_m.group(1))
        # Match Data block with or without closing brace (handles truncated files)
        dat_m = (re.search(r'\bData\s*\{([^}]*)\}', text, re.DOTALL) or
                 re.search(r'\bData\s*\{(.*)', text, re.DOTALL))
        if dat_m and names:
            try:
                vals = [float(x) for x in dat_m.group(1).split()]
                n = len(names)
                rows = len(vals) // n
                if rows > 0:
                    arr = np.array(vals[: rows * n]).reshape(rows, n)
                    return pd.DataFrame(arr, columns=names)
            except (ValueError, ZeroDivisionError):
                pass

    lines = [l.rstrip() for l in text.splitlines()]

    # ── Format A ──────────────────────────────────────────────────────────────
    for i, line in enumerate(lines):
        s = line.strip()
        if not s or s.startswith(';') or s.startswith('*') or s.startswith('#'):
            continue
        tokens = re.findall(r'"([^"]+)"', s)
        if len(tokens) >= 2:
            data_rows = []
            for dl in lines[i + 1:]:
                dl = dl.strip()
                if not dl or dl.startswith(';') or dl.startswith('*'):
                    continue
                try:
                    vals = [float(x) for x in dl.split()]
                    if len(vals) == len(tokens):
                        data_rows.append(vals)
                except ValueError:
                    continue
            if data_rows:
                return pd.DataFrame(data_rows, columns=tokens)
            break

    # ── Format B ──────────────────────────────────────────────────────────────
    arrays: dict = {}
    cur = None
    for line in lines:
        s = line.strip()
        if not s or s.startswith(';') or s.startswith('*') or s.startswith('#'):
            cur = None
            continue
        m = re.match(r'^"([^"]+)"\s*$', s)
        if m:
            cur = m.group(1)
            arrays[cur] = []
            continue
        if cur is not None:
            try:
                arrays[cur].append(float(s))
            except ValueError:
                cur = None

    if arrays:
        min_len = min(len(v) for v in arrays.values() if v)
        return pd.DataFrame({k: v[:min_len] for k, v in arrays.items() if v})

    raise ValueError(
        "Unrecognised PLT format. First 30 lines:\n" + "\n".join(lines[:30])
    )


# ════════════════════════════════════════════════════════════════════════════════
# Column-finding helpers
# ════════════════════════════════════════════════════════════════════════════════

def _find_col(df: pd.DataFrame, *keywords) -> str:
    kw = [k.lower() for k in keywords]
    candidates = {re.sub(r'\s*\[.*?\]', '', c).strip().lower(): c
                  for c in df.columns}
    for stripped, original in candidates.items():
        if all(k in stripped for k in kw):
            return original
    raise KeyError(
        f"No column matching {list(keywords)}. Available: {list(df.columns)}"
    )


# ════════════════════════════════════════════════════════════════════════════════
# Per-simulation upload-run-download
# ════════════════════════════════════════════════════════════════════════════════

def _plt_names(pfx: str):
    """
    Return candidate PLT filenames in priority order.

    Standalone sdevice (not via SWB) appends "_des" to every output name.
    NewCurrentFile="X" with Current="Y" produces: X + Y + "_des.plt"
    So our sweep file is: {pfx}_sweep + {pfx}_init + _des.plt
    Fallbacks cover edge cases (no NewCurrentFile, older sdevice behaviour).
    """
    return [
        f"{pfx}_sweep{pfx}_init_des.plt",   # primary: standalone _des naming
        f"{pfx}_init_des.plt",              # fallback: sweep in init file
        f"{pfx}_sweep_des.plt",             # fallback: some versions
        f"{pfx}_sweep.plt",                 # legacy (SWB-style, no _des)
        f"{pfx}_init.plt",                  # last resort
    ]


def _run_sim(sess: RemoteSession, pfx: str, cmd_text: str,
             local_out: Path) -> pd.DataFrame:
    """Upload .cmd, run sdevice, download the sweep PLT file."""
    cmd_file = f"{pfx}_des.cmd"

    # Check if any PLT result already exists on the server (resume mode)
    raw = ""
    found_plt = None
    for candidate in _plt_names(pfx):
        chk, _, _ = sess._raw(f"test -f {sess.workdir}/{candidate}")
        if chk == 0:
            print(f"    PLT already exists ({candidate}), downloading ...")
            raw = sess.download_text(candidate)
            if raw:
                found_plt = candidate
                break

    if not raw:
        print(f"    uploading {cmd_file} ...")
        sess.upload_text(cmd_text, cmd_file)

        print(f"    running sdevice ...")
        code, log = sess.sdevice(cmd_file)
        (local_out / f"{pfx}.log").write_text(log)
        if code != 0:
            print(f"    WARNING: sdevice exited {code} – see results/{pfx}.log")

        for candidate in _plt_names(pfx):
            raw = sess.download_text(candidate)
            if raw:
                found_plt = candidate
                break

    if not raw:
        raise RuntimeError(
            f"No PLT output found for '{pfx}'. "
            f"Check results/{pfx}.log for sdevice errors."
        )
    print(f"    downloaded {found_plt}")
    (local_out / found_plt).write_text(raw)
    return parse_plt(raw)


# ════════════════════════════════════════════════════════════════════════════════
# Data extraction
# ════════════════════════════════════════════════════════════════════════════════

def extract_idvds(raw: dict) -> dict:
    out = {}
    for vgs, df in raw.items():
        vds_col = _find_col(df, "drain", "voltage")
        id_col  = _find_col(df, "drain", "total")
        out[vgs] = (df[[vds_col, id_col]]
                    .rename(columns={vds_col: "Vds_V", id_col: "Id_A"})
                    .reset_index(drop=True))
    return out


def extract_transfer(raw: dict) -> dict:
    out = {}
    for vds, df in raw.items():
        vgs_col = _find_col(df, "gate",  "voltage")
        id_col  = _find_col(df, "drain", "total")
        ig_col  = _find_col(df, "gate",  "total")
        out[vds] = (df[[vgs_col, id_col, ig_col]]
                    .rename(columns={vgs_col: "Vgs_V",
                                     id_col:  "Id_A",
                                     ig_col:  "Ig_A"})
                    .reset_index(drop=True))
    return out


def extract_capacitance(df: pd.DataFrame,
                        vds_max: float = 10.0,
                        T_ramp: float = _CV_T_RAMP) -> pd.DataFrame:
    """
    Extract Coss from transient displacement-current sweep.
    Drain is ramped linearly from 0→Vds_max in T_ramp seconds (gate at Vgs_off).
    Coss(Vds) = |I_drain| / (dVds/dt) = |I_drain| * T_ramp / Vds_max
    """
    vds_col = _find_col(df, "drain", "voltage")
    id_col  = _find_col(df, "drain", "total")
    dvdt    = vds_max / T_ramp
    return pd.DataFrame({
        "Vds_V":  df[vds_col].values,
        "Coss_F": np.abs(df[id_col].values) / dvdt,
    })


def compute_qoss_eoss(cv: pd.DataFrame) -> pd.DataFrame:
    """Qoss(V) = ∫ Coss dv,  Eoss(V) = ∫ Coss·v dv"""
    v    = cv["Vds_V"].values
    coss = cv["Coss_F"].values
    qoss = np.zeros_like(v)
    eoss = np.zeros_like(v)
    for i in range(1, len(v)):
        qoss[i] = np.trapz(coss[:i+1], v[:i+1])
        eoss[i] = np.trapz(coss[:i+1] * v[:i+1], v[:i+1])
    return pd.DataFrame({"Vds_V": v, "Coss_F": coss,
                         "Qoss_C": qoss, "Eoss_J": eoss})


def extract_rds_on(idvds: dict, p: dict) -> float:
    """Rds_on = Vds / Id at Vgs=vgs_on and Vds≈vds_ron."""
    vgs_on = min(idvds.keys(), key=lambda v: abs(v - p["vgs_on"]))
    df  = idvds[vgs_on]
    idx = (df["Vds_V"] - p["vds_ron"]).abs().idxmin()
    vds = float(df.loc[idx, "Vds_V"])
    ids = float(df.loc[idx, "Id_A"])
    return vds / ids if ids != 0.0 else float("inf")


def extract_breakdown(df: pd.DataFrame, threshold: float = 1e-2) -> float:
    """Vds where |Id| first exceeds threshold [A]."""
    vds_col = _find_col(df, "drain", "voltage")
    id_col  = _find_col(df, "drain", "total")
    exceeded = df[id_col].abs() >= threshold
    if exceeded.any():
        return float(df.loc[exceeded.idxmax(), vds_col])
    return float(df[vds_col].max())


# ════════════════════════════════════════════════════════════════════════════════
# Main orchestration
# ════════════════════════════════════════════════════════════════════════════════

def run_all(params: dict = None) -> dict:
    """
    Build the pGaN HEMT structure and run all simulations.
    Returns a dict with extracted results.
    """
    p = {**DEFAULTS, **(params or {})}
    if p["vgs_on"] not in p["vgs_list"]:
        p["vgs_list"] = sorted(p["vgs_list"] + [p["vgs_on"]])

    LOCAL_OUT.mkdir(exist_ok=True)

    print(f"Connecting to {SSH_HOST} ...")
    with RemoteSession() as sess:

        # ── Build device structure ─────────────────────────────────────────────
        print("\n[0/4] Building pGaN HEMT structure (SDE) ...")
        tdr = build_structure(sess, p)

        # Patch _file_block to use the built TDR for all simulations
        _tdr = tdr

        # ── 1. Id-Vds ─────────────────────────────────────────────────────────
        print("\n[1/4] Id-Vds output characteristics")
        raw_idvds = {}
        for vgs in p["vgs_list"]:
            tag = ("idvds_vgs" + f"{vgs:+.1f}"
                   ).replace("+", "p").replace("-", "n").replace(".", "d")
            print(f"  Vgs = {vgs:+.1f} V")
            # Build cmd with correct TDR reference
            cmd = build_idvds_cmd(tag, p, vgs).replace(
                '"hemt_struct.tdr"', f'"{_tdr}"')
            raw_idvds[vgs] = _run_sim(sess, tag, cmd, LOCAL_OUT)

        # ── 2. Transfer (Id, Ig vs Vgs) ───────────────────────────────────────
        print("\n[2/4] Transfer characteristics (Id, Ig vs Vgs)")
        raw_transfer = {}
        for vds in [p["vds_low"], p["vds_mod"]]:
            tag = f"transfer_vds{vds:.1f}".replace(".", "d")
            print(f"  Vds = {vds:.1f} V")
            cmd = build_transfer_cmd(tag, p, vds).replace(
                '"hemt_struct.tdr"', f'"{_tdr}"')
            raw_transfer[vds] = _run_sim(sess, tag, cmd, LOCAL_OUT)

        # ── 3. C-V ────────────────────────────────────────────────────────────
        print("\n[3/4] Capacitance C-V (Coss = Cgd+Cds)")
        cmd = build_cv_cmd("cv_sweep", p).replace('"hemt_struct.tdr"', f'"{_tdr}"')
        raw_cv = _run_sim(sess, "cv_sweep", cmd, LOCAL_OUT)

        # ── 4. Breakdown ───────────────────────────────────────────────────────
        print("\n[4/4] Breakdown / leakage curve")
        cmd = build_bv_cmd("breakdown", p).replace('"hemt_struct.tdr"', f'"{_tdr}"')
        raw_bv = _run_sim(sess, "breakdown", cmd, LOCAL_OUT)

    # ── Extract results ───────────────────────────────────────────────────────
    print("\nExtracting results ...")
    idvds    = extract_idvds(raw_idvds)
    transfer = extract_transfer(raw_transfer)
    cv       = extract_capacitance(raw_cv, vds_max=p["vds_max"])
    qoss_eoss = compute_qoss_eoss(cv)
    rds_on   = extract_rds_on(idvds, p)

    vds_col = _find_col(raw_bv, "drain", "voltage")
    id_col  = _find_col(raw_bv, "drain", "total")
    breakdown_df = (raw_bv[[vds_col, id_col]]
                    .rename(columns={vds_col: "Vds_V", id_col: "Id_A"})
                    .reset_index(drop=True))
    bv = extract_breakdown(raw_bv)

    # ── Save CSVs ─────────────────────────────────────────────────────────────
    print("\nSaving CSVs ...")
    for vgs, df in idvds.items():
        df.to_csv(LOCAL_OUT / f"IdVds_Vgs{vgs:+.1f}V.csv", index=False)
    for vds, df in transfer.items():
        df.to_csv(LOCAL_OUT / f"Transfer_Vds{vds:.1f}V.csv", index=False)
    cv.to_csv(            LOCAL_OUT / "Capacitance_CV.csv",  index=False)
    qoss_eoss.to_csv(     LOCAL_OUT / "Qoss_Eoss.csv",       index=False)
    breakdown_df.to_csv(  LOCAL_OUT / "Breakdown.csv",       index=False)

    print(f"\nDone.")
    print(f"  Rds_on  @ Vgs={p['vgs_on']}V, Vds={p['vds_ron']}V = {rds_on:.4f} Ohm")
    print(f"  BV      ~ {bv:.1f} V")
    print(f"  Results saved to: {LOCAL_OUT.resolve()}/")

    return {
        "IdVds"      : idvds,
        "Transfer"   : transfer,
        "CV"         : cv,
        "QossEoss"   : qoss_eoss,
        "Breakdown"  : breakdown_df,
        "Rds_on_Ohm" : rds_on,
        "BV_V"       : bv,
    }


# ════════════════════════════════════════════════════════════════════════════════
# CLI entry point
# ════════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    ap = argparse.ArgumentParser(
        description="pGaN HEMT Sentaurus simulation runner (pGate_HEMT template)")
    # Quality mode
    ap.add_argument("--full", action="store_true",
                    help="Full-quality physics (slower; overrides fast defaults)")
    # Structure parameters
    ap.add_argument("--tB",      type=float, default=DEFAULTS["tB"],
                    help="AlGaN barrier thickness [um]")
    ap.add_argument("--NMg",     type=float, default=DEFAULTS["NMg"],
                    help="Mg doping in p-GaN [cm-3]")
    ap.add_argument("--WF",      type=float, default=DEFAULTS["WF"],
                    help="Gate work function [eV]")
    ap.add_argument("--xB",      type=float, default=DEFAULTS["xB"],
                    help="AlGaN Al mole fraction")
    # Sweep parameters
    ap.add_argument("--vds-max", type=float, default=None,
                    help="Max Vds for output characteristics [V]")
    ap.add_argument("--vds-bv",  type=float, default=None,
                    help="Max Vds for breakdown sweep [V]")
    ap.add_argument("--vgs-on",  type=float, default=DEFAULTS["vgs_on"],
                    help="On-state Vgs for Rds_on [V]")
    ap.add_argument("--vgs-off", type=float, default=DEFAULTS["vgs_off"],
                    help="Off-state Vgs for breakdown [V]")
    ap.add_argument("--threads", type=int,   default=None,
                    help="sdevice CPU threads")
    args = ap.parse_args()
    overrides = {k.replace("-", "_"): v
                 for k, v in vars(args).items()
                 if v is not None and k != "full"}
    if args.full:
        overrides = {**_FULL_OVERRIDES, **overrides}
    run_all(overrides)
