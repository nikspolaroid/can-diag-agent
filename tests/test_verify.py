"""Independent verification of week 1 (see docs/verification_week1.md).

All findings B1, B2, R1-R8 are fixed; the tests that documented them now guard the fixes.
"""
import csv
import json
from pathlib import Path

import numpy as np
import pytest

from machine.can_io import (PERIODS, decode_frames, encode_frames, load_dbc, read_log,
                            read_mf4, write_blf, write_mf4)
from machine.edrive import simulate
from machine.faults import FAULTS
from machine.generate import generate_case, load_ground_truth
from machine.params import DTC_INVERTER_OVERTEMP, DTC_MOTOR_OVERTEMP, Calibration, Plant

ROOT = Path(__file__).resolve().parents[1]
SEED = 0


@pytest.fixture(scope="module")
def db():
    return load_dbc()


@pytest.fixture(scope="module")
def runs():
    return {name: simulate(name, duration=600, seed=SEED) for name in FAULTS}


@pytest.fixture(scope="module")
def drift_roundtrip(tmp_path_factory, runs, db):
    """temp_sensor_drift has the richest content (derate, DTC, state 4)."""
    d = tmp_path_factory.mktemp("rt")
    r = runs["temp_sensor_drift"]
    frames = encode_frames(r["t"], r["signals"], db)
    write_blf(frames, d / "x.blf")
    back = read_log(d / "x.blf")
    dec = decode_frames(back, db)
    write_mf4(dec, d / "x.mf4", db)
    return {"run": r, "frames": frames, "back": back, "dec": dec, "mf4": d / "x.mf4"}


# --------------------------------------------------------------------------- DBC
def test_dbc_no_bit_overlap_and_fits_dlc(db):
    for m in db.messages:
        used = {}
        for s in m.signals:
            assert s.byte_order == "little_endian"
            for b in range(s.start, s.start + s.length):
                assert b not in used, f"{m.name}.{s.name} overlaps {used[b]} at bit {b}"
                assert b < 8 * m.length
                used[b] = s.name


def test_dbc_declared_range_is_representable(db):
    """[min|max] in the DBC must be reachable by the raw integer, else clipping lies."""
    for m in db.messages:
        for s in m.signals:
            lo_raw = -(2 ** (s.length - 1)) if s.is_signed else 0
            hi_raw = 2 ** (s.length - 1) - 1 if s.is_signed else 2 ** s.length - 1
            assert s.minimum >= lo_raw * s.scale + s.offset - 1e-9, s.name
            assert s.maximum <= hi_raw * s.scale + s.offset + 1e-9, s.name


def test_state_value_table_covers_model_states(db, runs):
    choices = db.get_message_by_name("DriveStatus").get_signal_by_name("State").choices
    produced = set()
    for r in runs.values():
        produced |= set(np.unique(r["signals"]["State"]).astype(int))
    assert produced <= set(choices)


def test_model_values_within_dbc_ranges(db, runs):
    for name, r in runs.items():
        for m in db.messages:
            for s in m.signals:
                v = r["signals"][s.name]
                assert v.min() >= s.minimum and v.max() <= s.maximum, (name, s.name, v.min(), v.max())


# ------------------------------------------------------------- encode / BLF / MF4
def test_encode_decode_error_within_half_lsb(drift_roundtrip, db):
    r, dec = drift_roundtrip["run"], drift_roundtrip["dec"]
    for name, period in PERIODS.items():
        for s in db.get_message_by_name(name).signals:
            ref = np.clip(r["signals"][s.name][::period], s.minimum, s.maximum)
            got = dec[name][s.name].to_numpy(dtype=float)
            assert len(got) == len(ref)
            assert np.max(np.abs(got - ref)) <= s.scale / 2 + 1e-9, s.name


def test_blf_preserves_order_timestamps_and_payload(drift_roundtrip):
    frames, back = drift_roundtrip["frames"], drift_roundtrip["back"]
    ts = np.array([m.timestamp for m in frames])
    tb = np.array([m.timestamp for m in back])
    assert np.all(np.diff(ts) > 0), "frames share timestamps or are unsorted"
    assert np.all(np.diff(tb) > 0)
    assert np.max(np.abs(tb - ts)) < 1e-6
    assert all(a.arbitration_id == b.arbitration_id and a.data == b.data for a, b in zip(frames, back))


def test_decode_ignores_unknown_ids(db):
    import can
    m = can.Message(timestamp=0.0, arbitration_id=0x7FF, data=bytes(8), is_extended_id=False)
    assert decode_frames([m], db) == {}


