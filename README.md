# can-diag-agent

An LLM agent that diagnoses machine behaviour from CAN measurements and classifies root causes as
**calibration**, **software** or **hardware/application** issues. Portfolio project, built with open-source tools only.

## Status
| Week | Topic | State |
|---|---|---|
| 1–2 | CAN foundations, synthetic e-drive, fault injection, BLF/MF4 logging | ✅ done |
| 3 | Signal & event detection | ⏳ |
| 4 | MCP server + LangGraph agent | ⏳ |
| 5 | Domain context (`knowledge/`) | 🚧 in progress |
| 6 | Benchmark | ⏳ |
| 7 | Simulation loop (replay vs. sim) | ⏳ |
| 8 | Docs & presentation | ⏳ |

## The machine
A synthetic electric drive (pump/fan-type load) with:
- a PI speed controller in the VCU at 10 ms, closed over CAN (`Speed_rpm`, `TorqueLimit_Nm`) with one-cycle delay,
- torque actuator lag, quadratic load torque and inertia,
- first-order motor and inverter thermal models,
- linear temperature derating (`T_derate_start_degC` → `T_derate_full_degC`, floor 20 %, 3 K flag hysteresis),
- overtemp DTCs `0x1001` (motor, 155 °C) and `0x1002` (inverter, 140 °C), 1 s debounce, 10 K heal hysteresis.

CAN layout is in [`machine/edrive.dbc`](machine/edrive.dbc): `DriveCmd` 0x100, `DriveStatus` 0x200,
`Electrical` 0x210 (10 ms), and `Thermal` 0x300, `Diag` 0x400 (100 ms).

## Reference faults (ground truth)
| Fault | Class | Root cause | Signature |
|---|---|---|---|
| `kp_too_high` | calibration | `Kp_speed` 0.30 → 1.05 | speed/torque limit-cycle oscillation |
| `derate_threshold_low` | calibration | `T_derate_start_degC` 130 → 75 | derating at normal temperatures |
| `scaling_bug` | software | `Speed_rpm` sent ×1.25 | VCU regulates the wrong speed; only the power balance is off (×1.25) |
| `frozen_signal` | software | `MotorTemp_degC` stale from t=200 s | flat line while power varies |
| `temp_sensor_drift` | hardware | motor temp sensor | temp ramps without current; derate + DTC 0x1001 |
| `overload` | application | +130 Nm load | high current, real overheating, derate, speed deviation |

## Quick start
```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/python -m machine.generate --out data --variants 1   # ~3 s per case
.venv/bin/pytest -q
```
Cases land in `data/cases/<case_id>/` (`raw.blf` raw frames, `signals.mf4` decoded signals) under an
opaque id. Ground truth is kept apart in `data/ground_truth/<case_id>.json` (+ `index.csv`): the agent
only ever gets access to `data/cases/`. Human-readable answers: [`benchmark/answer_key.md`](benchmark/answer_key.md).

## Layout
```
machine/     DBC, plant model, faults, CAN encode/decode, case generator
data/        generated cases (git-ignored)
detection/   event detectors (week 3)
mcp_server/  MCP tools (week 4)
agent/       LangGraph harness (week 4)
knowledge/   manual, parameters, DTCs, fault tree, playbooks (week 5)
simloop/     replay + sim-vs-measured (week 7)
benchmark/   runner + reports (week 6)
```
