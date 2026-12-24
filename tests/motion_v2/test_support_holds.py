"""The guided fit keeps a supported joint where it is while it follows the video elsewhere."""
from dataclasses import replace

import numpy as np

from exercise_motion_v2.source.articulation import Problem, fit_articulation, jacobian_function, residual_function
from exercise_motion_v2.source.refine import support_holds

FRAMES = 20


def leg(holds=(), slack=0.0):
    """Hip, knee and ankle of a straight-standing leg whose detected ankle wanders 10 cm."""
    hip, knee, ankle = (0.0, 1.0, 0.0), (0.05, 0.5, 0.0), (0.0, 0.0, 0.0)
    points = np.repeat(np.array([hip, knee, ankle])[None], FRAMES, axis=0)
    target = points.copy()
    target[:, 2, 0] += np.linspace(-.05, .05, FRAMES)
    return Problem(points, np.arange(FRAMES) / 30.0, ((0, 1), (1, 2)), 0, target, np.ones((FRAMES, 3)), (), (), holds, slack)


def ankle_travel(problem):
    return np.ptp(fit_articulation(problem, 30.0)[0][:, 2], axis=0).max()


def test_a_held_joint_stays_put_although_the_detector_wanders():
    holds = ((2, np.ones(FRAMES, bool)),)
    assert ankle_travel(leg()) > .05
    assert ankle_travel(leg(holds)) < .01
    assert ankle_travel(leg(holds, slack=.015)) < .04


def test_jacobian_of_a_hold_matches_its_residual():
    problem = leg(((2, np.arange(FRAMES) >= 5),), slack=.01)
    values = np.random.default_rng(0).normal(0, .05, problem.size)
    residual, step = residual_function(problem), 1e-6
    numeric = np.stack([(residual(values + step * e) - residual(values - step * e)) / (2 * step)
                        for e in np.eye(problem.size)], axis=1)
    np.testing.assert_allclose(jacobian_function(problem)(values).toarray(), numeric, atol=1e-4, rtol=1e-5)


def test_each_unbroken_support_span_is_held_and_a_still_foot_holds_its_ankle():
    names = ["left_ankle", "left_foot", "right_elbow"]
    elbow = np.zeros(FRAMES, bool)
    elbow[2:6] = elbow[10:15] = True
    holds = support_holds(names, {"right_elbow": elbow}, {"left_foot": np.ones(FRAMES, bool)})
    assert sorted((names[j], int(np.argmax(m)), int(m.sum())) for j, m in holds) == [
        ("left_ankle", 0, FRAMES), ("left_foot", 0, FRAMES), ("right_elbow", 2, 4), ("right_elbow", 10, 5)]
