# Playbook: Overtemperature

**Trigger:** limit violation on `MotorTemp_degC` / `InverterTemp_degC`, DTC 0x1001 / 0x1002.
**Candidates:** fault tree S5 (overload [APP], temperature sensor drift [HW], cooling degradation [HW], OverTemp_DTC_degC too low [CAL]).

## Steps

1. **Get the thermal history from the start of the log.** Temperature problems build over minutes, so never look only at the event window.
   Plot MotorTemp_degC, InverterTemp_degC, CoolantTemp_degC, PhaseCurrent_A, Torque_Nm, TorqueReq_Nm, DerateActive from log_start to t_event+10 s.

2. **Check the load.** Average |PhaseCurrent_A| and the share of time near `TorqueMax_Nm`. Long phases at high torque → overload is plausible.

3. **Check thermal causality.**
   - Does `MotorTemp_degC` rise during **low-current** phases? → impossible physically → sensor suspect.
   - `MotorTemp_degC < CoolantTemp_degC − 5 K` at any time → sensor suspect.
   - Does `InverterTemp_degC` follow the same load pattern? An inverter that stays cool under the same current while the motor reads hot points to the motor sensor.

4. **Simulation residual (main discriminator).**
   Run a nominal re-simulation and compute the residual `MotorTemp_meas − MotorTemp_sim`:
   - Stays within about ±5 K → the measured temperature is physically consistent → **APP overload** (or **HW cooling** if `CoolantTemp_degC` is elevated).
   - Grows over time (ramp) regardless of load → **HW sensor drift**.

5. **Check the DTC threshold.** Compare `OverTemp_DTC_degC` in the dataset with `parameters.csv`. If DTC 0x1001 was set at a temperature well below nominal 155 °C, add a **CAL** finding (it can co-exist with the root cause).

6. **Follow the chain.** Overtemp → derating (S2) → speed deviation (torque-limited, no DTC) → DTC 0x1001 / State 4 if the temperature still passes the threshold. Report the chain; the root cause is at its start.

## Decide

| Load | Coolant | Residual vs nominal sim | Conclusion |
|---|---|---|---|
| high, sustained | normal | small | **APP**: overload; recommend a duty-cycle limit / re-dimensioning |
| any | high/rising | small (with measured coolant) | **HW**: cooling system |
| low/moderate | normal | growing ramp | **HW**: motor temperature sensor drift |
| — | — | — | plus **CAL** if the DTC was set below nominal |

## Pitfall
Overload and sensor drift both end in "hot motor + derating" (and sometimes a DTC). Only the **residual against a nominal simulation** (and thermal causality) separates them. Do not decide from the DTC alone.
