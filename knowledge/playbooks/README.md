# Investigation playbooks

One playbook per symptom class. Pick the playbook(s) that match the observed symptoms. When several
symptoms appear, start with the **earliest** one: later ones are often consequences (for example
overtemperature, then derating, then speed deviation, then error state).

## Rules for every playbook
1. **Evidence before conclusion.** Every claim in the diagnosis cites a signal, a time window and a value.
2. **Earliest symptom first.** Establish the causal chain in time.
3. **Check the inputs.** Before blaming the drive, confirm the demand (`DriveCmd`) does not explain the behaviour.
4. **Simulation separates the classes.** Nominal simulation reproduces the measurement: APP/input. Changed parameter reproduces it: CAL. Nothing reproduces it and a plausibility relation is broken: SW/HW.
5. **State the confidence and the alternative.** Name the runner-up cause and why it was rejected.

## Diagnosis output template
```
symptom:        <S1..S6 name>, first seen t=<s>
root_cause:     <one sentence>
class:          calibration | software | hardware | application
evidence:       - <signal, window> : <finding with numbers>
                - <signal, window> : <finding with numbers>
rejected:       <alternative> because <evidence>
recommendation: <concrete action; parameter name + value for calibration>
confidence:     high | medium | low
```
