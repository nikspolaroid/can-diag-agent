"""Fault catalogue: each fault is a known root cause with ground truth for benchmarking.

The behaviour of a fault comes only from `calibration_overrides` and `effects`, never from
its name, so the description, the ground truth and the simulated behaviour cannot drift apart.

Supported effects (see machine/edrive.py):
  load_extra_Nm          extra mechanical load torque from t_fault
  can_speed_factor       inverter software multiplies Speed_rpm on CAN by this factor
  temp_drift_K_per_s     motor temperature sensor drifts upwards from t_fault
  freeze_motor_temp_can  MotorTemp_degC on CAN stops updating from t_fault
"""
from dataclasses import dataclass, field


@dataclass
class Fault:
    name: str
    fault_class: str                 # calibration | software | hardware | application | none
    description: str
    root_cause: str                  # parameter or component the diagnosis should name
    expected_symptoms: list[str]     # primary: what the diagnosis must find
    secondary_symptoms: list[str] = field(default_factory=list)   # consequences, also present
    calibration_overrides: dict = field(default_factory=dict)
    effects: dict = field(default_factory=dict)
    t_fault: float = 0.0             # s, when the effects become active

    @property
    def all_symptoms(self) -> list[str]:
        return self.expected_symptoms + self.secondary_symptoms


FAULTS: dict[str, Fault] = {
    "nominal": Fault(
        "nominal", "none", "Healthy machine, nominal calibration.", "none", []),
    "kp_too_high": Fault(
        "kp_too_high", "calibration",
        "Speed controller proportional gain set 3.5x too high (0.30 -> 1.05).",
        "Kp_speed", ["oscillation:Speed_rpm", "oscillation:TorqueReq_Nm"],
        secondary_symptoms=["limit:PhaseCurrent_A", "deviation:SpeedReq_rpm-Speed_rpm"],
        calibration_overrides={"Kp_speed": 1.05}),
    "derate_threshold_low": Fault(
        "derate_threshold_low", "calibration",
        "Derating start temperature calibrated 55 K too low (130 -> 75 degC).",
        "T_derate_start_degC", ["derating", "state:Derate"],
        calibration_overrides={"T_derate_start_degC": 75.0}),
    "scaling_bug": Fault(
        "scaling_bug", "software",
        "Inverter software sends Speed_rpm x1.25 on CAN. The VCU closes the speed loop on that "
        "value, so the real speed is only 0.8x the request while CAN shows the request.",
        "Speed_rpm signal scaling", ["implausible:Speed_rpm"],
        effects={"can_speed_factor": 1.25}),
    "frozen_signal": Fault(
        "frozen_signal", "software",
        "MotorTemp_degC stops updating on CAN (stale buffer) from t_fault.",
        "MotorTemp_degC transmission", ["stuck:MotorTemp_degC"],
        effects={"freeze_motor_temp_can": True}, t_fault=200.0),
    "temp_sensor_drift": Fault(
        "temp_sensor_drift", "hardware",
        "Motor temperature sensor drifts upwards (+0.25 K/s) from t_fault.",
        "motor temperature sensor", ["drift:MotorTemp_degC", "derating", "dtc:0x1001"],
        secondary_symptoms=["deviation:SpeedReq_rpm-Speed_rpm", "state:Fault"],
        effects={"temp_drift_K_per_s": 0.25}, t_fault=150.0),
    "overload": Fault(
        "overload", "application",
        "Mechanical overload: extra 130 Nm load torque from t_fault (e.g. blocked pump).",
        "mechanical load", ["limit:PhaseCurrent_A", "derating", "deviation:SpeedReq_rpm-Speed_rpm"],
        effects={"load_extra_Nm": 130.0}, t_fault=120.0),
}
