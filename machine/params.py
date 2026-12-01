"""Calibration parameters (what an engineer can tune) and plant constants (physics)."""
from dataclasses import dataclass, asdict


@dataclass
class Calibration:
    Kp_speed: float = 0.30            # Nm / rpm
    Ki_speed: float = 0.60            # Nm / (rpm*s)
    T_derate_start_degC: float = 130.0
    T_derate_full_degC: float = 165.0
    TorqueMax_Nm: float = 250.0
    SpeedSensorScale: float = 1.0     # measured = true * scale
    OverTemp_DTC_degC: float = 155.0

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Plant:
    J: float = 0.10            # kg m^2 rotor + load inertia
    b: float = 0.002           # Nm per rad/s viscous friction
    k_quad: float = 0.0012     # Nm per (rad/s)^2, pump/fan-like load
    tau_act: float = 0.005     # s, torque actuator lag
    kt: float = 0.8            # Nm / A
    R_phase: float = 0.012     # ohm
    R_inv: float = 0.004       # ohm, equivalent inverter loss resistance
    Rth_motor: float = 0.05    # K / W
    Cth_motor: float = 4000.0  # J / K  (light for 250 Nm on purpose: tau = 200 s fits 600 s logs)
    Rth_inv: float = 0.08
    Cth_inv: float = 800.0
    V_bat: float = 400.0
    R_bat: float = 0.05
    T_coolant: float = 65.0
    Ts_ctrl: float = 0.010     # controller period
    dt: float = 0.002          # plant integration step


DTC_MOTOR_OVERTEMP = 0x1001
DTC_INVERTER_OVERTEMP = 0x1002
INVERTER_OVERTEMP_DEGC = 140.0     # fixed limit, not calibratable
DTC_DEBOUNCE_S = 1.0               # both DTCs: condition must hold continuously for 1 s
DTC_HEAL_HYST_K = 10.0             # DTC_Active clears 10 K below the set thresholds
DERATE_HYST_K = 3.0                # DerateActive clears 3 K below T_derate_start_degC
