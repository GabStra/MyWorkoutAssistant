"""Gates recomputed from joint arrays alone. Pure numpy; no I/O and no solver knowledge.

``joints`` and ``reference`` have shape (T, J, 3); ``reference`` is the source-articulation temporal
reference the fit was asked to preserve. Each gate returns one contracts.Check.
"""
from __future__ import annotations

import numpy as np

from ..contracts import Check
from . import policy

OWNER = "validate.kinematics"


def _rms_third_difference(points: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.diff(points, n=3, axis=0) ** 2)))


def _per_joint_acceleration(points: np.ndarray) -> np.ndarray:
    return np.sqrt(np.mean(np.diff(points, n=2, axis=0) ** 2, axis=(0, 2)))


def body_scale(joints: np.ndarray, names: tuple[str, ...]) -> float:
    """Median hip-knee-ankle chain length of the first complete leg, else the largest span."""
    index = {n: i for i, n in enumerate(names)}
    for side in ("left", "right"):
        chain = [index.get(f"{side}_{n}") for n in ("hip", "knee", "ankle")]
        if None not in chain:
            hip, knee, ankle = (joints[:, i] for i in chain)
            legs = np.linalg.norm(knee - hip, axis=1) + np.linalg.norm(ankle - knee, axis=1)
            return max(0.01, float(np.median(legs)))
    return max(0.01, float(np.max(np.ptp(joints, axis=1))))


def jerk_check(joints: np.ndarray, reference: np.ndarray, fps: float) -> Check:
    floor = policy.JERK_FLOOR_AT_30HZ * (30.0 / fps) ** 3
    limit = max(policy.JERK_REFERENCE_FACTOR * _rms_third_difference(reference) + policy.JERK_ABSOLUTE_SLACK, floor)
    value = _rms_third_difference(joints)
    return Check("jerk", value <= limit, value, limit, OWNER)


def shake_check(joints: np.ndarray, reference: np.ndarray, fps: float) -> Check:
    floor = policy.SHAKE_FLOOR_AT_30HZ * (30.0 / fps) ** 2
    limits = np.maximum(policy.SHAKE_REFERENCE_FACTOR * _per_joint_acceleration(reference), floor)
    worst = float(np.max(_per_joint_acceleration(joints) / np.maximum(limits, 1e-12)))
    return Check("jointShake", worst <= 1.0, worst, 1.0, OWNER)


def root_continuity_check(joints: np.ndarray, names: tuple[str, ...], root: int, fps: float) -> Check:
    steps = np.linalg.norm(np.diff(joints[:, root], n=2, axis=0), axis=-1) * (fps / 30.0) ** 2
    limit = policy.ROOT_CONTINUITY_BODY_RATIO * body_scale(joints, names)
    value = float(steps.max()) if len(steps) else 0.0
    return Check("rootContinuity", value <= limit, value, limit, OWNER)


def bone_lengths(joints: np.ndarray, parents: tuple[int, ...]) -> dict[int, np.ndarray]:
    return {j: np.linalg.norm(joints[:, j] - joints[:, p], axis=-1) for j, p in enumerate(parents) if p >= 0}


def fixed_rig_check(joints: np.ndarray, parents: tuple[int, ...]) -> Check:
    spread = max(float(np.ptp(v)) for v in bone_lengths(joints, parents).values())
    return Check("fixedRig", spread < policy.RIG_CONSISTENCY_METERS, spread, policy.RIG_CONSISTENCY_METERS, OWNER)


def anatomy_excess(joints: np.ndarray, names: tuple[str, ...], parents: tuple[int, ...]) -> dict[str, np.ndarray]:
    """Per-sample violation of each anatomy rule (> 0 violates). One family per rule and bone."""
    lengths = {names[j]: v for j, v in bone_lengths(joints, parents).items()}
    rules = {f"degenerate:{n}": policy.DEGENERATE_BONE_METERS - v for n, v in lengths.items()}
    for name, left in lengths.items():
        right = lengths.get(name.replace("left_", "right_", 1))
        if name.startswith("left_") and right is not None:
            mean = np.maximum((left + right) * 0.5, 1e-9)
            rules[f"bilateral:{name}"] = np.abs(left - right) / mean - policy.BILATERAL_PROPORTION_TOLERANCE
    for side in ("left", "right"):
        for child, base, low, high in policy.SEGMENT_PROPORTIONS:
            a, b = lengths.get(f"{side}_{child}"), lengths.get(f"{side}_{base}")
            if a is not None and b is not None:
                ratio = a / np.maximum(b, 1e-9)
                rules[f"segment:{side}_{child}"] = np.maximum(low - ratio, ratio - high)
    return rules


