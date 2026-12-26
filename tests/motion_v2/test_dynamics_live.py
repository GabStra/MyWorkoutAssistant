"""The physics generator in the live pipeline: a failed motion is reported and nothing kinematic replaces it."""
from dataclasses import replace

import numpy as np

from exercise_motion_v2 import dynamics
from exercise_motion_v2.contracts import Check, Verdict
from exercise_motion_v2.dynamics.rig import I, NAMES
from exercise_motion_v2.dynamics.smooth import bend_kept
from exercise_motion_v2.orchestrate import Pipeline
from exercise_motion_v2.orchestrate.plan import planned_loads
from exercise_motion_v2.validate.terminal import source_loop_check

from test_orchestrate_pipeline import CLIP, make


def fallen(candidate):
    return replace(candidate, verdict=Verdict((Check("physics_stays_up", False, 1.2, 0.0, "dynamics"),), ()))


def crashed(candidate):
    raise ValueError("solver broke")


def stood(candidate):
    return replace(candidate, verdict=Verdict((Check("physics_stays_up", True, 0.0, 0.0, "dynamics"),), ("generated",)))


def test_failed_or_crashed_motion_leaves_no_winner(tmp_path):
    for name, generate in (("fallen", fallen), ("crashed", crashed)):
        result = Pipeline(make(generate=generate), tmp_path / name).run([CLIP])
        assert result.winner is None
        assert [f.stage for f in result.failures] == ["generate"]


def test_accepted_motion_is_the_delivered_candidate(tmp_path):
    result = Pipeline(make(generate=stood), tmp_path).run([CLIP])
    assert result.winner.verdict.known_gaps == ("generated",)
    assert result.candidates == [result.winner]


def test_fall_and_strength_are_reported():
    metrics = dict(fell={"t": 1.5, "why": "com"}, cycle_change_cm=[0.1], qp_infeasible_steps=0, worst_penetration_cm=0.0, joint_range_violation_deg=0.0,
                   assumed=[], unsupported_equipment=[], torque_peak_fraction_max=1.2, torque_peak_fraction={"hip": 1.2})
    motion = dynamics.Motion(None, None, None, None, None, 0.0, metrics, {})
    assert [c.name for c in dynamics.checks(motion) if not c.passed] == ["physics_steady_state", "physics_stays_up"]
    assert any(n.startswith("above_realistic_strength:1.20x:hip") for n in dynamics.notes(motion))


def test_planned_loads_use_the_first_weighted_set_and_bar():
    plan = dict(equipments=[dict(id="bar", barWeight=20)],
                workouts=[dict(exerciseDefinitionId="squat", equipmentId="bar", sets=[dict(reps=5), dict(weight=60)]),
                          dict(exerciseDefinitionId="plank", sets=[dict(seconds=30)])])
    assert planned_loads(plan) == {"squat": ["--load-kg=60", "--bar-kg=20"]}


def test_payload_takes_the_simulated_anchor():
    frame = dict(shoeOrientation={s: dict(forward=[0.0, 0.0, 1.0]) for s in ("left", "right")}, boneSides={})
    rings = dict(kind="RINGS", contacts={"left_hand": [0, 0, 0]}, tetherAnchor=[0, 0, 0], poses=[])
    payload = dict(frames=[frame], equipmentConstraints=dict(scene=dict(objects=[rings])))
    motion = dynamics.Motion(None, np.zeros((1, 0, 6)), np.array([[[1.0, 0, 0], [1.0, 0, 0]]]), None, None, 0.0, {}, {},
                             {"left": np.array([0.0, 2.0, 0.0])})
    dynamics.draw(payload, motion, np.array([0.5, 0.0, 0.0]))
    assert rings["tetherAnchor"] == [0.5, 2.0, 0.0]


def test_jerk_ladder_measures_only_moving_hinges():
    T = 40
    seen = np.zeros((T, len(NAMES), 3))
    bend = np.linspace(0.1, 1.5, T)
    for side in ("left", "right"):
        seen[:, I(f"{side}_shoulder")] = [0, 1, 0]
        seen[:, I(f"{side}_hip")] = [0, 1, 0]
        seen[:, I(f"{side}_knee")] = [0, 0.5, 0]
    seen[:, I("left_wrist"), 1], seen[:, I("left_wrist"), 0] = -np.cos(bend), np.sin(bend)
    seen[:, I("left_elbow")] = 0
    seen[:, I("left_shoulder")] = [0, 1, 0]
    kept = bend_kept(seen, seen)
    assert kept == {"left_elbow": 1.0}


