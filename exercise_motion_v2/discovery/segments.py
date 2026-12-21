"""Window proposal: motion intervals from frame-difference scores, then overlapping review windows."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from exercise_motion_v2.discovery import policy
from exercise_motion_v2.discovery.model import Window


@dataclass(frozen=True)
class Interval:
    start_s: float
    end_s: float
    score: float


def _merge(intervals: list[Interval], gap_s: float) -> list[Interval]:
    merged: list[Interval] = []
    for iv in sorted(intervals, key=lambda i: i.start_s):
        if merged and iv.start_s - merged[-1].end_s <= gap_s:
            p = merged[-1]
            merged[-1] = Interval(p.start_s, max(p.end_s, iv.end_s), max(p.score, iv.score))
        else:
            merged.append(iv)
    return merged


def motion_intervals(times: np.ndarray, scores: np.ndarray, duration_s: float) -> list[Interval]:
    """Active spans where frame difference exceeds median + ratio*(p90 - median); whole video when none."""
    whole = [Interval(0.0, duration_s, 1.0)]
    if len(scores) == 0:
        return whole
    s = np.sort(scores)
    median, high = s[len(s) // 2], s[int((len(s) - 1) * 0.9)]
    active = scores >= median + (high - median) * policy.MOTION_THRESHOLD_RATIO
    if not active.any():
        return whole
    t, sc = times[active], scores[active]
    gap = max(2.0 / policy.MOTION_FPS, policy.MOTION_MERGE_GAP_S)
    cuts = np.flatnonzero(np.diff(t) > gap) + 1
    pad = policy.MOTION_PADDING_S
    spans = [Interval(max(0.0, g[0] - pad), min(duration_s, g[-1] + pad), float(c.mean()))
             for g, c in zip(np.split(t, cuts), np.split(sc, cuts))]
    long_enough = [i for i in _merge(spans, policy.MOTION_MERGE_GAP_S)
                   if i.end_s - i.start_s >= policy.MOTION_MIN_INTERVAL_S]
    return sorted(long_enough, key=lambda i: -i.score)[:policy.MAX_MOTION_CANDIDATES] or whole


def tile_windows(interval: Interval, duration_s: float) -> list[Window]:
    """Overlapping windows covering the interval; a short interval becomes one full-length window."""
    step = policy.WINDOW_S - policy.OVERLAP_S
    last = max(min(interval.end_s, duration_s) - policy.WINDOW_S, 0.0)
    starts = list(np.arange(interval.start_s, last, step)) + [last]
    return [Window(round(s, 3), round(min(s + policy.WINDOW_S, duration_s), 3)) for s in starts]


def candidate_windows(intervals: list[Interval], duration_s: float, count: int) -> list[Window]:
    """Windows of the strongest intervals first, thinned to ``count`` evenly spaced picks."""
    ordered = sorted(intervals, key=lambda i: -i.score)
    windows = list(dict.fromkeys(w for iv in ordered for w in tile_windows(iv, duration_s)))
    if len(windows) <= count:
        return windows
    return [windows[i] for i in np.unique(np.linspace(0, len(windows) - 1, count).round().astype(int))]
