"""Fault catalogue: each fault is a known root cause with ground truth for benchmarking."""
from dataclasses import dataclass, field


@dataclass
class Fault:
    name: str
    fault_class: str                 # calibration | software | hardware | application
    description: str
    root_cause: str                  # parameter or component the agent should name
    expected_symptoms: list[str]
    calibration_overrides: dict = field(default_factory=dict)
    t_fault: float = 0.0             # s, when the fault becomes active


FAULTS: dict[str, Fault] = {
    "nominal": Fault(
        "nominal", "none", "Healthy machine, nominal calibration.", "none", []),
    "kp_too_high": Fault(
        "kp_too_high", "calibration",
        "Speed controller proportional gain set 3.5x too high (0.30 -> 1.05).",
        "Kp_speed", ["oscillation:Speed_rpm", "oscillation:TorqueReq_Nm"],
        calibration_overrides={"Kp_speed": 1.05}),
    "derate_threshold_low": Fault(
        "derate_threshold_low", "calibration",
        "Derating start temperature calibrated 55 K too low (130 -> 75 degC).",
        "T_derate_start_degC", ["derating", "state:Derate"],
        calibration_overrides={"T_derate_start_degC": 75.0, "T_derate_full_degC": 110.0}),
    "scaling_bug": Fault(
        "scaling_bug", "software",
        "Inverter software reports Speed_rpm with factor 1.25 on CAN (internal speed correct).",
        "Speed_rpm signal scaling", ["implausible:Speed_rpm", "deviation:SpeedReq_rpm-Speed_rpm"],
        t_fault=0.0),
    "frozen_signal": Fault(
        "frozen_signal", "software",
        "MotorTemp_degC stops updating on CAN (stale buffer) from t_fault.",
        "MotorTemp_degC transmission", ["stuck:MotorTemp_degC"],
        t_fault=200.0),
    "temp_sensor_drift": Fault(
        "temp_sensor_drift", "hardware",
        "Motor temperature sensor drifts upwards (+0.25 K/s) from t_fault.",
        "motor temperature sensor", ["drift:MotorTemp_degC", "derating", "dtc:0x1001"],
        t_fault=150.0),
    "overload": Fault(
        "overload", "application",
        "Mechanical overload: extra 130 Nm load torque from t_fault (e.g. blocked pump).",
        "mechanical load", ["limit:PhaseCurrent_A", "derating", "deviation:SpeedReq_rpm-Speed_rpm"],
        t_fault=120.0),
}
