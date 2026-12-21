"""Body-frame geometry shared by the objective (settling term) and the gates: one owner for the math."""
from __future__ import annotations

import numpy as np


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def body_scale(points: np.ndarray, names: tuple[str, ...]) -> float:
    """Median leg length (hip-knee-ankle) of the first complete side, else the largest joint extent."""
    for side in ("left", "right"):
        chain = [f"{side}_{n}" for n in ("hip", "knee", "ankle")]
        if all(n in names for n in chain):
            h, k, a = (points[:, names.index(n)] for n in chain)
            return max(0.01, float(np.median(np.linalg.norm(k - h, axis=1) + np.linalg.norm(a - k, axis=1))))
    return max(0.01, float(np.max(np.ptp(points, axis=1))))


def body_basis(points: np.ndarray, names: tuple[str, ...]) -> np.ndarray:
    """(T, 3, 3) body frame (columns lateral, up, forward); identity when the torso joints are missing."""
    if "pelvis" not in names or not all(n in names for n in ("left_hip", "right_hip", "neck")):
        return np.broadcast_to(np.eye(3), (len(points), 3, 3))
    root = names.index("pelvis")
    lateral = _unit(points[:, names.index("right_hip")] - points[:, names.index("left_hip")])
    up = points[:, names.index("neck")] - points[:, root]
    up = _unit(up - lateral * np.sum(up * lateral, axis=1, keepdims=True))
    side = _unit(lateral - up * np.sum(lateral * up, axis=1, keepdims=True))
    return np.stack([side, up, _unit(np.cross(side, up))], axis=-1)


def body_relative(points: np.ndarray, names: tuple[str, ...], basis: np.ndarray | None = None) -> np.ndarray:
    """Joints relative to the pelvis expressed in ``basis`` (default: this pose's own body frame)."""
    root = names.index("pelvis") if "pelvis" in names else 0
    basis = body_basis(points, names) if basis is None else basis
    return np.einsum("fji,fkj->fki", basis, points - points[:, root:root + 1])


def hold_weights(points: np.ndarray, names: tuple[str, ...], fps: float) -> np.ndarray:
    """(T-1, J, 1) weight of quiet, non-progressing intervals per joint (source defines what is a hold)."""
    scale, relative = body_scale(points, names), body_relative(points, names)
    radius, frames = max(2, round(fps * 0.2)), len(points)
    holds = np.zeros(points.shape[:2])
    for f in range(frames):
        values = relative[max(0, f - radius):min(frames, f + radius + 1)]
        span = np.linalg.norm(np.ptp(values, axis=0), axis=-1)
        path = np.sum(np.linalg.norm(np.diff(values, axis=0), axis=-1), axis=0)
        progress = np.linalg.norm(values[-1] - values[0], axis=-1) / np.maximum(path, 1e-12)
        holds[f] = np.clip(1 - span / (0.02 * scale), 0, 1) * (1 - np.clip((progress - 0.4) / 0.4, 0, 1))
    holds[:, names.index("pelvis") if "pelvis" in names else 0] = 0.0
    return np.minimum(holds[1:], holds[:-1])[:, :, None]


def settling_speed(points, names, fps, weights) -> float:
    relative = body_relative(points, names)
    return float(np.sqrt(np.sum((np.diff(relative, axis=0) * fps * weights) ** 2) / max(np.sum(weights) * 3, 1.0)))


