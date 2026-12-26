"""What is merely seen resting is a support only if it rests through the loop or the exercise says it bears."""
from types import SimpleNamespace

import numpy as np

from exercise_motion_v2.dynamics.reference import schedule


def test_a_passing_touch_or_a_loaded_hand_is_not_a_support():
    groups = ["left_foot", "right_foot", "left_hand"]
    frames = 60
    P = np.zeros((frames, len(groups), 3))
    P[30:, 1, 1] = .3  # the right foot touches down for half the loop
    model = SimpleNamespace(
        points=[(g, g) for g in groups], pt_r=np.zeros(len(groups)), pt_body=np.arange(len(groups)),
        surface=lambda x, r: (x[..., 1] - r, np.broadcast_to([0., 1., 0.], x.shape)), bearing=set(), weighted={"left_hand"})

    on = schedule(model, P, 30, [("right_foot", "floor", 0, 2)])[0]
    assert on[:, 0].all() and not on[:, 1:].any()

    model.bearing = {"right_foot", "left_hand"}
    on = schedule(model, P, 30, [])[0]
    assert on[5:25, 1].all() and not on[35:55, 1].any() and on[:, 2].all()


def test_knee_and_ankle_on_opposing_supports_do_not_compete():
    points = np.zeros((60, 3, 3))
    gap = np.broadcast_to([0., .025, .025], points.shape[:2])
    normals = np.broadcast_to([[0., 1., 0.], [0., -1., 0.], [0., 1., 0.]], points.shape)
    model = SimpleNamespace(
        points=[("knee", "leg"), ("anchor", "foot"), ("shin", "leg")], pt_r=np.zeros(3), pt_body=np.ones(3),
        surface=lambda x, r: (gap, normals), bearing=set(), weighted=set())
    on, _, _ = schedule(model, points, 30, [])
    assert on[:, :2].all() and not on[:, 2].any()
