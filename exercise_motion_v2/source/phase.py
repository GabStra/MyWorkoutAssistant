"""Source phase signal: the repetition's dominant 2D motion, measured against a stable body reference."""
from __future__ import annotations

import numpy as np

from .projection import Camera, Pose2D

REFERENCE_JOINTS = ("pelvis", "hips", "left_hip", "right_hip")
DOMINANT_RANGE_RATIO = 0.8   # joints within this fraction of the largest excursion define the phase


def source_phase_signal(pose: Pose2D, camera: Camera, times_s: np.ndarray) -> np.ndarray | None:
    """Vertical excursion (metres) of the dominant joints relative to the hips, sampled at ``times_s``.

    The dominant set is data-driven: every joint whose vertical range relative to the reference reaches
    80% of the largest. Returns None when the pose never observes both a reference and a mover.
    """
    names = list(pose.names)
    reference = [names.index(n) for n in REFERENCE_JOINTS if n in names]
    finite = np.isfinite(pose.joints[..., 1]).all(axis=0)
    if not reference or not finite[reference].any():
        return None
    anchor = pose.joints[:, [k for k in reference if finite[k]], 1].mean(axis=1)
    relative = pose.joints[:, :, 1] - anchor[:, None]
    candidates = [k for k in range(len(names)) if finite[k] and k not in reference]
    ranges = np.ptp(relative[:, candidates], axis=0)
    if not candidates or ranges.max() <= 0:
        return None
    movers = [k for k, r in zip(candidates, ranges) if r >= DOMINANT_RANGE_RATIO * ranges.max()]
    signal = relative[:, movers].mean(axis=1) / camera.transform[0]   # image units -> metres
    return np.interp(times_s, pose.times_s, signal)
