"""Head plausibility: keep the neck->head vector inside a cone around the upper spine, with a bounded turn rate.

No detector point says where the head is, but a hand the reconstruction holds at it does: that head is bounded
only by the neck's range around its rest posture, so the correction cannot carry it away from the hand.
"""
from __future__ import annotations

import math

import numpy as np

from ..contacts import out_of_the_chest
from .skeleton import index_of

MAX_HEAD_TO_TORSO = math.radians(30.0)
MAX_HEAD_TURN_RATE = math.radians(180.0)  # radians per second
REST_HEAD_LEAN = math.radians(50.0)  # SMPL's neutral neck->head, forward of spine3->neck
MAX_HEAD_FROM_REST = math.radians(50.0)  # cervical range of motion: flexion about 50 degrees, extension about 60
HELD_AT_HEAD = 0.6  # a wrist never farther from the head than this share of pelvis->neck is held at it
MIN_LENGTH = 1e-6


def _unit(vectors):
    return vectors / np.maximum(np.linalg.norm(vectors, axis=-1, keepdims=True), 1e-12)


def hand_at_head(points, idx) -> bool:
    """Whether one wrist stays at the head on every frame."""
    if not {"head", "neck", "pelvis"} <= idx.keys():
        return False
    torso = np.median(np.linalg.norm(points[:, idx["neck"]] - points[:, idx["pelvis"]], axis=-1))
    return any(np.linalg.norm(points[:, idx[wrist]] - points[:, idx["head"]], axis=-1).max() <= HELD_AT_HEAD * torso
               for wrist in ("left_wrist", "right_wrist") if wrist in idx)


def head_cone(points, idx):
    """((T, 3) axis, half-angle) the neck->head vector belongs in on each frame, or None without an upper trunk."""
    base = idx.get("spine3", idx.get("spine2"))
    if base is None or not {"head", "neck"} <= idx.keys():
        return None
    up = _unit(points[:, idx["neck"]] - points[:, base])
    if not ({"left_shoulder", "right_shoulder"} <= idx.keys() and hand_at_head(points, idx)):
        return up, MAX_HEAD_TO_TORSO
    ahead = out_of_the_chest(points[:, idx["right_shoulder"]] - points[:, idx["left_shoulder"]], up)
    ahead = _unit(ahead - np.sum(ahead * up, axis=-1, keepdims=True) * up)
    return math.cos(REST_HEAD_LEAN) * up + math.sin(REST_HEAD_LEAN) * ahead, MAX_HEAD_FROM_REST


def into_cone(offsets, axes, half_angle):
    """Offsets (T, 3) moved into the cone of ``half_angle`` around ``axes`` (T, 3); lengths preserved."""
    length = np.linalg.norm(offsets, axis=-1)
    along = np.sum(offsets * axes, axis=-1)
    off = offsets - along[:, None] * axes
    off_len = np.linalg.norm(off, axis=-1)
    min_along, max_off = length * math.cos(half_angle), length * math.sin(half_angle)
    inside = (along >= min_along) & (off_len <= max_off)
    shrink = np.minimum(1.0, max_off / np.maximum(off_len, 1e-9))
    corrected = _unit(axes * min_along[:, None] + off * shrink[:, None]) * length[:, None]
    return np.where((inside | (length <= MIN_LENGTH))[:, None], offsets, corrected)


def limit_turn_rate(offsets, times):
    """Spherically interpolate toward each target no faster than 180 deg/s (one frame at minimum)."""
    out, dt_floor = offsets.copy(), float(np.min(np.diff(times)))
    for t in range(1, len(offsets)):
        previous, target = out[t - 1], offsets[t]
        norms = np.linalg.norm(previous), np.linalg.norm(target)
        if min(norms) <= MIN_LENGTH:
            continue
        a, b = previous / norms[0], target / norms[1]
        angle = math.acos(max(-1.0, min(1.0, float(a @ b))))
        limit = MAX_HEAD_TURN_RATE * max(times[t] - times[t - 1], dt_floor)
        if angle <= max(limit, 1e-6):
            continue
        blend = limit / angle
        if abs(math.sin(angle)) > 1e-6:
            direction = (math.sin((1 - blend) * angle) * a + math.sin(blend * angle) * b) / math.sin(angle)
        else:
            direction = _unit(((1 - blend) * a + blend * b)[None])[0]
        out[t] = direction * norms[1]
    return out


def keep_head_plausible(points, names, times):
    """Points with the head replaced by neck + the plausible, rate-limited reference offset."""
    idx = index_of(names)
    cone = head_cone(points, idx)
    if cone is None:
        return points.copy()
    neck = points[:, idx["neck"]]
    seen = points[:, idx["head"]] - neck
    offsets = limit_turn_rate(into_cone(seen, *cone), times)
    out = points.copy()
    moved = np.any(offsets != seen, axis=-1)  # a plausible head keeps its exact coordinates
    out[moved, idx["head"]] = (neck + offsets)[moved]
    return out
