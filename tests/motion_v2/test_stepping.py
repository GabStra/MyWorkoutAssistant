"""Feet that step: found in the 2D track, cut from stance to stance, anchored per standing stretch."""
from types import SimpleNamespace

import numpy as np
import pytest

from exercise_motion_v2.contracts import Execution
from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics import simulate, smooth, steps

from exercise_motion_v2.fit.canonical import _per_stretch, technique_target
from exercise_motion_v2.source import repetition_spans
from exercise_motion_v2.source.stepping import steps_of
from exercise_motion_v2.validate.intent import bearing_joints

from motion_fixtures import at, standing, swing

FPS = 20.0
NAMES = [f"{side}_{part}" for part in ("shoulder", "hip", "knee", "ankle") for side in ("left", "right")]
HEIGHTS = {"shoulder": 0.25, "hip": 0.48, "knee": 0.65, "ankle": 0.82}
ASPECT = 16 / 9


def ramp(a, b, seconds):
    return a + (b - a) * 0.5 * (1 - np.cos(np.pi * np.linspace(0, 1, round(seconds * FPS))))


def lunge():
    """(step, drop) of one side lunge: stand, step out, bend, straighten, step back, stand."""
    hold = lambda value, seconds: np.full(round(seconds * FPS), value)
    step = np.concatenate([hold(0., 1.), ramp(0., .25, .6), hold(.25, 2.4), ramp(.25, 0., .6), hold(0., 1.)])
    drop = np.concatenate([hold(0., 1.8), ramp(0., .15, .9), ramp(.15, 0., .9), hold(0., 2.)])
    return step, drop


def track(step, drop):
    """(times, joints (T, K, 2) in image heights) of a front view whose left foot moves ``step`` sideways."""
    joints = np.zeros((len(step), len(NAMES), 2))
    for k, name in enumerate(NAMES):
        side, part = name.split("_")
        joints[:, k, 0] = .9 + (.05 if side == "left" else -.05)
        joints[:, k, 1] = HEIGHTS[part] + (drop if part in ("shoulder", "hip") else 0.)
        if part != "ankle":
            joints[:, k, 0] += step / 2
    joints[:, NAMES.index("left_ankle"), 0] += step
    return np.arange(len(step)) / FPS, joints


def frames(step, drop):
    times, joints = track(step, drop)
    return [{"sourceTimeSec": float(t), "joints": {n: [x / ASPECT, y] for n, (x, y) in zip(NAMES, row)}}
            for t, row in zip(times, joints)]


def test_only_a_relocated_foot_steps():
    step, drop = lunge()
    assert steps_of(*track(np.zeros_like(step), drop), NAMES) is None  # the same bend over planted feet
    noise = np.random.default_rng(0).normal(0., .002, len(step))
    assert steps_of(*track(noise, drop), NAMES) is None
    steps = steps_of(*track(step, drop), NAMES)
    assert steps.planted[:, 1].all()
    assert not steps.planted[round(1.3 * FPS), 0] and steps.planted[[5, round(3 * FPS)], 0].all()
    assert steps.same_stance(0, len(step) - 1) and not steps.same_stance(0, round(3 * FPS))
    # planted until the foot has left its place and from the moment it is back: the still test's window is not airtime
    moving = np.flatnonzero(~steps.planted[:, 0])
    went = np.flatnonzero((step > .03) & (step < .22))
    assert set(moving) <= set(np.flatnonzero((step > .01) & (step < .24))) and set(went) <= set(moving)


def test_two_feet_exchanging_places_are_a_swapped_label_not_a_step():
    times, joints = track(*[np.zeros(200)] * 2)
    ankles = [NAMES.index("left_ankle"), NAMES.index("right_ankle")]
    joints[:, ankles[0], 0], joints[:, ankles[1], 0] = 1.1, .7
    joints[80:140, ankles] = joints[80:140, ankles[::-1]]
    assert steps_of(times, joints, NAMES) is None


