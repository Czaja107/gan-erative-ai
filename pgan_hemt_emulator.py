"""
pgan_hemt_emulator.py

A lightweight, physics-inspired emulator for a p-GaN gate GaN HEMT.

Purpose
-------
This is designed for fast AI-agent / hackathon loops where full Sentaurus TCAD
is too slow to run at every optimization step.

The emulator maps:

    optimized geometry parameters + static device/process/circuit parameters
        -> IV curves, CV curves, compact-model metrics, converter loss metrics

It is NOT a replacement for TCAD. It is a constrained surrogate / emulator that
captures useful device-circuit tradeoffs:

    - wider device -> lower Ron but higher capacitance and gate charge
    - longer gate-drain spacing -> higher breakdown but higher Ron
    - longer field plate -> higher breakdown but higher Cgd/Coss
    - stronger p-GaN depletion -> higher Vth but possibly higher gate penalty
    - higher Al fraction / sheet charge -> lower Ron but threshold shifts

Recommended use
---------------
1. Optimize only OptimizedGeometry.
2. Keep StaticGeometry, ProcessParams, SweepSettings, and ConverterContext fixed.
3. Use the emulator output to run fast optimization.
4. Validate the best candidates with Sentaurus.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Dict, Any, Tuple
import numpy as np


# =============================================================================
# 1. Parameters split into optimized and static groups
# =============================================================================


@dataclass(frozen=True)
class OptimizedGeometry:
    """
    Geometry parameters that the AI agent is allowed to change.

    Units:
        W_mm: device width in mm
        Lg_um: gate length in microns
        Lgd_um: gate-drain spacing in microns
        field_plate_um: source-connected or gate-connected field plate length in microns
        t_pgan_nm: p-GaN gate layer thickness in nm
        t_algan_nm: AlGaN barrier thickness in nm
    """

    W_mm: float = 1.0
    Lg_um: float = 0.5
    Lgd_um: float = 4.0
    field_plate_um: float = 1.0
    t_pgan_nm: float = 70.0
    t_algan_nm: float = 15.0


@dataclass(frozen=True)
class StaticGeometry:
    """
    Geometry parameters kept fixed during optimization.

    These can later be promoted into OptimizedGeometry if desired.
    """

    Lgs_um: float = 1.0
    passivation_nm: float = 100.0
    substrate_thickness_um: float = 500.0
    buffer_thickness_um: float = 2.0
    gate_metal_overlap_um: float = 0.1


@dataclass(frozen=True)
class ProcessParams:
    """
    Static material/process assumptions.

    These are simplified effective parameters, not full TCAD inputs.
    """

    Al_fraction: float = 0.23
    pgan_doping_cm3: float = 3e17
    sheet_charge_cm2: float = 8e12
    mobility_cm2_Vs: float = 1200.0
    contact_resistance_ohm_mm: float = 0.5
    trap_density_cm2: float = 1e12
    gate_leakage_prefactor_A_per_mm: float = 1e-9
    temperature_K: float = 300.0


@dataclass(frozen=True)
class SweepSettings:
    """
    Bias sweeps used to generate IV and CV curves.
    """

    # Transfer curve Id-Vg
    transfer_Vds: Tuple[float, ...] = (0.1, 1.0, 5.0)
    Vgs_min: float = -2.0
    Vgs_max: float = 7.0
    Vgs_step: float = 0.05

    # Output curve Id-Vd
    output_Vgs: Tuple[float, ...] = (0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0)
    Vds_min: float = 0.0
    Vds_max: float = 60.0
    Vds_step: float = 0.25

    # CV curve
    cv_Vds_min: float = 0.0
    cv_Vds_max: float = 60.0
    cv_Vds_step: float = 0.25
    cv_Vgs_values: Tuple[float, ...] = (0.0, 2.0, 4.0, 6.0)
    cv_frequency_Hz: float = 1e6


@dataclass(frozen=True)
class ConverterContext:
    """
    Buck-converter operating point used for loss estimates.
    """

    Vin_V: float = 48.0
    Vout_V: float = 12.0
    Iout_A: float = 5.0
    fsw_Hz: float = 1e6
    Vgate_drive_V: float = 6.0
    dead_time_s: float = 10e-9
    safety_factor_breakdown: float = 1.5
    topology: str = "synchronous_buck"


# =============================================================================
# 2. Helper functions
# =============================================================================


def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def softplus(x: np.ndarray | float, beta: float = 1.0) -> np.ndarray | float:
    """Numerically stable softplus."""
    x_arr = np.asarray(x)
    out = np.log1p(np.exp(-np.abs(beta * x_arr))) / beta + np.maximum(x_arr, 0)
    if np.isscalar(x):
        return float(out)
    return out


def make_range(vmin: float, vmax: float, step: float) -> np.ndarray:
    return np.arange(vmin, vmax + 0.5 * step, step)


# =============================================================================
# 3. p-GaN HEMT emulator
# =============================================================================


class PGaNHEMTEmulator:
    """
    Fast p-GaN HEMT emulator.

    The central public method is:

        result = emulator.evaluate(optimized_geometry)

    The result dictionary contains:
        - input_parameters
        - curves
        - device_metrics
        - converter_metrics
        - validity
    """

    def __init__(
        self,
        static_geometry: StaticGeometry | None = None,
        process: ProcessParams | None = None,
        sweeps: SweepSettings | None = None,
        converter: ConverterContext | None = None,
    ) -> None:
        self.static_geometry = static_geometry or StaticGeometry()
        self.process = process or ProcessParams()
        self.sweeps = sweeps or SweepSettings()
        self.converter = converter or ConverterContext()

    # -------------------------------------------------------------------------
    # Compact metric extraction from geometry/process
    # -------------------------------------------------------------------------

    def compact_metrics(self, g: OptimizedGeometry) -> Dict[str, float]:
        """
        Convert geometry/process parameters into compact HEMT metrics.

        Outputs are intentionally approximate but physically constrained.
        """

        p = self.process
        sg = self.static_geometry

        # Normalize around baseline values.
        W_norm = g.W_mm / 1.0
        Lg_norm = g.Lg_um / 0.5
        Lgd_norm = g.Lgd_um / 4.0
        fp_norm = g.field_plate_um / 1.0
        tp_norm = g.t_pgan_nm / 70.0
        talg_norm = g.t_algan_nm / 15.0
        Al_norm = p.Al_fraction / 0.23
        ns_norm = p.sheet_charge_cm2 / 8e12
        mu_norm = p.mobility_cm2_Vs / 1200.0
        Rc_norm = p.contact_resistance_ohm_mm / 0.5

        # Effective threshold voltage.
        # Stronger p-GaN depletion and thicker p-GaN increase Vth.
        # Larger sheet charge and Al fraction tend to pull the device more normally-on.
        Vth = (
            1.6
            + 0.55 * (tp_norm - 1.0)
            + 0.35 * np.log10(p.pgan_doping_cm3 / 3e17)
            - 0.45 * (ns_norm - 1.0)
            - 0.25 * (Al_norm - 1.0)
            + 0.08 * (talg_norm - 1.0)
        )
        Vth = clamp(float(Vth), 0.5, 3.5)

        # Specific on-resistance in ohm*mm.
        # Access resistance increases with Lgd and Lgs, decreases with sheet charge/mobility.
        # Wider total device lowers absolute Ron, but Ron_ohm_mm remains width-normalized.
        R_channel_ohm_mm = 0.35 * Lg_norm / max(ns_norm * mu_norm, 0.2)
        R_access_ohm_mm = 0.75 * (sg.Lgs_um + g.Lgd_um) / 5.0 / max(ns_norm * mu_norm, 0.2)
        R_contact_ohm_mm = p.contact_resistance_ohm_mm
        R_field_plate_penalty = 0.06 * max(fp_norm - 1.0, 0.0)
        R_pgan_penalty = 0.05 * max(tp_norm - 1.0, 0.0)

        Ron_ohm_mm = (
            R_channel_ohm_mm
            + R_access_ohm_mm
            + R_contact_ohm_mm
            + R_field_plate_penalty
            + R_pgan_penalty
        )
        Ron_ohm = Ron_ohm_mm / max(g.W_mm, 1e-6)

        # Breakdown voltage.
        # Larger Lgd and field plate improve Vbr, but extremely long field plate saturates.
        fp_boost = 1.0 + 0.28 * np.tanh(g.field_plate_um / max(g.Lgd_um, 1e-6) * 2.0)
        passivation_boost = 1.0 + 0.05 * np.log1p(sg.passivation_nm / 100.0)
        trap_penalty = 1.0 / (1.0 + 0.05 * np.log10(max(p.trap_density_cm2, 1e9) / 1e12))
        Vbr = 35.0 * (g.Lgd_um ** 0.85) * fp_boost * passivation_boost * trap_penalty
        Vbr = clamp(float(Vbr), 20.0, 900.0)

        # Capacitance estimates in pF for the whole device.
        # Capacitances scale roughly with width and overlap/field plate.
        Cgs_pF = 0.38 * W_norm * (g.Lg_um / 0.5) * (15.0 / max(g.t_algan_nm, 5.0))
        Cgd0_pF = 0.055 * W_norm * (1.0 + 0.55 * fp_norm) * (4.0 / max(g.Lgd_um, 0.5)) ** 0.35
        Cds0_pF = 0.18 * W_norm * (4.0 / max(g.Lgd_um, 0.5)) ** 0.30

        # Gate charge and reverse transfer charge.
        Vdrive = self.converter.Vgate_drive_V
        Qg_nC = (Cgs_pF + Cgd0_pF) * Vdrive * 1e-3 * 1.25
        Qgd_nC = Cgd0_pF * min(self.converter.Vin_V, Vbr) * 1e-3 * 0.45

        # Current capability.
        # Simple velocity/current saturation proxy.
        overdrive = max(Vdrive - Vth, 0.1)
        Idsat_A = 0.55 * g.W_mm * overdrive / max(Ron_ohm_mm, 1e-6)
        Ion_A = min(Vdrive / max(Ron_ohm, 1e-6), Idsat_A)

        # Leakage proxies.
        Ioff_A = 1e-9 * g.W_mm * np.exp((self.converter.Vin_V / max(Vbr, 1.0)) * 3.0)
        gate_leakage_A = p.gate_leakage_prefactor_A_per_mm * g.W_mm * np.exp(max(Vdrive - 6.0, 0.0) / 1.2)

        return {
            "Vth_V": float(Vth),
            "Ron_ohm": float(Ron_ohm),
            "Ron_ohm_mm": float(Ron_ohm_mm),
            "Vbr_V": float(Vbr),
            "Cgs_0V_pF": float(Cgs_pF),
            "Cgd_0V_pF": float(Cgd0_pF),
            "Cds_0V_pF": float(Cds0_pF),
            "Ciss_0V_pF": float(Cgs_pF + Cgd0_pF),
            "Coss_0V_pF": float(Cds0_pF + Cgd0_pF),
            "Crss_0V_pF": float(Cgd0_pF),
            "Qg_nC": float(Qg_nC),
            "Qgd_nC": float(Qgd_nC),
            "Ion_A": float(Ion_A),
            "Idsat_A": float(Idsat_A),
            "Ioff_A": float(Ioff_A),
            "gate_leakage_A": float(gate_leakage_A),
        }

    # -------------------------------------------------------------------------
    # IV and CV curve generation
    # -------------------------------------------------------------------------

    def id_vg_curve(self, metrics: Dict[str, float]) -> Dict[str, Any]:
        Vgs = make_range(self.sweeps.Vgs_min, self.sweeps.Vgs_max, self.sweeps.Vgs_step)
        curves = {}
        gm_curves = {}

        Vth = metrics["Vth_V"]
        Ron = metrics["Ron_ohm"]
        Idsat = metrics["Idsat_A"]
        Ioff = metrics["Ioff_A"]
        s = 0.18  # threshold softness

        for Vds in self.sweeps.transfer_Vds:
            overdrive = softplus((Vgs - Vth) / s) * s
            linear_Id = Vds / max(Ron, 1e-9) * (overdrive / max(self.converter.Vgate_drive_V - Vth, 0.2))
            sat_factor = 1.0 / (1.0 + linear_Id / max(Idsat, 1e-12))
            Id = Ioff + linear_Id * sat_factor
            gm = np.gradient(Id, Vgs)
            curves[f"Vds={Vds:.2f}V"] = {"Vgs_V": Vgs, "Id_A": Id}
            gm_curves[f"Vds={Vds:.2f}V"] = {"Vgs_V": Vgs, "gm_S": gm}

        return {"Id_Vg": curves, "gm_Vg": gm_curves}

    def id_vd_curve(self, metrics: Dict[str, float]) -> Dict[str, Any]:
        Vds = make_range(self.sweeps.Vds_min, self.sweeps.Vds_max, self.sweeps.Vds_step)
        curves = {}

        Vth = metrics["Vth_V"]
        Ron = metrics["Ron_ohm"]
        Idsat_nom = metrics["Idsat_A"]
        Vdrive_ref = max(self.converter.Vgate_drive_V - Vth, 0.2)

        for Vgs in self.sweeps.output_Vgs:
            overdrive = max(Vgs - Vth, 0.0)
            if overdrive <= 0.0:
                Id = metrics["Ioff_A"] * np.ones_like(Vds)
            else:
                Ron_eff = Ron * Vdrive_ref / max(overdrive, 0.15)
                Id_linear = Vds / max(Ron_eff, 1e-9)
                Idsat = Idsat_nom * (overdrive / Vdrive_ref) ** 1.2
                Id = Id_linear / (1.0 + Id_linear / max(Idsat, 1e-12))

                # Crude breakdown/leakage rise near Vbr.
                breakdown_rise = metrics["Ioff_A"] * np.exp((Vds - 0.85 * metrics["Vbr_V"]) / 10.0)
                breakdown_rise[Vds < 0.75 * metrics["Vbr_V"]] = 0.0
                Id = Id + breakdown_rise

            curves[f"Vgs={Vgs:.2f}V"] = {"Vds_V": Vds, "Id_A": Id}

        return {"Id_Vd": curves}

    def cv_curves(self, metrics: Dict[str, float]) -> Dict[str, Any]:
        Vds = make_range(self.sweeps.cv_Vds_min, self.sweeps.cv_Vds_max, self.sweeps.cv_Vds_step)
        curves = {}

        Cgs0 = metrics["Cgs_0V_pF"]
        Cgd0 = metrics["Cgd_0V_pF"]
        Cds0 = metrics["Cds_0V_pF"]
        Vth = metrics["Vth_V"]

        for Vgs in self.sweeps.cv_Vgs_values:
            # Gate capacitance mildly increases above threshold.
            inversion_factor = 0.75 + 0.25 / (1.0 + np.exp(-(Vgs - Vth) / 0.25))
            Cgs = Cgs0 * inversion_factor * np.ones_like(Vds)

            # Cgd and Cds decrease with drain bias because the depletion region expands.
            Cgd = Cgd0 / (1.0 + Vds / 12.0) ** 0.55
            Cds = Cds0 / (1.0 + Vds / 18.0) ** 0.45

            Ciss = Cgs + Cgd
            Coss = Cds + Cgd
            Crss = Cgd

            curves[f"Vgs={Vgs:.2f}V"] = {
                "Vds_V": Vds,
                "Cgs_pF": Cgs,
                "Cgd_pF": Cgd,
                "Cds_pF": Cds,
                "Ciss_pF": Ciss,
                "Coss_pF": Coss,
                "Crss_pF": Crss,
            }

        return {"CV": curves}

    # -------------------------------------------------------------------------
    # Charge/energy and converter loss estimates
    # -------------------------------------------------------------------------

    def charge_energy_metrics(self, metrics: Dict[str, float]) -> Dict[str, float]:
        Vin = self.converter.Vin_V
        V = np.linspace(0.0, Vin, 500)

        Cgd0 = metrics["Cgd_0V_pF"] * 1e-12
        Cds0 = metrics["Cds_0V_pF"] * 1e-12
        Cgd = Cgd0 / (1.0 + V / 12.0) ** 0.55
        Cds = Cds0 / (1.0 + V / 18.0) ** 0.45
        Coss = Cgd + Cds

        Qoss_C = np.trapezoid(Coss, V)
        Eoss_J = np.trapezoid(V * Coss, V)

        return {
            "Qoss_nC_at_Vin": float(Qoss_C * 1e9),
            "Eoss_nJ_at_Vin": float(Eoss_J * 1e9),
            "Coss_at_Vin_pF": float(Coss[-1] * 1e12),
            "Cgd_at_Vin_pF": float(Cgd[-1] * 1e12),
            "Cds_at_Vin_pF": float(Cds[-1] * 1e12),
        }

    def converter_metrics(self, metrics: Dict[str, float]) -> Dict[str, float]:
        c = self.converter
        D = c.Vout_V / c.Vin_V
        I = c.Iout_A
        fsw = c.fsw_Hz
        Vdrv = c.Vgate_drive_V

        charge = self.charge_energy_metrics(metrics)

        # For a simple first-order synchronous buck estimate.
        Pout = c.Vout_V * I
        P_cond_high = (I**2) * metrics["Ron_ohm"] * D
        P_cond_low = (I**2) * metrics["Ron_ohm"] * (1.0 - D)

        # Gate-drive loss for two switches if synchronous.
        n_switches = 2 if c.topology == "synchronous_buck" else 1
        P_gate = n_switches * metrics["Qg_nC"] * 1e-9 * Vdrv * fsw

        # Coss loss. In real GaN hard-switching, exact accounting depends on topology,
        # dead time, reverse conduction, and whether energy is recovered. This is a proxy.
        P_coss = charge["Eoss_nJ_at_Vin"] * 1e-9 * fsw

        # Simple overlap switching estimate using Qgd as a proxy for transition time.
        # This is deliberately conservative and tunable.
        Rgate_effective_ohm = 2.0
        t_sw = Rgate_effective_ohm * (metrics["Qg_nC"] * 1e-9) / max(Vdrv, 0.1)
        P_overlap = 0.5 * c.Vin_V * I * t_sw * fsw

        # Dead-time reverse conduction proxy.
        V_reverse = 2.0  # GaN reverse conduction equivalent drop proxy [V]
        P_deadtime = V_reverse * I * c.dead_time_s * fsw * 2.0

        P_total_loss = P_cond_high + P_cond_low + P_gate + P_coss + P_overlap + P_deadtime
        efficiency = Pout / max(Pout + P_total_loss, 1e-12)

        return {
            "duty_cycle": float(D),
            "Pout_W": float(Pout),
            "P_conduction_high_W": float(P_cond_high),
            "P_conduction_low_W": float(P_cond_low),
            "P_gate_W": float(P_gate),
            "P_coss_W": float(P_coss),
            "P_overlap_W": float(P_overlap),
            "P_deadtime_W": float(P_deadtime),
            "P_total_loss_W": float(P_total_loss),
            "efficiency": float(efficiency),
            **charge,
        }

    # -------------------------------------------------------------------------
    # Validity checks
    # -------------------------------------------------------------------------

    def validity_checks(self, g: OptimizedGeometry, metrics: Dict[str, float]) -> Dict[str, Any]:
        c = self.converter
        reasons = []

        if metrics["Vbr_V"] < c.safety_factor_breakdown * c.Vin_V:
            reasons.append("Vbr below required safety margin")

        if not (0.8 <= metrics["Vth_V"] <= 2.8):
            reasons.append("Vth outside desired enhancement-mode range")

        if metrics["Ron_ohm"] <= 0:
            reasons.append("Nonphysical Ron")

        if metrics["Coss_0V_pF"] <= 0 or metrics["Cgd_0V_pF"] <= 0:
            reasons.append("Nonphysical capacitance")

        if metrics["gate_leakage_A"] > 1e-5:
            reasons.append("Gate leakage too high")

        if g.field_plate_um > 0.95 * g.Lgd_um:
            reasons.append("Field plate too long relative to gate-drain spacing")

        if g.t_algan_nm < 8.0 or g.t_algan_nm > 30.0:
            reasons.append("AlGaN thickness outside emulator calibrated range")

        if g.t_pgan_nm < 40.0 or g.t_pgan_nm > 120.0:
            reasons.append("p-GaN thickness outside emulator calibrated range")

        return {
            "valid_design": len(reasons) == 0,
            "reasons": reasons,
        }

    # -------------------------------------------------------------------------
    # Public evaluation method
    # -------------------------------------------------------------------------

    def evaluate(self, g: OptimizedGeometry, include_curves: bool = True) -> Dict[str, Any]:
        metrics = self.compact_metrics(g)
        metrics.update(self.charge_energy_metrics(metrics))
        converter = self.converter_metrics(metrics)
        validity = self.validity_checks(g, metrics)

        curves = {}
        if include_curves:
            curves.update(self.id_vg_curve(metrics))
            curves.update(self.id_vd_curve(metrics))
            curves.update(self.cv_curves(metrics))

        return {
            "input_parameters": {
                "optimized_geometry": asdict(g),
                "static_geometry": asdict(self.static_geometry),
                "process": asdict(self.process),
                "sweeps": asdict(self.sweeps),
                "converter": asdict(self.converter),
            },
            "curves": curves,
            "device_metrics": metrics,
            "converter_metrics": converter,
            "validity": validity,
        }


# =============================================================================
# 4. Example optimization objective and demo
# =============================================================================


def objective_for_agent(result: Dict[str, Any]) -> float:
    """
    Scalar objective for an optimizer/agent.

    Higher is better. Invalid designs receive a large penalty.
    """

    eta = result["converter_metrics"]["efficiency"]
    valid = result["validity"]["valid_design"]

    if not valid:
        return eta - 1.0

    # Optional soft penalties to discourage extreme designs.
    metrics = result["device_metrics"]
    penalty = 0.0
    penalty += 0.002 * max(metrics["Qg_nC"] - 10.0, 0.0)
    penalty += 0.002 * max(metrics["Qoss_nC_at_Vin"] - 10.0, 0.0)

    return eta - penalty


def random_search_demo(n: int = 200, seed: int = 1) -> Tuple[OptimizedGeometry, Dict[str, Any]]:
    """
    Simple random search over optimized geometry.

    Replace this with Bayesian optimization, genetic algorithms, an LLM agent,
    or active-learning logic later.
    """

    rng = np.random.default_rng(seed)
    emulator = PGaNHEMTEmulator()

    best_g = None
    best_result = None
    best_score = -np.inf

    for _ in range(n):
        g = OptimizedGeometry(
            W_mm=float(rng.uniform(0.3, 4.0)),
            Lg_um=float(rng.uniform(0.25, 1.2)),
            Lgd_um=float(rng.uniform(1.5, 10.0)),
            field_plate_um=float(rng.uniform(0.0, 5.0)),
            t_pgan_nm=float(rng.uniform(45.0, 110.0)),
            t_algan_nm=float(rng.uniform(10.0, 25.0)),
        )

        result = emulator.evaluate(g, include_curves=False)
        score = objective_for_agent(result)

        if score > best_score:
            best_score = score
            best_g = g
            best_result = result

    assert best_g is not None and best_result is not None
    return best_g, best_result


if __name__ == "__main__":
    emulator = PGaNHEMTEmulator()

    # Baseline design.
    baseline = OptimizedGeometry()
    baseline_result = emulator.evaluate(baseline, include_curves=True)

    print("Baseline optimized geometry:")
    print(asdict(baseline))
    print("\nBaseline device metrics:")
    for k, v in baseline_result["device_metrics"].items():
        print(f"  {k}: {v:.4g}")
    print("\nBaseline converter metrics:")
    for k, v in baseline_result["converter_metrics"].items():
        print(f"  {k}: {v:.4g}")
    print("\nBaseline validity:")
    print(baseline_result["validity"])

    # Fast random search demo.
    best_g, best_result = random_search_demo(n=300, seed=2)
    print("\n" + "=" * 72)
    print("Best design found by random search:")
    print(asdict(best_g))
    print("\nBest device metrics:")
    for k, v in best_result["device_metrics"].items():
        print(f"  {k}: {v:.4g}")
    print("\nBest converter metrics:")
    for k, v in best_result["converter_metrics"].items():
        print(f"  {k}: {v:.4g}")
    print("\nBest validity:")
    print(best_result["validity"])
