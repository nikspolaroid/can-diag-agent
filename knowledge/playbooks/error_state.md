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
   0x1A01/0x1A02 → `overtemp.md` · 0x1A10 → `overtemp.md` / `derating.md` · 0x2B01 → `oscillation.md` or `derating.md` · 0x2B02 → `implausible_value.md` · 0x3C01 → `oscillation.md` · 0x4D01/0x4D02 → `stuck_signal.md`

5. **Check the fault reaction.** Did `State` go to 4 only for DTCs whose reaction is "shutdown"? A shutdown for a "warning only" DTC → **SW**: wrong fault reaction.

6. **Report the full chain.** Example:
   `t=210 s 0x1A10 MotorTempPlausibility → t=260 s derating → t=300 s 0x1A01 MotorOverTemp → t=318 s State=4`.
   Root cause = the cause of the first link (here: temperature sensor drift, HW).

## Pitfall
Do not report the *last* or the most severe DTC as the root cause. Later DTCs are usually consequences.
