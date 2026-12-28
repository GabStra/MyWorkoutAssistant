"""Compare the exported motion with the detector's 2D joints in the registered source camera.

Independent of the fit target and of the producer's own corrections: it sees only the exported joints,
the raw detector and the camera. Only limbs seen near full length are judged. Findings are diagnostics
and visible known gaps, never gates: the thresholds are review bounds without calibrated negative controls.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .video_match import video_match

SIDES = ("left", "right")
LIMBS = {"arm": ("shoulder", "elbow", "wrist"), "leg": ("hip", "knee", "ankle")}
HIDDEN_RATIO, FULL_RATIO = 0.7, 0.9   # shorter segment, image length / true length at camera scale
MIN_COVERAGE = 0.25                   # mean trust below this: the camera cannot judge the limb
MEDIAN_GAP_DEG, TAIL_GAP_DEG = 20.0, 25.0
SWAP_MARGIN_DEG = 10.0
STRAIGHT_SEEN_DEG, STRAIGHT_TRUST, STRAIGHT_GAP_DEG = 20.0, 0.8, 30.0
# A leg is straight throughout when nearly every trusted view of it is, seen across the plane its knee folds in.
ALWAYS_STRAIGHT_MEDIAN_DEG, ALWAYS_STRAIGHT_P90_DEG = 8.0, 15.0
ALWAYS_STRAIGHT_COVERAGE, HINGE_IN_VIEW = 0.8, 0.85    # share of trusted frames; |cos| of knee axis to view
MOVING_RANGE_DEG, NEAR_EXTREME_FRACTION, TIMING_GAP_FRACTION = 20.0, 0.1, 0.15


@dataclass(frozen=True)
class Observation:
    """Detector joints (N, K, 2) in image units (y down) and the camera that saw them."""
    times_s: np.ndarray
    joints: np.ndarray
    confidence: np.ndarray
    names: tuple[str, ...]
    world_to_camera: np.ndarray          # (3, 3): exported world -> camera x right, y up
    similarity: tuple[float, float]      # (scale cos, scale sin): camera plane -> image
    swap_bilateral: bool
    head: np.ndarray | None = None       # (N, 3): middle of the head in image units and its confidence


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def _angle(a, b):
    """Degrees between image vectors (T, 2)."""
    return np.degrees(np.arccos(np.clip(np.sum(_unit(a) * _unit(b), axis=-1), -1.0, 1.0)))


def _observed(obs: Observation, joint: str, times):
    """Detector track of an anatomical joint in camera x/y orientation, with confidence."""
    if obs.swap_bilateral:
        side, part = joint.split("_", 1)
        joint = ("right_" if side == "left" else "left_") + part
    k = obs.names.index(joint)
    xy = np.stack([np.interp(times, obs.times_s, obs.joints[:, k, a]) for a in (0, 1)], -1)
    cos, sin = np.asarray(obs.similarity) / np.hypot(*obs.similarity)
    x, y = xy[:, 0], xy[:, 1]
    confidence = np.interp(times, obs.times_s, obs.confidence[:, k], left=0.0, right=0.0)
    return np.stack([cos * x + sin * y, sin * x - cos * y], -1), confidence


def _limb(obs, points, names, times, chain):
    """Per-frame (source segments, exported segments, trust) for one three-joint limb."""
    seen = [_observed(obs, joint, times) for joint in chain]
    camera = points @ obs.world_to_camera.T
    ids = [names.index(joint) for joint in chain]
    source = [seen[i + 1][0] - seen[i][0] for i in (0, 1)]
    exported = [camera[:, ids[i + 1], :2] - camera[:, ids[i], :2] for i in (0, 1)]
    scale = np.hypot(*obs.similarity)
    ratio = [np.linalg.norm(source[i], axis=-1)
             / (scale * np.median(np.linalg.norm(points[:, ids[i + 1]] - points[:, ids[i]], axis=-1)))
             for i in (0, 1)]
    visible = np.clip((np.minimum(*ratio) - HIDDEN_RATIO) / (FULL_RATIO - HIDDEN_RATIO), 0.0, 1.0)
    trust = np.nan_to_num(visible * np.minimum.reduce([c for _, c in seen]))
    return source, exported, trust


def _percentile(values, weights, fraction):
    order = np.argsort(values)
    total = np.cumsum(weights[order])
    return float(values[order][np.searchsorted(total, fraction * total[-1])])


def _extreme_timing(source_bend, exported_bend, trust, times):
    """Seconds from the exported extreme to the nearest source frame at that extreme; None if unjudgeable."""
    usable = trust > 0.5
    if usable.sum() < 3 or np.ptp(source_bend[usable]) < MOVING_RANGE_DEG:
        return None
    result = {}
    band = NEAR_EXTREME_FRACTION * np.ptp(source_bend[usable])
    for label, sign in (("mostBent", 1.0), ("straightest", -1.0)):
        near = usable & (sign * source_bend >= np.max(sign * source_bend[usable]) - band)
        ours = times[usable][np.argmax(sign * exported_bend[usable])]
        result[label] = float(np.min(np.abs(times[near] - ours)))
    return result


def _short_of_straight(source, solid, trust):
    """Degrees the figure's joint stays bent (in 3D) where the camera sees the limb long and straight.

    Image bends alone hide a bend made toward the camera. None with fewer than three such frames.
    """
    seen = _angle(*source)
    frames = (seen <= STRAIGHT_SEEN_DEG) & (trust >= STRAIGHT_TRUST)
    if frames.sum() < 3:
        return None
    return float(np.median(np.maximum(_angle(*solid)[frames] - seen[frames], 0.0)))


def seen_straight_legs(points, names, times, obs) -> tuple[str, ...]:
    """Sides whose knee the footage shows straight for the whole clip.

    Depth hides how far a knee folds only when it folds toward the camera. Seen side-on, a leg that looks
    straight is straight, which is better evidence than the reconstruction's knee angle.
    """
    hips = points[:, names.index("right_hip")] - points[:, names.index("left_hip")]
    if abs(float(np.median(_unit(hips) @ obs.world_to_camera[2]))) < HINGE_IN_VIEW:
        return ()
    straight = []
    for side in SIDES:
        source, _, trust = _limb(obs, points, names, times, [f"{side}_{part}" for part in LIMBS["leg"]])
        solid = trust >= STRAIGHT_TRUST
        if np.mean(solid) < ALWAYS_STRAIGHT_COVERAGE:
            continue
        seen = _angle(*source)[solid]
        if np.median(seen) <= ALWAYS_STRAIGHT_MEDIAN_DEG and np.percentile(seen, 90) <= ALWAYS_STRAIGHT_P90_DEG:
            straight.append(side)
    return tuple(straight)


def _judge(source, exported, trust, times):
    if np.mean(trust) < MIN_COVERAGE:
        return {"judged": False, "coverage": float(np.mean(trust))}
    bends = [_angle(*pair) for pair in (source, exported)]
    error = np.abs(bends[1] - bends[0])
    row = {"judged": True, "coverage": float(np.mean(trust)),
           "bendMedianDeg": _percentile(error, trust, 0.5), "bendP90Deg": _percentile(error, trust, 0.9),
           "extremeOffsetSec": _extreme_timing(bends[0], bends[1], trust, times)}
    for i, label in enumerate(("upper", "lower")):
        row[label + "DirectionMedianDeg"] = _percentile(_angle(source[i], exported[i]), trust, 0.5)
    return row


def _gaps(key, row, duration):
    if not row["judged"]:
        return []
    found = []
    for field, limit in (("bendMedianDeg", MEDIAN_GAP_DEG), ("bendP90Deg", TAIL_GAP_DEG),
                         ("upperDirectionMedianDeg", MEDIAN_GAP_DEG), ("lowerDirectionMedianDeg", MEDIAN_GAP_DEG)):
        if row[field] > limit:
            found.append(f"source_disagreement:{key}:{field}:{row[field]:.0f}deg")
    for label, offset in (row["extremeOffsetSec"] or {}).items():
        if offset > TIMING_GAP_FRACTION * duration:
            found.append(f"source_disagreement:{key}:{label}_timing:{offset:.2f}s")
    return found


def _swap_evidence(limbs):
    """Mean trusted segment direction error as labelled and with left/right exchanged."""
    totals = np.zeros((2, 2))
    for swapped in (0, 1):
        for side, other in (SIDES, SIDES[::-1]):
            source, _, trust = limbs[side]
            exported = limbs[other if swapped else side][1]
            for i in (0, 1):
                totals[swapped] += [float(np.sum(np.nan_to_num(_angle(source[i], exported[i])) * trust)), float(np.sum(trust))]
    return [float(value / weight) if weight > 0 else None for value, weight in totals]


def source_agreement(points: np.ndarray, names, times_s: np.ndarray, obs: Observation):
    """(diagnostics, known gaps) for exported joints (T, J, 3) at source-video seconds ``times_s``."""
    names, times = list(names), np.asarray(times_s, float)
    duration = float(times[-1] - times[0]) if len(times) > 1 else 0.0
    report, gaps = {"available": True, "limbs": {}}, []
    for limb, parts in LIMBS.items():
        chains = {side: [f"{side}_{part}" for part in parts] for side in SIDES}
        if not all(j in names and j in obs.names for chain in chains.values() for j in chain):
            continue
        limbs = {side: _limb(obs, points, names, times, chain) for side, chain in chains.items()}
        for side in SIDES:
            key = f"{side}_{limb}"
            row = report["limbs"][key] = _judge(*limbs[side], times)
            gaps += _gaps(key, row, duration)
            ids = [names.index(joint) for joint in chains[side]]
            solid = [points[:, b] - points[:, a] for a, b in zip(ids, ids[1:])]
            short = _short_of_straight(limbs[side][0], solid, limbs[side][2])
            if short is not None:
                row["shortOfStraightDeg"] = short
                if short > STRAIGHT_GAP_DEG:
                    gaps.append(f"source_disagreement:{key}:short_of_straight:{short:.0f}deg")
        direct, swapped = _swap_evidence(limbs)
        report[limb + "Sides"] = {"directionErrorDeg": direct, "swappedDirectionErrorDeg": swapped}
        if direct is not None and swapped is not None and swapped < direct - SWAP_MARGIN_DEG:
            gaps.append(f"source_disagreement:{limb}:sides_may_be_swapped:{direct - swapped:.0f}deg")
    if not any(row["judged"] for row in report["limbs"].values()):
        gaps.append("source_agreement_unjudged:no_limb_seen_near_full_length")
    report["videoMatch"], mismatches = video_match(points, names, times, obs, _observed)
    gaps += mismatches
    return report, tuple(gaps)
