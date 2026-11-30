"""CAN encode/decode and logging: physical signals <-> raw frames <-> BLF / MF4."""
from __future__ import annotations

from pathlib import Path

import can
import cantools
import numpy as np
import pandas as pd
from asammdf import MDF, Signal

DBC_PATH = Path(__file__).with_name("edrive.dbc")

# message name -> period in units of 10 ms
PERIODS = {"DriveCmd": 1, "DriveStatus": 1, "Electrical": 1, "Thermal": 10, "Diag": 10}
# small per-message offsets so frames don't share timestamps (like a real bus)
OFFSETS_S = {"DriveCmd": 0.0, "DriveStatus": 0.0012, "Electrical": 0.0021,
             "Thermal": 0.0033, "Diag": 0.0047}


def load_dbc(path: Path = DBC_PATH) -> cantools.database.Database:
    return cantools.database.load_file(str(path))


def _clip(sig: cantools.database.Signal, value: float) -> float:
    lo = sig.minimum if sig.minimum is not None else -np.inf
    hi = sig.maximum if sig.maximum is not None else np.inf
    return float(min(max(value, lo), hi))


def encode_frames(t: np.ndarray, signals: dict[str, np.ndarray], db=None) -> list[can.Message]:
    """Turn sampled physical values into time-ordered CAN frames."""
    db = db or load_dbc()
    frames: list[can.Message] = []
    for name, period in PERIODS.items():
        msg = db.get_message_by_name(name)
        for k in range(0, len(t), period):
            values = {s.name: _clip(s, signals[s.name][k]) for s in msg.signals}
            data = msg.encode(values, scaling=True, strict=False)
            frames.append(can.Message(timestamp=float(t[k]) + OFFSETS_S[name],
                                      arbitration_id=msg.frame_id, data=data,
                                      is_extended_id=False, channel=0))
    frames.sort(key=lambda m: m.timestamp)
    return frames


def write_blf(frames: list[can.Message], path: Path) -> None:
    with can.BLFWriter(str(path)) as w:
        for m in frames:
            w.on_message_received(m)


def read_log(path: Path) -> list[can.Message]:
    return list(can.LogReader(str(path)))


def decode_frames(frames, db=None) -> dict[str, pd.DataFrame]:
    """Decode raw frames into one DataFrame per message, indexed by time [s]."""
    db = db or load_dbc()
    rows: dict[str, list] = {}
    for m in frames:
        try:
            msg = db.get_message_by_frame_id(m.arbitration_id)
        except KeyError:
            continue                        # unknown ID: ignore, like a real tool
        d = msg.decode(m.data, decode_choices=False)
        d["t"] = m.timestamp
        rows.setdefault(msg.name, []).append(d)
    return {name: pd.DataFrame(r).set_index("t") for name, r in rows.items()}


def write_mf4(decoded: dict[str, pd.DataFrame], path: Path, db=None) -> None:
    """Store decoded physical signals in MF4 (one channel group per message)."""
    db = db or load_dbc()
    mdf = MDF(version="4.10")
    for name, df in decoded.items():
        msg = db.get_message_by_name(name)
        sigs = [Signal(samples=df[s.name].to_numpy(dtype=float),
                       timestamps=df.index.to_numpy(dtype=float),
                       name=s.name, unit=s.unit or "", comment=s.comment or "")
                for s in msg.signals]
        mdf.append(sigs, comment=name)
    mdf.save(str(path), overwrite=True)


def read_mf4(path: Path, raster: float | None = 0.01) -> pd.DataFrame:
    """Load an MF4 into a single time-aligned DataFrame (resampled to `raster` s)."""
    with MDF(str(path)) as mdf:
        return mdf.to_dataframe(raster=raster, time_from_zero=False)
