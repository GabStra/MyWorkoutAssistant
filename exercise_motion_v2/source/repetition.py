"""Find one repetition in the detector's 2D pose, before any GPU work or vision review.

The 2D track is far steadier than reconstructed depth, so it chooses the window; later stages still
refine the exact cut in 3D.
"""
from __future__ import annotations

import numpy as np

from .cycle import propose_cycles

MARGIN_S = 0.25  # room for the 3D cut to settle the exact endpoints


def repetition_span(frames: list[dict], aspect: float) -> tuple[float, float] | None:
    """(start, end) seconds of the best closing repetition in detector ``frames``, or None.

    ``aspect`` is video width over height: detector coordinates are normalized per axis.
    """
    names = sorted(set().union(*(frame["joints"] for frame in frames))) if frames else []
    if len(frames) < 2 or not {"left_hip", "right_hip"} <= set(names):
        return None
    times = np.array([frame["sourceTimeSec"] for frame in frames], float)
    points = np.zeros((len(frames), len(names) + 1, 3))
    for j, name in enumerate(names, 1):
        seen = [i for i, frame in enumerate(frames) if name in frame["joints"]]
        track = np.array([frames[i]["joints"][name] for i in seen], float)
        for axis, sign in enumerate((aspect, -1.0)):  # image y points down
            points[:, j, axis] = sign * np.interp(np.arange(len(frames)), seen, track[:, axis])
    hips = [names.index("left_hip") + 1, names.index("right_hip") + 1]
    points[:, 0] = points[:, hips].mean(axis=1)
    cycles = propose_cycles(points, ("pelvis", *names), (len(times) - 1) / (times[-1] - times[0]))
    if not cycles:
        return None
    best = cycles[0]
    return max(times[0], times[best.start] - MARGIN_S), min(times[-1], times[best.stop - 1] + MARGIN_S)
