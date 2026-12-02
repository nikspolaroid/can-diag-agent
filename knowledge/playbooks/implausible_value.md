# Playbook: Implausible value

**Trigger:** a value outside the physical range, or a broken plausibility relation (power balance, torque↔current, speed vs. request). The ECU has no DTC for this.
**Candidates:** fault tree S3 (scaling bug [SW], SpeedSensorScale [CAL], sensor gain/offset [HW], wrong DBC [SW-tooling]).

## Steps

1. **Quantify the relation that breaks.** For a window with meaningful power (> 5 kW):
   Plot Speed_rpm, Torque_Nm, PhaseCurrent_A, DcVoltage_V, DcCurrent_A from t0 to t1.
   - Power ratio `r_P = (Torque·Speed·2π/60) / (DcVoltage·DcCurrent)`. Expect about 0.9–0.95.
   - Torque-to-current ratio `r_I = Torque_Nm / PhaseCurrent_A`. Expect it constant (≈ k_t).
   - Range checks against the manual §4.

2. **Identify the odd signal out.** Each signal appears in more than one relation. The signal that breaks *every* relation it is part of, while the others hold, is the faulty one.
   - Power ratio wrong *and* torque/current wrong → Torque_Nm (or PhaseCurrent_A).
   - Power ratio wrong, torque/current fine → Speed_rpm, DcVoltage_V or DcCurrent_A; use the range check to narrow it down.

3. **Factor or offset? Constant or drifting?**
   - Fit `measured = a · expected + b` over the log.
   - `b ≈ 0` and `a` a "round" number (2, 0.5, 10, 0.1, 1/60 …) and constant from t = 0 → **SW scaling bug** (or a wrong DBC factor).
   - `a` within 0.95–1.05 on Speed → compare `SpeedSensorScale` in the dataset with `parameters.csv`. If the dataset value ≠ 1.0 and explains `a` → **CAL**.
   - `b ≠ 0`, or `a` drifts with time/temperature → **HW sensor**.

4. **Rule out a decoding problem.** If many signals are implausible at once, or values jump at byte boundaries, suspect the DBC used for decoding (tooling), not the ECU.

5. **Confirm.** In a nominal re-simulation, the simulated value of the suspicious signal should match the measured one divided by the fitted factor `a`.

## Decide

| Fit | Signal | Parameter | Conclusion |
|---|---|---|---|
| exact factor, constant, from start | any | nominal | **SW**: wrong scaling of `<signal>` by `a` |
| factor 0.95–1.05 | Speed_rpm | SpeedSensorScale ≠ 1 | **CAL**: SpeedSensorScale |
| offset or drifting | any | — | **HW**: sensor |
| many signals | many | — | **Tooling**: wrong DBC |

Recommendation for SW: the bug report should name the signal, the factor, the time window and the evidence (all three relations).
