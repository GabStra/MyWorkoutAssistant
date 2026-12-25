"""Body contacts stay clear of the solver's stability limit, where a lying body is thrown off its supports."""
import numpy as np

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics.humanoid import Model, Skeleton
from exercise_motion_v2.dynamics.simulate import DT, drawn_radii, fk

from motion_fixtures import standing


def test_body_contacts_span_several_time_steps():
    joints = standing()
    spec = dict(floor_y=0.0, names=list(SMPL_NAMES), joints0=joints[0].tolist(), equipment=[], objects=[])
    model = Model(Skeleton(joints, list(SMPL_NAMES)), 0.0, spec, np.eye(3), dt=DT)
    assert model.pt_geom
    assert min(model.m.geom_solref[list(model.pt_geom), 0]) >= 4 * DT


def test_resting_limb_points_are_as_thick_as_the_drawn_part():
    """The drawn hand and elbow are thicker than the default contact spheres; at the defaults they sink into the floor."""
    joints = standing()
    model = Model(Skeleton(joints, list(SMPL_NAMES)), 0.0, dt=DT)
    Q = np.repeat(model.m.qpos0[None], 8, axis=0)
    ref = dict(Q=Q, P=fk(model, Q)[0], on=np.ones((8, len(model.points)), bool))
    radii = drawn_radii(model, ref)
    names = [n for n, *_ in model.points]
    for point in ("left_elbow", "right_elbow", "left_palm_heel", "right_palm_heel"):
        assert radii[point] > model.pt_r[names.index(point)]
    assert not any(name.startswith(("pelvis", "back", "head")) or "heel_" in name or "toe" in name for name in radii)
