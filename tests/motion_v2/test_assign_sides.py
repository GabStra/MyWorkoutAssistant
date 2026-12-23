import numpy as np

from exercise_motion_v2.source.projection import Camera, Pose2D
from exercise_motion_v2.source.registration import assign_sides


class _Track:
    joint_names = ("left_knee", "right_knee", "left_ankle", "right_ankle")
    joints = np.tile(np.array([[-.3, .6, 0], [.1, .5, 0], [-.3, .2, 0], [.4, .6, 0]], float), (6, 1, 1))


class _Raw:
    track = _Track
    source_time_s = np.arange(6.0)


def test_a_stretch_of_exchanged_legs_takes_its_sides_from_the_reconstruction():
    truth = _Track.joints[..., :2].copy()
    seen = truth.copy()
    seen[2:5] = truth[2:5][:, [1, 0, 3, 2]]
    camera = Camera(np.eye(3), (1.0, 0.0, 0.0, 0.0, 0.0, 0.0), False)
    pose = Pose2D(np.arange(6.0), seen, np.ones((6, 4)), _Track.joint_names)
    assert np.array_equal(assign_sides(_Raw, pose, camera).joints, truth)
