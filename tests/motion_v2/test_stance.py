"""Feet keep the reconstructed width; only a narrower-than-hips one the camera cannot see is not taken literally."""
from types import SimpleNamespace

import numpy as np

from exercise_motion_v2.dynamics.rig import I
from exercise_motion_v2.dynamics.smooth import stance

from motion_fixtures import standing


def test_stance_is_the_reconstructed_width_unless_unseen_and_narrower_than_the_hips():
    joints = standing()
    hips = float(np.median(np.linalg.norm(joints[:, I("left_hip")] - joints[:, I("right_hip")], axis=1)))
    across = joints[0, I("left_hip")] - joints[0, I("right_hip")]
    across /= np.linalg.norm(across)
    from_front = SimpleNamespace(target=joints, M=np.array([[1., 0, 0], [0, 1., 0], np.cross(across, [0, 1., 0])]))
    from_side = SimpleNamespace(target=joints, M=np.array([[1., 0, 0], [0, 1., 0], across]))

    for view in (from_front, from_side):
        assert stance(view, 3 * hips) == 3 * hips
    assert stance(from_front, .5 * hips) == .5 * hips
    assert np.isclose(stance(from_side, .5 * hips), hips)
    assert np.isclose(stance(from_side, -.5 * hips), -hips)
