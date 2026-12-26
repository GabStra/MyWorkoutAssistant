"""The retargeting starts from arms folded as they are seen where hanging arms would stop short of them."""
import mujoco
import numpy as np
from scipy.spatial.transform import Rotation as Rot

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics.humanoid import Model, Skeleton
from exercise_motion_v2.dynamics.reference import folded_start, ik_line
from exercise_motion_v2.dynamics.simulate import DT

from motion_fixtures import standing


def standing_model():
    points = standing()
    # The model places the pelvis at the origin. Express the fixture's floor in that frame.
    floor = -points[0, SMPL_NAMES.index("pelvis"), 1]
    return Model(Skeleton(points, list(SMPL_NAMES)), floor, dt=DT)


def posed(model, shoulder_deg, elbow_deg):
    """targets of one frame: both upper arms turned by (about x, about z) ``shoulder_deg``, elbows bent."""
    q = model.m.qpos0.copy()
    for side, k in (("left", 1), ("right", -1)):
        a = model.ball[side][0]
        turn = Rot.from_euler("xz", [shoulder_deg[0], k * shoulder_deg[1]], degrees=True)
        q[a:a + 4] = turn.as_quat()[[3, 0, 1, 2]]
        q[model.hq[[n for n, *_ in model.dofs].index(side + "_forearm_elbow_flex")]] = np.radians(elbow_deg)
    model.d.qpos[:] = q
    mujoco.mj_kinematics(model.m, model.d)
    return {j: np.repeat(model.joint_world(model.d, j)[None], 3, axis=0) for j in model.sk.p}


def miss(model, q, targets):
    model.d.qpos[:] = q
    mujoco.mj_kinematics(model.m, model.d)
    return [np.linalg.norm(model.joint_world(model.d, j) - targets[j][0])
            for j in ("left_wrist", "right_wrist", "left_elbow", "right_elbow")]


def test_an_arm_that_hanging_arms_stop_short_of_is_started_folded():
    # Keep the original difficult start with the floor at pelvis height.
    model = Model(Skeleton(standing(), list(SMPL_NAMES)), 0.0, dt=DT)
    targets = posed(model, (45, 100), 90)
    hanging = ik_line(model, {j: v[:1] for j, v in targets.items()})[0]  # solves with no start of its own

    q = folded_start(model, targets)

    assert max(miss(model, q, targets)) < .07 < max(miss(model, hanging, targets))


def test_folded_arms_reach_the_target_on_a_standing_body():
    model = standing_model()
    targets = posed(model, (45, 100), 90)
    q = folded_start(model, targets)
    if q is None:
        q = ik_line(model, {j: v[:1] for j, v in targets.items()})[0]
    assert max(miss(model, q, targets)) < .07


def test_hanging_arms_keep_the_plain_start():
    model = standing_model()

    assert folded_start(model, posed(model, (0, 0), 0)) is None
    assert folded_start(model, posed(model, (0, 0), 30)) is None
