"""The agent's context (knowledge/) must describe the machine that is actually simulated."""
import csv
import re
from pathlib import Path

import pytest

from machine.faults import FAULTS
from machine.params import (DTC_INVERTER_OVERTEMP, DTC_MOTOR_OVERTEMP,
                            INVERTER_OVERTEMP_DEGC, Calibration, Plant)

KB = Path(__file__).resolve().parents[1] / "knowledge"
TEXT_FILES = sorted(KB.rglob("*.md")) + sorted(KB.rglob("*.csv"))


def _rows(name):
    with open(KB / name, newline="") as f:
        return list(csv.DictReader(f))


def test_parameter_table_matches_calibration_defaults():
    rows = {r["name"]: r for r in _rows("parameters.csv")}
    cal = Calibration().as_dict()
    assert set(rows) == set(cal)
    for name, value in cal.items():
        r = rows[name]
        assert float(r["nominal"]) == pytest.approx(value), name
        assert float(r["min"]) <= value <= float(r["max"]), name


def test_dtc_catalogue_matches_model():
    codes = {int(r["code"], 16) for r in _rows("dtc_catalogue.csv")}
    assert codes == {0, DTC_MOTOR_OVERTEMP, DTC_INVERTER_OVERTEMP}
    inv = next(r for r in _rows("dtc_catalogue.csv") if int(r["code"], 16) == DTC_INVERTER_OVERTEMP)
    assert f"{INVERTER_OVERTEMP_DEGC:.0f}" in inv["set_condition"]


@pytest.mark.parametrize("path", TEXT_FILES, ids=lambda p: str(p.relative_to(KB)))
def test_only_real_dtcs_are_mentioned(path):
    allowed = {"0x0000", "0x1001", "0x1002",
               "0x100", "0x200", "0x210", "0x300", "0x400"}       # DTCs + CAN IDs
    found = set(re.findall(r"0x[0-9A-Fa-f]{3,4}\b", path.read_text()))
    assert found <= allowed, f"unknown codes {found - allowed}"


@pytest.mark.parametrize("path", TEXT_FILES, ids=lambda p: str(p.relative_to(KB)))
def test_no_answer_key_leak(path):
    text = path.read_text()
    # fault ids like `kp_too_high` must not appear; plain domain words ("overload") are fine
    leaked = [n for n in FAULTS if n != "nominal" and (f"`{n}`" in text or ("_" in n and n in text))]
    assert not leaked, f"injected-fault names in agent context: {leaked}"


def test_coolant_temperature_documented():
    assert f"{Plant().T_coolant:.0f} °C" in (KB / "machine_manual.md").read_text()
