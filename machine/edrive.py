"""Synthetic electric drive: PI speed control, actuator lag, pump-like load,
first-order thermal models, temperature derating and an overtemp DTC.

simulate() returns physical signal values sampled at 10 ms (fast messages)
and 100 ms (Thermal, Diag), named exactly like the DBC signals.
"""
from __future__ import annotations

import math
from dataclasses import replace

import numpy as np

from .faults import FAULTS, Fault
from .params import (DTC_INVERTER_OVERTEMP, DTC_MOTOR_OVERTEMP,
                     INVERTER_OVERTEMP_DEGC, Calibration, Plant)

RPM_PER_RADS = 60.0 / (2.0 * math.pi)


def drive_cycle(duration: float, rng: np.random.Generator, ramp_rpm_s: float = 1000.0,
                dt: float = 0.01) -> np.ndarray:
    """Repeating speed-request profile with ramps, jittered per case."""
    base = [(0, 10), (1500, 30), (3000, 40), (2000, 30), (0, 10)]
    t_points, levels = [], []
    t = 0.0
    while t < duration:
        for lvl, hold in base:
            lvl = lvl * rng.uniform(0.9, 1.1)
            t_points.append(t)
            levels.append(lvl)
            t += hold * rng.uniform(0.85, 1.15)
    n = int(round(duration / dt))
    target = np.empty(n)
    idx = np.searchsorted(t_points, np.arange(n) * dt, side="right") - 1
    target[:] = np.asarray(levels)[idx]
    target[: int(2.0 / dt)] = 0.0            # standstill during start-up
    out = np.empty(n)
    v, step = 0.0, ramp_rpm_s * dt
    for i in range(n):
        v += max(-step, min(step, target[i] - v))
        out[i] = v
    return out


