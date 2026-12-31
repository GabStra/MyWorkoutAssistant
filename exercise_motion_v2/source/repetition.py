"""Find repetitions in the detector's 2D pose, before any GPU work or vision review.

The 2D track is far steadier than reconstructed depth, so it chooses the window; later stages still
refine the exact cut in 3D. A whole source video is searched shot by shot, in overlapping chunks.
"""
from __future__ import annotations

from collections import Counter

import numpy as np
from scipy.ndimage import gaussian_filter1d

from ..alternation import LIMBS, MOVING_LIMB_RATIO, _episodes, _from_rest
from ..track2d import clean, jump_cuts, median_step, torso_jumped, torso_segment
from .cycle import (DOMINANT, MIN_CYCLE_SECONDS, RANGE_RETENTION, closest_repetition, phase_bands,
                    propose_cycles, propose_periodic_cycles)
from .stepping import Steps, _runs as _stretches, steps_of

MARGIN_S = 0.25     # room for the 3D cut to settle the exact endpoints
CHUNK_S = 16.0      # longest stretch searched at once; chunks overlap by half
SHOT_JUMP = 0.12    # mean joint displacement between frames (image heights) that means a cut
MAX_GAP_S = 0.5     # longest dropout inside one shot
SEEN_RATIO = 0.8    # share of a window in which the moving joints must be detected
MAX_UNMEASURED_S = 12.0  # longest clip reviewed as one repetition when none could be measured
END_BAND = 0.15     # share of the travel counted as being at one end of the motion
LEFT_END = 0.3      # beyond this share of the travel the motion has left that end
AT_REST = 0.05      # this close to the nearest it gets to its end, the motion has not started
PARTS = {"arms": ("shoulder", "elbow", "wrist"), "legs": ("knee", "ankle")}
# joints whose travel shows each of a definition's moving regions ("pelvis": the body's path in the image)
REGION_JOINTS = {"upper_limb": ("elbow", "wrist"), "hands": ("wrist",), "elbows": ("elbow",),
                 "shoulders": ("shoulder",), "torso": ("shoulder", "pelvis"), "hips": ("hip", "knee", "pelvis"),
                 "lower_limb": ("knee", "ankle", "pelvis"), "knees": ("knee", "pelvis"), "feet": ("ankle",)}


def mirrored_parts(execution: dict | None) -> tuple[str, ...]:
    """Joints whose two sides move alike by definition, so the better-seen side speaks for both."""
    return tuple(part for limb, parts in PARTS.items() if (execution or {}).get(limb) == "mirrored"
                 for part in parts)


def shots(frames: list[dict], aspect: float) -> list[tuple[int, int]]:
    """[start, stop) runs showing one followed person continuously.

    A run ends at a torso jump (the source review's test for another person), a jump of all keypoints,
    a cut to another take, or a gap without a person. Brief detector dropouts do not end it.
    """
    return _runs(clean(frames, aspect), aspect)


def _runs(frames: list[dict], aspect: float) -> list[tuple[int, int]]:
    """``shots`` of an already cleaned track."""
    runs: list[list[int]] = []
    last = torso = None  # last frame with a person, last measured torso
    cuts = jump_cuts(frames, aspect)
    for i, frame in enumerate(frames):
        joints = frame["joints"]
        if not joints:
            continue
        here = torso_segment(joints, aspect)
        cut = last is None or i in cuts or frame["sourceTimeSec"] - frames[last]["sourceTimeSec"] > MAX_GAP_S
        if not cut:
            step = median_step(frames[last]["joints"], joints, aspect)
            cut = step is None or step > SHOT_JUMP or bool(here and torso and torso_jumped(here, torso, step))
        if cut:
            runs.append([i, i + 1])
            torso = here
        else:
            runs[-1][1] = i + 1
            torso = here or torso
        last = i
    return [(start, stop) for start, stop in runs]


def longest_shot(frames: list[dict], aspect: float) -> tuple[float, float] | None:
    """(start, end) seconds of the longest continuous shot, or None when nobody is seen."""
    runs = [(frames[a]["sourceTimeSec"], frames[b - 1]["sourceTimeSec"]) for a, b in shots(frames, aspect)]
    return max(runs, key=lambda run: run[1] - run[0], default=None)


