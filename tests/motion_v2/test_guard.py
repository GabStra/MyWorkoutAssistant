"""The guard keeps a correction only where nothing measured got worse and its target fault got better."""
import numpy as np

from exercise_motion_v2.contracts import PoseTrack
from exercise_motion_v2.guard import Judge
from exercise_motion_v2.source.projection import CAMERA_FLIP, Camera, Pose2D
from exercise_motion_v2.source.skeleton import SMPL_NAMES

FRAMES = 30
NAMES = tuple(SMPL_NAMES)
# looks along world z: image x = world x, image y (down) = -world y
CAMERA = Camera(np.eye(3), (1.0, 0.0, 0.0, 0.0, 0.0, 0.0), False)


def joint(name):
    return NAMES.index(name)


def scene():
    body = np.random.default_rng(0).uniform(-.5, .5, (len(NAMES), 3))
    joints = np.repeat(body[None], FRAMES, axis=0)
    times = np.arange(FRAMES) / 30.0
    track = PoseTrack(joint_names=NAMES, times_s=times, joints=joints, confidence=np.ones(joints.shape[:2]))
    seen = (joints @ (CAMERA_FLIP @ CAMERA.rotation).T)[..., :2] * (1.0, -1.0)
    pose = Pose2D(times, seen, np.ones(joints.shape[:2]), NAMES)
    return joints, Judge(track, times, 30.0, pose, CAMERA)


def moved(joints, name, offset):
    out = joints.copy()
    out[:, joint(name)] += offset
    return out


def fault_of(name, axis, target):
    return lambda points: float(np.abs(points[:, joint(name), axis] - target).mean())


def test_a_depth_change_that_removes_its_fault_is_kept_and_reported_as_unconfirmed():
    before, judge = scene()
    after = moved(before, "left_wrist", (0, 0, .1))
    kept, record = judge.judge("s", before, after, fault_of("left_wrist", 2, after[0, joint("left_wrist"), 2]))
    assert record.applied and np.array_equal(kept, after)
    assert "the image cannot confirm it" in record.reason


def test_a_step_that_leaves_its_fault_is_applied_and_reported():
    before, judge = scene()
    after = moved(before, "left_wrist", (0, 0, .1))
    kept, record = judge.judge("s", before, after, lambda points: 1.0)
    assert record.kind == "step_worse" and np.array_equal(kept, after)
    assert "did not improve" in record.reason


def test_a_miss_within_tracking_noise_is_not_worse():
    before, judge = scene()
    after = moved(before, "left_wrist", (.01, 0, .1))
    kept, record = judge.judge("s", before, after, fault_of("left_wrist", 2, after[0, joint("left_wrist"), 2]))
    assert record.applied and np.array_equal(kept, after)


def test_a_step_that_only_harms_is_applied_and_names_what_got_worse():
    before, judge = scene()
    after = moved(before, "left_knee", (.2, 0, 0))
    kept, record = judge.judge("s", before, after, lambda points: -points[0, joint("left_knee"), 0])
    assert record.kind == "step_worse" and np.array_equal(kept, after)
    assert "image:left_knee" in record.reason


def test_nothing_changed_records_nothing():
    before, judge = scene()
    assert judge.judge("s", before, before.copy(), lambda points: 0.0)[1] is None
