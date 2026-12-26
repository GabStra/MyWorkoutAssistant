import numpy as np

from exercise_motion_v2.source import repetition_spans, shots
from exercise_motion_v2.source.cycle import range_joints


def _frame(i, x):
    joints = {f"{side}_{part}": [x, y] for side in ("left", "right") for part, y in (("shoulder", .3), ("hip", .5))}
    return {"sourceTimeSec": i / 10, "joints": joints if x is not None else {}}


def test_shots_break_on_another_person_but_not_on_a_dropout():
    xs = [.3] * 10 + [None] * 2 + [.3] * 8 + [.7] * 10
    frames = [_frame(i, x) for i, x in enumerate(xs)]
    assert shots(frames, 16 / 9) == [(0, 20), (20, 30)]


def _curl(i, hidden, depth=1.0):
    """Two repetitions of a two-arm lift at 10 fps; the right arm is mostly undetected and noisy."""
    lift = depth * 0.2 * (1 - np.cos(2 * np.pi * i / 30)) / 2
    joints = {}
    for side, x in (("left", .45), ("right", .55)):
        joints |= {f"{side}_shoulder": [x, .3], f"{side}_hip": [x, .5], f"{side}_elbow": [x, .42 - lift / 2],
                   f"{side}_wrist": [x, .54 - lift]}
    if hidden:
        if i % 3:
            del joints["right_wrist"], joints["right_elbow"]
        else:
            joints["right_wrist"] = [.55, .3 + .03 * (i % 7)]
    return {"sourceTimeSec": i / 10, "joints": joints}


def test_hidden_arm_does_not_block_a_mirrored_repetition():
    frames = [_curl(i, hidden=True) for i in range(90)]
    assert repetition_spans(frames, 16 / 9, mirrored=("elbow", "wrist"))


def test_swapped_labels_are_not_a_cut():
    frames = [_curl(i, hidden=False) for i in range(20)]
    for frame in frames[10:]:
        joints = frame["joints"]
        for part in ("shoulder", "elbow", "wrist", "hip"):
            joints[f"left_{part}"], joints[f"right_{part}"] = joints[f"right_{part}"], joints[f"left_{part}"]
    assert shots(frames, 16 / 9) == [(0, 20)]


def test_a_joint_that_only_follows_does_not_define_the_range():
    travel = np.array([0.33, 0.31, 0.19])  # wrist, elbow, shoulder
    assert range_joints(travel, 0.4).tolist() == [True, True, False]


def test_a_torso_seen_end_on_jittering_is_not_another_person():
    """Lying towards the camera the torso is a few pixels long: its centre jumps while the limbs stay put."""
    frames = []
    for i in range(20):
        joints = {f"{side}_{part}": [x, y] for side, x in (("left", .45), ("right", .55))
                  for part, y in (("shoulder", .50), ("hip", .54), ("knee", .7), ("ankle", .85), ("wrist", .2))}
        if i % 2:  # the hips land on the far side of the shoulders
            for side in ("left", "right"):
                joints[f"{side}_hip"] = [joints[f"{side}_hip"][0], .42]
        frames.append({"sourceTimeSec": i / 10, "joints": joints})
    assert shots(frames, 16 / 9) == [(0, 20)]
