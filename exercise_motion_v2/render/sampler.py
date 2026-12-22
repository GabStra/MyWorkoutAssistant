"""Deterministic playback sampler. One owner for cursor/time mapping, wrap and seam metrics.

Cursor convention (identical to the Android ``FixedRigPlayback.samplePose``): a cursor is a
fractional frame index. Looping clips wrap modulo ``count`` so the interval
``[count-1, count)`` blends the last key into key 0 (the seam). Non-looping clips clamp to
``[0, count-1]``. Interpolation is linear (the Android non-rig branch) or cyclic Catmull-Rom.
"""
from __future__ import annotations

import numpy as np

from ..sampling import sample, sample_many


def cursor_for_time(t_s: float, fps: float, count: int, wrap: bool) -> float:
    """Playback time (seconds since clip start) to a fractional cursor."""
    c = t_s * fps
    return float(c % count) if wrap else float(min(max(c, 0.0), count - 1.0))


def cursor_grid(count: int, wrap: bool, per_frame: int = 1) -> np.ndarray:
    """Uniform cursors covering one playback period, including the seam interval when wrapping."""
    span = count if wrap else count - 1
    grid = np.arange(span * per_frame) / per_frame
    return grid if wrap else np.append(grid, count - 1.0)


def phase_cursors(count: int, wrap: bool, phases: int = 4) -> list[float]:
    """Cursors for per-phase view captures: evenly spaced phases plus both sides of the wrap."""
    span = count if wrap else count - 1
    cursors = [span * k / phases for k in range(phases)]
    if wrap:  # last key, mid-seam (fractional), first key, just after the wrap
        cursors += [count - 1.0, count - 0.5, 0.0, 0.5]
    else:
        cursors.append(count - 1.0)
    return sorted(set(round(float(c), 6) for c in cursors))


def seam_metrics(joints: np.ndarray, joint_names: tuple[str, ...] | list[str]) -> dict:
    """Wrap-seam quality: endpoint distances and the seam step against the median in-clip step.

    ``joints`` is (T, J, 3). Endpoint distances use per-joint |last - first|, as the legacy
    ``loopBridgeQualityMetrics`` does; the seam step ratio compares last->first with the median
    of in-clip per-frame maximum joint steps.
    """
    ends = np.linalg.norm(joints[-1] - joints[0], axis=1)
    steps = np.linalg.norm(np.diff(joints, axis=0), axis=2).max(axis=1) if len(joints) > 1 else np.zeros(1)
    med = float(np.median(steps)) or 1e-12
    worst = int(ends.argmax())
    return {
        "endpointAverageDistance": float(ends.mean()),
        "endpointMaxDistance": float(ends.max()),
        "endpointJoint": str(joint_names[worst]),
        "medianStepDistance": med,
        "seamToMedianStepRatio": float(ends.max() / med),
    }
