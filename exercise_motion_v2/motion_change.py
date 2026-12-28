"""How far an imposed constraint moved a movement: elbow and knee range, limb travel and trunk direction.

A constraint drafted or guessed about an exercise (mirrored limbs, a sagittal trunk, a level bar) may tidy
camera noise and a person's own left-right difference. Beyond these limits it has replaced the movement with
another one, and is dropped.
"""
from __future__ import annotations

import numpy as np

ANGLE_DEG = 20.    # the most either end of an elbow's or knee's range may move
TRAVEL_CM = 15.    # the most a wrist's or ankle's travel about its shoulder or hip may change
TRUNK_DEG = 20.    # the most the mean pelvis-to-neck direction may turn
SEEN_SHARE = .3    # a side the camera saw this much less than its partner is not evidence of its own motion
LIMBS = {"arms": ("shoulder", "elbow", "wrist"), "legs": ("hip", "knee", "ankle")}


def _seen(visibility: dict, side: str, end: str) -> float:
    other = "right" if side == "left" else "left"
    mine, theirs = (max(visibility.get(f"{s}_{end}", 1.), 1e-3) ** 4 for s in (side, other))
    return mine / (mine + theirs)


def _limb(at, side: str, parts) -> tuple[float, float, float]:
    """(lowest, highest joint angle in degrees, travel in cm) of one limb, ignoring stray frames."""
    root, middle, end = (at(f"{side}_{part}") for part in parts)
    u, v = root - middle, end - middle
    norm = np.maximum(np.linalg.norm(u, axis=1) * np.linalg.norm(v, axis=1), 1e-12)
    low, high = np.percentile(np.degrees(np.arccos(np.clip(np.sum(u * v, axis=1) / norm, -1., 1.))), (2, 98))
    travel = np.linalg.norm(np.subtract(*np.percentile(end - root, (98, 2), axis=0)))
    return float(low), float(high), float(travel) * 100


def motion_change(before, after, visibility=()) -> dict[str, tuple[float, str]]:
    """``{"arms" | "legs" | "torso": (worst change as a share of its limit, description)}``.

    ``before`` and ``after`` give a joint's (T, 3) track by name. A value above 1 is beyond the limit.
    """
    seen, out = dict(visibility), {}
    for group, parts in LIMBS.items():
        worst = (0., "")
        for side in ("left", "right"):
            if _seen(seen, side, parts[2]) < SEEN_SHARE:
                continue
            old, new = _limb(before, side, parts), _limb(after, side, parts)
            angle = max(abs(new[0] - old[0]), abs(new[1] - old[1])) / ANGLE_DEG
            travel = abs(new[2] - old[2]) / TRAVEL_CM
            text = (f"{side} {parts[1]} {old[0]:.0f}-{old[1]:.0f} -> {new[0]:.0f}-{new[1]:.0f} deg, "
                    f"{parts[2]} travel {old[2]:.0f} -> {new[2]:.0f} cm")
            worst = max(worst, (float(max(angle, travel)), text))
        out[group] = worst
    trunk = [np.mean(at("neck") - at("pelvis"), axis=0) for at in (before, after)]
    cosine = trunk[0] @ trunk[1] / max(np.linalg.norm(trunk[0]) * np.linalg.norm(trunk[1]), 1e-12)
    turned = float(np.degrees(np.arccos(np.clip(cosine, -1., 1.))))
    out["torso"] = (turned / TRUNK_DEG, f"trunk turned {turned:.0f} deg")
    return out


def dropped_rule(rule: str, excess: float, what: str):
    """The source repair recording a rule not imposed: its change as a share of the limit, and what that was."""
    from .source.repair_record import Repair  # here: the source package imports what imports this module
    return Repair("constraint_dropped", rule, excess, 0., True, f"imposing it gave {what}")
