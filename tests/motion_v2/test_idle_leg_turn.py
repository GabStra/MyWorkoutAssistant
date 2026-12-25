"""A leg that takes no part can point its toes apart from its knee; a working leg keeps the stiffer two-axis ankle."""
import numpy as np

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics.humanoid import Model, Skeleton
from exercise_motion_v2.dynamics.simulate import DT

from motion_fixtures import standing


def test_only_idle_legs_can_turn_the_foot_under_the_knee():
    joints = standing()
    skeleton = Skeleton(joints, list(SMPL_NAMES))
    spec = dict(floor_y=0.0, names=list(SMPL_NAMES), joints0=joints[0].tolist(), equipment=[], objects=[])

    def turns(**extra):
        model = Model(skeleton, 0.0, dict(spec, **extra), np.eye(3), dt=DT)
        return [n for n, *_ in model.dofs if n.endswith("ankle_turn")]

    assert turns() == []
    assert turns(idle_legs=True) == ["left_foot_ankle_turn", "right_foot_ankle_turn"]
