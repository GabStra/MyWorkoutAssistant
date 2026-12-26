"""Checks against what the exercise requires, never against the reconstruction it came from.

The other motion gates are relative to the temporal reference, so a noisy reference licenses a noisy result.
These read only the candidate and the contract's own statements.
"""
from __future__ import annotations

import numpy as np

from ..contacts import TRUNK_TARGETS, chosen_contacts, runs_cyclic
from ..contracts import Check
from .policy import SUPPORT_SLIDE_BODY_RATIO

OWNER = "validate.intent"
# A limb end that reverses nothing yet nearly stops between two faster stretches has stalled.
STALL_SHARE = .3        # speed below this share of the slower neighbouring peak
MIN_PEAK_MPS = .25      # slower travel than this is drift, not a stroke
NEIGHBOURHOOD_S = .35
SAME_WAY_COS = .7       # carrying on in the direction it was going; a turn-around or a hold is not a stall
MOVING_ENDS = ("left_wrist", "right_wrist", "left_ankle", "right_ankle")


def stalls(joints: np.ndarray, names, fps: float) -> dict[str, list[float]]:
    """Seconds at which each limb end stops partway through a stroke and carries on the same way."""
    out = {}
    reach = max(2, int(round(NEIGHBOURHOOD_S * fps)))
    for name in MOVING_ENDS:
        if name not in names:
            continue
        step = np.diff(joints[:, list(names).index(name)], axis=0) * fps
        speed = np.linalg.norm(step, axis=1)
        for i in range(reach, len(speed) - reach):
            if speed[i] > speed[i - 1] or speed[i] >= speed[i + 1]:
                continue
            a = i - reach + int(speed[i - reach:i].argmax())
            b = i + 1 + int(speed[i + 1:i + 1 + reach].argmax())
            peak = min(speed[a], speed[b])
            if peak < MIN_PEAK_MPS or speed[i] > STALL_SHARE * peak:
                continue
            if step[a] @ step[b] > SAME_WAY_COS * speed[a] * speed[b]:
                out.setdefault(name, []).append(round(i / fps, 2))
    return out


def support_drift(joints: np.ndarray, names, bearing) -> dict[str, float]:
    """Metres each weight-bearing joint wanders: what carries the body throughout must stay where it is."""
    index = list(names).index
    return {name: round(float(np.linalg.norm(np.ptp(np.percentile(
        joints[:, index(name)], (2, 98), axis=0), axis=0))), 3) for name in bearing if name in names}


def bearing_joints(names, rows, observed, reference: np.ndarray, stepping=()) -> tuple[str, ...]:
    """Joints that carry the body throughout: declared to bear on a fixed support, or seen planted all along.

    Sides of a one-sided declaration are chosen on ``reference``, never on the candidate being judged.
    """
    bearing = {name for name, mask in (observed or {}).items() if name in names and np.all(mask)}
    for row, joints in chosen_contacts(rows, reference, names):
        if row[2] in TRUNK_TARGETS and row[4] == "bears" and row[5] == "throughout":
            bearing.update(joints)
    # a foot seen stepping does not stay in one place, whatever the definition declared
    moved = {f"{joint.removesuffix('_foot')}_{part}" for joint in stepping for part in ("foot", "ankle")}
    return tuple(sorted(bearing - moved))


def intent_checks(joints: np.ndarray, names, fps: float, bearing, *, planted=None, cyclic=True, lateral_step=False) -> tuple[Check, ...]:
    """A stroke is never broken by a stall, and a support stays within the published slide of a planted foot."""
    names = list(names)
    halts = sum(len(at) for at in stalls(joints, names, fps).values())
    checks = (Check("limb_stalls", halts == 0, float(halts), 0.0, OWNER),)
    # Sliding is travel across the ground plane; travel toward the support is penetration or gap, judged elsewhere.
    horizontal = joints * [1., 0., 1.]
    drift = support_drift(horizontal, names, bearing)
    for name, mask in (planted or {}).items():
        # A step can change places only in flight. Use the source clock, never the output's own movement.
        if len(mask) != len(joints):
            raise ValueError(f"contact clock differs from joint clock for {name}")
        for frames in runs_cyclic(mask if cyclic else np.r_[mask, False]):
            travel = support_drift(horizontal[frames], names, (name,))
            drift[name] = max(drift.get(name, 0.), travel[name])
    if lateral_step:
        # Measure stagger relative to a single anatomical heading, never the rotating feet.
        span = lambda part: horizontal[:, names.index("left_" + part)] - horizontal[:, names.index("right_" + part)]
        forward = np.cross(np.median(span("hip"), axis=0), [0., 1., 0.])
        length = np.linalg.norm(forward)
        if length < 1e-6:
            raise ValueError("lateral step has no horizontal hip axis")
        stagger = float(np.max(np.abs(span("ankle") @ (forward / length))))
        trunk = np.linalg.norm(joints[:, names.index("neck")] - joints[:, names.index("pelvis")], axis=1)
        limit = SUPPORT_SLIDE_BODY_RATIO * float(np.median(trunk))
        checks += (Check("lateral_step_depth_m", stagger <= limit, stagger, limit, OWNER),)
    if drift:
        trunk = np.linalg.norm(joints[:, names.index("neck")] - joints[:, names.index("pelvis")], axis=1)
        limit = SUPPORT_SLIDE_BODY_RATIO * float(np.median(trunk))
        worst = max(drift.values())
        checks += (Check("support_drift_m", worst <= limit, worst, limit, OWNER),)
    return checks
