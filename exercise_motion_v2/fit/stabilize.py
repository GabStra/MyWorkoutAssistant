"""Final temporal stabilization of fitted joint tracks.

A zero-phase low-pass in seconds is applied to the root position and to every bone offset, so bone lengths
stay exact and nothing is mirrored or coupled between sides. Chains from the root to a supported joint are
left untouched, which keeps contacts exactly where the fit put them. The filtered track is a proposal: it is
rejected, with a reason, when it would lose movement range or fails to reduce the rapid variation.
Physics and validation judge the returned joints like any other fit.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np
from scipy.ndimage import median_filter
from scipy.signal import butter, sosfiltfilt

from exercise_motion_v2.fit import rig

CUTOFF_HZ = 3.0
MAX_CUTOFF_OF_RATE = 0.2
ORDER = 4
RANGE_KEPT = 0.95
RANGE_FLOOR_M = 0.02  # smaller excursions are indistinguishable from jitter
NEGLIGIBLE_M = 2e-4
# Endpoint drift up to this share of body height is closed. A larger break means the window is not one
# repetition; it is left for the loop gates to reject.
CLOSABLE_BODY_RATIO = 0.06
# A wrap step within this multiple of the cycle's typical fastest step already reads as motion. Closing it
# would only bend joints that barely move, which costs their range and articulation.
ORDINARY_WRAP_RATIO = 2.5


@dataclass(frozen=True)
class Stabilized:
    joints: np.ndarray       # the input itself when not applied
    applied: bool
    reason: str              # why the input was kept; empty when applied
    residual_before_m: float  # RMS of the rapid component, over all joints
    residual_after_m: float


def _lowpass(values: np.ndarray, rate: float, cyclic: bool) -> np.ndarray:
    """Zero-phase filter along time. A cyclic track is filtered across its seam, any seam step preserved."""
    sos = butter(ORDER, min(CUTOFF_HZ, MAX_CUTOFF_OF_RATE * rate), fs=rate, output="sos")
    count = len(values)
    if not cyclic:
        return sosfiltfilt(sos, values, axis=0, padlen=min(count - 1, int(rate)))
    ramp = np.linspace(0.0, 1.0, count).reshape((count,) + (1,) * (values.ndim - 1)) * (values[-1] - values[0])
    level = values - ramp  # first == last, so repeating it introduces no step
    period = level[:-1]
    cycles = 2 * int(np.ceil(rate / len(period))) + 1
    tiled = np.concatenate([period] * cycles)
    start = len(period) * (cycles // 2)
    smooth = sosfiltfilt(sos, tiled, axis=0)[start:start + count]
    return smooth + ramp


def _pin_leg(closed: np.ndarray, points: np.ndarray, names, side: str, weight: np.ndarray) -> None:
    """Put a standing foot back on its own track (its drift ramped out) and re-bend the knee to reach it."""
    hip, knee, ankle, foot = (names.index(f"{side}_{part}") for part in ("hip", "knee", "ankle", "foot"))
    target = points[:, ankle] + weight * (points[0, ankle] - points[-1, ankle])
    upper = np.median(np.linalg.norm(points[:, knee] - points[:, hip], axis=1))
    lower = np.median(np.linalg.norm(points[:, ankle] - points[:, knee], axis=1))
    root = closed[:, hip]
    reach = np.linalg.norm(target - root, axis=1, keepdims=True)
    along_leg = (target - root) / np.maximum(reach, 1e-9)
    distance = np.clip(reach, abs(upper - lower) + 1e-4, upper + lower - 1e-6)
    along = (upper ** 2 - lower ** 2 + distance ** 2) / (2 * distance)
    bend = closed[:, knee] - root
    bend = bend - np.sum(bend * along_leg, axis=1, keepdims=True) * along_leg
    bend = bend / np.maximum(np.linalg.norm(bend, axis=1, keepdims=True), 1e-9)
    closed[:, knee] = root + along * along_leg + np.sqrt(np.maximum(upper ** 2 - along ** 2, 0.0)) * bend
    closed[:, ankle] = root + distance * along_leg
    closed[:, foot] = closed[:, ankle] + points[:, foot] - points[:, ankle]


def _stature(names: list[str], lengths: np.ndarray) -> float:
    """Ankle to head along the bones. A lying body's vertical extent is its thickness, not its height."""
    chain = ("head", "neck", "spine3", "spine2", "spine1", "left_knee", "left_ankle")
    return float(sum(lengths[names.index(name)] for name in chain if name in names))


