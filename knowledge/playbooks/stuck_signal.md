# Playbook: Stuck / frozen signal

**Trigger:** `stuck_signal` event (zero variance / bit-identical over a window) (the ECU has no DTC for this).
**Candidates:** fault tree S4 (stale buffer [SW], sensor at rail [HW], whole message frozen/missing [SW/bus], genuine constant operation [no fault]).

## Steps

1. **Is constancy expected?**
   `get_signal_window(m, [State, Enable, SpeedReq_rpm, TorqueReq_Nm, <stuck signal>], t_start−2 s, t_end+2 s)`
   - Drive in Off/Ready, or demand constant *and* related signals also constant → **not a fault**. Close the event.

2. **Do related signals move?** For a frozen `Speed_rpm`, check `Torque_Nm`, `PhaseCurrent_A`, `DcCurrent_A`. For a frozen `Torque_Nm`, check `PhaseCurrent_A`, `Speed_rpm`. For a frozen `MotorTemp_degC`, check `InverterTemp_degC` and `PhaseCurrent_A` (losses keep changing, so the true temperature must too).
   Related signals changing while this one is bit-identical → a genuine freeze.

3. **Where is it frozen?**
   - At a DBC min/max or a physical rail → **HW** (sensor saturated or open circuit).
   - Mid-range, equal to the last valid value before the freeze → **SW** stale buffer.

4. **Signal or message?** Check the other signals of the same CAN message and the message timestamps.
   - All signals of the message frozen, or timestamps missing → message/task level.
   - Only this signal → a signal-specific update bug.

5. **Recovery behaviour.** When the signal resumes, does it *jump* to the value the related signals imply? A jump confirms that the real quantity kept changing while the reported value was stale.

6. **Confirm with simulation.** `simulate_with_params(m, {})`: the simulated signal keeps moving through the frozen window, and other signals match the simulation.

## Decide

| Related signals | Frozen value | Scope | Conclusion |
|---|---|---|---|
| move | mid-range, last valid value | one signal | **SW**: signal not refreshed (stale buffer) |
| move | at rail | one signal | **HW**: sensor saturated / open |
| move | mid-range | whole message | **SW**: sending task / message stalled |
| constant | — | — | no fault |

Report the freeze duration, the frozen value, and the jump at recovery.
