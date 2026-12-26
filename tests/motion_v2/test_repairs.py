"""Stabilizer and source repairs: each fixes its defect and leaves legitimate motion alone."""
import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from exercise_motion_v2.mannequin import contact_height
from exercise_motion_v2.contacts import resolve_contacts
from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.fit.stabilize import stabilize
from exercise_motion_v2.source.bend_repair import repair_bend_bursts
from exercise_motion_v2.source.foot_mirror import repair_mirrored_feet
from exercise_motion_v2.source.projection import Pose2D
from exercise_motion_v2.source.spine_fold import repair_spine_fold
from exercise_motion_v2.source.support_tilt import body_contacts, level_on_supports
from motion_fixtures import at, bone_lengths, standing, swing

ARM = ("left_elbow", "left_wrist", "left_hand")
TIMES = np.arange(90) / 30.


def raising(amplitude=1.2, hertz=1 / 3.):
    angles = amplitude * (1 - np.cos(2 * np.pi * hertz * TIMES)) / 2
    return swing(standing(90), ARM, "left_shoulder", angles)


def test_stabilize_removes_jitter_keeping_bones_range_and_supports():
    clean = raising()
    noisy = swing(clean, ("left_wrist", "left_hand"), "left_elbow", .03 * np.sin(2 * np.pi * 11 * TIMES))
    result = stabilize(noisy, SMPL_NAMES, TIMES, cyclic=True, supported={"left_foot", "right_foot"})
    assert result.applied, result.reason
    assert result.residual_after_m < .5 * result.residual_before_m
    np.testing.assert_allclose(bone_lengths(result.joints), bone_lengths(noisy), atol=1e-9)
    wrist = at("left_wrist")
    assert np.ptp(result.joints[:, wrist], axis=0).max() >= .95 * np.ptp(clean[:, wrist], axis=0).max()
    for name in ("left_foot", "right_foot"):
        np.testing.assert_allclose(result.joints[:, at(name)], noisy[:, at(name)], atol=1e-12)


def test_stabilize_keeps_input_for_clean_fast_short_or_irregular_tracks():
    fast = swing(standing(90), ARM, "left_shoulder", .8 * np.sin(2 * np.pi * 8 * TIMES))
    cases = ((raising(), TIMES, "no rapid variation"), (fast, TIMES, "range lost"),
             (standing(10), TIMES[:10], "too few"),
             (raising(), np.concatenate([TIMES[:45], TIMES[45:] + 1]), "irregular"))
    for points, times, reason in cases:
        result = stabilize(points, SMPL_NAMES, times, cyclic=True)
        assert not result.applied and result.joints is points and reason in result.reason


def flexed(frames=30):
    return swing(standing(frames), ("left_wrist", "left_hand"), "left_elbow", np.full(frames, 1.2))


def flipped(points, start, stop):
    out, window = points.copy(), slice(start, stop)
    root, mid, end = (at("left_" + n) for n in ("shoulder", "elbow", "wrist"))
    axis = points[window, end] - points[window, root]
    axis /= np.linalg.norm(axis, axis=1, keepdims=True)
    offset = points[window, mid] - points[window, root]
    out[window, mid] = points[window, root] + 2 * axis * np.sum(offset * axis, axis=1, keepdims=True) - offset
    return out


def test_bend_burst_is_repaired_and_evidence_can_veto_it():
    clean = flexed()
    broken = flipped(clean, 12, 15)
    repaired, records = repair_bend_bursts(broken, SMPL_NAMES, TIMES[:30])
    assert [(r.joint, r.start, r.stop, r.applied) for r in records] == [("left_elbow", 12, 15, True)]
    np.testing.assert_allclose(repaired, clean, atol=1e-9)

    def against(points, joint):  # the source prefers the frames as observed
        return np.linalg.norm(points[:, at(joint)] - broken[:, at(joint)], axis=1) + .01

    vetoed, records = repair_bend_bursts(broken, SMPL_NAMES, TIMES[:30], image_error=against)
    np.testing.assert_array_equal(vetoed, broken)
    assert not records[0].applied and "disagrees" in records[0].reason