def anatomy_proportion_check(joints: np.ndarray, names: tuple[str, ...], parents: tuple[int, ...]) -> Check:
    """Value is the number of frames violating any rule (0 passes)."""
    worst = np.max(list(anatomy_excess(joints, names, parents).values()), axis=0)
    bad_frames = int(np.count_nonzero(worst > 0.0))
    return Check("anatomy", bad_frames == 0, float(bad_frames), 0.0, OWNER)


def joint_triples(parents: tuple[int, ...]) -> list[tuple[int, int, int]]:
    """(parent, joint, child) for every interior joint of the skeleton tree."""
    return [(parents[j], j, c) for c, j in enumerate(parents) if j >= 0 and parents[j] >= 0]


def triple_angles(points: np.ndarray, triples: list[tuple[int, int, int]]) -> np.ndarray:
    p, j, c = (np.array(col) for col in zip(*triples))
    u, v = points[:, p] - points[:, j], points[:, c] - points[:, j]
    cosine = np.sum(u * v, axis=-1) / np.maximum(np.linalg.norm(u, axis=-1) * np.linalg.norm(v, axis=-1), 1e-12)
    return np.degrees(np.arccos(np.clip(cosine, -1.0, 1.0)))


def source_articulation_check(joints: np.ndarray, reference: np.ndarray, names: tuple[str, ...]) -> Check:
    """Largest change of the legacy articulation angles (hips, knees, ankles, shoulders, elbows) vs the reference, degrees."""
    index = {n: i for i, n in enumerate(names)}
    triples = [(index[p], index[j], index[c]) for j, p, c in policy.ARTICULATIONS
               if all(n in index for n in (j, p, c))]
    change = np.abs(triple_angles(joints, triples) - triple_angles(reference, triples))
    value = float(change.max())
    return Check("sourceArticulation", value < policy.SOURCE_ARTICULATION_MAX_DEGREES, value,
                 policy.SOURCE_ARTICULATION_MAX_DEGREES, OWNER)


def knee_envelope_check(joints: np.ndarray, reference: np.ndarray, names: tuple[str, ...]) -> Check:
    """Candidate knee flexion must stay inside the source envelope (+tolerance); value is the worst excess in degrees."""
    index = {n: i for i, n in enumerate(names)}
    worst = 0.0
    for side in ("left", "right"):
        chain = [index.get(f"{side}_{n}") for n in ("hip", "knee", "ankle")]
        if None in chain:
            continue
        source = triple_angles(reference, [tuple(chain)])
        proposed = triple_angles(joints, [tuple(chain)])
        low = source.min() - policy.KNEE_ENVELOPE_TOLERANCE_DEGREES
        high = source.max() + policy.KNEE_ENVELOPE_TOLERANCE_DEGREES
        worst = max(worst, float(low - proposed.min()), float(proposed.max() - high))
    return Check("sourceKneeEnvelope", worst <= policy.KNEE_MAX_EXCESS_DEGREES, worst, policy.KNEE_MAX_EXCESS_DEGREES, OWNER)


def loop_seam_gaps(joints: np.ndarray) -> list[tuple[int, float, float]]:
    """Joints whose wrap step (last frame -> first) exceeds every step inside the cycle.

    Returns (joint index, wrap metres, largest in-cycle step metres). A known gap: reported with the
    verdict, never used to mask or to pass a check.
    """
    wrap = np.linalg.norm(joints[0] - joints[-1], axis=-1)
    largest = np.linalg.norm(np.diff(joints, axis=0), axis=-1).max(axis=0)
    return [(int(j), float(wrap[j]), float(largest[j])) for j in np.flatnonzero(wrap > largest)]
