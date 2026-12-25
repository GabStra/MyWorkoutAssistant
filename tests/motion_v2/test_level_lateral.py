"""Shoulders that roll within a movement must not tilt the plane the other limbs are held in."""
import numpy as np

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics.depth import level_lateral

from motion_fixtures import standing


def test_the_axis_keeps_each_frames_heading_and_the_loops_tilt():
    names = list(SMPL_NAMES)
    joints = standing(40)
    phase = np.linspace(0, 2 * np.pi, 40, endpoint=False)
    for side, sign in (("left", 1), ("right", -1)):
        joints[:, names.index(f"{side}_shoulder"), 1] += sign * .1 * np.sin(phase)    # roll
        joints[:, names.index(f"{side}_shoulder"), 0] += sign * .05 * np.cos(phase)   # turn

    x = level_lateral(joints, names)

    np.testing.assert_allclose(x[:, 1], 0, atol=1e-6)
    assert np.ptp(x[:, 0]) > .1
