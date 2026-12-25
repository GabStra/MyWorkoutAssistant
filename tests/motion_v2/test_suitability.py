"""Suitability only orders and warns: the pure ranking and the legacy checks it carries."""
import numpy as np
from exercise_motion_v2 import suitability


def _measure(pose, in_plane):
    return {"values": {"pose": pose, "in_plane": in_plane}, "warnings": []}


def test_rank_orders_by_summed_ranks_and_keeps_unmeasured_last():
    assert suitability.rank([_measure(.5, .2), None, _measure(.9, .8)]) == [2, 0, 1]
    assert suitability.rank([_measure(.5, .5), _measure(.5, .5)]) == [0, 1]
    assert suitability.rank([None]) == [0]


def test_spread_windows_cover_the_whole_video_within_the_budget():
    windows = suitability.spread_windows(300.0)
    assert windows[0][0] == 0 and windows[-1][1] == 300
    assert sum(end - start for start, end in windows) <= 60
    assert suitability.spread_windows(2.0) == [(0.0, 2.0)]


def test_a_one_off_change_of_position_does_not_set_the_range_of_a_repetition():
    from exercise_motion_v2.source import repetition

    names = ("pelvis", "left_ankle", "left_wrist")
    travel = np.array([0.02, 0.6, 0.3])
    assert repetition._moving(travel, repetition._defining(names, ())).tolist() == [False, True, False]
    assert repetition._moving(travel, repetition._defining(names, ("upper_limb",))).tolist() == [False, False, True]


def test_a_limb_never_seen_whole_has_no_say_in_the_image_plane():
    trunk = {f"{side}_{part}": [.5, y] for side in ("left", "right") for part, y in (("shoulder", .3), ("hip", .6))}
    frames = [{"joints": trunk} for _ in range(12)]
    assert suitability._in_plane(frames, 16 / 9, [suitability.ARM]) == 0.0
