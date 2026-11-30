# Playbook: Error state

**Trigger:** `error_state` event: `State` = 4 (Fault), `DTC_Active` = 1, or `ErrorCount` increasing.
**Principle:** the error state is the **end** of a causal chain. Your job is to walk the chain back to its first link.

## Steps

1. **List all DTC events in time order.**
   `run_detectors(m, ["error_state"])` or `get_signal_window(m, [DTC_Code, DTC_Active, ErrorCount, State], log_start, log_end)`
   Build a timeline: `t → DTC_Code` for every 0→1 change of `DTC_Active` and every `ErrorCount` step.
   Note: `Diag` is 100 ms cyclic and shows one `DTC_Code` at a time; check the `ErrorCount` increments to catch DTCs that were overwritten.

2. **Take the first DTC**, and look up its meaning and reaction in `dtc_catalogue.csv`.

3. **Look at the 2–5 s before the first DTC.**
   `get_signal_window(m, <signals named in the DTC set_condition>, t_first−5 s, t_first+1 s)`
   - Verify that the set condition was really met (that rules out a monitor bug).
   - If the condition was *not* met in the measured signals → **SW**: diagnostic monitor bug (or the monitor sees a different, internal value).

4. **Branch to the symptom playbook** (fault tree S6 table):
   0x1001 / 0x1002 → `overtemp.md`, then `derating.md`. These are the only DTCs this ECU can set; other symptoms come from the detectors, not from `Diag`.

5. **Check the fault reaction.** `State` must be 4 exactly while `DTC_Active = 1` (and `Enable = 1`), and torque must still follow `TorqueLimit_Nm`. State 4 without an active DTC, torque cut to 0, or a DTC that never heals although the heal condition is met → **SW**: wrong fault reaction.

6. **Report the full chain.** Example:
   `t=150 s MotorTemp starts rising at low current (detector) → t=260 s derating → t=330 s 0x1001 MotorOverTemp, State=4`.
   Root cause = the cause of the first link (here: temperature sensor drift, HW), not the DTC.

## Pitfall
Do not report the *last* or the most severe DTC as the root cause. Later DTCs are usually consequences.
