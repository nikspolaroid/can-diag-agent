# Playbook: Oscillation

**Trigger:** `run_detectors` reports an `oscillation` event on `Speed_rpm`, `Torque_Nm`, `PhaseCurrent_A` or `DcCurrent_A`.
**Candidates:** see fault tree S1 (Kp too high [CAL], Ki too high [CAL], oscillating demand [APP], sensor noise [HW], resonance [APP/HW]).

## Steps

1. **Characterise the oscillation.**
   `get_signal_window(m, [Speed_rpm, Torque_Nm, PhaseCurrent_A, SpeedReq_rpm, TorqueReq_Nm], t_start−2 s, t_end)`
   - Dominant frequency (from the event evidence or an FFT of the window) and the peak-to-peak amplitude per signal.
   - Is it **coherent**, meaning the same frequency on speed, torque and current? Coherent points to a control loop; speed-only points to the sensor.
   - Is it **sustained or decaying**? Growing or sustained points to a stability problem; decaying after each step points to an under-damped but stable loop.

2. **Exclude the input.** Does `SpeedReq_rpm` or `TorqueReq_Nm` oscillate at the same frequency? If yes, the drive is following its demand: class **APP**, stop here and report it.

3. **Locate the frequency band.**
   - 2–20 Hz → proportional gain is the main suspect.
   - < 2 Hz with overshoot → integral gain is the main suspect.
   - Broadband / no clear peak on speed only → sensor noise (HW).

4. **Check the calibration.**
   `lookup_parameter(Kp_speed)`, `lookup_parameter(Ki_speed)`. Compare with nominal (0.05 / 0.5) and the range. A value above nominal is suspicious, not yet proof.

5. **Confirm with simulation (mandatory for a CAL conclusion).**
   - `simulate_with_params(m, {})` with the nominal dataset: is the oscillation present in the simulation?
   - `simulate_with_params(m, {Kp_speed: <measured value>})`: does it reproduce the measured frequency and amplitude?
   - Optionally sweep Kp (0.5×, 1×, 2× nominal) to show the trend.

6. **Decide.**

| Nominal sim | Sim with measured Kp | Conclusion |
|---|---|---|
| stable | oscillates like the measurement | **CAL: Kp_speed too high** → recommend the nominal value |
| stable | stable | not Kp: check Ki (repeat step 5 with Ki), then HW sensor/resonance |
| oscillates | oscillates | inputs or plant explain it: APP (demand/resonance) |

7. **Look for follow-on effects.** Current peaks (DTC 0x3C01) or a speed deviation (0x2B01) during the oscillation are consequences, not separate root causes.

## Typical good diagnosis
> Coherent 6.5 Hz oscillation on Speed/Torque/PhaseCurrent from t = 12.3 s, sustained, demand constant. `Kp_speed` = 0.15 (3× nominal). Nominal simulation is stable; simulation with Kp = 0.15 reproduces 6.4 Hz with a similar amplitude. **Calibration**: reduce `Kp_speed` to 0.05. Rejected: demand oscillation (SpeedReq constant), sensor noise (coherent across signals).
