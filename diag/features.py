"""STEP 1 - Analyse CAN data with pandas.

A measurement is 10 minutes of decoded CAN signals (one row every 10 ms). We cut it into
10-second windows and describe every window with a handful of numbers ("features") that an
engineer would also look at: is the speed following the request, is something oscillating,
is the temperature rising, is the drive derating, is there an error code ...

These feature rows are what we later turn into vectors (step 2).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from machine.can_io import read_mf4

WINDOW_S = 10.0          # length of one analysis window in seconds

# The features, with a plain-English explanation. The order defines the vector layout.
FEATURES = {
    "speed_error_rpm":   "mean |SpeedReq - Speed| (does the drive follow the request?)",
    "torque_ripple_Nm":  "std of the step-to-step change of TorqueReq (oscillation indicator)",
    "phase_current_max_A": "highest phase current in the window",
    "motor_temp_degC":   "mean motor temperature",
    "motor_temp_slope_K_per_min": "how fast the motor temperature changes",
    "inverter_temp_degC": "mean inverter temperature",
    "temp_per_current":  "motor temperature rise above coolant per 100 A phase current",
    "temp_frozen":       "1 if MotorTemp is stuck (stale, not updating) while power was changing",
    "power_ratio":       "mechanical power (CAN speed x torque) / DC power (about 0.97 when healthy)",
    "derate_fraction":   "share of the window with DerateActive = 1",
    "torque_limit_Nm":   "mean torque limit (250 Nm = no derating)",
    "dtc_active":        "1 if an error code (DTC) is active",
    "fault_state":       "1 if the drive State is 4 (Fault)",
}


def load_case(case_dir: Path | str) -> pd.DataFrame:
    """Read the decoded signals of one case (signals.mf4) into a pandas DataFrame."""
    return read_mf4(Path(case_dir) / "signals.mf4")


def window_features(df: pd.DataFrame, window_s: float = WINDOW_S) -> pd.DataFrame:
    """Cut the measurement into windows and compute one row of FEATURES per window."""
    rows = []
    t = df.index.to_numpy()
    for t0 in np.arange(t[0], t[-1] - window_s + 1e-9, window_s):
        w = df[(df.index >= t0) & (df.index < t0 + window_s)]
        rows.append({"t_start_s": round(float(t0), 2), **_features_of(w)})
    return pd.DataFrame(rows)


def _features_of(w: pd.DataFrame) -> dict:
    minutes = (w.index[-1] - w.index[0]) / 60
    p_mech = w["Torque_Nm"] * w["Speed_rpm"] * 2 * np.pi / 60
    p_dc = w["DcVoltage_V"] * w["DcCurrent_A"]
    loaded = p_dc > 5000                                  # power ratio only makes sense under load
    temp_rise = w["MotorTemp_degC"].mean() - w["CoolantTemp_degC"].mean()
    return {
        "speed_error_rpm": float((w["SpeedReq_rpm"] - w["Speed_rpm"]).abs().mean()),
        "torque_ripple_Nm": float(w["TorqueReq_Nm"].diff().std()),
        "phase_current_max_A": float(w["PhaseCurrent_A"].max()),
        "motor_temp_degC": float(w["MotorTemp_degC"].mean()),
        "motor_temp_slope_K_per_min": float((w["MotorTemp_degC"].iloc[-1] - w["MotorTemp_degC"].iloc[0]) / minutes),
        "inverter_temp_degC": float(w["InverterTemp_degC"].mean()),
        "temp_per_current": float(100 * temp_rise / max(w["PhaseCurrent_A"].mean(), 20.0)),
        "temp_frozen": float(np.ptp(w["MotorTemp_degC"]) == 0 and p_dc.std() > 1000),
        "power_ratio": float(np.median(p_mech[loaded] / p_dc[loaded])) if loaded.sum() > 50 else np.nan,
        "derate_fraction": float(w["DerateActive"].mean()),
        "torque_limit_Nm": float(w["TorqueLimit_Nm"].mean()),
        "dtc_active": float(w["DTC_Active"].max()),
        "fault_state": float((w["State"] == 4).any()),
    }


def describe(row: pd.Series) -> str:
    """One readable line per window - this is what the LLM gets to see."""
    parts = [f"t={row.t_start_s:.0f}s"]
    for name in FEATURES:
        v = row[name]
        parts.append(f"{name}={'n/a' if pd.isna(v) else round(float(v), 2)}")
    return ", ".join(parts)


def case_summary(feats: pd.DataFrame) -> dict:
    """A few headline numbers for the whole measurement."""
    return {
        "duration_s": float(feats.t_start_s.iloc[-1] + WINDOW_S),
        "max_motor_temp_degC": round(float(feats.motor_temp_degC.max()), 1),
        "max_inverter_temp_degC": round(float(feats.inverter_temp_degC.max()), 1),
        "max_phase_current_A": round(float(feats.phase_current_max_A.max()), 1),
        "derating_share": round(float(feats.derate_fraction.mean()), 3),
        "first_derate_s": _first(feats, feats.derate_fraction > 0),
        "dtc_seen": bool(feats.dtc_active.max() > 0),
        "first_dtc_s": _first(feats, feats.dtc_active > 0),
        "median_power_ratio": round(float(feats.power_ratio.median()), 3),
        "frozen_temp_windows": int(feats.temp_frozen.sum()),
        "max_torque_ripple_Nm": round(float(feats.torque_ripple_Nm.max()), 2),
    }


def _first(feats: pd.DataFrame, mask: pd.Series):
    return float(feats.t_start_s[mask].iloc[0]) if mask.any() else None
