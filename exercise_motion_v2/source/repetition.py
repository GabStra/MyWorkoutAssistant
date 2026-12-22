"""Find repetitions in the detector's 2D pose, before any GPU work or vision review.

The 2D track is far steadier than reconstructed depth, so it chooses the window; later stages still
refine the exact cut in 3D. A whole source video is searched shot by shot, in overlapping chunks.
"""
from __future__ import annotations

import numpy as np

from .cycle import RANGE_RETENTION, propose_cycles

MARGIN_S = 0.25     # room for the 3D cut to settle the exact endpoints
CHUNK_S = 16.0      # longest stretch searched at once; chunks overlap by half
SHOT_JUMP = 0.12    # mean joint displacement between frames (image heights) that means a cut
DOMINANT = 0.5      # joints travelling this share of the furthest one must all complete their range
SEEN_RATIO = 0.8    # share of a window in which the moving joints must be detected


def _shots(frames: list[dict], aspect: float) -> list[tuple[int, int]]:
    """[start, stop) runs with one followed person: cuts at empty frames and keypoint jumps."""
    cuts = [0]
    for i in range(1, len(frames)):
        before, after = frames[i - 1]["joints"], frames[i]["joints"]
        shared = before.keys() & after.keys()
        if not shared or np.mean([np.hypot((after[n][0] - before[n][0]) * aspect, after[n][1] - before[n][1])
                                  for n in shared]) > SHOT_JUMP:
            cuts.append(i)
    return list(zip(cuts, cuts[1:] + [len(frames)]))


def _track(frames: list[dict], aspect: float):
    """(points (T,J,3) with a hip-centre pelvis first, seen (T,J), names) or None without hips."""
    names = sorted(set().union(*(frame["joints"] for frame in frames)))
    if not {"left_hip", "right_hip"} <= set(names):
        return None
    points = np.zeros((len(frames), len(names) + 1, 3))
    seen = np.ones((len(frames), len(names) + 1), bool)
    for j, name in enumerate(names, 1):
        at = [i for i, frame in enumerate(frames) if name in frame["joints"]]
        track = np.array([frames[i]["joints"][name] for i in at], float)
        for axis, sign in enumerate((aspect, -1.0)):  # image y points down
            points[:, j, axis] = sign * np.interp(np.arange(len(frames)), at, track[:, axis])
        seen[:, j] = False
        seen[at, j] = True
    hips = [names.index("left_hip") + 1, names.index("right_hip") + 1]
    points[:, 0] = points[:, hips].mean(axis=1)
    return points, seen, ("pelvis", *names)


def _excursion(points: np.ndarray) -> np.ndarray:
    """Trimmed travel of the pelvis in the image and of every joint around it."""
    features = np.concatenate([points[:, :1], points[:, 1:] - points[:, :1]], axis=1)
    return np.linalg.norm(np.subtract(*np.percentile(features, (98, 2), axis=0)), axis=-1)


def _trim(points: np.ndarray, moving: np.ndarray, reach: float) -> tuple[int, int]:
    """[start, stop) of the excursion inside a closed loop, without the idle time around it."""
    features = np.concatenate([points[:, :1], points[:, 1:] - points[:, :1]], axis=1)[:, moving]
    ends = []
    for track in (features, features[::-1]):
        away = np.linalg.norm(track - track[0], axis=-1).max(axis=1)
        onset = int(np.argmax(away > 0.25 * reach))
        while onset and away[onset] > 0.05 * reach:
            onset -= 1
        ends.append(onset)
    return ends[0], len(points) - ends[1]


def repetition_spans(frames: list[dict], aspect: float, limit: int = 5) -> list[tuple[float, float]]:
    """Ranked, non-overlapping (start, end) seconds of complete repetitions in detector ``frames``.

    A repetition must cover the dominant excursion of the stretch it was found in, and of the video's
    typical repetition: a partial bounce closes a loop too, and is not one. ``aspect`` is width over height.
    """
    if len(frames) < 2:
        return []
    times = np.array([frame["sourceTimeSec"] for frame in frames], float)
    fps = (len(times) - 1) / (times[-1] - times[0])
    size = max(2, round(CHUNK_S * fps))
    found = []
    for begin, end in _shots(frames, aspect):
        if end - begin < 6:
            continue
        for low in range(begin, max(begin + 1, end - size // 2), size // 2):
            high = min(end, low + size)
            tracked = _track(frames[low:high], aspect)
            if tracked is None:
                continue
            points, seen, names = tracked
            travel = _excursion(points)
            moving = travel >= DOMINANT * travel.max()
            for cycle in propose_cycles(points, names, fps):
                window = slice(cycle.start, cycle.stop)
                reach = _excursion(points[window])
                if (np.all(reach[moving] >= RANGE_RETENTION * travel[moving])
                        and seen[window][:, moving].mean() >= SEEN_RATIO):
                    first, stop = _trim(points[window], moving, float(reach[moving].max()))
                    found.append((cycle.score, times[low + cycle.start + first], times[low + cycle.start + stop - 1],
                                  float(reach[moving].max())))
    if not found:
        return []
    typical = float(np.median([reach for *_, reach in found]))
    chosen: list[tuple[float, float]] = []
    for _, start, end, reach in sorted(found):
        if reach >= RANGE_RETENTION * typical and all(end <= a or start >= b for a, b in chosen):
            chosen.append((float(start), float(end)))
    return [(max(float(times[0]), a - MARGIN_S), min(float(times[-1]), b + MARGIN_S)) for a, b in chosen[:limit]]


def repetition_span(frames: list[dict], aspect: float) -> tuple[float, float] | None:
    """The best repetition of ``frames``, or None."""
    spans = repetition_spans(frames, aspect, limit=1)
    return spans[0] if spans else None
