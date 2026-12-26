"""The detector's 2D track, cleaned once for everything that judges it: windows, shots and the person check."""
from __future__ import annotations

import numpy as np
from scipy.ndimage import median_filter

from .contracts import PERSON_JUMP_TORSOS, PERSON_STEP_SHARE

# A keypoint this many torso lengths off its running median is a detector jump, not movement:
# clean tracks stay within it (under 0.1% of samples), jumps on noisy ones last 1-2 frames, rarely 5.
SPIKE_TORSOS, SPIKE_WINDOW_S = 0.25, 0.5
# A cut to another take: the hips move against shoulders AND ankles (so a camera move does not count) in one
# frame, far more than in the frames around it. Measured on the cached videos (24,700 frames) with the large
# events labelled by eye: edits of 0.18 torso lengths or more stood 44x or more above their neighbouring
# steps, real movement of that size at most 31x. Smaller edits are not detected.
CUT_TORSOS, CUT_RATIO = 0.18, 40.0


def torso_segment(joints: dict, aspect: float):
    """(centre, length) of the shoulder-to-hip segment in image heights, or None."""
    ends = [[(joints[f"{side}_{part}"][0] * aspect, joints[f"{side}_{part}"][1])
             for side in ("left", "right") if f"{side}_{part}" in joints] for part in ("shoulder", "hip")]
    if not all(ends):
        return None
    upper, lower = (np.mean(end, axis=0) for end in ends)
    return (upper + lower) / 2, float(np.linalg.norm(upper - lower))


def median_step(before: dict, joints: dict, aspect: float) -> float | None:
    """Median keypoint displacement in image heights; a left/right label swap is not movement."""
    def moved(a, b):
        return float(np.hypot((joints[b][0] - before[a][0]) * aspect, joints[b][1] - before[a][1]))

    shared = before.keys() & joints.keys()
    steps = []
    for name in shared:
        other = name.replace("left_", "right_") if name.startswith("left_") else name.replace("right_", "left_")
        if other != name and other in shared:
            direct, swapped = moved(name, name) + moved(other, other), moved(name, other) + moved(other, name)
            steps.append(moved(name, name) if direct <= swapped else moved(name, other))
        else:
            steps.append(moved(name, name))
    return float(np.median(steps)) if steps else None


def torso_jumped(torso, before_torso, step: float | None) -> bool:
    """True when another person is followed: the torso centre left its place and the keypoints went with it.

    A torso seen end on (lying towards the camera) is a few pixels long and its centre jitters by more than that
    while the rest of the body stays where it was; a replaced person leaves no majority of keypoints behind.
    """
    jump = float(np.linalg.norm(torso[0] - before_torso[0]))
    return jump > PERSON_JUMP_TORSOS * before_torso[1] and (step is None or step > PERSON_STEP_SHARE * jump)


def _window(frames: list[dict]) -> int:
    """Odd number of frames covering SPIKE_WINDOW_S."""
    span_s = frames[-1]["sourceTimeSec"] - frames[0]["sourceTimeSec"]
    return max(3, round(SPIKE_WINDOW_S * (len(frames) - 1) / span_s) | 1) if span_s > 0 else 3


def clean(frames: list[dict], aspect: float) -> list[dict]:
    """``frames`` with brief left/right swaps undone and detector jumps removed, one for one.

    Everything is judged against a running median, which follows any lasting change (a movement, a cut,
    another person) and ignores a brief one. A frame where most joints jump at once (a camera jolt, a lost
    body) is dropped whole: its remaining joints are no more trustworthy.
    """
    torsos = [torso[1] for frame in frames if (torso := torso_segment(frame["joints"], aspect))]
    if not torsos:
        return frames
    reach = SPIKE_TORSOS * float(np.median(torsos))
    window = _window(frames)
    names = sorted(set().union(*(frame["joints"] for frame in frames)))
    at, typical = {}, {}
    for name in names:
        at[name] = [i for i, frame in enumerate(frames) if name in frame["joints"]]
        track = np.array([frames[i]["joints"][name][:2] for i in at[name]], float) * (aspect, 1.0)
        typical[name] = dict(zip(at[name], median_filter(track, (window, 1), mode="nearest")))
    out = []
    for i, frame in enumerate(frames):
        joints = dict(frame["joints"])

        def off(name, point):
            return float(np.linalg.norm(np.multiply(point[:2], (aspect, 1.0)) - typical[name][i]))

        for left in [name for name in joints if name.startswith("left_")]:
            right = "right_" + left[5:]
            if right not in joints:
                continue
            a, b = joints[left], joints[right]
            if max(off(left, a), off(right, b)) > reach and max(off(left, b), off(right, a)) <= reach:
                joints[left], joints[right] = b, a
        kept = {name: point for name, point in joints.items() if off(name, point) <= reach}
        out.append({**frame, "joints": kept if 2 * len(kept) >= len(joints) else {}})
    return out


def jump_cuts(frames: list[dict], aspect: float) -> set[int]:
    """Indices, in a ``clean`` track, of frames that open another take of the same person."""
    def mean(joints, part):
        points = [joints[name][:2] for name in (f"left_{part}", f"right_{part}") if name in joints]
        return np.mean(points, axis=0) * (aspect, 1.0) if points else None

    seen = []
    for i, frame in enumerate(frames):
        ends = [mean(frame["joints"], part) for part in ("hip", "shoulder", "ankle")]
        if all(end is not None for end in ends):
            seen.append((i, frame, ends))
    if len(seen) < 10:
        return set()
    torso = float(np.median([np.linalg.norm(hip - shoulder) for _, _, (hip, shoulder, _) in seen]))
    window = _window([frame for _, frame, _ in seen])
    moved = []
    for end in (1, 2):
        track = median_filter(np.array([ends[0] - ends[end] for _, _, ends in seen]), (window, 1), mode="nearest")
        moved.append(np.linalg.norm(np.diff(track, axis=0), axis=1) / torso)
    steps = np.minimum(*moved)
    cuts = set()
    for i in np.flatnonzero(steps > CUT_TORSOS):
        around = np.r_[steps[max(0, i - 5):max(0, i - 1)], steps[i + 2:i + 6]]
        if around.size and steps[i] > CUT_RATIO * max(float(np.median(around)), 1e-3):
            cuts.add(seen[i + 1][0])
    return cuts
