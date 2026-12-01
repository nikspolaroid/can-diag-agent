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
| Speed controller | Runs in the VCU every 10 ms. The VCU only knows the speed from CAN: PI on `e = SpeedReq_rpm − Speed_rpm` (the `DriveStatus` value); output = torque demand, sent as `TorqueReq_Nm` and applied one cycle later. Gains `Kp_speed`, `Ki_speed`. Output saturates at ±`TorqueLimit_Nm` as received over CAN (so derating is respected); anti-windup by conditional integration (integrator frozen and kept inside the limit while saturated). Consequence: if `Speed_rpm` is wrong on CAN, the VCU regulates the wrong speed and the real shaft speed differs from the request. |
| Torque limiter | Inverter applies `Torque_Nm = clamp(TorqueReq_Nm, −TorqueLimit_Nm, +TorqueLimit_Nm)` through a fast current loop (≈ 5 ms lag). There is no separate torque mode. When derating is active, `Torque_Nm` < `TorqueReq_Nm` is expected. |
| Inverter + PMSM | Torque proportional to phase current (`I_ph ≈ Torque_Nm / k_t`). DC side: `P_dc = DcVoltage_V · DcCurrent_A ≈ P_mech / η`, η ≈ 0.90–0.95 in the normal operating range. |
| Thermal model | First order: `C_th · dT_motor/dt = k_loss · I_ph² − (T_motor − T_coolant) / R_th`. Coolant is held at 65 °C (constant in this machine). The inverter temperature follows the same structure with its own (faster) time constant. |
| Derating | Torque limit is reduced linearly with motor temperature (see §3). |
| Diagnostics | Only two monitors exist: motor and inverter overtemperature (see `dtc_catalogue.csv`). An active DTC increments `ErrorCount` and sets `State = 4`, but does not cut torque. **There are no on-board plausibility monitors**: broken relations (§1 below) and frozen signals must be found by the offline detectors. |

### Physical plausibility relations (use these to cross-check signals)

1. **Power balance:** `DcVoltage_V · DcCurrent_A ≈ Torque_Nm · Speed_rpm · 2π/60 / η`. A persistent ratio error outside about 0.8–1.25 at meaningful power (> 5 kW) means one of the four signals is mis-scaled or wrong.
2. **Torque ↔ current:** `PhaseCurrent_A` scales with `|Torque_Nm|`. A mismatch points to a scaling or sensor problem on one of the two.
3. **Thermal causality:** motor temperature may only rise when there are I² losses. A temperature rise with low current, or a jump faster than the thermal time constant allows, is physically implausible and points to the sensor or software.
4. **Thermal ordering:** at steady state `MotorTemp_degC ≥ CoolantTemp_degC`. A motor temperature below coolant is implausible.
5. **Liveness:** every measured signal carries sensor noise (including the 100 ms temperatures), so no measured signal of a running drive stays bit-identical for more than about 1 s while other dynamic signals change.

## 2. Operating states (`DriveStatus.State`)

| Value | State | Entry condition | Behaviour |
|---|---|---|---|
| 0 | Off | `Enable = 0` | No torque, controller reset |
| 1 | Ready | (defined in the DBC, not used by this software) | — |
| 2 | Run | `Enable = 1`, no derating, no active DTC | Normal closed-loop operation, `TorqueLimit_Nm = TorqueMax_Nm` |
| 3 | Derate | `Enable = 1`, `DerateActive = 1`, no active DTC | Torque limit reduced (§3) |
| 4 | Fault | `Enable = 1` and any DTC active (`DTC_Active = 1`) | Indication only: torque is still allowed, limited by derating. Returns to 3/2 automatically when the DTC heals |

Priority: `Off` (Enable = 0) > `Fault` > `Derate` > `Run`. The drive is enabled 1 s after the log starts.

## 3. Derating logic

```
T = MotorTemp_degC
if   T <= T_derate_start_degC:  TorqueLimit = TorqueMax_Nm
elif T >= T_derate_full_degC:   TorqueLimit = 0.2 · TorqueMax_Nm      (floor, never 0)
else: TorqueLimit = TorqueMax_Nm · max(0.2, (T_derate_full_degC − T) / (T_derate_full_degC − T_derate_start_degC))

DerateActive = 1  when T > T_derate_start_degC
DerateActive = 0  when T < T_derate_start_degC − 3 K   (hysteresis; evaluated every 10 ms
                  on the measured motor temperature; the limit itself has no hysteresis)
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

Typical operating ranges in the reference duty cycle (repeating 0 → 1500 → 3000 → 2000 → 0 rpm, ramps of 1000 rpm/s): speed 0–3500 rpm, torque ±250 Nm, phase current up to about 180 A, DC voltage about 395–400 V, coolant 65 °C, motor temperature in healthy operation below about 95 °C, inverter below about 90 °C. The motor thermal time constant is about 200 s and the inverter's about 65 s, deliberately short so that thermal effects show up within a 10-minute log.

## 5. Root-cause classes used by the agent

| Class | Meaning | Typical remedy |
|---|---|---|
| **Calibration** | Software and hardware work as designed, but a parameter value is wrong for this machine | Change the parameter in the calibration dataset and re-verify in simulation and on the bench |
| **Software** | The code does something it shouldn't (wrong scaling, stuck buffer, wrong state logic) whatever the calibration | Bug report to software with the evidence window; workaround only if safe |
| **Hardware** | A physical component misbehaves (sensor drift, wiring, cooling) | Component check or replacement; plausibility monitor review |
| **Application** | The machine is used outside its design envelope (sustained overload, ambient) | Inform the customer or application engineering; adjust duty cycle or dimensioning |

Rule of thumb: **if a simulation with nominal parameters replaying the measured inputs reproduces the measured behaviour**, the machine behaves as designed and the cause is application or input-side. **If simulation with one changed parameter reproduces it**, suspect calibration. **If no parameter change can reproduce it, and a plausibility relation (§1) is broken**, suspect software or hardware.
