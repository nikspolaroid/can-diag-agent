"""Generate reference cases: python -m machine.generate --out data --variants 1

Layout (the diagnosis pipeline only reads data/cases/; ground truth is for labelling and scoring):
  data/cases/<case_id>/raw.blf          raw CAN frames (what a logger records)
  data/cases/<case_id>/signals.mf4      decoded physical signals (what CANape/asammdf users work with)
  data/ground_truth/<case_id>.json      fault class, root cause, symptoms (benchmark only)
  data/ground_truth/index.csv           case_id -> fault, seed

case_id is an opaque hash of fault and seed, so neither the folder name nor its contents
reveal the answer.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path

from .can_io import decode_frames, encode_frames, load_dbc, write_blf, write_mf4
from .edrive import simulate
from .faults import FAULTS


def case_id(fault: str, seed: int) -> str:
    return "case_" + hashlib.sha1(f"{fault}:{seed}".encode()).hexdigest()[:8]


def generate_case(fault: str, seed: int, cases_dir: Path, gt_dir: Path | None = None,
                  duration: float = 600.0) -> Path:
    """Write one case. Returns the case folder; ground truth goes to `gt_dir`
    (default: a `ground_truth` folder next to `cases_dir`)."""
    gt_dir = gt_dir or cases_dir.parent / "ground_truth"
    db = load_dbc()
    res = simulate(fault, duration=duration, seed=seed)
    cid = case_id(fault, seed)
    case = cases_dir / cid
    case.mkdir(parents=True, exist_ok=True)
    gt_dir.mkdir(parents=True, exist_ok=True)
    frames = encode_frames(res["t"], res["signals"], db)
    write_blf(frames, case / "raw.blf")
    write_mf4(decode_frames(frames, db), case / "signals.mf4", db)
    f = res["fault"]
    gt = {"case_id": cid, "fault": f.name, "fault_class": f.fault_class,
          "root_cause": f.root_cause, "description": f.description,
          "t_fault_s": f.t_fault, "expected_symptoms": f.expected_symptoms,
          "secondary_symptoms": f.secondary_symptoms,
          "calibration_used": res["calibration"], "seed": seed, "duration_s": duration}
    (gt_dir / f"{cid}.json").write_text(json.dumps(gt, indent=2))
    return case


def load_ground_truth(case: Path, gt_dir: Path | None = None) -> dict:
    gt_dir = gt_dir or case.parent.parent / "ground_truth"
    return json.loads((gt_dir / f"{case.name}.json").read_text())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("data"), help="root; creates cases/ and ground_truth/")
    ap.add_argument("--variants", type=int, default=1, help="seeds per fault")
    ap.add_argument("--duration", type=float, default=600.0)
    ap.add_argument("--faults", nargs="*", default=list(FAULTS))
    a = ap.parse_args()
    cases_dir, gt_dir = a.out / "cases", a.out / "ground_truth"
    index = []
    for fault in a.faults:
        for seed in range(a.variants):
            case = generate_case(fault, seed, cases_dir, gt_dir, a.duration)
            index.append({"case_id": case.name, "fault": fault, "seed": seed})
            print("generated", case)
    with open(gt_dir / "index.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["case_id", "fault", "seed"])
        w.writeheader()
        w.writerows(index)


if __name__ == "__main__":
    main()
