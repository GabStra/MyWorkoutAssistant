import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_v2.contacts import hold_trunk

NAMES = ("pelvis", "left_hip", "right_hip", "spine3", "head")
BODY = np.array([[0, .1, 0], [0, .1, -.1], [0, .1, .1], [.35, .1, 0], [.65, .1, 0]], float)   # lying along +x
ROWS = [(part, "one", "floor", "none", "bears", "throughout") for part in ("upper_back", "hip")]


def test_an_arching_chest_does_not_swing_a_resting_head():
    arch = np.sin(np.linspace(0, np.pi, 21)) * .05          # the spine bends; hips and head stay down
    points = np.repeat(BODY[None], 21, axis=0)
    points[:, 3, 1] += arch
    held = hold_trunk(points, list(NAMES), ROWS)
    # only the shift that shares the arch between the three resting places remains, not a swing about them
    assert np.ptp(held[:, 4, 1]) <= arch.max() / 3 + 1e-6


def test_roll_of_a_resting_trunk_is_removed():
    angles = np.sin(np.linspace(0, 2 * np.pi, 21)) * .25
    points = np.stack([(BODY - BODY[0]) @ Rotation.from_euler("x", a).as_matrix().T + BODY[0] for a in angles])
    held = hold_trunk(points, list(NAMES), ROWS)
    assert np.ptp(held, axis=0).max() < .005
