"""Feet keep the reconstructed width; only a narrower-than-hips one the camera cannot see is not taken literally."""
from types import SimpleNamespace

import numpy as np

from exercise_motion_v2.contracts import Execution
from exercise_motion_v2.dynamics.rig import I
from exercise_motion_v2.dynamics.smooth import knee_place, legs_idle, stance

from motion_fixtures import standing


def test_missing_regions_need_evidence_for_a_quiet_stance():
    joints = standing()
    joints[:, I("left_knee"), 2] += .04
    assert legs_idle((), Execution(), joints, True)
    assert not legs_idle((), Execution(), joints, False)
    assert not legs_idle(("lower_limb",), Execution(), joints, True)
    joints[:, I("left_knee"), 1] += np.linspace(0., .14, len(joints))
    assert not legs_idle((), Execution(), joints, True)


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


def test_an_idle_knee_is_as_wide_as_reconstructed_between_the_straight_leg_and_over_the_foot():
    hips, ankles = .14, .56
    assert np.isclose(knee_place(hips, .44, ankles, .5), (.44 - hips) / (ankles - hips))
    assert knee_place(hips, .20, ankles, .5) == .5      # never inside the straight leg's line
    assert knee_place(hips, .80, ankles, .5) == 1.      # never outside the foot
    assert knee_place(hips, .40, hips, .5) == .5        # feet under the hips: no sideways room to read
    assert np.isclose(knee_place(-hips, -.44, -ankles, .5), knee_place(hips, .44, ankles, .5))