def _track(frames: list[dict], aspect: float, mirrored: tuple[str, ...] = ()):
    """(points (T,J,3) with a hip-centre pelvis first, seen (T,J), names) or None without hips."""
    names = sorted(set().union(*(frame["joints"] for frame in frames)))
    if not {"left_hip", "right_hip"} <= set(names):
        return None
    share = {name: np.mean([name in frame["joints"] for frame in frames]) for name in names}
    for part in mirrored:
        left, right = share.get(f"left_{part}"), share.get(f"right_{part}")
        if left is not None and right is not None and min(left, right) < SEEN_RATIO <= max(left, right):
            names.remove(f"left_{part}" if left < right else f"right_{part}")  # hidden: its track is guesswork
    points = np.zeros((len(frames), len(names) + 1, 3))
    seen = np.ones((len(frames), len(names) + 1), bool)
    for j, name in enumerate(names, 1):
        at = [i for i, frame in enumerate(frames) if name in frame["joints"]]
        track = np.array([frames[i]["joints"][name] for i in at], float) * (aspect, 1.0)
        for axis, sign in enumerate((1.0, -1.0)):  # image y points down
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


def _defining(names: tuple[str, ...], regions: tuple[str, ...]) -> np.ndarray:
    """Joints of the definition's moving ``regions``; every joint when it names none that were tracked.

    Without them whatever moved furthest sets the range, so a one-off change of position (legs lifted onto
    the bench) makes every repetition before and after it look partial.
    """
    parts = {part for region in regions for part in REGION_JOINTS.get(region, ())}
    chosen = np.array([name.rpartition("_")[2] in parts for name in names])
    return chosen if chosen.any() else np.ones(len(names), bool)


def _moving(travel: np.ndarray, defining: np.ndarray) -> np.ndarray:
    return defining & (travel >= DOMINANT * travel[defining].max())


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


def _at_rest(points: np.ndarray, moving: np.ndarray, times: np.ndarray,
             start: int, stop: int) -> tuple[int, int, int, int] | None:
    """(first, stop, padded first, padded stop) of the repetition from rest to rest around the loop [start, stop).

    A loop closes from any point of the motion, so one can start and end part way down and never reach the end
    position. The repetition instead runs from the far point of the loop to where the motion turns round on each
    side, at the end the loop was cut nearest, or for a cut in mid-motion the one the track holds longest. The margin only takes frames still at rest. None when a side never
    gets back to that end or the two turnarounds differ.
    """
    features = np.concatenate([points[:, :1], points[:, 1:] - points[:, :1]], axis=1)[:, moving]
    flat = features.reshape(len(points), -1)
    centred = flat - flat[start:stop].mean(axis=0)
    phase = centred @ np.linalg.svd(centred[start:stop], full_matrices=False)[2][0]
    low, high = np.percentile(phase[start:stop], (2, 98))
    span = max(float(high - low), 1e-9)
    cut = float(phase[start] + phase[stop - 1]) / 2  # a loop already cut near one end keeps that end
    rest = min((low, high), key=lambda end: abs(cut - end))
    if abs(cut - rest) > LEFT_END * span:
        rest = max((low, high), key=lambda end: int((np.abs(phase - end) <= END_BAND * span).sum()))
    away = np.abs(phase - rest) / span
    peak = start + int(np.argmax(away[start:stop]))
    ends, padded = [], []
    for step in (-1, 1):
        side = np.arange(peak, -1 if step < 0 else len(points), step)
        rested = np.flatnonzero(away[side] < LEFT_END)
        if not len(rested):
            return None
        run = side[rested[0]:]
        run = run[:np.argmax(np.r_[away[run] >= LEFT_END, True])]
        level = away[run].min() + AT_REST
        end = edge = int(run[np.argmax(away[run] <= level)])
        while (0 <= edge + step < len(points) and away[edge + step] <= level
               and abs(times[edge + step] - times[end]) <= MARGIN_S):
            edge += step
        ends.append(end)
        padded.append(edge)
    if abs(away[ends[0]] - away[ends[1]]) > END_BAND:  # two different poses: the loop would not close
        return None
    return ends[0], ends[1] + 1, padded[0], padded[1] + 1


def _complete(points, seen, moving, travel, cycles) -> list:
    """(cycle, excursion of the moving joints) for cycles that travel fully and were actually seen."""
    kept = []
    for cycle in cycles:
        window = slice(cycle.start, cycle.stop)
        reach = _excursion(points[window])
        if np.all(reach[moving] >= RANGE_RETENTION * travel[moving]) and seen[window][:, moving].mean() >= SEEN_RATIO:
            kept.append((cycle, float(reach[moving].max())))
    return kept


