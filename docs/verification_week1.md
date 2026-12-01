# Week 1 verification report

> **Status (2026-12-01): all findings resolved.** B1 integer MF4 storage for discrete signals ·
> B2 PI clamps at the CAN `TorqueLimit_Nm` · R1 opaque case ids, ground truth in `data/ground_truth/` ·
> R2 3 K `DerateActive` hysteresis · R3 `secondary_symptoms` in `Fault` · R5 abs() on current noise +
> clip warning · R6 `derate_threshold_low` overrides one parameter · R7 VCU closes the loop on CAN
> `Speed_rpm` · R8 DTC thresholds 155 °C / 140 °C, seed-sweep margin test · N2/N3/N4/N5/N6/N7 done ·
> N1 (State 1 Ready unused) documented in the manual. All xfail markers removed. The report below
> describes the state *before* the fixes.

Independent check of `machine/` (DBC, model, faults, CAN I/O, generator) and `tests/test_week1.py`.
Verified on 2026-11-30 with cantools 45.2.0, python-can 4.6.1, asammdf 8.8.34, numpy 2.5.5, pandas 3.1.1.

**Verdict:** the core is sound. The DBC layout is correct, encoding is lossless to within half an LSB,
the BLF round trip is exact and every fault produces its headline signature. There are **2 bugs**
(MF4 interpolation of enum channels, anti-windup ignores the derate limit) and **7 risks**, most of
which affect the *benchmark* rather than the simulation. The most important ones are R1 (the case
folder name gives away the answer) and R3/R7 (the ground truth doesn't list every symptom a fault produces).

New tests: `tests/test_verify.py` (30 cases): `22 passed, 8 xfailed`; `tests/test_week1.py` still `11 passed`. Each xfail is `strict=True`, so fixing a finding turns its test into
XPASS (red), which reminds you to remove the marker.

| ID | Severity | Area | One-line summary | Test |
|---|---|---|---|---|
| B1 | **bug** | MF4 | `read_mf4` interpolates DTC_Code/State/flags linearly → phantom DTC codes | `test_mf4_discrete_signals_stay_integer` |
| B2 | **bug** | model | PI anti-windup clamps at ±TorqueMax, not at the derate limit → windup and overshoot | `test_antiwindup_respects_derate_limit` |
| R1 | risk | benchmark | case folder `kp_too_high__s0/` + `ground_truth.json` next to the data leak the answer | `test_case_folder_does_not_leak_ground_truth` |
| R2 | risk | model | `DerateActive` has no hysteresis → chatters up to 1865 edges / 600 s | `test_derate_flag_does_not_chatter` |
| R3 | risk | ground truth | kp_too_high and temp_sensor_drift produce symptoms missing from `expected_symptoms` | `test_no_undeclared_symptoms[…]` |
| R4 | resolved | knowledge | `knowledge/` values differed from `params.py`; aligned by the knowledge session during this check | `test_knowledge_parameters_match_model` (now passes) |
| R5 | risk | DBC/encode | negative `PhaseCurrent_A` noise silently clipped to 0 by `encode_frames` | `test_model_values_within_dbc_ranges` |
| R6 | risk | ground truth | derate_threshold_low changes 2 parameters, ground truth names 1 | `test_fault_overrides_match_root_cause` |
| R7 | risk | model design | VCU speed loop uses inverter-internal speed, not CAN `Speed_rpm` → scaling_bug signature depends on that | — (design) |
| R8 | risk | model | overload sits 4 K below the inverter DTC and 8 K below the motor DTC: fragile ground truth | — (numbers below) |
| N1–N7 | nit | various | see the end | — |

---

## 1. DBC (`machine/edrive.dbc`)

**What I checked:** bit overlap, fit in the 8-byte DLC, signedness, whether each declared `[min|max]`
is reachable by the raw integer, VAL_ tables, and whether every value the model produces fits.

**Evidence:**
```
DriveCmd     SpeedReq_rpm   bits  0-15 S scale=1   dbc=[-10000,10000] raw range=[-32768,32767]
DriveCmd     TorqueReq_Nm   bits 16-31 S scale=0.1 dbc=[-400,400]     raw range=[-3276.8,3276.7]
DriveStatus  TorqueLimit_Nm bits 32-47 U scale=0.1 dbc=[0,400]        raw range=[0,6553.5]
DriveStatus  State          bits 56-58 U           dbc=[0,4]          VAL_ 0..4 Off/Ready/Run/Derate/Fault
Electrical   DcCurrent_A    bits 16-31 S scale=0.1 dbc=[-1000,1000]   raw range=[-3276.8,3276.7]
Thermal      MotorTemp_degC bits  0-15 U 0.1,-40   dbc=[-40,250]      raw range=[-40,6513.5]
Diag         DTC_Code       bits  0-15 U           dbc=[0,65535]
```
- No overlaps; all signals are Intel (little endian) and inside the DLC. ✅
- Signed where the physical value can be negative (speed, torque, DC current), unsigned elsewhere. ✅
- Every declared range is representable, and resolution (1 rpm, 0.1 Nm/A/V/K) is finer than the
  model noise (2 rpm, 0.3 Nm, 0.3 A, 0.2 K), so quantisation never hides a symptom. ✅
- Model values over all 7 cases (seed 0, 600 s) stay inside the DBC ranges, **except
  `PhaseCurrent_A`** (R5). Largest values: speed 3995 rpm (scaling_bug), torque ±250 Nm,
  phase current 314 A, DC current −83…230 A, V_dc 388…405 V, temperatures ≤ 188 °C.
- `State` VAL_ table covers all produced states (0, 2, 3, 4). State 1 "Ready" is never produced (N1).

### R5 (risk): negative phase-current noise silently clipped
`PhaseCurrent_A = |torque|/kt + N(0, 0.5)` goes below 0 at standstill (min −1.63 A; 168–409 samples
per case). `encode_frames` calls `_clip()` against the DBC minimum, so the logged values are cut
at 0. The decoded noise floor at standstill is then biased (half-normal instead of normal), and,
more importantly, `_clip` hides **any** future out-of-range value without a warning.
*Fix:* add the noise before `abs()` (a measured current magnitude can't be negative) or clip in the
model; in `encode_frames` count clipped samples per signal and `warnings.warn` when it's non-zero.

---

## 2. Model plausibility (`machine/edrive.py`, `params.py`)

**Units and constants: plausible.**
- k_t = 0.8 Nm/A → 250 Nm needs 312 A phase current; motor copper loss 3·0.012·312² ≈ 3.5 kW.
- Motor thermal τ = R_th·C_th = 0.05·4000 = **200 s**; steady-state rise at full torque 175 K. Inverter τ = 64 s.
  These suit 600 s cases (C_th = 4 kJ/K is light for a 250 Nm motor; a real one is ~15–30 kJ/K, N4).
- Pump load 0.0012·ω²: 118 Nm at 3000 rpm → 37 kW, ~93 A DC at 400 V. Consistent with the logged DC current.
- DC side: P_dc = T·ω + losses; V_dc = V_bat − R_bat·I. Regen gives negative DC current. ✅

**PI + one-sample delay:** `torque_cmd` is the value computed in the previous 10 ms step ✅.
Nominal loop crossover is ≈ Kp·(60/2π)/J ≈ 29 rad/s (4.6 Hz). With Kp = 1.05 it is ≈ 100 rad/s, where the 10 ms
delay + 5 ms actuator lag cost > 110° of phase, so the loop is unstable and saturates at ±250 Nm → a genuine
limit cycle. Measured: **14.3 Hz** dominant frequency in TorqueReq while moving, std 145 Nm (nominal
diff-std 0.9 Nm). At standstill (request 0) there is no oscillation, because the `w = max(0, …)`
clamp acts as a hard stop (std 3 Nm). Detectors should therefore look at moving windows (week 3 note).

**Fault onset is clean:** with the same seed, every case is bit-identical to `nominal` before
`t_fault`, and the software faults don't change the physics (true speed/temperature identical to nominal).
✅ Very useful for the sim-vs-measurement loop in week 7.

### B2 (bug): anti-windup does not see the derate limit
The VCU PI saturates at `±TorqueMax_Nm` (250) and integrates whenever `u` is inside that band. The
inverter then clips to the **derate limit** (down to 50 Nm). While derating limits torque, the PI is
"unsaturated" in its own view, so the integrator keeps growing up to ±250 Nm (wind-up). When the limit
or the request changes, the stored integral causes overshoot.

Evidence (seed 0) with a scratch copy where only the clamp was changed to `±limit`:
```
temp_sensor_drift  orig         overshoot max 454 rpm   TorqueReq > limit+1 Nm: 13.2 % of samples
temp_sensor_drift  aw-on-limit  overshoot max 149 rpm   TorqueReq > limit+1 Nm:  1.1 %
overload           orig         overshoot max 196 rpm   31.2 %
overload           aw-on-limit  overshoot max 123 rpm    9.8 %
nominal            both         overshoot max  91 rpm    0 %
```
The README and `knowledge/machine_manual.md` say "anti-windup by conditional integration", so an
agent would not expect this overshoot. It's also an *extra* symptom (speed overshoot after derating)
that belongs to no fault.
*Fix:* the VCU should receive `TorqueLimit_Nm` (it's already on CAN in DriveStatus) and clamp to
`±limit`: `u_sat = clip(u, -limit, limit)` (use the previous step's limit to keep the delay honest).
Alternatively, keep the behaviour and document it as a known controller weakness.

### R2 (risk): DerateActive chatters
`derate = limit < TorqueMax − 0.5` is evaluated every 10 ms on the noisy measured temperature
(σ = 0.2 K) with no hysteresis. Near `T_derate_start` the flag toggles very often:
```
derate_threshold_low  DerateActive edges in 600 s, seeds 0..4: 1865, 1205, 761, 565, 79
temp_sensor_drift     97–123      overload  39–59
```
State flips 2 ↔ 3 at the same rate. A week-3 event detector will report hundreds of "derate
events" unless it debounces; the count also depends strongly on the seed. Real inverters use a
hysteresis (typically 2–5 K) or a minimum on-time.
*Fix:* set `DerateActive` at `T > start` and clear it at `T < start − 3 K` (the limit value itself
can stay continuous), or filter the temperature (e.g. 1 s low-pass) before derating.

### R7 (risk, design): where is the speed loop closed?
DBC and manual put the PI in the **VCU** (`DriveCmd.TorqueReq_Nm` is sent by the VCU), and the manual
writes `e = SpeedReq_rpm − Speed_rpm`. A real VCU only knows speed via CAN (`DriveStatus.Speed_rpm`).
The model, however, closes the loop on the inverter-internal `speed_meas`. For `scaling_bug` this is
the deciding detail:
- as modelled: true speed follows the request, CAN speed = 1.25 × request → "deviation" symptom.
- if the VCU used the CAN speed (as the architecture implies): the loop would drive the CAN speed to the request,
  so the true speed would be 0.8 × the request, and `SpeedReq − Speed_rpm` ≈ 0. The only symptom left is the
  power balance (T·ω_CAN vs P_dc 25 % off).

Either variant is fine, but the model, DBC and manual must tell the same story, or the agent's
reasoning ("the VCU sees the wrong speed, so control should be affected") contradicts the data.
*Fix:* say explicitly in `faults.py`/manual that the VCU gets speed over a separate (internal)
resolver path, or move the speed loop into the inverter. The second variant is the more realistic,
harder benchmark (implausibility only via power balance).

### DTC debounce / heal: correct as specified ✅
- Set: motor temp > 150 °C continuously for 1 s (100 samples, verified at the set sample in the drift case).
- Heal (exercised with a fast thermal plant, `Cth_motor=300`, threshold 80 °C): `DTC_Active` falls only when
  T < threshold − 10 K, `DTC_Code` stays latched, `ErrorCount` increments once per set (3 sets, 2 heals).
- `State = 4` iff `DTC_Active`; `State = 3` iff derate and no DTC (checked on all cases).
- Minor points, see N2/N3.

---

## 3. Fault signatures vs. ground truth

Measured over 600 s, seed 0 (seeds 0–4 give the same picture):

| Case | T_motor true max | Derate % | DTC | Speed dev > 200 rpm | Phase-current limit (312 A) | Declared symptoms |
|---|---|---|---|---|---|---|
| nominal | 82.6 | 0 | – | 0 s | no (172 A) | – |
| kp_too_high | 119.9 | 0 | – | **78 s** | **yes (313 A)** | oscillation ×2 |
| derate_threshold_low | 82.6 | 75 | – | 0 s | no | derating, state:Derate |
| scaling_bug | 82.6 | 0 | – | 0 s (true); CAN ×1.25 ✅ | no | implausible, deviation |
| frozen_signal | 82.6 | 0 | – | 0 s | no | stuck MotorTemp ✅ |
| temp_sensor_drift | 82.0 | 42 | 0x1001 @ 428 s, State 4 | **57 s** | no | drift, derating, dtc:0x1001 |
| overload | 141.6 | 50 | – | 139 s | yes (314 A) | limit, derating, deviation ✅ |

Each headline signature is present ✅. Notes per fault:
- **kp_too_high** (R3): the ±250 Nm limit cycle also hits the phase-current limit, so
  `limit:PhaseCurrent_A` appears, the signature claimed for `overload`, along with a 300 rpm speed deviation and
  +37 K motor temperature. Physically correct, but undeclared. The `overload` vs `kp_too_high` distinction then
  rests on the 14 Hz oscillation, which is fine but should be written down.
- **temp_sensor_drift** (R3): the (false) derating drops the limit to its 50 Nm floor, which cannot carry
  the ~118 Nm pump load at 3000 rpm, so the speed collapses by ~1000 rpm (`deviation:SpeedReq_rpm-Speed_rpm`, 57 s)
  and the state goes to 4 (Fault). Both are undeclared, and the deviation symptom is otherwise used to
  identify `overload`. Telling them apart needs `PhaseCurrent` (172 A drift vs 314 A overload) and the I²-loss
  vs temperature-rise plausibility. Good benchmark content, but the ground truth should list it.
- **derate_threshold_low** (R6): overrides `T_derate_start_degC` **and** `T_derate_full_degC` (165 → 110),
  but `root_cause` names only the start and the description mentions only that. An agent that compares the
  data set with the nominal one finds two deviating parameters. The limit never goes below 191 Nm, so derating has no
  effect on speed, which is correct for "derating at normal temperature".
- **frozen_signal**: frozen at 80.3 °C from t = 200 s, true temperature keeps changing (ptp > 5 K) ✅. The
  inverter keeps derating on the live value (correct, the freeze is on CAN only).
- **overload** (R8): margins to the DTC thresholds are small and the ground truth depends on them:
  T_motor max 141.6 °C (DTC at 150), T_inverter max 124.6–126.8 °C over seeds 0–4 (inverter DTC at
  130, **no debounce**). A plant or noise tweak can make 0x1001/0x1002 and State 4 appear silently. The steady
  state holds at 1200 s too (derating balances it). *Fix:* either aim for the DTC (declare `dtc:0x1001`) or
  add a test with a ≥ 10 K margin, as `test_verify.py` does implicitly by checking undeclared symptoms.

*Fix for R3/R6:* add the observed secondary symptoms to `expected_symptoms` (or split them into
`primary_symptoms` / `secondary_symptoms` so scoring can weigh them), and either drop the
`T_derate_full_degC` override (but then the start 75 °C must stay < full 165 °C: fine) or name both parameters.
`test_no_undeclared_symptoms` is a generic check you can keep for every future fault.

### R1 (risk): the benchmark leaks the answer
`generate_case` writes `data/cases/kp_too_high__s0/{raw.blf, signals.mf4, ground_truth.json}`. If the
MCP server or agent ever sees the path, a directory listing or the case_id, the fault name is visible,
and an LLM *will* use it. *Fix:* name cases by an opaque id (e.g. `case_0007` or a hash of fault+seed)
and write ground truth to a separate tree (`data/ground_truth/case_0007.json`) that the MCP server
can't reach. The MF4 file comment/channel comments are neutral (checked).

---

## 4. Encode / decode / BLF / MF4 (`machine/can_io.py`)

Round trip on the `temp_sensor_drift` case (192 000 frames):
```
encoded frames sorted, 0 duplicate timestamps
BLF: 192000/192000 frames, max timestamp error 1.0e-09 s, payload + IDs identical
max |decoded − clipped model| per signal: 0.05 for 0.1-scaled, 0.5 for 1-scaled  (= half LSB, round-to-nearest)
mean error ≈ 0 (no truncation bias)
```
✅ cantools rounds to nearest, the per-message offsets (0–4.7 ms) keep the timestamps unique and ordered, and
the BLF round trip is exact. Unknown IDs are ignored by `decode_frames` (tested).

### B1 (bug): MF4 resampling invents DTC codes and states
`write_mf4` stores every channel as `float64`, and `read_mf4` resamples to 10 ms with
`to_dataframe(raster=0.01)`. asammdf interpolates float channels **linearly**, so at every transition
of a discrete signal you get values between the two levels:
```
DTC_Code     non-integer samples: 217.1 626.8 1036.5 1446.2 1855.9 2265.6 2675.3 3085.0 …
State        1.8 2.1 2.9 3.9
DTC_Active / ErrorCount / DerateActive   0.1 … 0.9
```
An agent reading the MF4 would see 9 DTC codes that don't exist and a state 1.8 (≈"Ready").
`DTC_Code` is the worst case: it is a code, not a quantity, so any interpolation is meaningless.
*Fix (any one):*
1. in `write_mf4`, store signals with `scale == 1 and offset == 0` (or with `choices`, or with `length ≤ 16` and an
   integer type) as integer dtype; asammdf uses "previous sample" interpolation for integers by default;
2. or `mdf.configure(float_interpolation=0)` before `to_dataframe` (step-hold for all, also fine for 10 ms data);
3. and attach the VAL_ table as an MF4 conversion (`conversion={"val_0": 0, "text_0": "Off", …}`) for State.

---

## 5. Test quality (`tests/test_week1.py`)

Good coverage of the happy path and one headline signature per fault. Gaps closed in `tests/test_verify.py`:
- DBC: bit overlap/DLC, representable ranges, VAL_ table vs produced states, model values within DBC ranges.
- Codec: half-LSB error bound for **every** signal (the old test only checks Speed_rpm), BLF timestamp/payload
  identity, unknown IDs, MF4 enum integrity.
- Model: fault-free prefix identical to nominal, software faults don't touch physics, derate formula, torque ≤ limit,
  State logic, DTC debounce (1 s), DTC heal (10 K hysteresis, latched code, ErrorCount), Kp oscillation band 2–20 Hz,
  anti-windup, derate chatter.
- Ground truth: no undeclared symptoms per fault, overrides vs root cause, ground_truth.json content,
  case-folder leakage, `knowledge/parameters.csv` agreeing with `Calibration` (passes now; keeps the RAG
  context and the simulator in sync from now on).

Weak spots that remain in `test_week1.py` (not changed, as instructed):
- `test_kp_too_high_oscillates` compares diff-std, which also grows with any noise; the frequency-band test is more specific.
- All signature tests run on the *model* arrays, not on the decoded MF4 that the agent will actually read
  (B1 shows the two can differ). Run at least one signature test per fault on `read_mf4(...)` output.
- Only seed 3 is tested; R2/R8 show seed sensitivity. A parametrised seed sweep (0–4) on the signature tests costs ~15 s.

---

## Nits
- **N1** `State` 1 "Ready" is in the VAL_ table but never produced (Enable 0 → state 0 "Off"). Either produce Ready
  (enabled, |speed req| = 0) or drop it.
- **N2** Single DTC slot: while 0x1002 is active, a motor overtemp is not recorded (and vice versa). Fine for now;
  document it ("one active DTC at a time") or use a small DTC list.
- **N3** Inverter DTC uses the *true* `T_inv` with no debounce, while the motor DTC uses the measured value with a 1 s
  debounce. Use `InverterTemp` measured + 1 s debounce for symmetry.
- **N4** `Cth_motor` 4 kJ/K is light for a 250 Nm machine (τ = 200 s is the real design choice; fine, but note it in the
  manual so nobody "corrects" it).
- **N5** DBC has no `BA_ "GenMsgCycleTime"` attributes (cycle times only in comments; `msg.cycle_time` is None). Tools like
  a message-timeout detector (0x4D02 idea) would want them. Also no `VAL_` for `DTC_Code` (0x1001/0x1002 only in a comment).
- **N6** Fault magnitudes (130 Nm, 0.25 K/s, ×1.25) and the fault behaviour are hard-coded on `f.name` in
  `edrive.py`; `Fault` objects with other names or magnitudes silently do nothing. Move magnitudes into `Fault`
  (e.g. `params: dict`) so the description and the behaviour can't drift apart.
- **N7** BLF/MF4 timestamps start at 0 s (BLF header date 1970). Real logs carry an absolute start time;
  harmless, but set `MDF.start_time` / BLF start to a fixed date for realism.

## Reproduce
```bash
cd can-diag-agent
.venv/bin/pytest -q -rxX tests/test_verify.py
```
