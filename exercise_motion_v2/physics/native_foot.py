"""Native foot geometry asset: loader (the only file access in physics) and pure parsing.

The asset holds, per side, the heel and toe material marker offsets in the ankle->foot bone frame, the
reference ankle->foot length they were measured on and the model-derived foot width.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

import numpy as np

ASSET = Path(__file__).parent / "assets" / "native_foot_geometry_v1.json"
SCHEMA = "native_foot_geometry_v1"


@dataclass(frozen=True)
class NativeFoot:
    reference_length_m: float       # ankle -> foot-joint bone length the offsets were measured on
    heel_local_m: np.ndarray        # (3,) heel marker, in (forward, lateral, up) from the ankle
    toe_local_m: np.ndarray         # (3,) toe marker, same frame
    width_m: float | None           # full foot width; None = estimate from foot length


def parse_native_feet(payload: Mapping) -> dict[str, NativeFoot]:
    """Validate an asset payload (``sides`` -> geometry) and return per-side NativeFoot."""
    if payload.get("schema", SCHEMA) != SCHEMA:
        raise ValueError("unsupported native foot geometry schema")
    feet = {}
    for side in ("left", "right"):
        row = payload["sides"][side]
        length = float(row["ankleToFootJointLengthMeters"])
        heel = np.asarray(row["heelFromAnkleLocalMeters"], dtype=float)
        toe = np.asarray(row["toeFromAnkleLocalMeters"], dtype=float)
        width = (row.get("footProfile") or {}).get("widthMeters")
        if not math.isfinite(length) or length <= 0 or heel.shape != (3,) or toe.shape != (3,) \
                or not np.isfinite([*heel, *toe]).all():
            raise ValueError(f"invalid native foot geometry for {side}")
        feet[side] = NativeFoot(length, heel, toe, None if width is None else float(width))
    return feet


def load_native_feet(path: Path = ASSET) -> dict[str, NativeFoot]:
    return parse_native_feet(json.loads(Path(path).read_text()))


def native_foot_payload() -> dict:
    """Serialize the uncalibrated model geometry used for sole checks."""
    asset = json.loads(ASSET.read_text())
    parse_native_feet(asset)
    return {"version": 1, **{key: asset[key] for key in ("source", "modelSha256", "sides")}}
