"""Handle, fist and cable orientation: each case is a defect the output gates did not see."""
import numpy as np

from exercise_motion_v2.physics.grip import neutral_axes
from exercise_motion_v2.physics.grip_held import _anchor

NAMES = ("left_shoulder", "right_shoulder", "left_hip", "right_hip",
         "left_elbow", "left_wrist", "right_elbow", "right_wrist", "left_ankle",
         "pelvis", "spine3", "neck", "head")


def _body(arm, forearm=None):
    """(T,13,3) upright body facing +x whose left arm points along ``arm`` (T,3), mirrored on the right."""
    base = np.array([[0, 1.5, -.2], [0, 1.5, .2], [0, .9, -.1], [0, .9, .1], *[[0, 0, 0]] * 4, [0, .05, -.1],
                     [0, .9, 0], [0, 1.45, 0], [0, 1.58, 0], [0, 1.75, 0]])
    points = np.repeat(base[None], len(arm), axis=0).astype(float)
    forearm = arm if forearm is None else forearm
    for side, shoulder, mirror in (("left", 0, 1), ("right", 1, -1)):
        points[:, NAMES.index(f"{side}_elbow")] = points[:, shoulder] + arm * [1, 1, mirror] * .3
        points[:, NAMES.index(f"{side}_wrist")] = (points[:, NAMES.index(f"{side}_elbow")]
                                                   + forearm * [1, 1, mirror] * .25)
    return points


def test_neutral_handle_stays_front_to_back_through_a_lateral_raise():
    lift = np.concatenate((np.linspace(.05, np.pi / 2, 20), np.linspace(np.pi / 2, .05, 20)))
    lean = .06 * np.sin(np.linspace(0, 7 * np.pi, 40))  # depth noise on a sideways arm
    arm = np.stack((lean, -np.cos(lift), -np.sin(lift)), axis=1)
    arm /= np.linalg.norm(arm, axis=1, keepdims=True)
    bend = (1 - lift / (np.pi / 2))[:, None] * [.9, 0, 0]       # elbows bent forward at the bottom only
    forearm = (arm + bend) / np.linalg.norm(arm + bend, axis=1, keepdims=True)
    axis = neutral_axes(_body(arm, forearm), NAMES, "left")
    assert np.abs(axis[[19, 20], 0]).min() > .9                 # palms down at the top: front to back


def test_a_vertical_working_cable_hangs_close_to_vertical():
    centre = np.stack((np.full(20, .3), np.linspace(1.0, 1.4, 20), np.zeros(20)), axis=1)
    points = _body(np.tile([.6, -.8, 0.], (20, 1)))
    lean = lambda anchor: np.degrees(np.arctan2(abs(anchor[0] - .3), anchor[1] - 1.2))
    assert lean(_anchor(points, NAMES, centre, "front", "high")) < 15
    level = np.stack((np.linspace(.2, .6, 20), np.full(20, 1.2), np.zeros(20)), axis=1)
    assert _anchor(points, NAMES, level, "front", "high")[0] > .9  # a level pull keeps the pulley away
