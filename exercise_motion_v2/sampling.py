"""Joint-key playback shared by physical measurements and render validation."""
from __future__ import annotations

import numpy as np

from .contracts import SMPL_NAMES, SMPL_PARENTS

PLAYBACK_METHOD = "catmull"


def dense_cursors(frames: int, subdivisions: int, offset: float, loop: bool) -> np.ndarray:
    intervals = frames if loop else frames - 1
    positions = (np.arange(intervals * subdivisions) + offset) / subdivisions
    return positions if loop else np.append(positions, frames - 1.0)


def sample_many(keys: np.ndarray, cursors: np.ndarray, wrap: bool, method: str = "linear") -> np.ndarray:
    """Interpolate scalar or vector keys at fractional frame positions."""
    n = len(keys)
    if not n:
        raise ValueError("empty clip")
    c = cursors % n if wrap else np.clip(cursors, 0, n - 1)
    i = np.floor(c).astype(int)
    a = (c - i).reshape((-1,) + (1,) * (keys.ndim - 1))
    pick = lambda k: keys[k % n if wrap else np.clip(k, 0, n - 1)]
    p1, p2 = keys[i], pick(i + 1)
    if method == "linear":
        return p1 * (1 - a) + p2 * a
    if method != "catmull":
        raise ValueError(f"unknown method {method!r}")
    p0, p3 = pick(i - 1), pick(i + 2)
    return 0.5 * (2 * p1 + (p2 - p0) * a + (2 * p0 - 5 * p1 + 4 * p2 - p3) * a**2
                  + (3 * p1 - p0 - 3 * p2 + p3) * a**3)


def sample(keys: np.ndarray, cursor: float, wrap: bool, method: str = "linear") -> np.ndarray:
    return sample_many(keys, np.array([cursor]), wrap, method)[0]


def sample_joints(keys, names, cursors, wrap, method=PLAYBACK_METHOD):
    """Interpolate directions and lengths separately. Preserve every key, including nonrigid source data."""
    points = sample_many(keys, cursors, wrap, method)
    if tuple(names) != SMPL_NAMES or method != PLAYBACK_METHOD:
        return points
    parents = SMPL_PARENTS[1:]
    offsets = points[:, 1:] - points[:, parents]
    lengths = np.linalg.norm(keys[:, 1:] - keys[:, parents], axis=-1, keepdims=True)
    norms = np.linalg.norm(offsets, axis=-1, keepdims=True)
    if np.any(norms < 1e-12):
        raise ValueError("undefined playback bone direction")
    offsets *= sample_many(lengths, cursors, wrap, method) / norms
    for j, parent in enumerate(parents, 1):
        points[:, j] = points[:, parent] + offsets[:, j - 1]
    return points


def sample_playback(keys, names, cursors, wrap):
    """Rigid playback for SMPL tracks, joint interpolation for other source topologies."""
    from .rig_playback import fixed_rig, sample_rig
    if tuple(names) != SMPL_NAMES:
        return sample_joints(keys, names, cursors, wrap)
    return sample_rig(fixed_rig(keys, names), cursors, wrap)
