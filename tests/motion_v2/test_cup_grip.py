"""Which way both hands hold one dumbbell comes from how far apart the footage shows them."""
import numpy as np

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.implements import DUMBBELL_HEAD_M
from exercise_motion_v2.physics.grip import palm_center
from exercise_motion_v2.physics.grip_selection import SHARED, cup_palms, cupped_gap, seen_hand_gap, shared_grip


def _goblet(apart=.12, count=8):
    """Standing, upper arms down, forearms up to the chest, wrists ``apart``."""
    base = dict(pelvis=(0, 1, 0), spine3=(0, 1.35, 0), neck=(0, 1.5, 0), head=(0, 1.62, 0))
    for side, sign in (("left", 1), ("right", -1)):
        base.update({f"{side}_hip": (sign * .1, 1, 0), f"{side}_knee": (sign * .1, .55, 0),
                     f"{side}_ankle": (sign * .1, .08, 0), f"{side}_shoulder": (sign * .18, 1.45, 0),
                     f"{side}_elbow": (sign * .16, 1.19, .1), f"{side}_wrist": (sign * apart / 2, 1.3, .3),
                     f"{side}_hand": (sign * apart / 2, 1.34, .36)})
    frame = np.array([base.get(name, (0, 1, 0)) for name in SMPL_NAMES], float)
    return np.repeat(frame[None], count, axis=0)


def _seen(wrists_apart, shoulders_apart=.1, count=10, lateral=1.):
    shoulders = np.tile([[0., 0.], [shoulders_apart, 0.]], (count, 1, 1))
    wrists = np.tile([[0., .3], [wrists_apart, .3]], (count, 1, 1))
    return seen_hand_gap(wrists, shoulders, np.ones(count), .36, lateral)


def test_spacing_is_read_against_the_shoulder_line():
    assert np.isclose(_seen(.035), .126)
    assert _seen(.035, lateral=.1) is None  # seen along the shoulders: nothing to measure


def test_only_hands_closer_than_a_head_is_wide_cup_it():
    assert np.isclose(cupped_gap(_seen(.035)), .126)
    assert cupped_gap(_seen(.067)) is None  # a palm under each head
    assert cupped_gap(None) is None


def test_a_cupped_weight_hangs_below_the_hands_and_the_other_hold_is_unchanged():
    names = SMPL_NAMES
    points = cup_palms(_goblet(), names)
    palms = [palm_center(points, names, side) for side in ("left", "right")]
    handle = shared_grip(points, names, .12).handles[SHARED]
    axis = (handle.end - handle.start) / np.linalg.norm(handle.end - handle.start, axis=1)[:, None]
    assert (axis[:, 1] > .8).all()  # upright, the held head on top
    held_head = handle.center + axis * DUMBBELL_HEAD_M
    for palm in palms:
        assert (palm[:, 1] < held_head[:, 1]).all() and (palm[:, 1] > handle.center[:, 1]).all()

    level = shared_grip(_goblet(.28), names)
    assert not level.cupped
    along = level.handles[SHARED].end - level.handles[SHARED].start
    assert np.allclose(np.abs(along[:, 0]), np.linalg.norm(along, axis=1))
