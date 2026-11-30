"""Generate reference cases: python -m machine.generate --out data/cases --variants 1

Each case folder contains:
  raw.blf            raw CAN frames (what a logger records)
  signals.mf4        decoded physical signals (what CANape/asammdf users work with)
  ground_truth.json  fault class, root cause, expected symptoms (for benchmarking only;
                     never shown to the agent)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .can_io import decode_frames, encode_frames, load_dbc, write_blf, write_mf4
from .edrive import simulate
from .faults import FAULTS


def generate_case(fault: str, seed: int, out_dir: Path, duration: float = 600.0) -> Path:
    db = load_dbc()
    res = simulate(fault, duration=duration, seed=seed)
    case = out_dir / f"{fault}__s{seed}"
    case.mkdir(parents=True, exist_ok=True)
    frames = encode_frames(res["t"], res["signals"], db)
    write_blf(frames, case / "raw.blf")
    write_mf4(decode_frames(frames, db), case / "signals.mf4", db)
    f = res["fault"]
    gt = {"case_id": case.name, "fault": f.name, "fault_class": f.fault_class,
          "root_cause": f.root_cause, "description": f.description,
          "t_fault_s": f.t_fault, "expected_symptoms": f.expected_symptoms,
          "calibration_used": res["calibration"], "seed": seed, "duration_s": duration}
    (case / "ground_truth.json").write_text(json.dumps(gt, indent=2))
    return case


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("data/cases"))
    ap.add_argument("--variants", type=int, default=1, help="seeds per fault")
    ap.add_argument("--duration", type=float, default=600.0)
    ap.add_argument("--faults", nargs="*", default=list(FAULTS))
    a = ap.parse_args()
    for fault in a.faults:
        for seed in range(a.variants):
            print("generated", generate_case(fault, seed, a.out, a.duration))


if __name__ == "__main__":
    main()
