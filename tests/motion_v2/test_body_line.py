"""A definition may declare that knees, hips and shoulders stay in line, which no hip keypoint can show."""
from __future__ import annotations

import numpy as np

from exercise_motion_v2.contracts import PoseTrack
from exercise_motion_v2.fit.canonical import straight_from_knees, technique_target
from exercise_motion_v2.validate.technique import body_line_check

NAMES = ("pelvis", *(f"{side}_{part}" for side in ("left", "right")
                     for part in ("hip", "knee", "ankle", "shoulder", "elbow", "wrist")))


def bent_lowering(frames=5):
    """A kneeling body leaning forward with its hips bent 40 degrees, y up and travel along x."""
    out = []
    for lean in np.linspace(0.1, 1.2, frames):
        def along(angle, length):
            return np.array([np.sin(angle), np.cos(angle), 0.0]) * length
        points = {"pelvis": None}
        for side, z in (("left", 0.1), ("right", -0.1)):
            knee = np.array([0.0, 0.1, z])
            hip = knee + along(lean - np.radians(20), 0.4)
            shoulder = hip + along(lean + np.radians(20), 0.5) + [0.0, 0.0, z]
            elbow = shoulder + [0.05, -0.28, 0.0]
            points.update({f"{side}_hip": hip, f"{side}_knee": knee, f"{side}_ankle": knee - [0.4, -0.05, 0.0],
                           f"{side}_shoulder": shoulder, f"{side}_elbow": elbow,
                           f"{side}_wrist": elbow + [0.0, -0.25, 0.0]})
        points["pelvis"] = (points["left_hip"] + points["right_hip"]) / 2 + [0.0, 0.05, 0.0]
        out.append([points[n] for n in NAMES])
    return np.array(out)


def joint(points, name):
    return points[:, NAMES.index(name)]


def length(points, a, b):
    return np.linalg.norm(joint(points, a) - joint(points, b), axis=1)


def test_hips_open_without_moving_knees_bones_or_arm_directions():
    bent = bent_lowering()
    straight = straight_from_knees(bent, NAMES)
    assert not body_line_check(bent, list(NAMES)).passed
    assert body_line_check(straight, list(NAMES)).value < 1.0
    for name in ("left_knee", "right_knee", "left_ankle", "right_ankle"):
        np.testing.assert_allclose(joint(straight, name), joint(bent, name))
    for a, b in (("left_hip", "left_knee"), ("left_hip", "left_shoulder"), ("pelvis", "left_hip"),
                 ("left_hip", "right_hip"), ("left_shoulder", "right_shoulder")):
        np.testing.assert_allclose(length(straight, a, b), length(bent, a, b))
    for part in ("elbow", "wrist"):
        np.testing.assert_allclose(joint(straight, f"left_{part}") - joint(straight, "left_shoulder"),
                                   joint(bent, f"left_{part}") - joint(bent, "left_shoulder"))


def test_only_a_declared_line_changes_the_reference():
    bent = bent_lowering()
    pose = PoseTrack(np.arange(len(bent)) / 30.0, bent, NAMES, np.ones(bent.shape[:2]))
    assert technique_target(pose, pose.execution) is pose
    declared = PoseTrack(pose.times_s, bent, NAMES, pose.confidence, body_line="knees_to_shoulders")
    target = technique_target(declared, declared.execution)
    assert body_line_check(target.joints, list(NAMES)).passed
    np.testing.assert_allclose(target.observed_joints, bent)
