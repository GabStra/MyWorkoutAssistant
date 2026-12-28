"""A bar carried on the upper back is held: its hands stay on it in the simulation, at the grip the input has."""
import numpy as np

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics.humanoid import GRIP_INSET, Model, Skeleton

from motion_fixtures import standing


def test_hands_are_tied_to_a_bar_on_the_back():
    joints = standing()
    bar = dict(id="bar", kind="BARBELL", contacts={"left_hand": [.3, 0, 0], "right_hand": [-.3, 0, 0]},
               parts=[dict(role="grip", start=[-1, 0, 0], end=[1, 0, 0], radius=.015),
                      dict(role="plate", start=[.9, 0, 0], end=[1, 0, 0], radius=.2)],
               poses=[[0, 1.4, 0, 0, 0, 0, 1]])
    spec = dict(floor_y=0.0, names=list(SMPL_NAMES), joints0=joints[0].tolist(), equipment=["BARBELL"], objects=[bar],
                bar_position="upper_back", bar_grip_m=.9, load_kg=40, bar_kg=20)
    model = Model(Skeleton(joints, list(SMPL_NAMES)), 0.0, spec, np.eye(3))

    held = {other: (host, anchor) for host, other, anchor, _, _ in model.loops}
    assert set(held) == {"left_hand", "right_hand"} and {host for host, _ in held.values()} == {"thorax"}
    np.testing.assert_allclose(held["left_hand"][1][0] - held["right_hand"][1][0], .9 - 2 * GRIP_INSET)
    np.testing.assert_allclose(held["left_hand"][1][1:], held["right_hand"][1][1:])
    assert model.m.neq == 2  # one connection for each hand; the bar itself is part of the trunk
