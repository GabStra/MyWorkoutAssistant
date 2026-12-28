"""A hand held at the head witnesses its pose: the correction must not carry the head away from it."""
import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.source.faults import head_implausibility
from exercise_motion_v2.source.head import MAX_HEAD_FROM_REST, REST_HEAD_LEAN, keep_head_plausible

NAMES = list(SMPL_NAMES)
TIMES = np.arange(10) / 30.


def upright(tuck_deg, wrist=(.05, 1.55, .2)):
    """Ten upright frames facing +z (x is the body's left), the head ``tuck_deg`` forward of its rest posture."""
    points = np.zeros((10, len(NAMES), 3))
    for name, at in (("pelvis", (0, 1., 0)), ("spine3", (0, 1.3, 0)), ("neck", (0, 1.5, 0)), ("left_wrist", wrist),
                     ("right_wrist", (-.2, .9, 0)), ("left_shoulder", (.18, 1.45, 0)),
                     ("right_shoulder", (-.18, 1.45, 0))):
        points[:, NAMES.index(name)] = at
    lean = REST_HEAD_LEAN + np.radians(tuck_deg)
    points[:, NAMES.index("head")] = points[:, NAMES.index("neck")] + .09 * np.array([0, np.cos(lean), np.sin(lean)])
    return points


def test_a_head_with_a_hand_held_at_it_keeps_its_reconstructed_pose():
    for tuck in (0, 40, -40):
        points = upright(tuck)
        assert np.array_equal(keep_head_plausible(points, NAMES, TIMES), points)
        assert head_implausibility(points, NAMES, TIMES) == 0
    turned = Rotation.from_euler("xyz", (80, 30, 10), degrees=True).apply(upright(30).reshape(-1, 3))
    turned = turned.reshape(10, len(NAMES), 3)  # measured on the trunk, not on the world
    assert np.array_equal(keep_head_plausible(turned, NAMES, TIMES), turned)


def test_the_necks_range_still_bounds_a_head_with_a_hand_at_it():
    fixed = keep_head_plausible(upright(90), NAMES, TIMES)
    assert np.allclose(fixed[:, NAMES.index("head")],
                       upright(np.degrees(MAX_HEAD_FROM_REST))[:, NAMES.index("head")])


def test_a_hand_that_leaves_the_head_says_nothing_about_it():
    points = upright(40, wrist=(.3, .9, 0))
    assert head_implausibility(points, NAMES, TIMES) > 0
    assert not np.array_equal(keep_head_plausible(points, NAMES, TIMES), points)
    once = upright(40)
    once[5, NAMES.index("left_wrist")] = (.3, .9, 0)  # held means on every frame
    assert not np.array_equal(keep_head_plausible(once, NAMES, TIMES), once)
