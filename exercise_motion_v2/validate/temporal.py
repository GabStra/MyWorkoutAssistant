"""Temporal quality relative to the source reference: root-relative shake, introduced spikes, body rotation."""
from __future__ import annotations

import numpy as np

from ..contracts import Artifact, Check
from . import policy

OWNER = "validate.temporal"
SPIKE_JOINTS = ("left_wrist", "right_wrist", "left_ankle", "right_ankle",
                "left_knee", "right_knee", "left_elbow", "right_elbow")  # temporal_metrics.py:185


def _root_relative(points: np.ndarray, root: int) -> np.ndarray:
    return points - points[:, root:root + 1]


def _relative_acceleration(points: np.ndarray, root: int) -> np.ndarray:
    return np.sqrt(np.mean(np.diff(_root_relative(points, root), n=2, axis=0) ** 2, axis=(0, 2)))


def _spike_limit(before: np.ndarray, scale: float) -> np.ndarray:
    """Largest local residual allowed relative to the reference (temporal_metrics.py:189)."""
    return np.maximum(np.maximum(scale * 0.012, before * 2.5), before + scale * 0.008)


def _midpoint_residual(points: np.ndarray, root: int, joints: list[int]) -> np.ndarray:
    """Distance of each interior sample from the chord of its neighbours, root-relative (uniform clock)."""
    rel = _root_relative(points, root)[:, joints]
    return np.linalg.norm(rel[1:-1] - 0.5 * (rel[:-2] + rel[2:]), axis=-1)


def introduced_spikes(art: Artifact) -> int:
    """Samples where processing made a limb joint spike beyond the reference-relative limit."""
    joints = [art.names.index(n) for n in SPIKE_JOINTS if n in art.names]
    if not joints or len(art.joints) < 3:
        return 0
    scale = float(np.median(np.linalg.norm(np.ptp(art.joints, axis=1), axis=-1)))
    if scale <= 1e-8:
        return 0
    before = _midpoint_residual(art.reference, art.root, joints)
    after = _midpoint_residual(art.joints, art.root, joints)
    return int(np.count_nonzero(after > _spike_limit(before, scale)))


def relative_shake_check(art: Artifact) -> Check:
    floor = policy.SHAKE_FLOOR_AT_30HZ * (30.0 / art.fps) ** 2
    limits = np.maximum(policy.SHAKE_REFERENCE_FACTOR * _relative_acceleration(art.reference, art.root), floor)
    ratio = float(np.max(_relative_acceleration(art.joints, art.root) / np.maximum(limits, 1e-12)))
    spikes = introduced_spikes(art)
    return Check("relativeJointShake", ratio <= 1.0 and spikes == 0, ratio + spikes, 1.0, OWNER)


def _axes(points: np.ndarray, names: tuple[str, ...]) -> np.ndarray:
    """Unit lateral and up axes of the torso per frame, shape (T, 2, 3)."""
    at = {n: points[:, names.index(n)] for n in ("left_hip", "right_hip", "pelvis", "neck")}
    lateral = at["right_hip"] - at["left_hip"]
    lateral /= np.maximum(np.linalg.norm(lateral, axis=1, keepdims=True), 1e-12)
    up = at["neck"] - at["pelvis"]
    up -= lateral * np.sum(up * lateral, axis=1, keepdims=True)
    up /= np.maximum(np.linalg.norm(up, axis=1, keepdims=True), 1e-12)
    return np.stack([lateral, up], axis=1)


def _axis_roughness(axes: np.ndarray, fps: float) -> float:
    second = np.diff(axes, n=2, axis=0)
    return float(np.degrees(np.sqrt(np.mean(np.sum(second ** 2, axis=-1)))) * (fps / 30.0) ** 2)


def body_rotation_check(art: Artifact) -> Check:
    """Torso orientation may not be rougher than 2.5x the reference (floor 0.5 deg at 30 Hz)."""
    if len(art.joints) < 5:
        return Check("bodyRotation", True, 0.0, 0.0, OWNER)
    limit = max(0.5, _axis_roughness(_axes(art.reference, art.names), art.fps) * 2.5)
    value = _axis_roughness(_axes(art.joints, art.names), art.fps)
    return Check("bodyRotation", value <= limit, value, limit, OWNER)
