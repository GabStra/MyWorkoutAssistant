"""Gates judged against source targets (contracts.SourceTargets). Pure numpy."""
from __future__ import annotations

import numpy as np

from ..contracts import Artifact, Check, SourceTargets
from . import kinematics, policy

OWNER = "validate.targets"


def positional_spans(points: np.ndarray, root: int) -> np.ndarray:
    """Per joint: extent of its root-relative excursion."""
    relative = points - points[:, root:root + 1]
    return np.linalg.norm(np.ptp(relative, axis=0), axis=-1)


def joint_range_check(art: Artifact, targets: SourceTargets) -> Check:
    """Moving joints keep at least 85% of the target's root-relative span. Value is the worst preserved ratio."""
    wanted = positional_spans(targets.target, art.root)
    got = positional_spans(art.joints, art.root)
    moving = wanted > policy.RANGE_MOVING_BODY_RATIO * kinematics.body_scale(targets.target, art.names)
    worst = float(np.min(got[moving] / wanted[moving])) if moving.any() else 1.0
    return Check("jointRange", worst >= policy.RANGE_PRESERVED_RATIO, worst, policy.RANGE_PRESERVED_RATIO, OWNER)


def root_travel_check(art: Artifact, targets: SourceTargets) -> Check:
    """Root travel is preserved to 90% (minus 1 mm), or the target travel is small relative to the body."""
    before = float(np.linalg.norm(np.ptp(targets.target[:, art.root], axis=0)))
    after = float(np.linalg.norm(np.ptp(art.joints[:, art.root], axis=0)))
    small = before < policy.ROOT_TRAVEL_SMALL_BODY_RATIO * kinematics.body_scale(art.joints, art.names)
    shortfall = max(0.0, policy.ROOT_TRAVEL_PRESERVED_RATIO * before - after)
    return Check("rootTravel", small or shortfall <= policy.ROOT_TRAVEL_TOLERANCE_METERS, shortfall,
                 policy.ROOT_TRAVEL_TOLERANCE_METERS, OWNER)


def _body_frame_points(points: np.ndarray, names: tuple[str, ...]) -> np.ndarray:
    """Pelvis-relative coordinates in the torso frame (lateral, up, forward)."""
    at = {n: points[:, names.index(n)] for n in ("left_hip", "right_hip", "pelvis", "neck")}
    lateral = at["right_hip"] - at["left_hip"]
    lateral /= np.maximum(np.linalg.norm(lateral, axis=1, keepdims=True), 1e-12)
    up = at["neck"] - at["pelvis"]
    up -= lateral * np.sum(up * lateral, axis=1, keepdims=True)
    up /= np.maximum(np.linalg.norm(up, axis=1, keepdims=True), 1e-12)
    basis = np.stack([lateral, up, np.cross(lateral, up)], axis=-1)
    return np.einsum("fji,fkj->fki", basis, points - at["pelvis"][:, None])


def settling_speed(points: np.ndarray, names: tuple[str, ...], fps: float, weights: np.ndarray) -> float:
    velocity = np.diff(_body_frame_points(points, names), axis=0) * fps * weights
    return float(np.sqrt(np.sum(velocity ** 2) / max(np.sum(weights) * 3.0, 1.0)))


def settling_check(art: Artifact, targets: SourceTargets) -> Check:
    """Joints the source holds still must not drift faster than 1.1x the source's own settling speed."""
    basis = art.reference if targets.settling_basis is None else targets.settling_basis
    limit = max(settling_speed(basis, art.names, art.fps, targets.hold_weights) * policy.SETTLING_REFERENCE_FACTOR,
                policy.SETTLING_FLOOR)
    value = settling_speed(art.joints, art.names, art.fps, targets.hold_weights)
    return Check("settling", value <= limit, value, limit, OWNER)


def target_checks(art: Artifact, targets: SourceTargets | None) -> list[Check]:
    if targets is None:
        return [Check(f"missing:{name}", False, 0.0, 1.0, OWNER) for name in policy.TARGET_GATES]
    return [joint_range_check(art, targets), root_travel_check(art, targets), settling_check(art, targets)]
