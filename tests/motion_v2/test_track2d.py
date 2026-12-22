"""Brief detector faults are cleaned out of the 2D track; lasting changes stay."""
from __future__ import annotations

from exercise_motion_v2.track2d import clean, jump_cuts

POSE = {"left_shoulder": (.60, .60), "right_shoulder": (.62, .60), "left_hip": (.40, .60),
        "right_hip": (.42, .60), "left_ankle": (.20, .70), "right_ankle": (.22, .70)}


def _frames(changed: range = range(0), dx: float = 0.0, hip_dy: float = 0.0) -> list[dict]:
    return [{"sourceTimeSec": i / 30, "joints": {
        name: [x + (dx if i in changed else 0), y + (hip_dy if i in changed and "hip" in name else 0)]
        for name, (x, y) in POSE.items()}} for i in range(90)]


def test_spikes_jolts_and_swaps_are_cleaned_but_a_lasting_move_is_kept():
    jolted = clean(_frames(range(40, 43), dx=.3), 1.0)
    assert [bool(frame["joints"]) for frame in jolted[39:44]] == [True, False, False, False, True]
    frames = _frames()
    for frame in frames:
        frame["joints"]["left_ankle"] = [.20, .90]  # sides well apart
    swapped = frames[40]["joints"]
    swapped["left_ankle"], swapped["right_ankle"] = swapped["right_ankle"], swapped["left_ankle"]
    assert clean(frames, 1.0)[40]["joints"] == frames[39]["joints"]
    assert clean(_frames(range(45, 90), dx=.3), 1.0) == _frames(range(45, 90), dx=.3)


def test_lasting_hip_move_opens_a_take_but_a_camera_move_does_not():
    assert jump_cuts(clean(_frames(range(45, 90), hip_dy=-.08), 1.0), 1.0) == {45}
    assert jump_cuts(clean(_frames(range(40, 43), hip_dy=-.08), 1.0), 1.0) == set()
    assert jump_cuts(clean(_frames(range(45, 90), dx=.08), 1.0), 1.0) == set()
