"""The size of the defect each source correction targets, read from joints alone; lower is better."""
from __future__ import annotations

import numpy as np

from .bend_repair import CHAINS
from .foot_mirror import TURNOUT_DEG, _turnout
from .head import MAX_HEAD_TO_TORSO, MAX_HEAD_TURN_RATE
from .skeleton import bones, index_of
from .spine_fold import CHAIN, _kinks


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def _degrees(a, b):
    return np.degrees(np.arccos(np.clip(np.sum(_unit(a) * _unit(b), axis=-1), -1.0, 1.0)))


def head_implausibility(points, names, times) -> float:
    """Mean degrees per frame the neck->head vector leaves its cone or turns faster than a head can."""
    idx = index_of(names)
    base = idx.get("spine3", idx.get("spine2"))
    if base is None or not {"head", "neck"} <= idx.keys():
        return 0.0
    neck = points[:, idx["neck"]]
    offset = points[:, idx["head"]] - neck
    outside = np.maximum(_degrees(offset, neck - points[:, base]) - np.degrees(MAX_HEAD_TO_TORSO), 0.0)
    fast = np.maximum(_degrees(offset[1:], offset[:-1])
                      - np.degrees(MAX_HEAD_TURN_RATE) * np.maximum(np.diff(times), 1e-6), 0.0)
    return float(outside.mean() + (fast.mean() if len(fast) else 0.0))


def skeleton_inconsistency(points, names) -> float:
    """Metres bones change length over time or differ between left and right: a rigid symmetric body has none."""
    idx = index_of(names)
    lengths = {names[c]: np.linalg.norm(points[:, c] - points[:, p], axis=-1) for c, p in bones(names)}
    wobble = sum(float(v.std()) for v in lengths.values())
    uneven = sum(abs(float(np.median(v) - np.median(lengths["right_" + n[5:]])))
                 for n, v in lengths.items() if n.startswith("left_") and "right_" + n[5:] in idx)
    return wobble + uneven


def hinge_jerk(points, names) -> float:
    """RMS third difference of the elbows and knees seen from their own root: a flip is a spike."""
    idx = index_of(names)
    paths = [points[:, idx[mid]] - points[:, idx[root]]
             for root, mid, _ in (chain.split() for chain in CHAINS) if {root, mid} <= idx.keys()]
    if not paths or len(points) < 4:
        return 0.0
    return float(np.sqrt(np.mean([np.sum(np.diff(p, n=3, axis=0) ** 2, axis=-1) for p in paths])))


def spine_kink(points, names) -> float:
    """Degrees of the sharpest spine kink over the clip."""
    idx = index_of(names)
    if not set(CHAIN) <= idx.keys():
        return 0.0
    return float(_kinks(_unit(np.diff(points[:, [idx[n] for n in CHAIN]], axis=1))).max())


def implausible_turnout(points, names) -> float:
    """Share of foot frames turned out further about their shin than a leg allows (the repair's own limit)."""
    idx = index_of(names)
    if not {"left_hip", "right_hip"} <= idx.keys():
        return 0.0
    across = points[:, idx["right_hip"]] - points[:, idx["left_hip"]]
    shares = []
    for side, outward in (("left", -1.0), ("right", 1.0)):
        joints = [f"{side}_{part}" for part in ("knee", "ankle", "foot")]
        if not set(joints) <= idx.keys():
            continue
        knee, ankle, toe = (points[:, idx[n]] for n in joints)
        angle, ok = _turnout(toe - ankle, _unit(knee - ankle), across, outward)
        if ok.any():
            shares.append(np.mean((angle[ok] < TURNOUT_DEG[0]) | (angle[ok] > TURNOUT_DEG[1])))
    return float(sum(shares))


def leg_asymmetry(points, names) -> float:
    """Mean degrees between each leg bone and the mirror image of the other side's."""
    idx = index_of(names)
    wanted = [f"{side}_{part}" for side in ("left", "right") for part in ("hip", "knee", "ankle")]
    if not set(wanted) <= idx.keys():
        return 0.0
    axis = _unit(points[:, idx["right_hip"]] - points[:, idx["left_hip"]])
    total = []
    for a, b in (("hip", "knee"), ("knee", "ankle")):
        left, right = (points[:, idx[f"{s}_{b}"]] - points[:, idx[f"{s}_{a}"]] for s in ("left", "right"))
        total.append(_degrees(left, right - 2 * np.sum(right * axis, axis=-1, keepdims=True) * axis).mean())
    return float(np.mean(total))
