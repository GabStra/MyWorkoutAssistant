"""SpinePose spine-curve fusion into a world PoseTrack (pure).

Only the three spine joints move: pelvis, neck and everything above and below them stay where the body
reconstruction put them, so hands, implements and supports are unaffected.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np
from scipy.ndimage import uniform_filter1d

from ..contracts import PoseTrack

SPINE = {"spine1": 0.75, "spine2": 1.0, "spine3": 0.75}  # share of the mid-spine displacement


def fold_angle(base: np.ndarray, mid: np.ndarray, top: np.ndarray) -> np.ndarray:
    """Unsigned angle (rad) between the lower and upper spine segments; arrays (T,3)."""
    a, b = mid - base, top - mid
    cos = (a * b).sum(-1) / np.maximum(np.linalg.norm(a, axis=-1) * np.linalg.norm(b, axis=-1), 1e-12)
    return np.arccos(np.clip(cos, -1.0, 1.0))


def _unit(v: np.ndarray) -> np.ndarray:
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def _bow(base: np.ndarray, mid: np.ndarray, top: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Offset of ``mid`` from the base->top chord (T,3), and that offset as a fraction of the chord."""
    chord = top - base
    off = mid - base - _unit(chord) * ((mid - base) * _unit(chord)).sum(-1, keepdims=True)
    return off, np.linalg.norm(off, axis=-1) / np.maximum(np.linalg.norm(chord, axis=-1), 1e-12)


def fuse_spine(track: PoseTrack, curves: np.ndarray, *, gain: float = 1.0, max_deg: float = 35.0,
               window: int = 9) -> PoseTrack:
    """Bow the spine joints between pelvis and neck as far as SpinePose's curve does.

    ``curves`` (T,K,3) are spine points hip->neck on the same frames. Only the amount of bend is taken (it does
    not depend on the camera); the side it bends to follows the existing SMPL curvature.
    """
    names = list(track.joint_names)
    pelvis, mid, neck = (track.joints[:, names.index(n)] for n in ("pelvis", "spine2", "neck"))
    offset, ratio = _bow(pelvis, mid, neck)
    wanted = _bow(curves[:, 0], curves[:, len(curves[0]) // 2], curves[:, -1])[1]
    hips = track.joints[:, names.index("left_hip")] - track.joints[:, names.index("right_hip")]
    ahead = _unit(np.cross(_unit(hips), neck - pelvis))
    side = np.sign((offset * ahead).sum(-1, keepdims=True))
    direction = ahead * np.where(side == 0, 1.0, side)
    limit = np.tan(np.radians(max_deg) / 2) / 2  # bow ratio of a symmetric fold of ``max_deg``
    delta = uniform_filter1d(gain * (wanted - ratio), window, axis=0, mode="nearest")
    delta = np.clip(ratio + delta, 0.0, np.maximum(limit, ratio)) - ratio
    shift = direction * (delta * np.linalg.norm(neck - pelvis, axis=-1))[:, None]
    out = track.joints.copy()
    for name, share in SPINE.items():
        out[:, names.index(name)] += share * shift
    return replace(track, joints=out)