@pytest.mark.parametrize("points", [flexed(), flipped(flexed(), 8, 20), standing()],
                         ids=["clean", "sustained", "straight"])
def test_bend_repair_leaves_legitimate_elbows(points):
    repaired, records = repair_bend_bursts(points, SMPL_NAMES, TIMES[:30])
    np.testing.assert_array_equal(repaired, points)
    assert not records


def kinked(offset):
    points = standing(10)
    points[:, at("spine2"), 0] += offset
    return points


def test_spine_fold_is_softened_but_clean_or_severe_spines_are_kept():
    folded = kinked(.062)
    repaired, records = repair_spine_fold(folded, SMPL_NAMES)
    assert records[0].applied and records[0].before > 50 >= records[0].after
    chain = [at(n) for n in ("pelvis", "spine1", "spine2", "spine3", "neck")]
    np.testing.assert_allclose(np.linalg.norm(np.diff(repaired[:, chain], axis=1), axis=-1),
                               np.linalg.norm(np.diff(folded[:, chain], axis=1), axis=-1), atol=1e-9)
    clean = standing(10)
    assert repair_spine_fold(clean, SMPL_NAMES) == (clean, ())
    severe = kinked(.5)
    kept, records = repair_spine_fold(severe, SMPL_NAMES)
    assert kept is severe and not records[0].applied and records[0].reason


def test_depth_mirrored_foot_is_restored_only_along_the_view_axis():
    clean = standing()
    broken = clean.copy()
    ankle, toe = at("left_ankle"), at("left_foot")
    broken[:, toe, 0] = 2 * broken[:, ankle, 0] - broken[:, toe, 0]
    repaired, records = repair_mirrored_feet(broken, SMPL_NAMES, (1, 0, 0))
    assert [(r.target, r.applied) for r in records] == [("left_foot", True)]
    np.testing.assert_allclose(repaired, clean, atol=1e-12)
    for points, axis in ((clean, (1, 0, 0)), (broken, (0, 0, 1))):
        kept, records = repair_mirrored_feet(points, SMPL_NAMES, axis)
        np.testing.assert_array_equal(kept, points)
        assert not any(r.applied for r in records)
    lifted, records = repair_mirrored_feet(broken, SMPL_NAMES, (1, .3, 0),
                                           planted={"left_foot": np.ones(30, bool)})
    np.testing.assert_array_equal(lifted, broken)
    assert records and not records[0].applied


def quadruped():
    points = standing(12)
    place = {"pelvis": (0, .5, 0), "spine3": (.4, .55, 0), "neck": (.55, .58, 0), "head": (.66, .62, 0),
             "left_hip": (0, .48, -.1), "right_hip": (0, .48, .1), "left_shoulder": (.45, .55, -.17),
             "right_shoulder": (.45, .55, .17)}
    for side, z in (("left", -.15), ("right", .15)):
        place.update({side + "_knee": (0, .06, z), side + "_ankle": (-.4, .07, z), side + "_foot": (-.52, .025, z),
                      side + "_wrist": (.5, .035, z), side + "_elbow": (.48, .3, z)})
    for name, xyz in place.items():
        points[:, at(name)] = xyz
    return points


PLANTED = ("left_knee", "right_knee", "left_wrist", "right_wrist")


def test_support_tilt_levels_a_pitched_floor_rigidly_and_ignores_level_or_feet_only():
    level = quadruped()
    pitched = swing(level, [n for n in SMPL_NAMES if n != "pelvis"], "pelvis", np.full(12, np.radians(35)))
    contacts = {name: np.ones(12, bool) for name in PLANTED}
    repaired, _, records = level_on_supports(pitched, SMPL_NAMES, contacts)
    assert records[0].applied, records[0].reason
    heights = [np.median(repaired[:, at(n), 1]) for n in PLANTED]
    assert np.ptp(heights) < .05
    for a, b in (("pelvis", "head"), ("left_wrist", "right_knee")):
        np.testing.assert_allclose(np.linalg.norm(repaired[:, at(a)] - repaired[:, at(b)], axis=1),
                                   np.linalg.norm(pitched[:, at(a)] - pitched[:, at(b)], axis=1), atol=1e-9)
    for points, claimed in ((level, PLANTED), (pitched, ("left_foot", "right_foot"))):
        kept, _, records = level_on_supports(points, SMPL_NAMES, {n: np.ones(12, bool) for n in claimed})
        assert kept is points and not records
    kept, _, records = level_on_supports(pitched, SMPL_NAMES, {n: np.ones(12, bool) for n in PLANTED[:2]})
    assert kept is pitched and not records  # two level supports say nothing about pitch


