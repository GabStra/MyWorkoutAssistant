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


def _rms(values: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.sum(values ** 2, axis=-1))))


def _excursion(joints: np.ndarray, root: int) -> np.ndarray:
    relative = joints - joints[:, root:root + 1]
    relative[:, root] = joints[:, root]
    return np.linalg.norm(np.ptp(relative, axis=0), axis=1)


def stabilize(joints: np.ndarray, names: tuple[str, ...], times_s: np.ndarray, *, cyclic: bool,
              supported: Iterable[str] = ()) -> Stabilized:
    """Remove rapid variation from (T, J, 3) joints. ``supported`` names joints resting on a surface."""
    points = np.asarray(joints, float)

    def keep(reason: str, residual: float = 0.0) -> Stabilized:
        return Stabilized(joints, False, reason, residual, residual)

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