def close_loop(joints: np.ndarray, names: tuple[str, ...], supported: Iterable[str] = ()) -> np.ndarray:
    """Spread a cycle's endpoint drift over every frame, so the wrap step matches the steps beside it.

    Source noise and drift leave the last frame short of the first, and nothing else closes that: the
    solver has no wrap term and filtering preserves it. A linear share per frame in bone-offset space keeps
    bone lengths exact. A blend of offsets still shifts a planted foot by millimetres, so ``supported`` feet
    are pinned to their own track afterwards.
    """
    points = np.asarray(joints, float)
    steps = np.linalg.norm(np.diff(points, axis=0), axis=2).max(axis=1)
    if np.linalg.norm(points[0] - points[-1], axis=1).max() <= ORDINARY_WRAP_RATIO * np.median(steps):
        return joints
    parents = rig.parents_for(tuple(names))
    lengths = np.array([0.0 if p < 0 else np.median(np.linalg.norm(points[:, j] - points[:, p], axis=1))
                        for j, p in enumerate(parents)])
    skeleton = rig.Rig(tuple(names), parents, lengths)
    params = rig.observed_params(points, skeleton)
    pace = 0.5 * (params[1] - params[0] + params[-1] - params[-2])
    excess = params[0] - params[-1] - pace
    # Move no more than needed: a wrap step within the cycle's own typical step of the pace is ordinary motion.
    shape = (len(params), len(names), 3)
    typical = np.median(np.linalg.norm(np.diff(params.reshape(shape), axis=0), axis=2), axis=0)
    size = np.maximum(np.linalg.norm(excess.reshape(shape[1:]), axis=1), 1e-12)
    keep = np.repeat(np.clip(1.0 - typical / size, 0.0, 1.0), 3)
    excess = excess * keep
    if not np.any(excess):
        return joints
    weight = np.linspace(-0.5, 0.5, len(params))[:, None]
    closed = rig.forward(params + weight * excess, skeleton)
    standing = set(supported)
    for side in ("left", "right"):
        if f"{side}_foot" in standing or f"{side}_ankle" in standing:
            _pin_leg(closed, points, list(names), side, weight)
    drift = (points[0] - points[-1]) - 0.5 * (points[1] - points[0] + points[-1] - points[-2])
    height = max(0.01, float(np.median(np.ptp(points[:, :, 1], axis=1))), _stature(list(names), lengths))
    if np.linalg.norm(drift, axis=1).max() > CLOSABLE_BODY_RATIO * height:
        return joints
    return closed


