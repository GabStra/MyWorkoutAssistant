"""A weight cupped in both hands hides them: a wrist found part way down the forearm does not count."""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np

from exercise_motion_v2.dynamics.smooth import FitInput, I, hidden_wrists, seen_elbow_bend


def _input(apart):
    frames, joints = 3, 24
    current = np.zeros((frames, joints, 3))
    u = np.zeros((frames, joints, 2))
    for side in ('left', 'right'):
        current[:, I(f'{side}_wrist'), 0] = 0.25
        u[:, I(f'{side}_wrist'), 0] = [0.25, 0.20, 0.05]  # the whole forearm, 80 % of it, a fifth of it
    return FitInput(
        candidate=SimpleNamespace(pose=SimpleNamespace(hands_apart=apart)), target=current.copy(), current=current,
        floor=0.0, times=np.arange(frames) / 30.0, u=u, w=np.ones((frames, joints)), camera=np.eye(3),
        image_transform=(1.0, 0.0, 0.0, 0.0, 1.0, 0.0), spine_uv=np.zeros((frames, 3, 2)),
        spine_w=np.zeros((frames, 3)), contacts=(), handles=(), equipment=("DUMBBELL",), hold=False)


def test_a_wrist_hidden_by_a_cupped_weight_counts_less():
    weight = hidden_wrists(_input(0.12)).w
    for name in ('wrist', 'hand'):
        assert np.allclose(weight[:, I(f'left_{name}')], [1.0, 0.5, 0.0])
    assert np.all(weight[:, I('left_elbow')] == 1.0)


def test_other_grips_keep_every_wrist():
    given = _input(None)
    assert hidden_wrists(given) is given


def _arms(bends_deg):
    """A cupped grip whose pictures show both elbows bent by ``bends_deg``, every forearm whole."""
    given = _input(0.12)
    frames = len(bends_deg)
    u = np.zeros((frames, 24, 2))
    current = np.zeros((frames, 24, 3))
    turn = np.radians(bends_deg)
    for side in ('left', 'right'):
        u[:, I(f'{side}_elbow'), 0] = 0.3
        u[:, I(f'{side}_wrist')] = u[:, I(f'{side}_elbow')] + 0.25 * np.stack([np.cos(turn), np.sin(turn)], -1)
        current[:, I(f'{side}_elbow'), 0] = 0.3
        current[:, I(f'{side}_wrist'), 0] = 0.55
    return replace(given, target=current.copy(), current=current, times=np.arange(frames) / 30.0, u=u,
                   w=np.ones((frames, 24)), spine_uv=np.zeros((frames, 3, 2)), spine_w=np.zeros(frames))


def test_elbows_that_hardly_bend_hold_one_bend():
    held = hidden_wrists(_arms(np.tile([10.0, 30.0], 30))).held_elbow
    assert 10.0 < np.degrees(held) < 30.0
    assert np.allclose(seen_elbow_bend(replace(_arms([0.0] * 30), held_elbow=held)), held)


def test_elbows_that_are_the_movement_are_left_to_move():
    moving = np.concatenate([np.linspace(0, 120, 30), np.linspace(120, 0, 30)])
    given = hidden_wrists(_arms(moving))
    assert given.held_elbow is None
    assert np.ptp(np.degrees(seen_elbow_bend(given))) > 90.0
