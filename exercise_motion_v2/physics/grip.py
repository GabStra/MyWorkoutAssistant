"""Implement scene: dumbbell handle pose inferred from the hand, and grip distance measures.

The handle centre sits in the palm between wrist and hand tip; the handle axis is perpendicular to
the forearm and chosen by a grip angle (``"pronated"`` = across the body, ``"neutral"`` = sagittal).
The caller selects the grip from the exercise definition; nothing here knows exercise names.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .geometry import joint_index, unit

from ..implements import HANDLE_HALF_M, HANDLE_RADIUS_M

PALM_FRACTION = 0.58          # grip centre along the palm from the inset to the hand tip
FOREARM_INSET = 0.17 * 0.90   # palm inset as a fraction of forearm length (before caps)
UP = np.array([0., 1., 0.])


@dataclass(frozen=True)
class Handle:
    """Handle segment per frame, in world coordinates."""
    start: np.ndarray    # (T,3)
    end: np.ndarray      # (T,3)
    center: np.ndarray   # (T,3)
    radius: float = HANDLE_RADIUS_M


def palm_center(points: np.ndarray, names, side: str) -> np.ndarray:
    """(T,3) grip centre inside the palm along wrist -> hand."""
    ix = joint_index(names)
    wrist, hand, elbow = (points[:, ix[f"{side}_{j}"]] for j in ("wrist", "hand", "elbow"))
    delta = hand - wrist
    length = np.linalg.norm(delta, axis=1, keepdims=True)
    forearm = np.linalg.norm(wrist - elbow, axis=1, keepdims=True)
    inset = np.minimum(np.maximum(forearm * FOREARM_INSET, length * .42) * .08, length * .15)
    return wrist + unit(delta, UP) * (inset + (length - inset) * PALM_FRACTION)


def grip_axis(points: np.ndarray, names, side: str, angle: str = "neutral") -> np.ndarray:
    """(T,3) unit handle axis perpendicular to the forearm. ``angle`` in {'neutral', 'pronated'}."""
    if angle not in ("neutral", "pronated"):
        raise ValueError(f"unknown grip angle {angle!r}")
    ix = joint_index(names)
    lateral = unit(points[:, ix["right_shoulder"]] - points[:, ix["left_shoulder"]], np.array([1., 0, 0]))
    forearm = unit(points[:, ix[f"{side}_wrist"]] - points[:, ix[f"{side}_elbow"]], UP)
    sagittal = np.cross(lateral, forearm)
    wanted = sagittal if angle == "neutral" else lateral
    axis = wanted - forearm * np.sum(wanted * forearm, axis=1, keepdims=True)
    return unit(axis, lateral)


def infer_handle(points: np.ndarray, names, side: str, angle: str = "neutral") -> Handle:
    center = palm_center(points, names, side)
    half = grip_axis(points, names, side, angle) * HANDLE_HALF_M
    return Handle(center - half, center + half, center)


def segment_distance(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Distance from points (T,3) to per-frame segments a->b (T,3)."""
    ab = b - a
    t = np.clip(np.sum((p - a) * ab, axis=1) / np.maximum(np.sum(ab * ab, axis=1), 1e-12), 0., 1.)
    return np.linalg.norm(p - (a + ab * t[:, None]), axis=1)


def grip_error(points: np.ndarray, names, hand: str, handle_start: np.ndarray, handle_end: np.ndarray) -> np.ndarray:
    return segment_distance(points[:, joint_index(names)[hand]], handle_start, handle_end)


def handle_pad_clearance(handle: Handle, shell_points: np.ndarray) -> np.ndarray:
    """(T,) distance from the handle surface to the nearest torso-shell vertex; <0 = overlap."""
    d = np.stack([segment_distance(shell_points[:, v], handle.start, handle.end)
                  for v in range(shell_points.shape[1])], axis=1)
    return d.min(axis=1) - handle.radius
