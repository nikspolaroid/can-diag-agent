# E-Drive System Manual (synthetic reference machine)

> Scope: the diagnosis agent's reference description of the synthetic e-drive used in this project.
> Source of truth for calibration values is `parameters.csv`; for fault codes, `dtc_catalogue.csv`.

## 1. System overview

```
 DriveCmd (0x100) ──► [ Speed PI controller ] ──► torque demand ──► [ Torque limiter ] ──► [ Inverter + PMSM ] ──► shaft
                              ▲                                          ▲                       │
                              │ Speed_rpm (× SpeedSensorScale)           │ TorqueLimit_Nm        │ phase current I_ph
                              └──────────────────────────────────────────┤                       ▼
                                                                         └──── [ Derating ] ◄── [ Thermal model ] ◄── CoolantTemp
```

| Block | Behaviour |
|---|---|
| Speed controller | PI on speed error `e = SpeedReq_rpm − Speed_rpm`; output = torque demand (Nm). Gains `Kp_speed`, `Ki_speed`. Anti-windup: integrator clamped when the output saturates at `TorqueLimit_Nm`. |
| Torque limiter | `Torque_Nm = clamp(demand, −TorqueLimit_Nm, +TorqueLimit_Nm)`. In torque mode (`SpeedReq_rpm = 0`, `TorqueReq_Nm ≠ 0`) the demand is `TorqueReq_Nm` directly. |
| Inverter + PMSM | Torque proportional to phase current (`I_ph ≈ Torque_Nm / k_t`). DC side: `P_dc = DcVoltage_V · DcCurrent_A ≈ P_mech / η`, η ≈ 0.90–0.95 in the normal operating range. |
| Thermal model | First order: `C_th · dT_motor/dt = k_loss · I_ph² − (T_motor − T_coolant) / R_th`. Coolant is near-constant (slow drift only). The inverter temperature follows the same structure with its own (faster) time constant. |
| Derating | Torque limit is reduced linearly with motor temperature (see §3). |
| Diagnostics | Monitors set DTCs (see `dtc_catalogue.csv`), increment `ErrorCount`, and may force the Fault state. |

### Physical plausibility relations (use these to cross-check signals)

1. **Power balance:** `DcVoltage_V · DcCurrent_A ≈ Torque_Nm · Speed_rpm · 2π/60 / η`. A persistent ratio error outside about 0.8–1.25 at meaningful power (> 5 kW) means one of the four signals is mis-scaled or wrong.
2. **Torque ↔ current:** `PhaseCurrent_A` scales with `|Torque_Nm|`. A mismatch points to a scaling or sensor problem on one of the two.
3. **Thermal causality:** motor temperature may only rise when there are I² losses. A temperature rise with low current, or a jump faster than the thermal time constant allows, is physically implausible and points to the sensor or software.
4. **Thermal ordering:** at steady state `MotorTemp_degC ≥ CoolantTemp_degC`. A motor temperature below coolant is implausible.
5. **Liveness:** 10 ms signals of a running drive (`Speed_rpm`, `Torque_Nm`, `PhaseCurrent_A`) are never bit-identical for more than about 0.5 s while other dynamic signals change.

## 2. Operating states (`DriveStatus.State`)

| Value | State | Entry condition | Behaviour |
|---|---|---|---|
| 0 | Off | `Enable = 0` | No torque, controller reset |
| 1 | Ready | `Enable = 1`, no active fault, no demand | Torque 0, controller armed |
| 2 | Run | `Enable = 1` and a speed or torque demand | Normal closed-loop operation, `TorqueLimit_Nm = TorqueMax_Nm` |
| 3 | Derate | Run and `DerateActive = 1` | Torque limit reduced (§3) |
| 4 | Fault | A DTC with reaction "shutdown" is active | Torque forced to 0; only leaves on `Enable` 0→1 once the fault has cleared |

Transitions: `Off → Ready → Run ⇄ Derate`. Any state can go to `Fault`. Leaving `Fault` requires the fault to clear *and* a re-enable.

## 3. Derating logic

```
T = MotorTemp_degC
if   T <= T_derate_start_degC:  TorqueLimit = TorqueMax_Nm
elif T >= T_derate_full_degC:   TorqueLimit = 0
else: TorqueLimit = TorqueMax_Nm · (T_derate_full_degC − T) / (T_derate_full_degC − T_derate_start_degC)

DerateActive = 1  when TorqueLimit < TorqueMax_Nm
DerateActive = 0  when T < T_derate_start_degC − 5 K  (hysteresis)
```

Key points for diagnosis:
- Derating is **temperature-driven only** (motor temperature). If `DerateActive = 1` while `MotorTemp_degC < T_derate_start_degC`, then either the calibration threshold is not what it should be or the measured temperature is not what the controller sees.
- The derating feeds back into the thermal model: less torque means less current means slower heating. A sustained overload therefore settles in derating rather than running away. A temperature that keeps rising *during* deep derating is suspicious (sensor drift).
- `OverTemp_DTC_degC` sits between the start and full points. At that point a DTC is set (see the catalogue). Derating starts *before* the DTC by design.

## 4. CAN interface summary

| Message | ID | Cycle | Signals |
|---|---|---|---|
| DriveCmd | 0x100 | 10 ms | SpeedReq_rpm, TorqueReq_Nm, Enable |
| DriveStatus | 0x200 | 10 ms | Speed_rpm, Torque_Nm, TorqueLimit_Nm, DerateActive, State |
| Electrical | 0x210 | 10 ms | DcVoltage_V, DcCurrent_A, PhaseCurrent_A |
| Thermal | 0x300 | 100 ms | MotorTemp_degC, InverterTemp_degC, CoolantTemp_degC |
| Diag | 0x400 | 100 ms | DTC_Code, DTC_Active, ErrorCount |

Typical operating ranges: speed 0–8000 rpm, torque ±250 Nm, DC voltage 350–420 V, coolant 25–65 °C, motor temperature at normal steady state below 120 °C.

## 5. Root-cause classes used by the agent

| Class | Meaning | Typical remedy |
|---|---|---|
| **Calibration** | Software and hardware work as designed, but a parameter value is wrong for this machine | Change the parameter in the calibration dataset and re-verify in simulation and on the bench |
| **Software** | The code does something it shouldn't (wrong scaling, stuck buffer, wrong state logic) whatever the calibration | Bug report to software with the evidence window; workaround only if safe |
| **Hardware** | A physical component misbehaves (sensor drift, wiring, cooling) | Component check or replacement; plausibility monitor review |
| **Application** | The machine is used outside its design envelope (sustained overload, ambient) | Inform the customer or application engineering; adjust duty cycle or dimensioning |

Rule of thumb: **if a simulation with nominal parameters replaying the measured inputs reproduces the measured behaviour**, the machine behaves as designed and the cause is application or input-side. **If simulation with one changed parameter reproduces it**, suspect calibration. **If no parameter change can reproduce it, and a plausibility relation (§1) is broken**, suspect software or hardware.
