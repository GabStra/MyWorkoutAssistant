"""The shoulders shrug and retract on a collar bone that turns where the input's does, and every bone keeps its length."""
import mujoco
import numpy as np

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics.humanoid import Model, Skeleton
from exercise_motion_v2.dynamics.reference import girdle_seen
from exercise_motion_v2.dynamics.simulate import DT, joints

from motion_fixtures import standing


def moved_girdle():
    model = Model(Skeleton(standing(), list(SMPL_NAMES)), 0.0, dt=DT)
    names = [n for n, *_ in model.dofs]
    q = model.m.qpos0.copy()
    asked = {}
    for name, deg in (("left_girdle_girdle_elev", 25), ("left_girdle_girdle_prot", -15),
                      ("right_girdle_girdle_elev", 10), ("right_girdle_girdle_prot", 20)):
        asked[names.index(name)] = np.radians(deg)
        q[model.hq[names.index(name)]] = np.radians(deg)
    return model, q, asked


def test_a_moved_girdle_moves_the_shoulder_and_keeps_every_bone():
    model = Model(Skeleton(standing(), list(SMPL_NAMES)), 0.0, dt=DT)
    names = [name for name, *_ in model.dofs]
    q = model.m.qpos0.copy()
    rest = joints(model, q)[0]
    q[model.hq[names.index("left_girdle_girdle_elev")]] = np.radians(30)
    q[model.hq[names.index("right_girdle_girdle_prot")]] = np.radians(-20)

    moved = joints(model, q)[0]

    at = SMPL_NAMES.index
    assert moved[at("left_shoulder"), 1] - rest[at("left_shoulder"), 1] > .05  # shrugged
    assert moved[at("right_shoulder"), 2] - rest[at("right_shoulder"), 2] < -.03  # pulled back
    for a, b in (("spine3", "spine2"), ("neck", "spine3"), ("left_collar", "spine3"), ("right_collar", "spine3"),
                 ("left_shoulder", "left_collar"), ("right_shoulder", "right_collar"), ("left_elbow", "left_shoulder")):
        assert np.isclose(np.linalg.norm(moved[at(a)] - moved[at(b)]), np.linalg.norm(rest[at(a)] - rest[at(b)]),
                          rtol=0, atol=1e-6)


def test_the_collar_bones_are_read_back_exactly_from_where_the_shoulders_are():
    model, q, asked = moved_girdle()
    model.d.qpos[:] = q
    mujoco.mj_kinematics(model.m, model.d)

    seen = girdle_seen(model, {j: model.joint_world(model.d, j)[None] for j in model.sk.p})

    assert seen.keys() == asked.keys()
    for i, angle in seen.items():
        assert np.isclose(angle[0], asked[i], atol=1e-4)