def test_mf4_continuous_signals_match_decoded(drift_roundtrip):
    df = read_mf4(drift_roundtrip["mf4"])
    dec = drift_roundtrip["dec"]["Thermal"]["MotorTemp_degC"]
    # resampled to 10 ms; values must stay within the decoded envelope
    assert df["MotorTemp_degC"].min() >= dec.min() - 1e-9
    assert df["MotorTemp_degC"].max() <= dec.max() + 1e-9


def test_mf4_discrete_signals_stay_integer(drift_roundtrip):
    df = read_mf4(drift_roundtrip["mf4"])
    for c in ("DTC_Code", "DTC_Active", "State", "DerateActive", "ErrorCount", "Enable"):
        v = df[c].to_numpy()
        assert np.all(v == np.round(v)), f"{c} has interpolated values {np.unique(v[v != np.round(v)])[:5]}"
    assert set(np.unique(df["DTC_Code"])) <= {0, DTC_MOTOR_OVERTEMP, DTC_INVERTER_OVERTEMP}


# ------------------------------------------------------------------- model logic
def test_fault_free_prefix_identical_to_nominal(runs):
    """Same seed -> same drive cycle and noise; a fault must not change anything before t_fault."""
    nom = runs["nominal"]
    for name in ("frozen_signal", "temp_sensor_drift", "overload"):
        r = runs[name]
        pre = r["t"] < r["fault"].t_fault
        for k, v in nom["signals"].items():
            assert np.array_equal(r["signals"][k][pre], v[pre]), (name, k)


def test_software_faults_do_not_touch_physics(runs):
    # frozen_signal only affects what is sent on CAN. scaling_bug is excluded on purpose:
    # the VCU closes the speed loop on the wrong CAN speed, so the real shaft slows down (R7).
    nom = runs["nominal"]["truth"]
    for name in ("frozen_signal",):
        tr = runs[name]["truth"]
        assert np.array_equal(tr["Speed_true_rpm"], nom["Speed_true_rpm"]), name
        assert np.array_equal(tr["MotorTemp_true_degC"], nom["MotorTemp_true_degC"]), name


def test_derate_limit_follows_formula(runs):
    r = runs["derate_threshold_low"]
    cal = Calibration(**r["calibration"])
    T = r["signals"]["MotorTemp_degC"]           # equals the inverter-internal T_m_meas (no freeze here)
    span = cal.T_derate_full_degC - cal.T_derate_start_degC
    expected = cal.TorqueMax_Nm * np.clip((cal.T_derate_full_degC - T) / span, 0.2, 1.0)
    assert np.allclose(r["signals"]["TorqueLimit_Nm"], expected)


def test_torque_never_exceeds_limit(runs):
    for name, r in runs.items():
        s = r["signals"]
        # applied torque (+0.3 Nm noise, 5 ms lag) must respect the limit within noise/lag
        assert np.max(np.abs(s["Torque_Nm"]) - s["TorqueLimit_Nm"]) < 3.0, name


def test_state_consistent_with_flags(runs):
    for name, r in runs.items():
        s = r["signals"]
        en = s["Enable"] == 1
        exp = np.where(~en, 0, np.where(s["DTC_Active"] == 1, 4, np.where(s["DerateActive"] == 1, 3, 2)))
        assert np.array_equal(s["State"], exp), name


def test_dtc_debounce_one_second(runs):
    r = runs["temp_sensor_drift"]
    s, t = r["signals"], r["t"]
    k_set = int(np.argmax(s["DTC_Active"] > 0))
    assert s["DTC_Code"][k_set] == DTC_MOTOR_OVERTEMP
    win = s["MotorTemp_degC"][k_set - 99:k_set + 1]    # 1 s = 100 x 10 ms ending at the set sample
    assert np.all(win > r["calibration"]["OverTemp_DTC_degC"])
    assert s["ErrorCount"].max() == 1


def test_dtc_heals_with_10k_hysteresis_and_code_stays_latched():
    # fast motor thermal model (tau 15 s) + low DTC threshold, derating disabled, so the
    # temperature crosses the DTC set and heal thresholds several times in 300 s
    cal = Calibration(OverTemp_DTC_degC=80.0, T_derate_start_degC=200.0, T_derate_full_degC=230.0)
    r = simulate("nominal", duration=300, seed=SEED, calibration=cal, plant=Plant(Cth_motor=300.0))
    s = r["signals"]
    act = s["DTC_Active"]
    rises = np.flatnonzero(np.diff(act) > 0) + 1
    falls = np.flatnonzero(np.diff(act) < 0) + 1
    assert len(rises) >= 1 and len(falls) >= 1, "scenario did not exercise heal"
    assert np.all(s["MotorTemp_degC"][falls] < cal.OverTemp_DTC_degC - 10)
    assert np.all(s["DTC_Code"][falls] == DTC_MOTOR_OVERTEMP)       # latched after heal
    assert s["ErrorCount"].max() == len(rises)