def test_a_stepping_repetition_is_cut_from_stance_to_stance():
    step, drop = lunge()
    spans = repetition_spans(frames(np.tile(step, 3), np.tile(drop, 3)), ASPECT, regions=("lower_limb", "hips"))
    assert spans
    moving = np.abs(np.gradient(np.tile(step, 3))) > 1e-4
    for start, end in spans:
        a, b = round(start * FPS), round(end * FPS)
        assert not moving[a] and not moving[b]
        assert np.tile(step, 3)[a] == np.tile(step, 3)[b] == 0.
        assert np.tile(step, 3)[a:b].max() == .25 and end - start < len(step) / FPS


def test_a_stepping_foot_is_not_a_support_held_in_one_place():
    rows = (("foot", "both", "floor", "none", "bears", "throughout"),)
    names = ["left_ankle", "right_ankle", "left_foot", "right_foot"]
    points = np.zeros((4, len(names), 3))
    assert bearing_joints(names, rows, None, points, ("left_foot",)) == ("right_foot",)


def test_each_standing_stretch_has_its_own_place_and_the_step_keeps_its_lift():
    track_ = np.zeros((30, 3))
    track_[:10, 0] = np.linspace(-.01, .01, 10)
    track_[10:20, 0], track_[10:20, 1] = np.linspace(0., .4, 10), .1
    track_[20:, 0] = .4 + np.linspace(-.01, .01, 10)
    standing = np.r_[np.ones(10, bool), np.zeros(10, bool), np.ones(10, bool)]
    held = _per_stretch(track_, standing)
    assert np.allclose(held[:10, 0], 0.) and np.allclose(held[20:, 0], .4)
    assert held[10:20, 1].min() > .09 and np.all(np.diff(held[10:20, 0]) > 0)


def test_camera_pan_does_not_create_two_steps():
    pan, drop = lunge()
    times, joints = track(np.zeros_like(pan), drop)
    joints[:, :, 0] += pan[:, None]
    assert steps_of(times, joints, NAMES) is None


@pytest.mark.parametrize("execution", [Execution(stance="stationary_bilateral"), Execution(legs="mirrored")])
def test_steps_do_not_override_explicit_execution(execution):
    with pytest.raises(ValueError, match="source shows"):
        technique_target(SimpleNamespace(stepping=("right_foot",)), execution)


def test_automatic_replant_window_preserves_the_step_and_respects_explicit_bounds():
    from exercise_motion_v2.contracts import SMPL_NAMES
    from exercise_motion_v2.orchestrate.clips import _cycles
    from motion_fixtures import at, standing

    step, drop = lunge()
    points = standing(len(step))
    points[:, at("left_foot"), 2] -= step
    points[:, at("pelvis"), 1] -= drop
    # Partial motions at both ends leave quieter poses inside the two home stances.
    points[:6, at("head"), 0] += np.linspace(.1, 0, 6)
    points[-6:, at("head"), 0] += np.linspace(0, .1, 6)
    planted = np.abs(np.gradient(step)) < 1e-6
    source = SimpleNamespace(stepping=("left_foot",), observed_contact={"left_foot": planted},
                             joints=points, joint_names=SMPL_NAMES)
    result = SimpleNamespace(track=source, raw=SimpleNamespace(fps=FPS))
    clip = SimpleNamespace(start_s=0., end_s=0.)
    cycle, = _cycles(clip, result, 2)
    a, b = cycle.start, cycle.stop - 1
    assert 0 < a < np.argmax(drop) < b < len(step) - 1
    assert planted[a] and planted[b] and step[a] == step[b] == 0.
    assert _cycles(SimpleNamespace(start_s=.2, end_s=5.), result, 2) == []
    points[np.flatnonzero(~planted)[-1] + 1:, at("left_foot"), 2] -= .25
    assert _cycles(clip, result, 2) == []  # never returned to the starting stance


