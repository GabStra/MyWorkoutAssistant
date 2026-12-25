"""Body contacts stay clear of the solver's stability limit, where a lying body is thrown off its supports."""
import numpy as np

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics.humanoid import Model, Skeleton
from exercise_motion_v2.dynamics.simulate import DT

from motion_fixtures import standing


def test_body_contacts_span_several_time_steps():
    joints = standing()
    spec = dict(floor_y=0.0, names=list(SMPL_NAMES), joints0=joints[0].tolist(), equipment=[], objects=[])
    model = Model(Skeleton(joints, list(SMPL_NAMES)), 0.0, spec, np.eye(3), dt=DT)
    assert model.pt_geom
    assert min(model.m.geom_solref[list(model.pt_geom), 0]) >= 4 * DT
