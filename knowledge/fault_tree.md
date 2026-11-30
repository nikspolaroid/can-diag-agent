# Fault Tree: symptom → candidate causes → distinguishing evidence

How to use it: start from the **symptom** that `run_detectors` reports. List *every* candidate under it, then remove candidates using the **distinguishing evidence**. Never conclude from the symptom alone. At least two independent pieces of evidence are needed for a root cause, and one of them should be a simulation check (`simulate_with_params`) whenever the class is calibration.

Class tags: **[CAL]** calibration · **[SW]** software · **[HW]** hardware · **[APP]** application/usage

---

## S1. Oscillation (speed / torque / current)
Playbook: `playbooks/oscillation.md`

| Candidate | Class | Supporting evidence | Against |
|---|---|---|---|
| `Kp_speed` too high | CAL | Frequency roughly 2–20 Hz; Speed, Torque and PhaseCurrent oscillate *coherently* (same frequency, torque leads speed); appears right after speed steps and settles poorly; `lookup_parameter(Kp_speed)` above nominal; simulation with the measured Kp reproduces it and simulation with nominal Kp removes it | Oscillation only on one signal; Kp nominal |
| `Ki_speed` too high | CAL | Low frequency (< 2 Hz), large overshoot after steps | High-frequency content dominates |
| Oscillating demand (input) | APP | `SpeedReq_rpm` or `TorqueReq_Nm` itself oscillates at the same frequency | Demand is constant during the oscillation |
| Sensor noise / resolver fault | HW | Oscillation only on `Speed_rpm`; Torque and Current are smooth; broadband rather than a single peak | Coherent oscillation across signals |
| Mechanical resonance | APP/HW | Fixed frequency regardless of Kp in simulation; amplitude depends on speed band | Simulation with nominal Kp is stable while measured is not, at the same inputs |

**Key discriminator:** run the simulation twice (nominal versus measured calibration). Only a [CAL] cause flips the result.

## S2. Derating (`DerateActive = 1` / `TorqueLimit_Nm < TorqueMax_Nm`)
Playbook: `playbooks/derating.md`

| Candidate | Class | Supporting evidence | Against |
|---|---|---|---|
| `T_derate_start_degC` too low | CAL | Derate starts at a `MotorTemp_degC` well below the nominal 140 °C; the `TorqueLimit` slope matches the linear law with a lower start; temperature trend is physically consistent | Derate onset ≈ 140 °C |
| Sustained overload | APP | High `TorqueReq`/`PhaseCurrent` for minutes; the temperature rise matches I² losses; simulation with nominal parameters **reproduces** the temperature and derate onset | Temperature rises without load |
| Temperature sensor drift / offset | HW | `MotorTemp_degC` rises with low current (thermal causality broken); the residual against nominal simulation grows over time; `InverterTemp` and `CoolantTemp` stay normal; often with DTC 0x1A10 | Simulation tracks the measured temperature |
| Cooling degradation | HW | `CoolantTemp_degC` elevated or rising; motor and inverter temperatures both higher than simulated with the measured coolant | Coolant normal |
| Derate logic bug | SW | `DerateActive` / `TorqueLimit` do not follow the documented law (§3 of the manual) for the *measured* temperature *and* the actual parameter values | Limit follows the law exactly |

**Key discriminator:** onset temperature (versus calibration), plus whether the temperature rise is explained by the measured current (simulation residual).

## S3. Implausible value (power balance / range / relation broken)
Playbook: `playbooks/implausible_value.md`

| Candidate | Class | Supporting evidence | Against |
|---|---|---|---|
| Wrong scaling factor in software or DBC | SW | Constant ratio (for example ×2, ×0.5, ×10) between the signal and its physically expected value over the whole log; appears from t = 0; other relations hold; DTC 0x2B02 | Ratio drifts over time |
| `SpeedSensorScale` mis-calibrated | CAL | Speed ratio constant and small (0.9–1.1); `lookup_parameter` ≠ 1.0 | Ratio far outside 0.95–1.05 (outside the calibratable range → SW) |
| Sensor gain or offset error | HW | Offset (additive) rather than factor; or drifting with temperature/time | Exact rational factor |
| Wrong DBC used for decoding | SW (tooling) | Many signals implausible at once; values jump in steps of a byte boundary | Only one signal affected |