def _by_agreement(frames: list[dict], aspect: float, windows: list[tuple], mirrored: tuple[str, ...] = ()) -> list[int]:
    """Order of ``windows`` ((group, start, end), best loop first) that also favours the video's usual posture.

    The joints that do not move in most windows show how the exercise is held: a variant (hips raised, seated,
    another stance) repeats the same motion in another posture. Each window's loop rank is added to its rank by
    median distance to the other windows' posture, within its group. It assumes most windows show the exercise.
    """
    if len(windows) < 3:
        return list(range(len(windows)))
    postures, moving = [], Counter()
    for _, start, end in windows:
        tracked = _track([f for f in frames if start <= f["sourceTimeSec"] <= end], aspect, mirrored)
        if tracked is None:
            return list(range(len(windows)))
        points, seen, names = tracked
        shoulders = [j for j, name in enumerate(names) if name.endswith("_shoulder")]
        torso = np.median(np.linalg.norm(points[:, shoulders].mean(axis=1) - points[:, 0], axis=-1)) if shoulders else 0
        if torso <= 0:
            return list(range(len(windows)))
        travel = _excursion(points)
        moving.update(name for name, far in zip(names, travel >= DOMINANT * travel.max()) if far)
        postures.append({name: np.median(points[seen[:, j], j] - points[seen[:, j], 0], axis=0) / torso
                         for j, name in enumerate(names) if j and seen[:, j].any()})
    still = {name for posture in postures for name in posture if moving[name] <= len(windows) / 2}

    def apart(a, b):
        shared = sorted(still & a.keys() & b.keys())
        return np.mean([np.linalg.norm(a[name] - b[name]) for name in shared]) if shared else np.inf

    distance = [np.median([apart(a, b) for j, b in enumerate(postures) if j != i]) for i, a in enumerate(postures)]
    rank = np.argsort(np.argsort(distance, kind="stable"))
    return sorted(range(len(windows)), key=lambda i: (windows[i][0], i + int(rank[i]), i))


def _steps(frames: list[dict], aspect: float, times: np.ndarray) -> Steps | None:
    """The steps of one shot, or None when its feet stay where they are."""
    tracked = _track(frames, aspect)
    if tracked is None:
        return None
    points, seen, names = tracked
    return steps_of(times, np.where(seen[..., None], points[..., :2] * (1.0, -1.0), np.nan), names)


def _height(points: np.ndarray, names: tuple[str, ...], joint: int) -> np.ndarray:
    return points[:, joint, 1] - points[:, [names.index("left_ankle"), names.index("right_ankle")], 1].mean(axis=1)


