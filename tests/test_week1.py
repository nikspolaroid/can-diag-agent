"""Week 1: DBC, encode/decode round trip, logging, and that each fault leaves its signature."""
import json

import numpy as np
import pytest

from machine.can_io import (decode_frames, encode_frames, load_dbc, read_log, read_mf4,
                            write_blf, write_mf4)
from machine.edrive import simulate
from machine.faults import FAULTS
from machine.generate import generate_case


@pytest.fixture(scope="module")
def db():
    return load_dbc()


@pytest.fixture(scope="module")
def runs():
    return {name: simulate(name, duration=600, seed=3) for name in FAULTS}


def test_dbc_layout(db):
    assert {m.name for m in db.messages} == {"DriveCmd", "DriveStatus", "Electrical", "Thermal", "Diag"}
    temp = db.get_signal_by_name("Thermal", "MotorTemp_degC") if hasattr(db, "get_signal_by_name") \
        else db.get_message_by_name("Thermal").get_signal_by_name("MotorTemp_degC")
    assert (temp.scale, temp.offset) == (0.1, -40)


def test_roundtrip_by_hand(db):
    msg = db.get_message_by_name("DriveStatus")
    data = msg.encode({"Speed_rpm": -1234, "Torque_Nm": 56.7, "TorqueLimit_Nm": 200.0,
                       "DerateActive": 1, "State": 3})
    # Speed_rpm: little endian signed 16 bit at bit 0 -> -1234 = 0xFB2E
    assert data[0:2] == bytes([0x2E, 0xFB])
    out = msg.decode(data, decode_choices=False)
    assert out["Speed_rpm"] == -1234 and out["Torque_Nm"] == pytest.approx(56.7)


def test_blf_and_mf4_roundtrip(tmp_path, db):
    res = simulate("nominal", duration=20, seed=0)
    frames = encode_frames(res["t"], res["signals"], db)
    assert len(frames) == 2000 * 3 + 200 * 2
    write_blf(frames, tmp_path / "x.blf")
    back = read_log(tmp_path / "x.blf")
    assert len(back) == len(frames)
    dec = decode_frames(back, db)
    sp = dec["DriveStatus"]["Speed_rpm"].to_numpy()
    assert np.max(np.abs(sp - np.round(res["signals"]["Speed_rpm"]))) <= 1   # 1 rpm resolution
    write_mf4(dec, tmp_path / "x.mf4", db)
    df = read_mf4(tmp_path / "x.mf4")
    assert "MotorTemp_degC" in df and len(df) > 1900


def _hold_mask(r):
    return r["t"] > 20


def test_nominal_is_healthy(runs):
    s = runs["nominal"]["signals"]
    assert s["DerateActive"].max() == 0 and s["DTC_Active"].max() == 0
    assert s["MotorTemp_degC"].max() < 100


def test_kp_too_high_oscillates(runs):
    std = lambda r: np.diff(r["signals"]["TorqueReq_Nm"][_hold_mask(r)]).std()
    assert std(runs["kp_too_high"]) > 20 * std(runs["nominal"])


def test_derate_threshold_low_derates_without_overtemp(runs):
    s = runs["derate_threshold_low"]["signals"]
    assert s["DerateActive"].mean() > 0.2 and s["MotorTemp_degC"].max() < 100


def test_scaling_bug_speed_implausible(runs):
    s = runs["scaling_bug"]["signals"]
    hi = s["SpeedReq_rpm"] > 2500
    ratio = np.median(s["Speed_rpm"][hi] / s["SpeedReq_rpm"][hi])
    assert ratio == pytest.approx(1.25, abs=0.03)


def test_frozen_signal_is_constant_after_fault(runs):
    r = runs["frozen_signal"]
    after = r["signals"]["MotorTemp_degC"][r["t"] > 210]
    assert np.ptp(after) == 0
    assert np.ptp(r["truth"]["MotorTemp_true_degC"][r["t"] > 210]) > 5


def test_sensor_drift_sets_dtc_while_true_temp_is_normal(runs):
    r = runs["temp_sensor_drift"]
    assert r["signals"]["DTC_Code"].max() == 0x1001
    assert r["truth"]["MotorTemp_true_degC"].max() < 100


def test_overload_real_overheat_and_derate(runs):
    r = runs["overload"]
    assert r["truth"]["MotorTemp_true_degC"].max() > 130
    assert r["signals"]["DerateActive"].mean() > 0.2
    assert r["signals"]["PhaseCurrent_A"].max() > 280


def test_generate_case_writes_ground_truth(tmp_path):
    case = generate_case("kp_too_high", seed=0, out_dir=tmp_path, duration=30)
    gt = json.loads((case / "ground_truth.json").read_text())
    assert gt["fault_class"] == "calibration" and gt["root_cause"] == "Kp_speed"
    assert (case / "raw.blf").exists() and (case / "signals.mf4").exists()
