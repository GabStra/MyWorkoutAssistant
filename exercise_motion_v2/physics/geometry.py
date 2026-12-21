"""Shared vector helpers. One owner for unit vectors, projection and pad-local transforms."""
from __future__ import annotations

import numpy as np

EPS = 1e-8


def dot(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.sum(a * b, axis=-1, keepdims=True)


def unit(v: np.ndarray, fallback: np.ndarray) -> np.ndarray:
    """Normalize along the last axis; where the length vanishes use ``fallback``."""
    n2 = np.sum(v * v, axis=-1, keepdims=True)
    return np.where(n2 > EPS, v / np.sqrt(np.maximum(n2, 1e-30)), fallback)


def unit_strict(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v)
    if not np.isfinite(n) or n < 1e-6:
        raise ValueError("indeterminate direction")
    return v / n


def joint_index(names: tuple[str, ...] | list[str]) -> dict[str, int]:
    return {n: i for i, n in enumerate(names)}


def angle_between(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Angle in radians between vectors along the last axis."""
    c = np.sum(a * b, axis=-1) / np.maximum(np.linalg.norm(a, axis=-1) * np.linalg.norm(b, axis=-1), 1e-12)
    return np.arccos(np.clip(c, -1.0, 1.0))


def require_finite(points: np.ndarray, names) -> np.ndarray:
    pts = np.asarray(points, dtype=float)
    if pts.ndim != 3 or pts.shape[1:] != (len(names), 3) or not np.isfinite(pts).all():
        raise ValueError("points must be finite frames x joints x 3")
    return pts
