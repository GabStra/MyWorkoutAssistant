"""The reference is the movement the input shows: balance and the solver's warm start must not change it."""
import mujoco
import numpy as np

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics import reference
from exercise_motion_v2.dynamics.humanoid import Model, Skeleton
from exercise_motion_v2.dynamics.simulate import DT

from motion_fixtures import standing


def model():
    joints = standing()
    spec = dict(floor_y=0.0, names=list(SMPL_NAMES), joints0=joints[0].tolist(), equipment=[], objects=[])
    return Model(Skeleton(joints, list(SMPL_NAMES)), 0.0, spec, np.eye(3), dt=DT)


def test_a_centre_of_mass_the_supports_already_hold_is_not_moved():
    M = model()
    mujoco.mj_kinematics(M.m, M.d)
    P = np.repeat(M.points_world(M.d)[None], 60, axis=0)
    on = np.array([["heel" in n or "toe" in n for n, *_ in M.points]] * 60)
    middle = (P[0][on[0]].min(0) + P[0][on[0]].max(0)) / 2
    com = np.repeat(middle[None], 60, axis=0) + [0, .9, 0]
    com[:, 0] += .005 * np.sin(np.linspace(0, 6 * np.pi, 60, endpoint=False))  # quick, but well inside the feet
    out, info = reference.filter_com(M, com, P, on, 30)
    assert np.abs(out - com).max() < 1e-4, info


def test_a_straight_arm_starts_from_the_arm_the_input_shows():
    M = model()
    k = [n for n, *_ in M.dofs].index("left_forearm_elbow_flex")
    arm = dict(left_shoulder=[0., 0, 0], left_elbow=[0., -.3, 0], left_wrist=[0., -.3, .3])  # bent 90 deg
    targets = {name: np.array([p]) for name, p in arm.items()}
    a = M.ball['left'][0]
    q = M.m.qpos0.copy()
    q[M.hq[k]] = 0.
    reference.unlock_elbows(M, q, targets, 0)
    assert np.isclose(q[M.hq[k]], np.pi / 2, atol=.02)
    q[M.hq[k]] = 1.  # a bent elbow is the solver's to place
    reference.unlock_elbows(M, q, targets, 0)
    assert q[M.hq[k]] == 1.