def _out_and_back(points: np.ndarray, names: tuple[str, ...], steps: Steps, times: np.ndarray,
                  moving: np.ndarray) -> list[tuple[int, int]]:
    """[start, stop) of each single repetition that leaves the upright stance by a step and returns to it.

    It runs from standing still to standing still, so it never starts or ends mid-step. A stretch holding
    several repetitions (stepping into a split stance for a set and out again) is not one.
    """
    height = _height(points, names, 0)
    stances: list[list[tuple[int, int]]] = []
    for a, b in _stretches(steps.planted.all(axis=1)):
        same = next((stance for stance in stances if steps.same_stance(stance[0][0], a)), None)
        if same is None:
            stances.append([(a, b)])
        else:
            same.append((a, b))
    if not stances:
        return []
    home = max(stances, key=lambda visits: np.median(np.concatenate([height[a:b] for a, b in visits])))
    joints = [0, *(j for j, name in enumerate(names) if moving[j] and not name.endswith("_ankle"))]
    signal = max((_height(points, names, j) for j in joints), key=np.ptp)
    signal = gaussian_filter1d(signal, 2.0)

    def rested(a, b):  # frames at rest taken from a stance, at most half of it
        return int(min(np.searchsorted(times, times[a] + MARGIN_S) - a, (b - a) // 2))

    spans = []
    for (a, b), (c, d) in zip(home, home[1:]):
        first, stop = b - 1 - rested(a, b), c + rested(c, d) + 1
        if len(phase_bands(signal[first:stop])) == 3:
            spans.append((first, stop))
    return spans


def repetition_spans(frames: list[dict], aspect: float, limit: int = 5,
                     mirrored: tuple[str, ...] = (), closing_only: bool = False,
                     regions: tuple[str, ...] = ()) -> list[tuple[float, float]]:
    """Ranked, non-overlapping (start, end) seconds of complete repetitions in detector ``frames``.

    A repetition must cover the dominant excursion of the stretch it was found in, and of the video's
    typical repetition: a partial bounce closes a loop too, and is not one. ``aspect`` is width over height.
    ``closing_only`` leaves out best-effort spans whose ends do not measurably return to the start.
    A measured closing repetition always ranks above a best-effort one, whatever their seam scores.
    """
    if len(frames) < 2:
        return []
    frames = clean(frames, aspect)
    times = np.array([frame["sourceTimeSec"] for frame in frames], float)
    fps = (len(times) - 1) / (times[-1] - times[0])
    size = max(2, round(CHUNK_S * fps))
    found = []
    for begin, end in _runs(frames, aspect):
        if end - begin < 6:
            continue
        steps, away = _steps(frames[begin:end], aspect, times[begin:end]), []
        if steps is not None:
            points, seen, names = _track(frames[begin:end], aspect)  # both ankles define the stance
            travel = _excursion(points)
            moving = _moving(travel, _defining(names, regions))
            for first, stop in _out_and_back(points, names, steps, times[begin:end], moving):
                window = points[first:stop]
                reach = float(_excursion(window)[moving].max())
                if seen[first:stop][:, moving].mean() < SEEN_RATIO:
                    continue
                score = float(np.linalg.norm(window[0] - window[-1], axis=-1).max()) / max(reach, 1e-9)
                span = times[begin + first], times[begin + stop - 1]
                away.append(span)
                found.append((False, score, *span, reach, *span))
        for low in range(begin, max(begin + 1, end - size // 2), size // 2):
            high = min(end, low + size)
            tracked = _track(frames[low:high], aspect, mirrored)
            if tracked is None:
                continue
            points, seen, names = tracked
            travel = _excursion(points)
            defining = _defining(names, regions)
            moving = _moving(travel, defining)
            active_names = tuple(n for n, flag in zip(names, moving) if flag)
            proposed = propose_periodic_cycles(points, names, fps, active_joints=active_names)
            complete = _complete(points, seen, moving, travel, proposed)
            if not complete:
                complete = _complete(points, seen, moving, travel, propose_cycles(points, names, fps))
            best_effort = not complete
            if best_effort and not closing_only:  # noisy tracks may never close; the fit and its gates then own the seam
                closest = closest_repetition(points, names, fps, defining=defining)
                complete = _complete(points, seen, moving, travel, [closest] if closest else [])
            for cycle, reach in complete:
                rested = _at_rest(points, moving, times[low:high], cycle.start, cycle.stop)
                if rested:
                    first, stop, before, after = (low + i for i in rested)
                else:
                    first, stop = (low + cycle.start + i
                                   for i in _trim(points[cycle.start:cycle.stop], moving, reach))
                    before, after = begin, end
                if steps is not None:  # only whole steps count; other windows must keep both feet down
                    a, b = first - begin, stop - 1 - begin
                    if (not steps.planted[a:b + 1].all() or not steps.same_stance(a, b)
                            or any(times[first] < high and times[stop - 1] > low_ for low_, high in away)):
                        continue
                found.append((best_effort, cycle.score, times[first], times[stop - 1], reach,
                              times[before], times[after - 1]))
    if not found:
        return []
    # best-effort spans are guesses: they do not set the typical range a measured repetition must reach
    typical = float(np.median([row[4] for row in found if not row[0]] or [row[4] for row in found]))
    chosen: list[tuple[float, float]] = []
    padded: list[tuple[float, float]] = []
    groups: list[bool] = []
    for best_effort, _, start, end, reach, first, last in sorted(found):
        if reach >= RANGE_RETENTION * typical and all(end <= a or start >= b for a, b in chosen):
            chosen.append((float(start), float(end)))
            groups.append(best_effort)
            # the margin stays inside the repetition's own shot, and at rest when a rest was found
            padded.append((float(max(first, start - MARGIN_S)), float(min(last, end + MARGIN_S))))
    order = _by_agreement(frames, aspect, [(group, *span) for group, span in zip(groups, chosen)], mirrored)
    return [padded[i] for i in order][:limit]


def alternating_spans(frames: list[dict], aspect: float, limit: int = 5) -> list[tuple[float, float]]:
    """Ranked (start, end) seconds holding consecutive excursions, enough for one repetition of each side.

    Neither sides nor rest are settled here: the detector swaps left and right on a side view, and a long
    hold at the far end can pass for rest. Three excursions keep a whole left+right pair inside the window
    either way (two are accepted when the footage has no third); the 3D alternation finder cuts it.
    """
    if len(frames) < 2:
        return []
    frames = clean(frames, aspect)
    times = np.array([frame["sourceTimeSec"] for frame in frames], float)
    size = max(2, round(2 * CHUNK_S * (len(times) - 1) / (times[-1] - times[0])))
    found = []
    for begin, end in _runs(frames, aspect):
        # in chunks: the rest position of one set is not that of the set-up before it
        for low in range(begin, max(begin + 1, end - size // 2), size // 2):
            high = min(end, low + size)
            tracked = _track(frames[low:high], aspect) if high - low >= 6 else None
            if tracked is not None:
                found += _pairs(tracked[0], tracked[2], times[low:high])
    chosen: list[tuple[float, float]] = []
    groups: list[tuple[bool, bool]] = []
    widest = max((row[3] for row in found), default=0.0)
    for short, partial, _, reach, start, end in sorted(found):
        if reach >= MOVING_LIMB_RATIO * widest and all(end <= a or start >= b for a, b in chosen):
            chosen.append((start, end))
            groups.append((short, partial))
    order = _by_agreement(frames, aspect, [(group, *span) for group, span in zip(groups, chosen)])
    return [chosen[i] for i in order][:limit]


def _pairs(points, names, times) -> list:
    """(short, partial, relative end gap, reach, start, end) per run of consecutive excursions with rest around it."""
    distance = [_from_rest(points[:, names.index(tip)] - points[:, names.index(anchor)])[0]
                for anchor, tip in LIMBS.values() if anchor in names and tip in names]
    travel = [float(np.percentile(d, 98)) for d in distance]
    if not travel or max(travel) <= 0:
        return []
    activity = np.max([d / t for d, t in zip(distance, travel) if t >= MOVING_LIMB_RATIO * max(travel)], axis=0)
    episodes = [(a, b) for a, b in _episodes(activity) if times[b - 1] - times[a] >= MIN_CYCLE_SECONDS]
    found = []
    for count in (3, 2):
        for i in range(len(episodes) - count + 1):
            run = episodes[i:i + count]
            first, stop = run[0][0], run[-1][1]
            if first == 0 or stop == len(times):
                continue  # opens or closes mid-excursion: there is no rest to cut in
            start = max(times[first] - 2 * MARGIN_S, times[episodes[i - 1][1] - 1] if i else times[0])
            after = episodes[i + count][0] if i + count < len(episodes) else len(times) - 1
            last = min(times[stop - 1] + 2 * MARGIN_S, times[after])
            partial = min(activity[a:b].max() for a, b in run) < RANGE_RETENTION
            a, b = np.searchsorted(times, (start, last))
            gap = float(np.linalg.norm(points[a] - points[min(b, len(times) - 1)], axis=-1).max())
            reach = float(_excursion(points[a:b]).max())  # seam error is judged against how far the window goes
            found.append((count < 3, bool(partial), gap / max(reach, 1e-9), reach, float(start), float(last)))
    return found


def measured_complete(frames: list[dict], aspect: float, span, mirrored: tuple[str, ...] = (),
                      regions: tuple[str, ...] = ()) -> bool:
    """True when ``span`` (None: the whole clip) is a repetition measured to close over its full range."""
    closing = repetition_spans(frames, aspect, mirrored=mirrored, closing_only=True, regions=regions)
    if not closing:
        return False
    start, end = span or (frames[0]["sourceTimeSec"], frames[-1]["sourceTimeSec"])
    # the span holds one closing repetition and little besides it
    return any(start <= a + MARGIN_S and end >= b - MARGIN_S and (b - a) >= 0.6 * (end - start)
               for a, b in closing)


def repetition_span(frames: list[dict], aspect: float, mirrored: tuple[str, ...] = (),
                    alternating: bool = False, regions: tuple[str, ...] = ()) -> tuple[float, float] | None:
    """The best repetition of ``frames`` (``alternating``: the best left+right pair), or None."""
    spans = (alternating_spans(frames, aspect, limit=1) if alternating
             else repetition_spans(frames, aspect, limit=1, mirrored=mirrored, regions=regions))
    return spans[0] if spans else None