def test_kp_too_high_oscillates_in_2_to_20_hz_band(runs):
    s = runs["kp_too_high"]["signals"]
    x = s["TorqueReq_Nm"][s["SpeedReq_rpm"] > 1000][:4096]
    x = (x - x.mean()) * np.hanning(x.size)
    f = np.fft.rfftfreq(x.size, 0.01)
    f_peak = f[np.argmax(np.abs(np.fft.rfft(x))[1:]) + 1]
    assert 2.0 < f_peak < 20.0


def test_antiwindup_respects_derate_limit(runs):
    def overshoot(r):
        return np.max((r["truth"]["Speed_true_rpm"] - r["signals"]["SpeedReq_rpm"])[r["t"] > 5])
    nom = overshoot(runs["nominal"])
    for name in ("temp_sensor_drift", "overload"):
        assert overshoot(runs[name]) < 1.7 * nom, name


def test_derate_flag_does_not_chatter(runs):
    d = runs["derate_threshold_low"]["signals"]["DerateActive"]
    assert np.abs(np.diff(d)).sum() < 20


# ------------------------------------------------- ground truth vs. actual symptoms
def _speed_dev_s(r, thr=200.0):
    # what the agent can observe: request vs. the speed reported on CAN
    dev = np.abs(r["signals"]["SpeedReq_rpm"] - r["signals"]["Speed_rpm"])[r["t"] > 5]
    return np.sum(dev > thr) * Plant().Ts_ctrl


def _at_current_limit(r):
    p, cal = Plant(), Calibration(**r["calibration"])
    return r["signals"]["PhaseCurrent_A"].max() > 0.98 * cal.TorqueMax_Nm / p.kt


def test_nominal_has_no_symptoms(runs):
    r = runs["nominal"]
    assert _speed_dev_s(r) == 0 and not _at_current_limit(r)


@pytest.mark.parametrize("name", [n for n in FAULTS if n != "nominal"])
def test_no_undeclared_symptoms(runs, name):
    """Every strong symptom a fault produces should be listed in expected_symptoms."""
    r = runs[name]
    s, exp = r["signals"], set(FAULTS[name].all_symptoms)
    observed = set()
    if _speed_dev_s(r) > 5:
        observed.add("deviation:SpeedReq_rpm-Speed_rpm")
    if _at_current_limit(r):
        observed.add("limit:PhaseCurrent_A")
    if s["DerateActive"].mean() > 0.05:
        observed.add("derating")
    for code in set(np.unique(s["DTC_Code"]).astype(int)) - {0}:
        observed.add(f"dtc:0x{code:04X}".replace("0X", "0x"))
    observed = {o.lower() for o in observed}
    missing = observed - {e.lower() for e in exp}
    assert not missing


# ------------------------------------------------------------- benchmark hygiene
def test_case_folder_does_not_leak_ground_truth(tmp_path):
    case = generate_case("kp_too_high", seed=0, cases_dir=tmp_path / "cases", duration=5)
    visible = [case.name] + [p.name for p in case.iterdir()]
    assert not any("kp_too_high" in v or "ground_truth" in v for v in visible)


def test_fault_overrides_match_root_cause():
    for f in FAULTS.values():
        if f.calibration_overrides:
            assert set(f.calibration_overrides) == {f.root_cause}, f.name


def test_ground_truth_json_complete(tmp_path):
    case = generate_case("overload", seed=1, cases_dir=tmp_path / "cases", duration=5)
    gt = load_ground_truth(case)
    assert gt["t_fault_s"] == 120.0 and gt["fault_class"] == "application" and gt["seed"] == 1
    assert gt["calibration_used"] == Calibration().as_dict()


@pytest.mark.skipif(not (ROOT / "knowledge" / "parameters.csv").exists(), reason="knowledge/ not written yet")
def test_knowledge_parameters_match_model():
    """RAG context must agree with the simulator, else the agent flags the nominal Kp as wrong (R4)."""
    cal = Calibration().as_dict()
    with open(ROOT / "knowledge" / "parameters.csv") as fh:
        rows = {r["name"]: r for r in csv.DictReader(fh)}
    for name, val in cal.items():
        if name in rows:
            assert float(rows[name]["nominal"]) == pytest.approx(val), name
            assert float(rows[name]["min"]) <= val <= float(rows[name]["max"]), name