def simulate(fault: str | Fault = "nominal", duration: float = 600.0, seed: int = 0,
             calibration: Calibration | None = None, plant: Plant = Plant()) -> dict:
    f = FAULTS[fault] if isinstance(fault, str) else fault
    cal = replace(calibration or Calibration(), **f.calibration_overrides)
    rng = np.random.default_rng(seed)

    p = plant
    n_sub = int(round(p.Ts_ctrl / p.dt))
    speed_req = drive_cycle(duration, rng)
    n = len(speed_req)
    load_extra = 130.0 if f.name == "overload" else 0.0

    # state
    w = 0.0               # rad/s
    torque = 0.0          # applied torque (after actuator lag)
    integ = 0.0
    torque_cmd_pending = 0.0
    T_m = T_inv = p.T_coolant
    dtc_timer = 0.0
    dtc_code, dtc_active, err_count = 0, 0, 0
    frozen_temp = None

    fast = {k: np.zeros(n) for k in (
        "SpeedReq_rpm", "TorqueReq_Nm", "Enable", "Speed_rpm", "Torque_Nm", "TorqueLimit_Nm",
        "DerateActive", "State", "DcVoltage_V", "DcCurrent_A", "PhaseCurrent_A",
        "MotorTemp_degC", "InverterTemp_degC", "CoolantTemp_degC",
        "DTC_Code", "DTC_Active", "ErrorCount")}
    truth = {"MotorTemp_true_degC": np.zeros(n), "Speed_true_rpm": np.zeros(n)}

    for k in range(n):
        t = k * p.Ts_ctrl
        enable = 1 if t >= 1.0 else 0
        active = t >= f.t_fault

        # --- sensors --------------------------------------------------------
        speed_meas = w * RPM_PER_RADS * cal.SpeedSensorScale + rng.normal(0, 2.0)
        T_m_meas = T_m + rng.normal(0, 0.2)
        if f.name == "temp_sensor_drift" and active:
            T_m_meas += 0.25 * (t - f.t_fault)

        # --- derating + diagnostics (inverter SW) ---------------------------
        span = max(cal.T_derate_full_degC - cal.T_derate_start_degC, 1e-6)
        frac = np.clip((cal.T_derate_full_degC - T_m_meas) / span, 0.2, 1.0)
        limit = cal.TorqueMax_Nm * frac
        derate = int(limit < cal.TorqueMax_Nm - 0.5)

        if T_m_meas > cal.OverTemp_DTC_degC:
            dtc_timer += p.Ts_ctrl
        else:
            dtc_timer = 0.0
        if dtc_timer > 1.0 and not dtc_active:
            dtc_code, dtc_active, err_count = DTC_MOTOR_OVERTEMP, 1, min(err_count + 1, 255)
        elif T_inv > INVERTER_OVERTEMP_DEGC and not dtc_active:
            dtc_code, dtc_active, err_count = DTC_INVERTER_OVERTEMP, 1, min(err_count + 1, 255)
        elif dtc_active and T_m_meas < cal.OverTemp_DTC_degC - 10 and T_inv < INVERTER_OVERTEMP_DEGC - 10:
            dtc_active = 0      # healed; code stays latched for the log

        # --- VCU speed controller (one-sample computation delay) ----------
        torque_cmd = torque_cmd_pending
        if enable:
            err = speed_req[k] - speed_meas
            u = cal.Kp_speed * err + integ
            u_sat = float(np.clip(u, -cal.TorqueMax_Nm, cal.TorqueMax_Nm))
            if u == u_sat:                     # conditional integration anti-windup
                integ += cal.Ki_speed * err * p.Ts_ctrl
            torque_cmd_pending = u_sat
        else:
            integ, torque_cmd_pending = 0.0, 0.0
        torque_target = float(np.clip(torque_cmd, -limit, limit)) if enable else 0.0

        # --- plant integration ---------------------------------------------
        for _ in range(n_sub):
            torque += (torque_target - torque) * p.dt / p.tau_act
            t_load = p.k_quad * w * abs(w) + p.b * w + (load_extra if active and w > 1 else 0.0)
            w = max(0.0, w + (torque - t_load) / p.J * p.dt)
            i_ph = abs(torque) / p.kt
            p_loss_m = 3 * p.R_phase * i_ph ** 2
            p_loss_i = 3 * p.R_inv * i_ph ** 2
            T_m += (p_loss_m - (T_m - p.T_coolant) / p.Rth_motor) / p.Cth_motor * p.dt
            T_inv += (p_loss_i - (T_inv - p.T_coolant) / p.Rth_inv) / p.Cth_inv * p.dt

        i_ph = abs(torque) / p.kt
        p_dc = torque * w + 3 * (p.R_phase + p.R_inv) * i_ph ** 2
        v_dc = p.V_bat - p.R_bat * p_dc / p.V_bat
        i_dc = p_dc / v_dc

        speed_can = w * RPM_PER_RADS + rng.normal(0, 2.0)
        if f.name == "scaling_bug":
            speed_can *= 1.25
        temp_can = T_m_meas
        if f.name == "frozen_signal" and active:
            frozen_temp = T_m_meas if frozen_temp is None else frozen_temp
            temp_can = frozen_temp

        state = 0 if not enable else (4 if dtc_active else (3 if derate else 2))
        row = fast
        row["SpeedReq_rpm"][k] = speed_req[k]
        row["TorqueReq_Nm"][k] = torque_cmd
        row["Enable"][k] = enable
        row["Speed_rpm"][k] = speed_can
        row["Torque_Nm"][k] = torque + rng.normal(0, 0.3)
        row["TorqueLimit_Nm"][k] = limit
        row["DerateActive"][k] = derate
        row["State"][k] = state
        row["DcVoltage_V"][k] = v_dc + rng.normal(0, 0.3)
        row["DcCurrent_A"][k] = i_dc + rng.normal(0, 0.3)
        row["PhaseCurrent_A"][k] = i_ph + rng.normal(0, 0.5)
        row["MotorTemp_degC"][k] = temp_can
        row["InverterTemp_degC"][k] = T_inv + rng.normal(0, 0.2)
        row["CoolantTemp_degC"][k] = p.T_coolant + rng.normal(0, 0.1)
        row["DTC_Code"][k] = dtc_code
        row["DTC_Active"][k] = dtc_active
        row["ErrorCount"][k] = err_count
        truth["MotorTemp_true_degC"][k] = T_m
        truth["Speed_true_rpm"][k] = w * RPM_PER_RADS

    t_fast = np.arange(n) * p.Ts_ctrl
    return {"t": t_fast, "signals": fast, "truth": truth, "calibration": cal.as_dict(),
            "fault": f}
