"""SpinePose spine-curve fusion into a world PoseTrack (pure). Replaces the legacy per-joint profile fusion."""
from __future__ import annotations

from dataclasses import replace

import numpy as np
from scipy.ndimage import uniform_filter1d

from ..contracts import PoseTrack

LOWER = ("pelvis", "spine2", "neck")  # fold measured between these three joints
UPPER = ("spine2", "spine3", "neck", "head", "left_collar", "right_collar", "left_shoulder", "right_shoulder",
         "left_elbow", "right_elbow", "left_wrist", "right_wrist", "left_hand", "right_hand")
PIVOT = "spine1"


def fold_angle(base: np.ndarray, mid: np.ndarray, top: np.ndarray) -> np.ndarray:
    """Unsigned angle (rad) between the lower and upper spine segments; arrays (T,3)."""
    a, b = mid - base, top - mid
    cos = (a * b).sum(-1) / np.maximum(np.linalg.norm(a, axis=-1) * np.linalg.norm(b, axis=-1), 1e-12)
    return np.arccos(np.clip(cos, -1.0, 1.0))


def _rotate(points: np.ndarray, axis: np.ndarray, angle: np.ndarray) -> np.ndarray:
    """Rodrigues rotation of (T,N,3) about per-frame unit ``axis`` (T,3) by per-frame ``angle`` (T,)."""
    k, c, s = axis[:, None], np.cos(angle)[:, None, None], np.sin(angle)[:, None, None]
    return points * c + np.cross(k, points) * s + k * (points * k).sum(-1, keepdims=True) * (1 - c)


def fuse_spine(track: PoseTrack, curves: np.ndarray, *, gain: float = 1.0, max_deg: float = 35.0,
               window: int = 9) -> PoseTrack:
    """Bend the upper body about the spine1 lateral axis so the SMPL fold follows SpinePose's.

    ``curves`` (T,K,3) are SpinePose spine points hip->neck on the same frames. Fold is frame-invariant
    (unsigned); the bend direction follows the existing SMPL curvature.
    """
    names = list(track.joint_names)
    ix = lambda group: [names.index(n) for n in group]  # noqa: E731
    j = track.joints
    smpl = fold_angle(*(j[:, i] for i in ix(LOWER)))
    spine = fold_angle(curves[:, 0], curves[:, len(curves[0]) // 2], curves[:, -1])
    lateral = j[:, names.index("left_hip")] - j[:, names.index("right_hip")]
    axis = lateral / np.maximum(np.linalg.norm(lateral, axis=-1, keepdims=True), 1e-12)
    base, mid, top = (j[:, i] for i in ix(LOWER))
    forward = np.cross(axis, top - base)  # positive rotation about ``axis`` bends toward this direction
    toward = np.sign(((top - mid - (mid - base)) * forward).sum(-1))
    delta = uniform_filter1d(spine - smpl, window, axis=0, mode="nearest")
    delta = np.where(toward == 0, 1.0, toward) * np.clip(gain * delta, -np.radians(max_deg), np.radians(max_deg))
    pivot = j[:, names.index(PIVOT)][:, None]
    up = ix(UPPER)
    bent = _rotate(j[:, up] - pivot, axis, delta) + pivot
    out = j.copy()
    out[:, up] = bent
    return replace(track, joints=out)
