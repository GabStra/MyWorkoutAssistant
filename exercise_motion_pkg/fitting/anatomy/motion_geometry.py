"""Spatial measurements shared by fitting and motion validation."""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from ...render_geometry import _cross3, _unit


def body_orientation_axes(points, names):
    """Dimensionless axes expose rotation noise even on a narrow skeleton."""
    required = ('left_hip', 'right_hip', 'pelvis', 'neck')
    if not all(name in names for name in required):
        return np.empty((len(points), 0, 3))
    left, right, pelvis, neck = [points[:, names.index(name)] for name in required]
    lateral = right - left
    lateral /= np.maximum(np.linalg.norm(lateral, axis=1, keepdims=True), 1e-12)
    up = neck - pelvis
    up -= lateral * np.sum(up * lateral, axis=1, keepdims=True)
    up /= np.maximum(np.linalg.norm(up, axis=1, keepdims=True), 1e-12)
    return np.stack([lateral, up], axis=1)


def body_local_head_direction(points, names):
    """Head articulation relative to the moving torso, independent of world pose."""
    if 'head' not in names or 'neck' not in names:
        return None
    axes = body_orientation_axes(points, names)
    if not axes.shape[1]:
        return None
    direction = points[:, names.index('head')] - points[:, names.index('neck')]
    direction /= np.maximum(np.linalg.norm(direction, axis=1, keepdims=True), 1e-12)
    lateral, up = axes[:, 0], axes[:, 1]
    return np.stack([np.sum(direction * axis, axis=1)
                     for axis in (lateral, up, np.cross(lateral, up))], axis=1)


def refresh_motion_bounds(payload: dict[str, Any]) -> None:
    """Bounds describe final joints; the floor is a separate, persistent plane."""
    points = [point for frame in payload.get("frames", [])
              for point in frame.get("joints", {}).values()
              if isinstance(point, (list, tuple)) and len(point) == 3
              and all(math.isfinite(float(value)) for value in point)]
    if not points:
        return
    values = np.asarray(points, dtype=float)
    low, high = values.min(axis=0), values.max(axis=0)
    payload["bounds"] = {
        **{f"min{axis}": float(low[i]) for i, axis in enumerate("XYZ")},
        **{f"max{axis}": float(high[i]) for i, axis in enumerate("XYZ")},
        "center": ((low + high) / 2).tolist(), "size": (high - low).tolist(),
    }


def transport_side(side: np.ndarray, old_axis: np.ndarray, new_axis: np.ndarray) -> np.ndarray | None:
    """Minimal rotation of a bone frame, without attributing bone swing to roll."""
    cosine = float(np.clip(np.dot(old_axis, new_axis), -1, 1))
    if cosine < -0.999999:
        return None  # Antiparallel swing has no unique minimal transport axis.
    cross = _cross3(old_axis, new_axis)
    cross_side = _cross3(cross, side)
    transported = side + cross_side + _cross3(cross, cross_side) / (1 + cosine)
    return _unit(transported - new_axis * np.dot(transported, new_axis))


def positional_spans(points, root):
    relative = points - points[:, root:root + 1]
    return np.linalg.norm(np.ptp(relative, axis=0), axis=-1)
