"""Simulator: DBC, encode/decode round trip, logging, and that each fault leaves its signature."""
import numpy as np
import pytest

from machine.can_io import (decode_frames, encode_frames, load_dbc, read_log, read_mf4,
                            write_blf, write_mf4)
from machine.edrive import simulate
from machine.faults import FAULTS
from machine.generate import generate_case, load_ground_truth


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


def _power_ratio(s):
    """mechanical power from CAN speed and torque / DC power (about 0.97 when healthy)."""
    p_mech = s["Torque_Nm"] * s["Speed_rpm"] * 2 * np.pi / 60
    p_dc = s["DcVoltage_V"] * s["DcCurrent_A"]
    m = p_dc > 5000
    return np.median(p_mech[m] / p_dc[m])


def test_scaling_bug_speed_implausible(runs):
    r = runs["scaling_bug"]
    s, hi = r["signals"], r["signals"]["SpeedReq_rpm"] > 2500
    # the VCU regulates the (wrong) CAN speed onto the request ...
    assert np.median(s["Speed_rpm"][hi] / s["SpeedReq_rpm"][hi]) == pytest.approx(1.0, abs=0.02)
    # ... so the real shaft only turns at 0.8x, which only the power balance reveals
    assert np.median(r["truth"]["Speed_true_rpm"][hi] / s["SpeedReq_rpm"][hi]) == pytest.approx(0.8, abs=0.02)
    assert _power_ratio(s) / _power_ratio(runs["nominal"]["signals"]) == pytest.approx(1.25, abs=0.04)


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
    case = generate_case("kp_too_high", seed=0, cases_dir=tmp_path / "cases", duration=30)
    gt = load_ground_truth(case)
    assert gt["fault_class"] == "calibration" and gt["root_cause"] == "Kp_speed"
    assert (case / "raw.blf").exists() and (case / "signals.mf4").exists()


@pytest.mark.parametrize("seed", range(5))
def test_overload_ground_truth_has_margin_to_dtcs(seed):
    """Overload must stay >= 10 K below both DTC thresholds for every seed,
    otherwise a noise change silently adds a DTC that the ground truth doesn't list."""
    from machine.params import INVERTER_OVERTEMP_DEGC, Calibration
    s = simulate("overload", duration=600, seed=seed)["signals"]
    assert s["MotorTemp_degC"].max() <= Calibration().OverTemp_DTC_degC - 10
    assert s["InverterTemp_degC"].max() <= INVERTER_OVERTEMP_DEGC - 10
    assert s["DTC_Code"].max() == 0


def test_signatures_survive_the_mf4_file(tmp_path, db):
    """Check the drift case on what the diagnosis pipeline actually reads: the decoded MF4."""
    case = generate_case("temp_sensor_drift", seed=0, cases_dir=tmp_path / "cases")
    df = read_mf4(case / "signals.mf4")
    assert set(np.unique(df["DTC_Code"])) == {0, 0x1001}
    assert set(np.unique(df["State"])) <= {0, 2, 3, 4}
    assert df["MotorTemp_degC"].max() > 180 and df["DerateActive"].max() == 1