**Key discriminator:** factor versus offset, constant versus drifting, a single signal versus many.

## S4. Stuck / frozen signal
Playbook: `playbooks/stuck_signal.md`

| Candidate | Class | Supporting evidence | Against |
|---|---|---|---|
| Stale buffer / task not updating | SW | Value bit-identical mid-range for > 500 ms while related signals move; often resumes later with a jump; DTC 0x4D01 | Value at a rail |
| Sensor saturated at a rail | HW | Frozen exactly at the DBC min/max or the physical limit | Mid-range frozen value |
| Whole message frozen or missing | SW / bus | All signals of the same message frozen or timestamps missing (DTC 0x4D02) | Other signals in the message change |
| Genuine constant operation | — (no fault) | Demand constant, drive in Ready/Off, related signals also constant | Related signals change |

## S5. Overtemperature (`MotorTemp_degC` high, DTC 0x1A01)
Playbook: `playbooks/overtemp.md`

| Candidate | Class | Supporting evidence | Against |
|---|---|---|---|
| Overload / duty cycle beyond design | APP | Long periods near `TorqueMax_Nm`; nominal simulation reproduces the temperature (small residual) | Simulation residual large |
| Temperature sensor drift | HW | Temperature higher than nominal simulation by a growing offset; rise not explained by losses; DTC 0x1A10 | Residual stays small |
| Cooling degradation | HW | High or rising `CoolantTemp`; inverter also hot | Coolant normal |
| `OverTemp_DTC_degC` too low | CAL | DTC set at a temperature below nominal 165 °C | DTC at ≈ 165 °C |

## S6. Error state (`State = 4`, `ErrorCount` rising, DTC active)
Playbook: `playbooks/error_state.md`

The error state is a *consequence*, not a root cause. Find the **first** DTC (lowest timestamp where `DTC_Active` 0→1) and the signal behaviour in the 2–5 s before it, then branch to S1–S5 for that DTC:

| First DTC | Branch to |
|---|---|
| 0x1A01, 0x1A02 | S5 Overtemperature |
| 0x1A10 | S5 / S2 (sensor-drift branch) |
| 0x2B01 | S1 Oscillation or S2 Derating (saturation) |
| 0x2B02 | S3 Implausible value |
| 0x3C01 | S1 (Kp-induced current spikes) |
| 0x4D01, 0x4D02 | S4 Stuck signal |

---

## Mapping: injected faults ↔ expected diagnosis (benchmark ground truth)

| Injected fault | Class | Primary symptom | Expected DTC(s) | Root cause the agent must name | Expected fix |
|---|---|---|---|---|---|
| `kp_too_high` | CAL | S1 Oscillation | possibly 0x2B01 | `Kp_speed` above nominal | Reduce `Kp_speed` to about nominal (0.05) and verify in simulation |
| `derate_threshold_low` | CAL | S2 Derating | possibly 0x2B01 | `T_derate_start_degC` too low | Restore `T_derate_start_degC` to 140 °C |
| `scaling_bug` | SW | S3 Implausible value | 0x2B02 | Wrong factor on the affected signal | Bug report: fix the signal scaling in software or DBC |
| `frozen_signal` | SW | S4 Stuck signal | 0x4D01 | Stale update of the affected signal | Bug report: the sending task or buffer is not refreshing |
| `temp_sensor_drift` | HW | S2 Derating / S5 Overtemp | 0x1A10, later 0x1A01 | Motor temperature sensor drift | Check or replace the sensor; review the plausibility monitor |
| `overload` | APP | S5 Overtemp → S2 Derating | 0x1A01 | Sustained load beyond the thermal design | Inform the application: reduce the duty cycle, or re-dimension the motor or cooling |
