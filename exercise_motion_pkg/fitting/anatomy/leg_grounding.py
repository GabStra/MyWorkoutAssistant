"""Solve grounded leg geometry at unchanged bone lengths."""
import numpy as np


def realize_leg_grounding(points, names, side, delta):
    """Lower one foot rigidly by ``delta`` (positive down) with a two-bone IK.

    The shoe is translated straight down (its world orientation and every bone
    length are preserved); the knee is re-solved against the fixed hip with the
    original ankle->toe heading.  Returns ``(points, reachable_mask)``.
    """
    from exercise_motion_pkg.leg_geometry import _flat_leg_pose, _source_knee_poles

    names = list(names)
    hip, knee, ankle, toe = (
        np.asarray(points[:, names.index(f"{side}_{part}")], dtype=float)
        for part in ("hip", "knee", "ankle", "foot"))
    delta = np.asarray(delta, dtype=float)
    thigh = float(np.median(np.linalg.norm(knee - hip, axis=1)))
    shin = float(np.median(np.linalg.norm(ankle - knee, axis=1)))
    foot = float(np.median(np.linalg.norm(toe - ankle, axis=1)))
    heading = (toe - ankle) / np.maximum(
        np.linalg.norm(toe - ankle, axis=1, keepdims=True), 1e-12)
    toe_target = toe - delta[:, None] * np.array([0.0, 1.0, 0.0])[None, :]
    flat_knees, flat_ankles, _, distance = _flat_leg_pose(
        hip, toe_target, heading, thigh, shin, foot,
        knee_poles=_source_knee_poles(hip, knee, ankle), source_axes=ankle - hip)
    reachable = distance <= thigh + shin + 1e-6
    out = np.array(points, dtype=float, copy=True)
    indexes = np.flatnonzero(reachable)
    out[indexes, names.index(f"{side}_knee")] = flat_knees[indexes]
    out[indexes, names.index(f"{side}_ankle")] = flat_ankles[indexes]
    out[indexes, names.index(f"{side}_foot")] = toe_target[indexes]
    return out, reachable
