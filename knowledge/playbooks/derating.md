# Playbook: Derating

**Trigger:** `derating` event (`DerateActive` 0→1, or `TorqueLimit_Nm < TorqueMax_Nm`, or `Torque_Nm` saturated at a reduced limit while demand is higher).
**Candidates:** fault tree S2 (threshold too low [CAL], overload [APP], temperature sensor drift [HW], cooling degradation [HW], derate logic bug [SW]).

## Steps

1. **Find the onset.**
   `get_signal_window(m, [MotorTemp_degC, TorqueLimit_Nm, DerateActive, State, Torque_Nm, TorqueReq_Nm], onset−30 s, onset+30 s)`
   - Note `MotorTemp_degC` **at the derate onset** (T_onset).

2. **Compare the onset temperature with the calibration.**
   `lookup_parameter(T_derate_start_degC)`, `lookup_parameter(T_derate_full_degC)`, `lookup_parameter(TorqueMax_Nm)`.
   - T_onset ≈ the dataset value but the dataset value < nominal 130 °C → **CAL suspect** (threshold too low).
   - T_onset ≈ 130 °C → derating is correct for the temperature. The question becomes *why the temperature is high* → go to step 3.
   - T_onset clearly different from the dataset value → the logic does not follow the parameter → **SW suspect** (verify the law in step 5).

3. **Is the temperature physically explained?**
   - `get_signal_window(m, [PhaseCurrent_A, Torque_Nm, CoolantTemp_degC, InverterTemp_degC], log_start, onset)`
   - `simulate_with_params(m, {})`: compare the simulated and measured `MotorTemp_degC`.
     - Small residual (< 5 K) → the temperature is real and caused by the load → **APP (overload)** if the load is high; check coolant for **HW cooling**.
     - Residual growing over time, measured temperature above simulated, current low → **HW temperature sensor drift**. A DTC 0x1001 may follow, at a current that cannot explain it.

4. **Confirm a calibration cause with simulation.**
   `simulate_with_params(m, {T_derate_start_degC: <dataset value>})` should reproduce the measured onset and `TorqueLimit` profile, while the nominal simulation shows no derating (or later derating).

5. **Check the derate law (SW check).**
   With the measured temperature and the actual parameters, compute the expected `TorqueLimit` (manual §3) and compare it with the measured `TorqueLimit_Nm`. A systematic mismatch with correct parameters means **SW bug in the derate logic**.

6. **Decide.**

| Onset temperature | Temperature explained by sim? | Conclusion |
|---|---|---|
| < nominal 130 °C, equals the dataset value | yes | **CAL**: `T_derate_start_degC` too low → restore 130 °C |
| ≈ 130 °C | yes, high load | **APP**: overload / duty cycle |
| ≈ 130 °C | yes, coolant high | **HW**: cooling |
| ≈ 130 °C (as measured) | no, growing offset | **HW**: temperature sensor drift |
| ≠ dataset value | — | **SW**: derate logic |

## Pitfall
A low calibrated threshold and sensor drift both give "derating at a normal-looking load". They are separated by **the measured temperature at onset** (a low threshold derates at a *low measured* temperature; drift derates at a *high measured* temperature that the simulation does not explain).