def close_seam(joints: np.ndarray, names: tuple[str, ...], planted: Iterable[str] = ()) -> np.ndarray:
    """Make a loop restart at the speed it had, changing only the frames beside the restart.

    A repetition is nearly still where it restarts, so a mismatch no bigger than an ordinary step, which
    ``close_loop`` leaves in, shows as a jump. Each side of the restart takes half of it, eased to nothing
    over a quarter of the cycle, in bone-offset space so lengths stay exact. ``planted`` legs stay where they
    are. A mismatch too big to be drift is left for the loop gates.
    """
    points = np.asarray(joints, float)
    frames = len(points)
    ease = frames // 4
    if ease < 2:
        return joints
    names = list(names)
    parents = rig.parents_for(tuple(names))
    lengths = np.array([0.0 if p < 0 else np.median(np.linalg.norm(points[:, j] - points[:, p], axis=1))
                        for j, p in enumerate(parents)])
    drift = points[0] - points[-1] - 0.5 * (points[1] - points[0] + points[-1] - points[-2])
    height = max(0.01, float(np.median(np.ptp(points[:, :, 1], axis=1))), _stature(names, lengths))
    if np.linalg.norm(drift, axis=1).max() > CLOSABLE_BODY_RATIO * height:
        return joints
    skeleton = rig.Rig(tuple(names), parents, lengths)
    params = rig.observed_params(points, skeleton)
    excess = params[0] - params[-1] - 0.5 * (params[1] - params[0] + params[-1] - params[-2])
    ramp = np.linspace(0.0, 1.0, ease + 1)[1:]
    ramp = 0.5 * ramp * ramp * (3.0 - 2.0 * ramp)
    weight = np.zeros(frames)
    weight[-ease:], weight[:ease] = ramp, -ramp[::-1]
    healed = rig.forward(params + weight[:, None] * excess, skeleton)
    standing = set(planted)
    for side in ("left", "right"):
        if f"{side}_foot" in standing or f"{side}_ankle" in standing:
            _pin_leg(healed, points, names, side, np.zeros((frames, 1)))
    return healed


def _rms(values: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.sum(values ** 2, axis=-1))))


def _excursion(joints: np.ndarray, root: int) -> np.ndarray:
    relative = joints - joints[:, root:root + 1]
    relative[:, root] = joints[:, root]
    return np.linalg.norm(np.ptp(relative, axis=0), axis=1)


def stabilize(joints: np.ndarray, names: tuple[str, ...], times_s: np.ndarray, *, cyclic: bool,
              supported: Iterable[str] = ()) -> Stabilized:
    """Close a cycle's endpoint drift, then remove rapid variation from (T, J, 3) joints.

    ``supported`` names joints resting on a surface. ``applied`` is true when either step changed the track.
    """
    closed = None
    if cyclic and len(joints) >= 4 * ORDER:
        candidate = close_loop(joints, names, supported)
        if candidate is not joints:
            joints = closed = candidate
    points = np.asarray(joints, float)

    def keep(reason: str, residual: float = 0.0) -> Stabilized:
        return Stabilized(joints, closed is not None, reason, residual, residual)

    steps = np.diff(np.asarray(times_s, float))
    if len(points) < 4 * ORDER or len(steps) != len(points) - 1:
        return keep("too few frames")
    step = float(np.median(steps))
    if not step > 0 or np.max(np.abs(steps - step)) > 0.1 * step:
        return keep("irregular sampling")

    rate = 1.0 / step
    parents = rig.parents_for(tuple(names))
    lengths = np.array([0.0 if p < 0 else np.median(np.linalg.norm(points[:, j] - points[:, p], axis=1))
                        for j, p in enumerate(parents)])
    skeleton = rig.Rig(tuple(names), parents, lengths)  # this track's own lengths, not a left/right average
    params = rig.observed_params(points, skeleton)
    smooth = _lowpass(params, rate, cyclic)
    for name in set(supported):
        joint = skeleton.names.index(name)
        while joint >= 0:
            smooth[:, skeleton.dof_of(joint)] = params[:, skeleton.dof_of(joint)]
            joint = parents[joint]
    result = rig.forward(smooth, skeleton)

    before = _rms(points - _lowpass(points, rate, cyclic))
    if before < NEGLIGIBLE_M:
        return keep("no rapid variation", before)
    # A single-frame spike is not movement range, so measure the input range without it.
    steady = median_filter(points, size=(3, 1, 1), mode="wrap" if cyclic else "nearest")
    wanted = _excursion(steady, skeleton.root)
    moving = wanted > RANGE_FLOOR_M
    lost = np.where(moving & (_excursion(result, skeleton.root) < RANGE_KEPT * wanted))[0]
    if len(lost):
        return keep("range lost: " + ", ".join(skeleton.names[j] for j in lost), before)
    after = _rms(result - _lowpass(result, rate, cyclic))
    if not after < before:
        return keep("rapid variation not reduced", before)
    return Stabilized(result, True, "", before, after)