@pytest.mark.parametrize("home, pause", [(1.0, 0.2), (0.15, 2.4)], ids=["brief stop out", "cut close to the step"])
def test_a_brief_stop_the_foot_travelled_to_or_that_the_cut_shortened_is_still_a_place(home, pause):
    hold = lambda value, seconds: np.full(round(seconds * FPS), value)
    step = np.concatenate([hold(0., home), ramp(0., .25, .6), hold(.25, pause), ramp(.25, 0., .6), hold(0., home)])
    steps = steps_of(*track(step, np.zeros_like(step)), NAMES)
    out = round((home + .6 + pause / 2) * FPS)
    assert steps is not None and steps.planted[:, 1].all()
    assert steps.planted[[0, out, -1], 0].all() and not steps.planted[:, 0].all()


def test_a_weight_transfer_is_demanded_only_of_a_returning_foot_and_only_when_asked():
    points = [(f"{side}_{name}", f"{side}_foot") for side in ("left", "right")
              for name in ("heel_i", "heel_o", "toe_i", "toe_o")]
    M = SimpleNamespace(points=points, step_return_m=.1)
    sole = np.array([[0, 0, 0], [0, 0, .1], [.2, 0, 0], [.2, 0, .1]])
    P = np.tile(np.vstack([sole, sole + [0, 0, .3]]), (60, 1, 1))
    P[20:40, 4:] += [0, 0, .5]  # the right foot stands wide between the two swings
    on = np.ones((60, 8), bool)
    on[10:20, 4:] = on[40:50, 4:] = False
    com = np.tile([.1, .5], (60, 1))

    (row, bound), = steps.return_rows(M, com, P, on)  # the step out asks nothing

    lifted = np.flatnonzero(row)
    assert set(lifted % 60) == {39}  # as the foot lifts to come back
    reach = lambda point: row @ np.r_[np.full(60, point[0]), np.full(60, point[1])]
    assert reach([.1, .05]) < bound < reach([.1, .2])  # within 10 cm of the standing foot's middle
    M.step_return_m = None
    assert steps.return_rows(M, com, P, on) == []


def stepping_runs(monkeypatch, stands, turned=0.):
    """``run_balance`` over a stand-in for the simulation; returns the demands tried, the output and the scene."""
    given = standing(30)
    tried = []

    def run(*args):
        scene = args[4]
        demand = scene["step_return_m"], scene["step_hold_heading"]
        tried.append(demand)
        joints = given.copy()
        if not scene["step_hold_heading"]:
            angle = np.radians(turned) * np.sin(np.linspace(0, 2 * np.pi, len(given)))
            joints = swing(joints, list(SMPL_NAMES), "pelvis", angle, axis=1)
        ok = stands(*demand)
        return dict(joints=joints, metrics=dict(fell=None if ok else {"t": 1}, cycle_change_cm=[0.1] if ok else []))

    monkeypatch.setattr(simulate, "_run", run)
    spec = dict(stepping=("left_foot",))
    out = simulate.run_balance(given, None, list(SMPL_NAMES), None, spec, None, None, 0., None)
    return tried, out, spec


def test_a_step_is_planned_harder_only_after_the_body_fails_the_gentler_plan(monkeypatch):
    tried, out, spec = stepping_runs(monkeypatch, lambda limit, hold: limit == .2)

    assert tried == [(None, False), (.2, False)]
    assert out["metrics"]["step_return_m"] == spec["step_return_m"] == .2


def test_the_chest_is_held_only_when_the_step_twists_it_and_only_if_that_stands(monkeypatch):
    tried, out, spec = stepping_runs(monkeypatch, lambda limit, hold: True, turned=30)
    assert tried == [(None, False), (None, True)] and spec["step_hold_heading"]

    tried, out, spec = stepping_runs(monkeypatch, lambda limit, hold: not hold, turned=30)
    assert not out["metrics"]["step_hold_heading"] and not spec["step_hold_heading"]


def test_the_stance_of_a_step_is_both_feet_down_on_straight_legs():
    J = standing(4)
    J[1, at("left_ankle")] += [-.4, .1, 0]
    down = np.array([True, True, False, True])

    assert smooth.standing_on_both(J, down).round(2).tolist() == [1, 0, 0, 1]
