import numpy as np

from exercise_motion_v2.dynamics import body_heading
from exercise_motion_v2.implements import square_to_axis

NAMES = ("pelvis", "neck") + tuple(f"{side}_{part}" for side in ("left", "right")
                                   for part in ("hip", "shoulder", "wrist"))


def pose(yaw_deg: float, depth: float):
    """A standing body with its left-right line turned ``yaw_deg``, sunk by ``depth``."""
    across = np.array([np.sin(np.radians(yaw_deg)), 0., np.cos(np.radians(yaw_deg))])
    joints = {"pelvis": np.array([0., 1. - depth, 0.]), "neck": np.array([0., 1.5 - depth, 0.])}
    for side, sign in (("left", .5), ("right", -.5)):
        for part, height, width in (("hip", 1., .2), ("shoulder", 1.45, .35), ("wrist", 1.45, .9)):
            joints[f"{side}_{part}"] = np.array([0., height - depth, 0.]) + sign * width * across
    return np.stack([joints[name] for name in NAMES])


def test_the_bar_is_square_where_the_movement_starts_and_later_turning_stays():
    loop = np.stack([pose(4., 0.)] * 4 + [pose(-6., .4)] * 6 + [pose(4., 0.)] * 4)
    turned = loop @ square_to_axis(body_heading(loop, NAMES, False, bar=True)).T
    line = turned[:, NAMES.index("left_wrist")] - turned[:, NAMES.index("right_wrist")]
    yaw = np.degrees(np.arctan2(line[:, 0], line[:, 2]))
    np.testing.assert_allclose(yaw[:4], 0., atol=1e-6)
    np.testing.assert_allclose(yaw[4:10], -10., atol=1e-6)
