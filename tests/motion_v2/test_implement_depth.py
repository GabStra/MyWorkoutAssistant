"""A weight is measured against the pad as it is turned."""
import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_v2.dynamics.simulate import implement_depth


def test_depth_is_measured_from_the_inclined_face():
    turn = Rotation.from_euler("z", 30, degrees=True)
    pad = np.r_[0., 0., 0., turn.as_quat(), .4, .03, .15]      # top face through the origin
    up, along = turn.apply([0, 1, 0]), turn.apply([1, 0, 0])
    at = lambda height: np.r_[along * .2 + up * height, 0, 0, 1].reshape(1, 1, 6)
    size = [(.16, .08)]

    assert implement_depth(at(.081), size, [pad]) == 0
    assert .005 < implement_depth(at(.07), size, [pad]) < .015
