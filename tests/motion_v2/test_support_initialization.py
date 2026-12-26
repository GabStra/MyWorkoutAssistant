"""Production shoe geometry, kinematic closure and transitions without retained files."""
from dataclasses import replace

import numpy as np
import pytest

from exercise_motion_v2.contracts import Contact
from exercise_motion_v2.mannequin import contact_height
from exercise_motion_v2.physics import ground_legs, load_native_feet
from exercise_motion_v2.physics.ground import foot_clearance
from exercise_motion_v2.physics.plan import build_support_plan
from exercise_motion_v2.physics.shoe import foot_scale, shoe_vertices, sole_height


NAMES = ("left_hip", "right_hip", "left_shoulder", "right_shoulder",
         "left_knee", "left_ankle", "left_foot", "right_knee", "right_ankle", "right_foot")


def _stance(bend):
    keys = np.array([[-.1, .9, 0], [.1, .9, 0], [-.2, 1.4, 0], [.2, 1.4, 0],
                     [-.1, .5, bend], [-.1, .1, 0], [-.1, .04, .13],
                     [.1, .5, bend], [.1, .1, 0], [.1, .04, .13]])
    points = np.repeat(keys[None], 24, axis=0)
    points[:, :, 0] += .005 * np.sin(np.arange(24) / 5)[:, None]
    return points


def _sole(points):
    return sole_height(shoe_vertices(points, NAMES, "left", load_native_feet(), foot_scale(points, NAMES)))


def _plan(points, mask):
    floor_y = _sole(points)[0] - .012
    obs = {"left_foot": mask, "right_foot": np.zeros(len(points), bool)}
    feet = foot_clearance(points, NAMES, 30., floor_y, load_native_feet(), obs)
    return build_support_plan(points, NAMES, floor_y, feet)


def _lengths(points):
    return np.linalg.norm(np.diff(points[:, [0, 4, 5, 6]], axis=1), axis=-1)


def test_close_bent_leg_with_continuous_touchdown_and_liftoff():
    points = _stance(.15)
    original = points.copy()
    mask = np.zeros(len(points), bool)
    mask[8:16] = True
    plan = _plan(points, mask)
    result = ground_legs(points, NAMES, plan)
    np.testing.assert_array_equal(points, original)
    np.testing.assert_array_equal(result[:, 7:], original[:, 7:])
    np.testing.assert_allclose(_lengths(result), _lengths(points), atol=1e-12, rtol=0)
    np.testing.assert_array_equal(result[:, 5:, [0, 2]], points[:, 5:, [0, 2]])
    gap = _sole(result) - plan.floor_y
    np.testing.assert_allclose(gap[mask], 0, atol=1e-12)
    np.testing.assert_allclose(gap[[0, -1]], .012, atol=1e-12)
    assert np.all(np.diff(gap[2:9]) < 0) and np.all(np.diff(gap[15:22]) > 0)


def test_extended_leg_reaches_with_foot_pitch_without_moving_hip_or_knee():
    points = _stance(.01)
    plan = _plan(points, np.ones(len(points), bool))
    result = ground_legs(points, NAMES, plan)
    np.testing.assert_array_equal(result[:, :6], points[:, :6])
    np.testing.assert_allclose(_lengths(result), _lengths(points), atol=1e-12, rtol=0)
    np.testing.assert_allclose(_sole(result), plan.floor_y, atol=1e-9)
    assert not np.allclose(points[:, 6], result[:, 6])


def test_leg_reaching_flatter_than_the_knee_margin_is_lifted_not_refused():
    """A free straight leg of a lying body is flatter than the margin kept against locking the knee."""
    keys = _stance(.0)[0]
    for x, leg in ((-.1, (4, 5, 6)), (.1, (7, 8, 9))):
        keys[list(leg)] = [[x, .111, .4], [x, .1, .8], [x, .23, .84]]
    keys[:2, 1] = .12
    points = np.repeat(keys[None], 24, axis=0)
    mask = np.zeros(len(points), bool)
    mask[8:16] = True
    plan = _plan(points, mask)
    plan = replace(plan, floor_y=_sole(points)[0] + .01)
    result = ground_legs(points, NAMES, plan)
    np.testing.assert_allclose(_lengths(result), _lengths(points), atol=1e-12, rtol=0)
    np.testing.assert_allclose(_sole(result), plan.floor_y, atol=1e-9)
    np.testing.assert_array_equal(result[:, :4], points[:, :4])


def test_support_mask_must_match_pose_clock():
    points = _stance(.1)
    plan = _plan(points, np.ones(len(points), bool))
    bad = replace(plan.chains[0], active=np.ones(len(points)-1, bool))
    with pytest.raises(ValueError, match="contact mask"):
        ground_legs(points, NAMES, replace(plan, chains=(bad,)))


@pytest.mark.parametrize("feet_at, leans", [((.2, 0.), False), ((0., 1.), True)])
def test_resting_forearm_reaches_the_floor_without_swinging_its_arm_sideways(feet_at, leans):
    legs = _stance(.3)
    legs[:, :, 0] += feet_at[0]
    legs[:, :, 2] += feet_at[1]
    mask = np.ones(len(legs), bool)
    plan = replace(_plan(legs, mask), contacts=tuple(
        Contact(f"right_{part}", "floor", 0, len(legs) - 1, 0.) for part in ("elbow", "wrist")))
    # The elbow and wrist rest on the floor, but the pose holds them above it under a steep upper arm (within reach).
    arm = plan.floor_y + np.array([[.05, .36, 0.], [.26, .09, 0.], [.48, .05, 0.], [.56, .07, 0.]])
    names = (*NAMES, "right_elbow", "right_wrist", "right_hand")
    points = np.concatenate([legs, np.repeat(arm[None, 1:], len(legs), axis=0)], axis=1)
    points[:, names.index("right_shoulder")] = arm[0]
    ix = [names.index(f"right_{part}") for part in ("shoulder", "elbow", "wrist", "hand")]
    result = ground_legs(points, names, plan)
    for joint, column in (("right_elbow", ix[1]), ("right_wrist", ix[2])):
        np.testing.assert_allclose(result[:, column, 1] - plan.floor_y, contact_height(result, names, joint), atol=1e-9)
    np.testing.assert_allclose(np.linalg.norm(np.diff(result[:, ix], axis=1), axis=-1),
                               np.linalg.norm(np.diff(points[:, ix], axis=1), axis=-1), atol=1e-9)
    travel = np.linalg.norm((result - points)[:, ix[1]][:, [0, 2]], axis=-1)
    if leans:  # feet far from the elbow: the body tilts onto it and the sole stays down
        assert travel.max() < .01
        np.testing.assert_allclose(_sole(result), plan.floor_y, atol=1e-9)
        hips_to_shoulder = [np.linalg.norm(p[:, ix[0]] - p[:, 0], axis=-1) for p in (points, result)]
        np.testing.assert_allclose(*hips_to_shoulder, atol=2e-3)
    else:  # nothing to lean about: only the arm moves
        np.testing.assert_array_equal(result[:, ix[0]], points[:, ix[0]])
