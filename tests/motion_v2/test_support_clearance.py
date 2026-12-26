import numpy as np

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.fit.canonical import plant_feet
from exercise_motion_v2.physics import LIMB_PENETRATION_LIMIT_M, Pad, cross_bench, limb_penetration, resting_block
from motion_fixtures import at, standing

NAMES = ("pelvis",) + tuple(f"{side}_{part}" for side in ("left", "right")
                            for part in ("hip", "knee", "ankle", "foot", "shoulder", "elbow", "wrist"))


def _split_stance(rear_aside=0.):
    """Left foot on the floor; right foot laced on a support behind, its knee low in front of it."""
    joints = {"pelvis": (0., .55, 0.), "left_hip": (-.07, .5, 0.), "right_hip": (.07, .5, 0.),
              "left_knee": (-.08, .42, .34), "left_ankle": (-.08, .05, .2), "left_foot": (-.08, .01, .33),
              "right_knee": (.07 + rear_aside, .12, .02), "right_ankle": (.07 + rear_aside, .32, -.36),
              "right_foot": (.07 + rear_aside, .23, -.46), "left_shoulder": (-.18, 1., 0.),
              "right_shoulder": (.18, 1., 0.), "left_wrist": (-.25, .5, 0.), "right_wrist": (.25, .5, 0.),
              "left_elbow": (-.22, .75, 0.), "right_elbow": (.22, .75, 0.)}
    points = np.repeat(np.array([joints[name] for name in NAMES])[None], 4, axis=0)
    for side in ("left", "right"):  # the hands swing, so they rest on nothing
        points[:, NAMES.index(f"{side}_wrist"), 1] += np.linspace(0., .4, 4)
    return points


def test_block_under_a_rear_foot_stays_clear_of_the_shin():
    points = _split_stance()
    pads = resting_block(points, NAMES)
    assert limb_penetration(points, NAMES, pads) <= LIMB_PENETRATION_LIMIT_M
    centred = Pad("block", np.array([.07, .25, -.36]), np.eye(3), .15, .15, ("right_ankle",))
    assert limb_penetration(points, NAMES, [centred]) > LIMB_PENETRATION_LIMIT_M


def test_raised_leg_folds_in_the_plane_of_its_own_foot():
    out = plant_feet(_split_stance(rear_aside=.09), NAMES, ("left", "right"), raised=("right",))
    for joint in ("right_knee", "right_ankle"):
        np.testing.assert_allclose(out[:, NAMES.index(joint), 0], .07, atol=1e-6)


def test_a_foot_raised_well_aside_keeps_its_place():
    out = plant_feet(_split_stance(rear_aside=.4), NAMES, ("left", "right"), raised=("right",))
    assert out[0, NAMES.index("right_ankle"), 0] > .3


def test_a_planted_hand_that_drifts_a_little_still_rests_while_the_other_one_works():
    points = _split_stance()
    for side, travel in (("left", .11), ("right", .54)):  # reconstruction drift beside a real pull
        points[:, NAMES.index(f"{side}_wrist"), 1] = .56 + np.linspace(0., travel, 4)
    joints = resting_block(points, NAMES)[0].support_joints
    assert "left_wrist" in joints and "right_wrist" not in joints


def test_a_bench_under_a_knee_and_a_hand_lies_square_to_the_body():
    joints = {"pelvis": (0., .9, 0.), "left_hip": (-.09, .9, 0.), "right_hip": (.09, .9, 0.),
              "left_knee": (-.1, .5, .05), "left_ankle": (-.1, .5, -.35), "left_foot": (-.1, .45, -.45),
              "right_knee": (.25, .5, 0.), "right_ankle": (.25, .08, 0.), "right_foot": (.25, .02, .12),
              "left_shoulder": (-.18, 1., .5), "right_shoulder": (.18, 1., .5),
              "left_wrist": (-.3, .52, .55), "right_wrist": (.25, .7, .5),
              "left_elbow": (-.24, .76, .53), "right_elbow": (.22, .85, .5)}
    points = np.repeat(np.array([joints[name] for name in NAMES])[None], 4, axis=0)
    points[:, NAMES.index("right_wrist"), 1] += np.linspace(0., .4, 4)  # the working hand
    pad = resting_block(points, NAMES)[0]
    assert set(pad.support_joints) == {"left_knee", "left_wrist"}
    np.testing.assert_allclose(np.abs(pad.axes[:, 0]), [0., 0., 1.], atol=1e-6)
    for name in ("left_knee", "left_wrist"):
        local = (points[0, NAMES.index(name)] - pad.center) @ pad.axes
        assert abs(local[0]) < pad.half_x and abs(local[2]) < pad.half_z


def test_a_back_resting_on_the_upper_part_only_lies_across_a_flat_bench():
    """Head and hips off the bench: it runs left to right under the shoulders, level, and only there."""
    up = standing()
    lying = np.stack([-up[..., 1], up[..., 0] + .6, up[..., 2]], -1)  # on the back, head towards -x
    [pad] = cross_bench(lying, SMPL_NAMES)
    assert pad.support_joints == ("spine3",) and np.allclose(pad.axes[:, 1], (0, 1, 0))
    assert abs(pad.axes[2, 0]) > .99 and pad.half_x > 3 * pad.half_z  # long side across the body
    assert abs(pad.center[0] - np.median(lying[:, at("spine3"), 0])) < 1e-6
    assert abs(pad.center[0] - np.median(lying[:, at("pelvis"), 0])) > pad.half_z
    assert cross_bench(up, SMPL_NAMES) == []  # an upright trunk leans on a backrest
