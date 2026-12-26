import numpy as np

from exercise_motion_v2 import dynamics
from exercise_motion_v2.contracts import SMPL_NAMES


def arms(bend_deg):
    """(20,24,3) joints with every elbow and knee bent ``bend_deg``."""
    J = np.zeros((20, 24, 3))
    a = np.radians(bend_deg)
    for first, middle, end in dynamics.BENDS:
        J[:, middle] = [0, -.3, 0]
        J[:, end] = J[:, middle] + .25 * np.array([0, -np.cos(a), np.sin(a)])
    return J


def departure(made, given):
    motion = dynamics.Motion(made, None, None, None, given, 0.0, {}, {})
    return dynamics.bend_departure(motion)


def test_a_limb_that_stops_bending_is_measured():
    assert len(dynamics.BENDS) == 4 and SMPL_NAMES[dynamics.BENDS[0][1]] == "left_elbow"
    assert departure(arms(132), arms(135)) < dynamics.BEND_DEPARTURE_DEG
    assert departure(arms(3), arms(135)) > dynamics.BEND_DEPARTURE_DEG


def test_part_of_the_loop_is_enough():
    made = arms(90)
    made[:4] = arms(0)[:4]
    assert departure(made, arms(90)) > dynamics.BEND_DEPARTURE_DEG
