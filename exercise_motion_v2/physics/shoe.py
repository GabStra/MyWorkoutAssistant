"""Foot and shoe model: rest pitch, shoe sole geometry and heel pitch.

The sole is the native cage's contact polyline: heel, ball and toe stations interpolated between the
native heel and toe material markers (see ``native_foot``), expressed in the live ankle->foot bone frame.
``rest_pitch`` / ``heel_pitch`` are ankle->toe axis angles (negative = toe below ankle, the planted case).
"""
from __future__ import annotations

import numpy as np

from typing import Mapping

from .geometry import joint_index, unit
from ..mannequin import SOLE_STATIONS
from .native_foot import NativeFoot
from .support import Pad

MIN_REST_FRAMES = 3


def sole_pairs(ankle, forward, lateral, up, length, heel, toe, half_width, height):
    """(left, right) sole points of the heel, ball and toe stations: the native cage's vertices 5/6.

    Station centres interpolate between the heel and toe markers, offset up by the station height; sole points
    sit 0.4 half-widths either side of the centre, one station half-height below it. Vectors are (..,3).
    """
    left, right = [], []
    for at, lift, w_scale, h_scale in SOLE_STATIONS:
        local = heel + (toe - heel) * at
        center = (ankle + forward * local[..., 0:1] + lateral * local[..., 1:2]
                  + up * (local[..., 2:3] + height * (lift + .60)))
        base = center - up * height * h_scale
        left.append(base - lateral * half_width * w_scale * .4)
        right.append(base + lateral * half_width * w_scale * .4)
    return left, right


def flat_pitch(native: NativeFoot) -> float:
    """Ankle->toe pitch (radians) at which the heel and toe sole stations are level."""
    run, rise = (native.toe_local_m - native.heel_local_m)[[0, 2]]
    return float(-np.arctan2(rise, run))


def heel_pitch(points: np.ndarray, names, side: str) -> np.ndarray:
    """(T,) pitch of the ankle->toe axis in radians."""
    ix = joint_index(names)
    axis = points[:, ix[f"{side}_foot"]] - points[:, ix[f"{side}_ankle"]]
    return np.arctan2(axis[:, 1], np.linalg.norm(axis[:, [0, 2]], axis=1))


def rest_pitch(points: np.ndarray, names, side: str, planted: np.ndarray) -> float | None:
    """Median pitch over planted frames; None when fewer than ``MIN_REST_FRAMES`` are planted."""
    if np.count_nonzero(planted) < MIN_REST_FRAMES:
        return None
    return float(np.median(heel_pitch(points, names, side)[planted]))


def foot_scale(points: np.ndarray, names) -> float:
    """Body foot scale from the first frame: hip or shoulder width, whichever dominates."""
    ix = joint_index(names)
    span = lambda a, b: float(np.linalg.norm(points[0, ix[a]] - points[0, ix[b]]))
    return max(span("left_hip", "right_hip") * .98, span("left_shoulder", "right_shoulder") * .58)


def foot_frame(points: np.ndarray, names, side: str):
    """(ankle, forward, lateral, up, length) of the ankle->foot bone; lateral follows the hip axis."""
    ix = joint_index(names)
    ankle, toe = points[:, ix[f"{side}_ankle"]], points[:, ix[f"{side}_foot"]]
    length = np.linalg.norm(toe - ankle, axis=1, keepdims=True)
    forward = (toe - ankle) / np.maximum(length, 1e-12)
    hips = points[:, ix["right_hip"]] - points[:, ix["left_hip"]]
    lateral = unit(hips - forward * np.sum(hips * forward, axis=1, keepdims=True), np.array([1., 0., 0.]))
    return ankle, forward, lateral, np.cross(lateral, forward), length


def shoe_vertices(points: np.ndarray, names, side: str, feet: Mapping[str, NativeFoot], scale: float) -> np.ndarray:
    """(T,6,3) sole contact polyline: left/right sole points of the heel, ball and toe stations.

    Heel and toe markers come from the native geometry scaled by the live bone length.
    """
    native = feet[side]
    ankle, forward, lateral, up, length = foot_frame(points, names, side)
    factor = length / native.reference_length_m
    heel, toe = native.heel_local_m * factor, native.toe_local_m * factor
    width = factor * .5 * native.width_m if native.width_m else np.maximum(length * .26, scale * .15)
    height = np.maximum(length * .28, scale * .15)
    left, right = sole_pairs(ankle, forward, lateral, up, length, heel, toe, width, height)
    return np.stack([p for pair in zip(left, right) for p in pair], axis=1)


def sole_height(vertices: np.ndarray) -> np.ndarray:
    """(T,) height of the lowest shoe vertex."""
    return vertices[:, :, 1].min(axis=1)


def shoe_pad_penetration(vertices: np.ndarray, pad: Pad) -> np.ndarray:
    """(T,) deepest shoe vertex inside the pad slab (m); 0 when clear."""
    local = (vertices - pad.center) @ pad.axes
    inside = ((np.abs(local[..., 0]) <= pad.half_x) & (np.abs(local[..., 2]) <= pad.half_z)
              & (local[..., 1] < 0) & (local[..., 1] > -pad.thickness))
    return np.max(np.where(inside, -local[..., 1], 0.0), axis=1)
