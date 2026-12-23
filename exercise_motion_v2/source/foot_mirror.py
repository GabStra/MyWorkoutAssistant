"""Undo a depth-mirrored foot.

A monocular reconstruction can flip the ankle-to-toe vector along the camera ray: it looks right in the video
and points the toe the wrong way in 3D. A side whose turnout about its own shin is implausible for most of the
clip is reflected along the view axis, which leaves its image projection exactly unchanged. It is applied only
when the reflected foot is plausible and a planted toe keeps its height.
"""
from __future__ import annotations

import numpy as np

from .repair_record import Repair
from .skeleton import index_of

TURNOUT_DEG = (-35.0, 70.0)   # about the shin, positive = toe out
MIN_IN_PLANE = 0.4            # share of the foot vector across the shin for turnout to be defined
BAD_SHARE, GOOD_SHARE = 0.6, 0.9
MAX_PLANTED_LIFT_M = 0.02


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def _turnout(foot, shin_up, across, outward):
    """(angle degrees, defined) of ``foot`` about the shin, from the leg's forward direction."""
    forward = np.cross(shin_up, across)
    ok = np.linalg.norm(forward, axis=1) > 0.3 * np.linalg.norm(across, axis=1)
    forward = _unit(forward)
    plane = foot - shin_up * np.sum(foot * shin_up, axis=1, keepdims=True)
    ok &= np.linalg.norm(plane, axis=1) > MIN_IN_PLANE * np.linalg.norm(foot, axis=1)
    side = _unit(np.cross(shin_up, forward))
    side *= np.sign(np.sum(side * across, axis=1, keepdims=True)) * outward
    return np.degrees(np.arctan2(np.sum(plane * side, axis=1), np.sum(plane * forward, axis=1))), ok


def _share_plausible(angle, ok):
    return float(np.mean((angle[ok] >= TURNOUT_DEG[0]) & (angle[ok] <= TURNOUT_DEG[1])))


def repair_mirrored_feet(points: np.ndarray, names, view_axis: np.ndarray,
                         planted: dict | None = None) -> tuple[np.ndarray, tuple[Repair, ...]]:
    """``view_axis`` is the camera's depth direction in world coordinates."""
    idx = index_of(names)
    if not {"left_hip", "right_hip"} <= idx.keys():
        return points, ()
    axis = _unit(np.asarray(view_axis, float))
    across = points[:, idx["right_hip"]] - points[:, idx["left_hip"]]
    out, records = points.copy(), []
    for side, outward in (("left", -1.0), ("right", 1.0)):
        joints = [f"{side}_{part}" for part in ("knee", "ankle", "foot")]
        if not set(joints) <= idx.keys():
            continue
        knee, ankle, toe = (points[:, idx[n]] for n in joints)
        shin_up = _unit(knee - ankle)
        foot = toe - ankle
        angle, ok = _turnout(foot, shin_up, across, outward)
        if ok.sum() < max(3, len(points) // 2):
            continue
        before = _share_plausible(angle, ok)
        if 1 - before < BAD_SHARE:
            continue
        flipped = foot - 2 * axis * (foot @ axis)[:, None]
        new_angle, new_ok = _turnout(flipped, shin_up, across, outward)
        after = _share_plausible(new_angle, new_ok) if new_ok.sum() >= ok.sum() // 2 else 0.0
        mask = np.zeros(len(points), bool)
        for name in joints[1:]:
            mask |= np.asarray((planted or {}).get(name, False))
        lift = float(np.abs((flipped - foot)[mask, 1]).max()) if mask.any() else 0.0
        reason = ("the reflected foot is not plausible either" if after < GOOD_SHARE else
                  f"a planted toe would change height by {lift:.3f} m" if lift > MAX_PLANTED_LIFT_M else "")
        if not reason:
            out[:, idx[joints[2]]] = ankle + flipped
        records.append(Repair("mirrored_foot", joints[2], 1 - before, 1 - after, not reason, reason))
    return out, tuple(records)
