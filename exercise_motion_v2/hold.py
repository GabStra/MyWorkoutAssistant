"""Static holds (``completionMode`` stable_hold): the window, the near-still loop and the forearm contact.

A hold has no repetition. Its window is the longest stretch where the 2D track stays put, and its loop
keeps only the slow motion observed there (breathing, small settling), which closes it by construction.
"""
from __future__ import annotations

import numpy as np

STILL = 0.06            # joint travel from the stretch's first frame, in image heights (tolerates breathing/micro-drift)
MIN_HOLD_S, MAX_HOLD_S = 1.5, 4.0
KEEP_HZ = 1.0
MAX_LOOP_TRAVEL_M = 0.12    # a reconstructed window moving more than this is not a hold
ELBOW_REST_M = 0.12         # elbow this close to the lowest foot carries weight on the forearm


def stable_span(frames: list[dict], aspect: float) -> tuple[float, float] | None:
    """(start, end) seconds of the longest still stretch of at least MIN_HOLD_S, centred, or None."""
    names = sorted(set().union(*(f["joints"] for f in frames))) if frames else []
    if not names:
        return None
    track = np.array([[f["joints"].get(n, (np.nan, np.nan)) for n in names] for f in frames], float)
    track[..., 0] *= aspect
    times = np.array([f["sourceTimeSec"] for f in frames], float)
    best, start = (0.0, 0, 0), 0
    for stop in range(1, len(frames) + 1):
        while start < stop - 1:
            moved = np.linalg.norm(track[start:stop] - track[start], axis=-1)
            moved = moved[np.isfinite(moved)]
            # A few detector jitters do not end a hold.
            if moved.size and np.percentile(moved, 98) <= STILL:
                break
            start += 1
        length = times[stop - 1] - times[start]
        if length > best[0]:
            best = (float(length), start, stop)
    length, start, stop = best
    if length < MIN_HOLD_S:
        return None
    middle, half = (times[start] + times[stop - 1]) / 2, min(length, MAX_HOLD_S) / 2
    return float(middle - half), float(middle + half)


def still_loop(joints: np.ndarray, times: np.ndarray) -> np.ndarray:
    """``joints`` (T,J,3) as a closed loop keeping motion up to KEEP_HZ. Raises if the window is not a hold."""
    count = len(joints)
    if count < 8:
        raise ValueError("hold window is too short")
    if np.ptp(joints, axis=0).max() > 2 * MAX_LOOP_TRAVEL_M:
        raise ValueError("source moves too much for a static hold")
    ramp = np.linspace(-0.5, 0.5, count)[:, None, None]
    closed = joints - ramp * (joints[-1] - joints[0])  # drift would otherwise ring at the seam
    spectrum = np.fft.rfft(closed, axis=0)
    fps = (count - 1) / (times[-1] - times[0])
    spectrum[np.fft.rfftfreq(count, 1 / fps) > KEEP_HZ] = 0
    loop = np.fft.irfft(spectrum, n=count, axis=0)
    if np.ptp(loop, axis=0).max() > MAX_LOOP_TRAVEL_M:
        raise ValueError("source moves too much for a static hold")
    return loop


def forearm_contacts(joints: np.ndarray, names) -> dict[str, np.ndarray]:
    """Elbows that stay at foot level through the hold, as observed contacts."""
    ix = {name: i for i, name in enumerate(names)}
    feet = [ix[n] for n in ("left_ankle", "left_foot", "right_ankle", "right_foot") if n in ix]
    floor = joints[:, feet, 1].min(axis=1)
    return {side + "_elbow": np.ones(len(joints), bool) for side in ("left", "right")
            if side + "_elbow" in ix and np.median(joints[:, ix[side + "_elbow"], 1] - floor) < ELBOW_REST_M}