def test_a_bar_the_hands_left_fails():
    metrics = dict(fell=None, qp_infeasible_steps=0, worst_penetration_cm=0.0, joint_range_violation_deg=0.0,
                   cycle_change_cm=[0.0])
    for off_cm, failed in ((2.0, []), (40.0, ["physics_hands_on_bar_m"])):
        motion = dynamics.Motion(None, None, None, None, None, 0.0, {**metrics, "palms_off_bar_cm": off_cm}, {})
        assert [c.name for c in dynamics.checks(motion) if not c.passed] == failed


def test_palms_off_bar_measures_across_the_shaft():
    joints = np.zeros((4, len(NAMES), 3))
    for side, x in (("left", .4), ("right", -.4)):
        joints[:, I(f"{side}_wrist")] = joints[:, I(f"{side}_hand")] = (x, 0.0, .3)
    bar = np.tile((0.0, 0.0, 0.0, 1.0, 0.0, 0.0), (4, 1))
    assert np.isclose(dynamics.palms_off_bar(joints, list(NAMES), bar), .3)


def test_half_a_repetition_cannot_be_closed_by_the_generator():
    stand = np.random.default_rng(0).uniform(0, 1.7, (len(NAMES), 3))
    half = np.stack([stand + (.5 * t, 0, 0) for t in np.linspace(0, 1, 10)])
    assert not source_loop_check(half).passed
    assert source_loop_check(np.concatenate([half, half[::-1]])).passed


def test_back_bar_is_level_throughout_and_a_single_large_roll_is_rejected():
    from exercise_motion_v2.dynamics.simulate import level_back_bar

    bar = np.array([[0., 1., 0., 1., .001, 0.],
                    [.1, .7, .3, .6, -.002, .8],
                    [0., 1., 0., 1., .001, 0.]])
    original = bar.copy()
    assert np.isclose(level_back_bar(bar, .85), .0017)
    np.testing.assert_array_equal(bar[:, :3], original[:, :3])
    np.testing.assert_allclose(bar[:, 3:], [[1., 0., 0.], [.6, 0., .8], [1., 0., 0.]])

    bar[1, 3:] = [0., .6, .8]
    error = level_back_bar(bar, .85)
    assert bar[1, 4] == .6  # an invalid pose remains visible for diagnosis
    metrics = dict(fell=None, qp_infeasible_steps=0, worst_penetration_cm=0., joint_range_violation_deg=0.,
                   cycle_change_cm=[0.], back_bar_end_error_m=error)
    motion = dynamics.Motion(None, None, None, None, None, 0., metrics, {})
    assert [c.name for c in dynamics.checks(motion) if not c.passed] == ["physics_back_bar_end_error_m"]

    floating = replace(motion, metrics={**metrics, "back_bar_end_error_m": 0., "back_bar_contact_error_m": .054})
    assert [c.name for c in dynamics.checks(floating) if not c.passed] == ["physics_back_bar_contact_error_m"]


def test_mirrored_bar_keeps_its_transverse_axis_without_hiding_a_bad_frame():
    from exercise_motion_v2.dynamics.simulate import align_held_bar

    target = np.array([.6, 0., .8])
    bar = np.array([[0., 1., 0., .601, .001, .799], [.1, 1.8, .2, .6, 0., .8]])
    centers = bar[:, :3].copy()
    assert align_held_bar(bar, .85, target) < .002
    np.testing.assert_array_equal(bar[:, :3], centers)
    np.testing.assert_array_equal(bar[:, 3:], [target, target])
    bar[1, 3:] = [0., 0., 1.]
    error = align_held_bar(bar, .85, target)
    np.testing.assert_array_equal(bar[1, 3:], [0., 0., 1.])
    metrics = dict(fell=None, qp_infeasible_steps=0, worst_penetration_cm=0., joint_range_violation_deg=0.,
                   cycle_change_cm=[0.], held_bar_end_error_m=error)
    motion = dynamics.Motion(None, None, None, None, None, 0., metrics, {})
    assert [c.name for c in dynamics.checks(motion) if not c.passed] == ["physics_held_bar_end_error_m"]
