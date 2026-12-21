"""Rigid world alignment as pure functions: gravity/floor levelling and point-set fitting."""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from ..contracts import PoseTrack

UP = np.array([0.0, 1.0, 0.0])


def _unit(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v)
    if n < 1e-12:
        raise ValueError("zero-length vector")
    return v / n


def rotation_between(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Minimal rotation taking direction ``a`` onto ``b``."""
    a, b = _unit(a), _unit(b)
    c = float(a @ b)
    if c < -1 + 1e-9:  # antiparallel: half-turn about any perpendicular
        axis = _unit(np.cross(a, [1.0, 0.0, 0.0] if abs(a[0]) < 0.9 else UP))
        return 2 * np.outer(axis, axis) - np.eye(3)
    v = np.cross(a, b)
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k / (1 + c)


def fit_plane(points: np.ndarray, passes: int = 3, keep: float = 0.8) -> tuple[np.ndarray, float]:
    """Trimmed least-squares plane ``n . x + offset = 0`` through (N,3) points."""
    pts = points
    for _ in range(passes):
        c = pts.mean(axis=0)
        n = np.linalg.svd(pts - c)[2][-1]
        d = np.abs((points - c) @ n)
        pts = points[d <= np.quantile(d, keep)]
    return n, -float(n @ c)


def fit_rigid(src: np.ndarray, dst: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Kabsch: rotation R and translation t minimising |R src + t - dst|."""
    sc, dc = src.mean(axis=0), dst.mean(axis=0)
    u, _, vt = np.linalg.svd((src - sc).T @ (dst - dc))
    r = vt.T @ np.diag([1.0, 1.0, np.sign(np.linalg.det(vt.T @ u.T))]) @ u.T
    return r, dc - r @ sc


def apply_rigid(track: PoseTrack, rotation: np.ndarray, translation: np.ndarray) -> PoseTrack:
    return replace(track, joints=track.joints @ rotation.T + translation)


def level_to_floor(track: PoseTrack, normal: np.ndarray, offset: float) -> PoseTrack:
    """Rotate the plane ``normal . x + offset = 0`` to horizontal and drop it to y = 0, body above."""
    body = np.median(track.joints.reshape(-1, 3) @ normal) + offset
    if body < 0:
        normal, offset = -normal, -offset
    return apply_rigid(track, rotation_between(normal, UP), UP * offset)
