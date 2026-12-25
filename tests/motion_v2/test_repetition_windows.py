"""Whole-video repetition search: full repetitions are found after setup, partial bounces are not."""
import numpy as np

from exercise_motion_v2.source import repetition_spans
from exercise_motion_v2.source.repetition import _at_rest

FPS = 10.0
STANDING = {"shoulder": (0.5, 0.3), "hip": (0.5, 0.55), "knee": (0.5, 0.72), "ankle": (0.5, 0.9), "wrist": (0.5, 0.55)}


def video(lifts):
    """One side-on person whose wrists rise by ``lifts`` (image heights) per frame."""
    frames = []
    for n, lift in enumerate(lifts):
        joints = {}
        for side, offset in (("left", -0.02), ("right", 0.02)):
            for name, (x, y) in STANDING.items():
                joints[f"{side}_{name}"] = [x + offset, y - (lift if name == "wrist" else 0.0)]
        frames.append({"sourceTimeSec": n / FPS, "joints": joints})
    return frames


def rep(height, seconds=2.0):
    return height * 0.5 * (1 - np.cos(2 * np.pi * np.arange(round(seconds * FPS)) / (seconds * FPS)))


def test_full_repetitions_beat_bounces_after_a_long_setup():
    rest = np.zeros(200)
    lifts = np.concatenate([rest, rep(0.05, 1.0), rep(0.3), np.zeros(5), rep(0.3), rest[:20]])
    spans = repetition_spans(video(lifts), aspect=16 / 9)
    assert spans
    for start, end in spans:
        inside = lifts[round(start * FPS):round(end * FPS) + 1]
        assert inside.max() > 0.25 and end - start < 3.5


def test_no_window_in_a_still_video():
    assert repetition_spans(video(np.zeros(100)), aspect=16 / 9) == []


def test_a_loop_cut_part_way_moves_out_to_the_end_of_the_motion():
    # standing, a slow way down, a quick way up; the loop offered runs from part way down to the same spot
    one = np.concatenate([np.zeros(4), np.linspace(0, 0.3, 36), np.linspace(0.3, 0, 14)[1:]])
    height = np.concatenate([one, one, one])
    points = np.zeros((len(height), 2, 3))
    points[:, 0, 1] = -height
    start = 4 + 6  # a sixth of the way down
    first, stop, before, after = _at_rest(points, np.array([True, False]), np.arange(len(height)) / FPS,
                                          start, start + len(one))
    assert height[first] <= 0.05 * 0.3 and height[stop - 1] <= 0.05 * 0.3
    assert height[before] <= 0.05 * 0.3 and height[after - 1] <= 0.05 * 0.3
    assert height[first:stop].max() == 0.3 and before <= first < stop <= after
