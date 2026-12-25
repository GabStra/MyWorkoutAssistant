"""A joint that takes no part in the movement keeps its own angle and small variation, not zero or one constant."""
import numpy as np

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics.humanoid import Model, Skeleton
from exercise_motion_v2.dynamics.reference import gist
from exercise_motion_v2.dynamics.simulate import DT

from motion_fixtures import standing


def test_a_still_joint_keeps_its_soft_bend_and_natural_variation():
    model = Model(Skeleton(standing(), list(SMPL_NAMES)), 0.0, dt=DT)
    names = [n for n, *_ in model.dofs]
    knee, elbow = (model.hq[names.index(n)] for n in ("left_shank_knee_flex", "left_forearm_elbow_flex"))
    wave = np.sin(np.linspace(0, 2 * np.pi, 90, endpoint=False))
    Q = np.repeat(model.m.qpos0[None], 90, axis=0)
    Q[:, knee] = np.radians(6 + 2 * wave)
    Q[:, elbow] = np.radians(60 + 50 * wave)

    out, weight, _, moving = gist(model, Q, 30)

    np.testing.assert_allclose(out[:, [knee, elbow]], Q[:, [knee, elbow]], atol=1e-6)
    assert "left_shank_knee_flex" not in moving and "left_forearm_elbow_flex" in moving
    assert weight[names.index("left_shank_knee_flex")] > weight[names.index("left_forearm_elbow_flex")]


def test_a_quick_turnaround_in_a_slow_movement_is_part_of_the_gist():
    """A pull held back at its top has its shape above 1 Hz; cutting it there takes range away."""
    model = Model(Skeleton(standing(), list(SMPL_NAMES)), 0.0, dt=DT)
    elbow = model.hq[[n for n, *_ in model.dofs].index("left_forearm_elbow_flex")]
    phase = np.linspace(0, 2 * np.pi, 120, endpoint=False)  # 4 s
    Q = np.repeat(model.m.qpos0[None], 120, axis=0)
    Q[:, elbow] = np.radians(60 + 45 * np.cos(phase) + 8 * np.cos(5 * phase))  # 1.25 Hz

    out = gist(model, Q, 30)[0]

    np.testing.assert_allclose(out[:, elbow], Q[:, elbow], atol=1e-6)
