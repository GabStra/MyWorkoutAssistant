"""Head plausibility: keep the neck->head vector inside a cone around the upper spine, with a bounded turn rate."""
from __future__ import annotations

import math

import numpy as np

from .skeleton import index_of

MAX_HEAD_TO_TORSO = math.radians(30.0)
MAX_HEAD_TURN_RATE = math.radians(180.0)  # radians per second
MIN_LENGTH = 1e-6


def _unit(vectors):
    return vectors / np.maximum(np.linalg.norm(vectors, axis=-1, keepdims=True), 1e-12)


def into_cone(offsets, axes):
    """Offsets (T, 3) moved into the cone of half-angle 30 deg around ``axes`` (T, 3); lengths preserved."""
    length = np.linalg.norm(offsets, axis=-1)
    along = np.sum(offsets * axes, axis=-1)
    off = offsets - along[:, None] * axes
    off_len = np.linalg.norm(off, axis=-1)
    min_along, max_off = length * math.cos(MAX_HEAD_TO_TORSO), length * math.sin(MAX_HEAD_TO_TORSO)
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
    base = idx.get("spine3", idx.get("spine2"))
    if "head" not in idx or "neck" not in idx or base is None:
        return points.copy()
    neck = points[:, idx["neck"]]
    axes = _unit(neck - points[:, base])
    offsets = limit_turn_rate(into_cone(points[:, idx["head"]] - neck, axes), times)
    out = points.copy()
    out[:, idx["head"]] = neck + offsets
    return out
