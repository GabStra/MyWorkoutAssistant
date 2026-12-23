"""Repair short isolated hinge flips of elbows and knees.

Monocular reconstruction can swing a hinge to the other side of its limb for a few frames while both ends
stay put. A burst is repaired only when the bend direction, seen from the trunk, is steady before and after
it and far from that direction inside it. The proposal rotates the hinge about the root-to-end line, so
both ends and both bone lengths are exactly preserved. Sustained changes and near-straight limbs, whose
bend plane is unobservable, are left alone.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

import numpy as np

from .skeleton import index_of

MAX_BURST_SECONDS = 0.12
STEADY_DEG = 20.0            # how much the neighbouring frames may disagree
FLIP_DEG = 70.0              # how far every burst frame must be from both neighbours
MIN_BEND_RATIO = 0.08        # bend height over upper bone below which the plane is unobservable
EVIDENCE_TOLERANCE = 0.05    # relative image-error increase the evidence veto accepts
CHAINS = tuple(f"{side}_{a} {side}_{b} {side}_{c}" for side in ("left", "right")
               for a, b, c in (("shoulder", "elbow", "wrist"), ("hip", "knee", "ankle")))


@dataclass(frozen=True)
class BendRepair:
    joint: str
    start: int
    stop: int                # exclusive
    deviation_deg: float
    applied: bool
    reason: str = ""         # why the input was kept; empty when applied


def _unit(vectors):
    return vectors / np.maximum(np.linalg.norm(vectors, axis=-1, keepdims=True), 1e-12)


def _angle(a, b):
    return np.degrees(np.arccos(np.clip(np.sum(a * b, axis=-1), -1.0, 1.0)))


def _trunk_frames(points, idx):
    """(T, 3, 3) columns across/up/front of the trunk, or None when it is degenerate."""
    up = _unit(points[:, idx["neck"]] - points[:, idx["pelvis"]])
    across = points[:, idx["right_hip"]] - points[:, idx["left_hip"]]
    across = across - up * np.sum(across * up, axis=1, keepdims=True)
    if np.any(np.linalg.norm(across, axis=1) < 1e-6):
        return None
    across = _unit(across)
    return np.stack([across, up, np.cross(across, up)], axis=2)


def _bursts(local, observable, times, max_seconds):
    """(start, stop, deviation) of isolated flips, shortest first, never overlapping."""
    step = float(np.median(np.diff(times)))
    i, count = 2, len(times)
    while i < count - 2:
        for stop in range(i + 1, count - 1):
            window = slice(i - 2, stop + 2)
            if times[stop - 1] - times[i] > max_seconds + 1e-9 or np.any(np.diff(times[window]) > 2 * step):
                break
            if not observable[window].all():
                break
            before, after = local[i - 1], local[stop]
            if max(_angle(before, after), _angle(local[i - 2], before), _angle(after, local[stop + 1])) > STEADY_DEG:
                continue
            inside = local[i:stop]
            if min(_angle(inside, before).min(), _angle(inside, after).min()) < FLIP_DEG:
                continue
            yield i, stop, float(_angle(inside, before).max())
            i = stop + 1
            break
        i += 1


def repair_bend_bursts(points: np.ndarray, names, times: np.ndarray, *,
                       image_error: Callable[[np.ndarray, str], np.ndarray] | None = None,
                       max_seconds: float = MAX_BURST_SECONDS) -> tuple[np.ndarray, tuple[BendRepair, ...]]:
    """(joints, records). ``image_error(joints, joint_name)`` gives per-frame 2D error against the source
    (NaN where unseen); a proposal that fits the source worse is rejected."""
    idx = index_of(names)
    times = np.asarray(times, float)
    out, records = points.copy(), []
    needed = {"neck", "pelvis", "left_hip", "right_hip"}
    if len(points) < 6 or not needed <= idx.keys() or np.any(np.diff(times) <= 0):
        return out, ()
    frames = _trunk_frames(points, idx)
    if frames is None:
        return out, ()
    for chain in CHAINS:
        root_name, mid_name, end_name = chain.split()
        if not {root_name, mid_name, end_name} <= idx.keys():
            continue
        root, mid, end = (points[:, idx[n]] for n in (root_name, mid_name, end_name))
        axis = _unit(end - root)
        upper = mid - root
        along = np.sum(upper * axis, axis=1, keepdims=True)
        bend = upper - axis * along
        height = np.linalg.norm(bend, axis=1)
        observable = height > np.maximum(MIN_BEND_RATIO * np.linalg.norm(upper, axis=1), 1e-8)
        local = np.einsum("tij,ti->tj", frames, _unit(bend))
        for start, stop, deviation in _bursts(local, observable, times, max_seconds):
            alpha = ((times[start:stop] - times[start - 1]) / (times[stop] - times[start - 1]))[:, None]
            blend = _unit((1 - alpha) * local[start - 1] + alpha * local[stop])
            direction = np.einsum("tij,tj->ti", frames[start:stop], blend)
            direction -= axis[start:stop] * np.sum(direction * axis[start:stop], axis=1, keepdims=True)
            if np.any(np.linalg.norm(direction, axis=1) < 1e-6):
                records.append(BendRepair(mid_name, start, stop, deviation, False, "bend direction undefined"))
                continue
            proposal = out.copy()
            proposal[start:stop, idx[mid_name]] = (root[start:stop] + axis[start:stop] * along[start:stop]
                                                   + _unit(direction) * height[start:stop, None])
            reason = _vetoed(image_error, out, proposal, mid_name, slice(start, stop))
            if not reason:
                out = proposal
            records.append(BendRepair(mid_name, start, stop, deviation, not reason, reason))
    return out, tuple(records)


def _vetoed(image_error, before, after, joint, window) -> str:
    if image_error is None:
        return ""
    old, new = image_error(before, joint)[window], image_error(after, joint)[window]
    seen = np.isfinite(old) & np.isfinite(new)
    if not seen.any() or new[seen].mean() <= old[seen].mean() * (1 + EVIDENCE_TOLERANCE) + 1e-9:
        return ""
    return f"source image disagrees: error {old[seen].mean():.4f} -> {new[seen].mean():.4f}"
