"""Production shoe geometry, kinematic closure and transitions without retained files."""
from dataclasses import replace

import numpy as np
import pytest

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


def test_support_mask_must_match_pose_clock():
    points = _stance(.1)
    plan = _plan(points, np.ones(len(points), bool))
    bad = replace(plan.chains[0], active=np.ones(len(points)-1, bool))
    with pytest.raises(ValueError, match="contact mask"):
        ground_legs(points, NAMES, replace(plan, chains=(bad,)))
