# Investigation playbooks

One playbook per symptom class. The agent picks the playbook(s) matching the events from `run_detectors`. When several symptoms appear, start with the **earliest** event: later ones are often consequences (for example overtemp → derating → speed deviation → error state).

## Tools assumed (planned MCP tools; signatures indicative)

| Tool | Use |
|---|---|
| `run_detectors(measurement, detectors=None)` | Returns typed events `{type, signal, t_start, t_end, severity, evidence}` |
| `get_signal_window(measurement, signals, t_start, t_end)` | Raw or resampled samples plus basic stats for a time window |
| `lookup_parameter(name)` | Calibrated value in the measurement's dataset, plus the nominal/min/max from `parameters.csv` |
| `simulate_with_params(measurement, params={})` | Replays the measured inputs (DriveCmd, coolant) through the plant model; returns simulated signals and residuals against the measurement. `params={}` means the nominal dataset |

## Rules for every playbook
1. **Evidence before conclusion.** Every claim in the final diagnosis cites a tool result (signal, time window, value).
2. **Earliest event first.** Establish the causal chain in time.
3. **Check the inputs.** Before blaming the drive, confirm the demand (`DriveCmd`) does not explain the behaviour.
4. **Simulation separates the classes.** Nominal simulation reproduces the measurement → APP/input. Changed parameter reproduces it → CAL. Nothing reproduces it and a plausibility relation is broken → SW/HW.
5. **State the confidence and the alternative.** Name the runner-up cause and why it was rejected.

## Diagnosis output template
```
symptom:        <S1..S6 name>, first seen t=<s>
root_cause:     <one sentence>
class:          calibration | software | hardware | application
evidence:       - <tool> → <finding with numbers>
                - <tool> → <finding with numbers>
rejected:       <alternative> because <evidence>
recommendation: <concrete action; parameter name + value for calibration>
confidence:     high | medium | low
```