def test_a_foot_stacked_a_hand_width_off_the_other_says_nothing_about_the_floors_slope():
    """Side plank: the top foot, 0.17 m along the floor from the lower one, must not tilt the body."""
    points = np.zeros((4, len(SMPL_NAMES), 3))
    for name, value in (("right_wrist", (0., .025, 1.2)), ("right_foot", (0., .025, 0.)), ("left_foot", (0., .2, .17))):
        points[:, at(name)] = value
    claims = {name: np.ones(4, bool) for name in ("right_wrist", "right_foot", "left_foot")}
    points[:, at("right_elbow")] = (0., .025, .95)
    levelled, kept, _ = level_on_supports(points, SMPL_NAMES, claims)
    assert np.allclose(levelled, points, atol=.03)
    assert not kept["left_foot"].any()


def test_body_contacts_need_a_continuous_claim_the_track_supports():
    names = ("nose", "left_knee", "right_knee")
    joints = np.tile(np.array([[.5, .1], [.4, .8], [.6, .8]]), (10, 1, 1))
    joints[:, 2, 0] += np.linspace(0, .4, 10)  # the right knee travels
    pose = Pose2D(TIMES[:10], joints, np.ones((10, 3)), names)
    claim = {side + "Knee": "on_ground" for side in ("left", "right")}
    claim.update({side + "KneeContactContinuity": "continuous" for side in ("left", "right")})
    assert [span.joint for span in body_contacts(claim, pose)] == ["left_knee"]
    assert not body_contacts({"leftKnee": "on_ground"}, pose)


def test_supports_level_the_floor_from_two_points_and_drop_a_stacked_one_with_sides_from_geometry():
    points = np.zeros((4, len(SMPL_NAMES), 3))
    for name, value in (("right_wrist", (0., .035, 1.2)), ("left_wrist", (0., .8, .5)),
                        ("right_foot", (0., .025, 0.)), ("left_foot", (0., .2, .05))):
        points[:, at(name)] = value
    points[:, at("right_elbow")] = (0., .035, .95)
    wrist = contact_height(points, SMPL_NAMES, "right_wrist")
    points[:, at("right_wrist"), 1] = points[:, at("right_elbow"), 1] = wrist
    tilted = Rotation.from_euler("x", -25, degrees=True).apply(points.reshape(-1, 3)).reshape(points.shape)
    rows = (("hand", "one", "floor", "none", "bears", "throughout"),
            ("foot", "one", "bench_or_box", "none", "bears", "throughout"),
            ("foot", "one", "floor", "none", "bears", "throughout"),
            ("upper_back", "one", "ball", "none", "bears", "throughout"))
    floor, soles, unenforced = resolve_contacts(rows, tilted, SMPL_NAMES)
    assert floor == {"right_wrist": True, "left_wrist": False, "right_foot": True, "left_foot": False}
    assert soles == {"right_foot": "floor", "left_foot": "surface"}
    assert unenforced == ("upper_back_on_ball:bears:throughout",)
    claims = {name: np.ones(4, bool) for name in ("right_wrist", "right_foot", "left_foot")}
    levelled, kept, records = level_on_supports(tilted, SMPL_NAMES, claims)
    heights = levelled[0, [at("right_wrist"), at("right_foot")], 1]
    assert np.isclose(heights[0] - heights[1], wrist - .025, atol=2e-3)
    assert [n for n, m in kept.items() if m.any()] == ["right_wrist", "right_foot"]
    assert all(r.applied for r in records)
