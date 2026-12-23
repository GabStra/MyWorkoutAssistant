"""Estimate fixed framing from the uncorrected reconstruction and observed proximal joints."""
from __future__ import annotations

from dataclasses import replace
from statistics import mean

import numpy as np

from .load import RawClip, SourceError
from .projection import Camera, Pose2D, mirrored_name
from .skeleton import ALIGNMENT_JOINTS


def register_camera(raw: RawClip, pose: Pose2D, rotation: np.ndarray) -> Camera:
    """Hold reconstruction orientation and bilateral identity fixed across the clip."""
    rotation = np.asarray(rotation, dtype=float)
    if (rotation.shape != (3, 3) or not np.isfinite(rotation).all()
            or not np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-6, rtol=0)
            or not np.isclose(np.linalg.det(rotation), 1.0, atol=1e-6, rtol=0)):
        raise SourceError("invalid reconstruction camera orientation")

    clock = raw.source_time_s
    if (not np.isfinite(clock).all() or np.any(np.diff(clock) < 0)
            or not np.isfinite(pose.times_s).all() or np.any(np.diff(pose.times_s) <= 0)):
        raise SourceError("invalid registration clock")
    shared = [n for n in ALIGNMENT_JOINTS if n in raw.track.joint_names and n in pose.names]
    inside = (pose.times_s >= clock[0]) & (pose.times_s <= clock[-1])
    times = pose.times_s[inside]
    image = pose.joints[inside][:, [pose.names.index(n) for n in shared]]
    confidence = pose.confidence[inside][:, [pose.names.index(n) for n in shared]]
    valid = np.isfinite(image).all(axis=-1) & np.isfinite(confidence) & (confidence > 0)
    if len(clock) < 5 or valid.any(axis=1).sum() < 5 or valid.sum() < 6:
        raise SourceError("insufficient proximal observations for camera registration")

    # An exposure can occur twice in the reconstruction. Match its first sample
    # at the exact timestamp and interpolate only between distinct exposures.
    right = np.searchsorted(clock, times, side="left")
    left = np.maximum(0, right - 1)
    span = clock[right] - clock[left]
    weight = np.divide(times - clock[left], span, out=np.zeros_like(times), where=span > 0)
    points = raw.track.joints[:, [raw.track.joint_names.index(n) for n in shared]]
    projected = (rotation @ points[..., None])[..., :2, 0]
    motion = (projected[left] + weight[:, None, None] * (projected[right] - projected[left]))[valid]
    observed = image[valid]

    # Preserve the reference reduction order. Even rounding changes to framing
    # can change finite-difference refinement near a validation boundary.
    center = np.array([mean(axis) for axis in motion.T])
    image_center = np.array([mean(axis) for axis in observed.T])
    centered = motion - center
    variance = sum(x * x + y * y for x, y in centered)
    if variance <= 1e-12:
        raise SourceError("degenerate camera registration geometry")
    products = centered * (observed - image_center)
    scale = sum(x + y for x, y in products) / variance
    if not np.isfinite(scale) or scale <= 1e-12:
        raise SourceError("invalid camera registration scale")
    offset = image_center - np.median(scale * centered + image_center - observed, axis=0)
    return Camera(rotation, tuple(map(float, (scale, 0.0, *center, *offset))), False)


# A limb's joints change sides together: a detector that loses left from right loses the whole limb.
SIDED_LIMBS = (("elbow", "wrist"), ("knee", "ankle", "heel", "foot_index"))


SWITCH_FRAMES = 1.0  # one change costs one typical frame of disagreement, so a lone noisy frame never exchanges


def _cheapest_labelling(kept, exchanged):
    """(T,) True where exchanged: the sequence of labellings with the least misfit plus changes (Viterbi)."""
    gap = np.abs(exchanged - kept)
    switch = SWITCH_FRAMES * float(np.median(gap[gap > 0])) if np.any(gap > 0) else 0.0
    cost = np.stack([kept, exchanged], axis=1)
    total, came = cost[0].copy(), np.zeros((len(cost), 2), int)
    for i in range(1, len(cost)):
        options = total[:, None] + switch * (1.0 - np.eye(2))   # [from, to]
        came[i] = options.argmin(axis=0)
        total = options.min(axis=0) + cost[i]
    state = np.zeros(len(cost), int)
    state[-1] = total.argmin()
    for i in range(len(cost) - 1, 0, -1):
        state[i - 1] = came[i, state[i]]
    return state.astype(bool)


def assign_sides(raw: RawClip, pose: Pose2D, camera: Camera) -> Pose2D:
    """``pose`` with left and right taken from the reconstruction, frame by frame and limb by limb.

    A side view lets the detector exchange the two legs or arms, with high confidence, for long stretches. The
    reconstruction keeps each limb's identity over time, so the labelling is the one nearer its projection.
    With ``camera.swap_bilateral`` the result stays mirrored, as readers of that camera expect.
    """
    names, joints, confidence = list(pose.names), pose.joints.copy(), pose.confidence.copy()
    for limb in SIDED_LIMBS:
        parts = [p for p in limb if all(f"{side}_{p}" in names and f"{side}_{p}" in raw.track.joint_names
                                        for side in ("left", "right"))]
        if not parts:
            continue
        order = [f"left_{p}" for p in parts] + [f"right_{p}" for p in parts]
        # the pose columns that hold each reconstruction joint under this camera
        here = [names.index(mirrored_name(n, camera.swap_bilateral)) for n in order]
        there = here[len(parts):] + here[:len(parts)]
        track = raw.track.joints[:, [raw.track.joint_names.index(n) for n in order]]
        seen = (camera.rotation @ track[..., None])[..., :2, 0]  # image axes, as registered
        expected = np.stack([np.interp(pose.times_s, raw.source_time_s, seen[:, j, a])
                             for j in range(len(order)) for a in range(2)], -1).reshape(len(pose.times_s), -1, 2)
        scale, _, cx, cy, ox, oy = camera.transform
        expected = scale * (expected - (cx, cy)) + (ox, oy)
        weight = np.nan_to_num(confidence[:, here])

        def cost(columns, part):  # one side's limb against that side's projection
            chosen = slice(part * len(parts), (part + 1) * len(parts))
            off = np.linalg.norm(joints[:, columns[chosen]] - expected[:, chosen], axis=-1)
            return np.sum(weight[:, chosen] * np.nan_to_num(off), axis=1)

        # Judged on both limbs together and over time: a reconstruction that under-bends one limb can leave
        # that side alone preferring the wrong label, and one noisy frame must not exchange anything.
        kept = cost(here, 0) + cost(here, 1)
        exchanged = cost(there, 0) + cost(there, 1)
        swap = np.flatnonzero(_cheapest_labelling(kept, exchanged))
        joints[np.ix_(swap, here)], confidence[np.ix_(swap, here)] = (
            joints[np.ix_(swap, there)], confidence[np.ix_(swap, there)])
    return replace(pose, joints=joints, confidence=confidence)
