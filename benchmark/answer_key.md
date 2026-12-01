# Benchmark answer key (never give this to the agent)

The machine-readable source is `machine/faults.py` and `data/ground_truth/<case_id>.json`
(case folders under `data/cases/` have opaque ids; `data/ground_truth/index.csv` maps them).
This table is the human-readable expected diagnosis. It lives outside `knowledge/`,
because anything in `knowledge/` is agent context and would leak the answers.

| Injected fault | Class | Primary symptom | DTC in log | Root cause the agent must name | Expected recommendation |
|---|---|---|---|---|---|
| `nominal` | none | — | none | no fault | no action |
| `kp_too_high` | calibration | S1 oscillation (~15 Hz limit cycle, ±130 rpm); also hits the phase-current limit and deviates from the speed request | none | `Kp_speed` = 1.05 vs. nominal 0.30 | restore `Kp_speed` to 0.30, verify in simulation |
| `derate_threshold_low` | calibration | S2 derating at ~75–85 °C | none | `T_derate_start_degC` = 75 vs. nominal 130 | restore 130 °C |
| `scaling_bug` | software | S3 implausible `Speed_rpm`: CAN speed follows the request, but the power balance is off by ×1.25 from t = 0 (real shaft at 0.8× request) | none | wrong scaling of `Speed_rpm` on CAN | bug report: fix the signal scaling; the VCU controller itself is fine |
| `frozen_signal` | software | S4 `MotorTemp_degC` frozen from t = 200 s | none | stale `MotorTemp_degC` update | bug report: sending task/buffer not refreshing |
| `temp_sensor_drift` | hardware | S2/S5 temperature ramps at low current, then derating, speed collapses at the 50 Nm limit floor, State 4 | 0x1001 | motor temperature sensor drift (+0.25 K/s from t = 150 s) | check or replace the sensor |
| `overload` | application | S5 high current → real overheating → S2 derating, speed deviation | none (derating keeps it ≥ 10 K below 155 °C motor / 140 °C inverter) | +130 Nm mechanical load from t = 120 s | inform the application: reduce load/duty cycle or re-dimension |

## Scoring (draft for week 6)
- **Class correct**: calibration / software / hardware / application / none.
- **Root cause correct**: names the parameter or the signal/component above.
- **Recommendation actionable**: for calibration, the parameter and a value near nominal.
- **No hallucinated evidence**: every cited number must be traceable to a tool call.
