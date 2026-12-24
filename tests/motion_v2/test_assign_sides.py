import numpy as np

from exercise_motion_v2.source.evidence import camera_from_record
from exercise_motion_v2.source.projection import Camera, Pose2D, observe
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


def test_a_retained_mirrored_camera_still_reads_each_side_from_the_reconstruction():
    truth = _Track.joints[..., :2]  # image axes, as registered
    mirrored = truth[:, [1, 0, 3, 2]]
    seen = mirrored.copy()
    seen[2:5] = truth[2:5]  # the detector exchanged the legs for a while
    camera = camera_from_record({"cameraRotation": np.eye(3).tolist(), "bilateralAssignment": "swapped",
                                 "cameraImageTransform": [1.0, 0.0, 0.0, 0.0, 0.0, 0.0]})
    pose = assign_sides(_Raw, Pose2D(np.arange(6.0), seen, np.ones((6, 4)), _Track.joint_names), camera)
    assert np.array_equal(pose.joints, mirrored)
    targets, _ = observe(pose, camera, _Track.joint_names, range(4), pose.times_s)
    assert np.allclose(targets, truth * (1.0, -1.0))  # the camera frame is y-up


def test_an_undetected_side_does_not_hand_the_seen_one_to_the_other_label():
    seen = _Track.joints[..., :2] + .02  # ordinary detector noise
    confidence = np.ones((6, 4))
    seen[:, [0, 2]], confidence[:, [0, 2]] = np.nan, 0.0  # the left leg is hidden behind the right
    camera = Camera(np.eye(3), (1.0, 0.0, 0.0, 0.0, 0.0, 0.0), False)
    pose = assign_sides(_Raw, Pose2D(np.arange(6.0), seen, confidence, _Track.joint_names), camera)
    assert np.array_equal(pose.confidence, confidence)
