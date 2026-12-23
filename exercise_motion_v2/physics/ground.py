"""Floor contact: shoe sole height, floor level, contact decisions and contact runs.

Pipeline per foot: planted frames (observed contact when supplied, else geometric: toe quiet and low)
-> rest pitch -> shoe -> lowest sole vertex height. The floor is the median sole height over the
quietest frames, so the measured sole clearance is relative to a floor that no foot is forced onto.
Geometric and source-observed contact stay separate measures.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import numpy as np

from exercise_motion_v2.contracts import Contact

from .body import body_masks, joint_floor, lying, trunk_underside
from .geometry import joint_index
from .native_foot import NativeFoot
from .shoe import foot_scale, rest_pitch, shoe_vertices, sole_height

CONTACT_TOL_M = 0.02        # sole within 2 cm of the floor counts as geometric contact
SPEED_TOL_MPS = 0.25        # planted toe moves slower than this
SIDES = ("left", "right")


@dataclass(frozen=True)
class FootClearance:
    """Geometric and source-observed contact are kept as two separate measures."""
    side: str
    sole_height_m: np.ndarray             # (T,) lowest shoe vertex above floor; <0 = penetration
    geometric_contact: np.ndarray         # (T,) sole near floor and toe not travelling
    observed_contact: np.ndarray | None   # (T,) source-video evidence, or None when absent
    rest_pitch_rad: float | None
    vertices: np.ndarray                  # (T,V,3) shoe vertices used for the heights

    @property
    def in_contact(self) -> np.ndarray:
        """Contact decision: source evidence when present, else geometry."""
        return self.geometric_contact if self.observed_contact is None else self.observed_contact


def toe_speed(points: np.ndarray, names, side: str, fps: float) -> np.ndarray:
    toe = points[:, joint_index(names)[f"{side}_foot"]]
    if len(toe) < 2:
        return np.zeros(len(toe))
    return np.linalg.norm(np.gradient(toe, axis=0), axis=1) * fps


def _observed_for(side: str, observed: dict[str, np.ndarray] | None, frames: int) -> np.ndarray | None:
    for joint in (f"{side}_foot", f"{side}_ankle"):
        if observed and joint in observed:
            mask = np.asarray(observed[joint], dtype=bool)
            if mask.shape != (frames,):
                raise ValueError(f"observed contact for {joint} must have shape ({frames},)")
            return mask
    return None


def _quiet_low(points, names, side, fps) -> np.ndarray:
    """Frames where the toe is quiet and in the lower half of its own height range."""
    toe_y = points[:, joint_index(names)[f"{side}_foot"], 1]
    return (toe_speed(points, names, side, fps) <= SPEED_TOL_MPS) & (toe_y <= np.median(toe_y))


def foot_vertices(points, names, side, fps, observed, native: Mapping[str, NativeFoot]) -> tuple[np.ndarray, float | None]:
    """Sole vertices for one foot and its rest pitch (observed or quiet-low planted frames)."""
    planted = _observed_for(side, observed, len(points))
    pitch = rest_pitch(points, names, side, _quiet_low(points, names, side, fps) if planted is None else planted)
    return shoe_vertices(points, names, side, native, foot_scale(points, names)), pitch


def infer_floor(points: np.ndarray, names, fps: float, native: Mapping[str, NativeFoot], observed=None) -> float:
    """Floor y: median lowest-sole height over the quietest frames of the lowest foot."""
    masks = body_masks(observed, len(points))
    planted_foot = any(np.any(mask) for side in SIDES
                       if (mask := _observed_for(side, observed, len(points))) is not None)
    if masks and not planted_foot:
        return joint_floor(points, names, masks)
    lows, speeds = [], []
    for side in SIDES:
        vertices, _ = foot_vertices(points, names, side, fps, observed, native)
        lows.append(sole_height(vertices))
        speeds.append(toe_speed(points, names, side, fps))
    low, speed = np.min(lows, axis=0), np.min(speeds, axis=0)
    floor = float(np.median(low[speed <= np.median(speed)]))
    # Lying with the feet in the air: the trunk, not a raised sole, is what touches the floor.
    return min(floor, trunk_underside(points, names)) if lying(points, names) else floor


def foot_clearance(points: np.ndarray, names, fps: float, floor_y: float, native: Mapping[str, NativeFoot],
                   observed: dict[str, np.ndarray] | None = None) -> list[FootClearance]:
    out = []
    for side in SIDES:
        vertices, pitch = foot_vertices(points, names, side, fps, observed, native)
        height = sole_height(vertices) - floor_y
        planted = (height <= CONTACT_TOL_M) & (toe_speed(points, names, side, fps) <= SPEED_TOL_MPS)
        out.append(FootClearance(side, height, planted, _observed_for(side, observed, len(points)), pitch, vertices))
    return out


def runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Inclusive (start, end) index pairs of consecutive True values."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], mask.astype(int), [0]))))
    return [(int(a), int(b) - 1) for a, b in zip(edges[::2], edges[1::2])]


def floor_contacts(clearances: list[FootClearance]) -> tuple[Contact, ...]:
    """Contact targets the floor. Reconstruction error is a measurement, never an allowance."""
    return tuple(
        Contact(f"{c.side}_foot", "floor", a, b, 0.0)
        for c in clearances for a, b in runs(c.in_contact))
