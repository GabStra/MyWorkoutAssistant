"""Canonical left/right mirroring as an explicit, optional step after the fit.

Reflects each side through the sagittal plane (through the root, normal along left-hip -> right-hip)
and blends toward the reflection of the partner. ``strength`` 0 keeps the fitted asymmetry untouched,
1 makes the pair exactly mirrored. Pure function of joints; the caller decides which names to mirror.
"""
from __future__ import annotations

import numpy as np


def sagittal_reflect(points: np.ndarray, root: np.ndarray, normal: np.ndarray) -> np.ndarray:
    """Reflect (T, 3) points through the plane through ``root`` with unit ``normal`` (both (T, 3))."""
    return points - 2.0 * np.sum((points - root) * normal, axis=1, keepdims=True) * normal


def mirror_blend(joints: np.ndarray, pairs: list[tuple[int, int]],
                 strength: float, root: int, hip_pair: tuple[int, int]) -> np.ndarray:
    """Return joints with every (left, right) pair pulled ``strength`` of the way to exact mirror."""
    if strength <= 0.0:
        return joints
    across = joints[:, hip_pair[1]] - joints[:, hip_pair[0]]
    normal = across / np.maximum(np.linalg.norm(across, axis=1, keepdims=True), 1e-9)
    out, pull = joints.copy(), 0.5 * min(strength, 1.0)
    for left, right in pairs:
        left_target = sagittal_reflect(joints[:, right], joints[:, root], normal)
        right_target = sagittal_reflect(joints[:, left], joints[:, root], normal)
        out[:, left] = joints[:, left] + pull * (left_target - joints[:, left])
        out[:, right] = joints[:, right] + pull * (right_target - joints[:, right])
    return out
