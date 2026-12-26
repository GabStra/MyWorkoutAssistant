"""Body contacts stay clear of the solver's stability limit, where a lying body is thrown off its supports."""
import numpy as np

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics.humanoid import Model, RestMesh, Skeleton, contact_points
from exercise_motion_v2.dynamics.simulate import DT, drawn_radii, fk

from motion_fixtures import standing


def test_bench_under_hips_catches_the_drawn_thigh_on_its_own_segment():
    skeleton = Skeleton(standing(), list(SMPL_NAMES))
    mesh = RestMesh(skeleton)
    points = contact_points(skeleton, mesh, supported_hips=("left",))
    seat = [(body, centre, radius) for name, _, body, centre, radius in points if name.endswith("_seat")]
    assert len(seat) == 1
    body, centre, radius = seat[0]
    assert body == "left_thigh"
    assert skeleton.p["left_knee"][1] < centre[1] < skeleton.p["left_hip"][1]
    assert np.isclose(radius, mesh.reach([body], centre, (0, 0, -1)))
    assert not any(name.endswith("_seat") for name, *_ in contact_points(skeleton, mesh))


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


def test_planted_contact_has_one_anchor_across_seam_and_releases_between_stances():
    from types import SimpleNamespace
    from exercise_motion_v2.dynamics.reference import pins_from

    points = np.zeros((8, 1, 3))
    points[:, 0, 0] = [.01, .02, .10, .30, .30, .15, -.02, -.01]
    on = np.array([True, True, False, True, True, False, True, True])[:, None]
    model = SimpleNamespace(pt_r=None, surface=lambda p, r: (np.zeros(on.shape), None))
    pins = pins_from(model, points, on, np.array([0., 1., 0.]))
    assert all(np.isclose(pins[i][0][1][0], 0.) for i in [6, 7, 0, 1])
    assert not pins[2] and not pins[5]
    assert all(np.isclose(pins[i][0][1][0], .30) for i in [3, 4])


def test_upper_back_support_follows_a_hinge_and_detects_one_frame_of_lost_contact():
    from scipy.spatial.transform import Rotation
    from exercise_motion_v2.physics.torso import upper_back_mount, upper_back_correction

    body = standing(5)
    rotations = Rotation.from_euler('z', np.array([0., 30., 60., 30., 0.])[:, None], degrees=True).as_matrix()
    body = body @ rotations.transpose(0, 2, 1)
    centre = upper_back_mount(body, SMPL_NAMES, .02)
    bar = np.column_stack([centre, np.tile([0., 0., 1.], (len(body), 1))])
    assert np.max(np.linalg.norm(upper_back_correction(body, SMPL_NAMES, bar, .02), axis=1)) < .001
    bar[2, :3] -= rotations[2, :, 0] * .06
    error = np.linalg.norm(upper_back_correction(body, SMPL_NAMES, bar, .02), axis=1)
    assert error.argmax() == 2 and error[2] > .01


def test_unseen_rig_height_depends_on_highest_grip_not_balance_residual(monkeypatch):
    from types import SimpleNamespace
    from exercise_motion_v2.dynamics import statics

    model = SimpleNamespace(straps=[dict(body=s + '_hand', anchor=np.array([0., 4., z]))
                                    for s, z in [('left', -.2), ('right', .2)]])
    joints = {name: standing()[:, i] for i, name in enumerate(SMPL_NAMES)}
    joints['left_hand'][4, 1] += .2
    # A pure balance cost would prefer an arbitrarily high rig.
    monkeypatch.setattr(statics, 'residual', lambda *args: 1. / args[-1][:, 1])
    anchors, _ = statics.solve_anchors(model, None, None, None, joints, joints['pelvis'], 30)
    highest = statics.hand(joints, 'left_hand')[:, 1].max()
    np.testing.assert_allclose(anchors[:, 1], highest + statics.STRAP_HEADROOM_M)


def test_mirrored_arm_tracking_corrects_side_drift_without_resisting_the_lift():
    import mujoco
    from exercise_motion_v2.dynamics.reference import arm_symmetry_error

    model = Model(Skeleton(standing(), list(SMPL_NAMES)), 0.0, dt=DT)
    data = model.d
    model.arm_plane = (0, .15)
    mujoco.mj_forward(model.m, data)
    error, rows = arm_symmetry_error(model, data)
    # Whole-body rise and reach preserve symmetry. Side drift moves both arms off centre.
    np.testing.assert_allclose(rows[:, 1:3], 0, atol=1e-10)
    np.testing.assert_allclose(rows[:, 0].reshape(-1, 3), [[2., 0., 0.]] * 4)
    velocity = np.linspace(-.2, .2, model.m.nv)
    mujoco.mj_integratePos(model.m, data.qpos, velocity, 1e-6)
    mujoco.mj_forward(model.m, data)
    moved, _ = arm_symmetry_error(model, data)
    np.testing.assert_allclose((moved - error) / 1e-6, rows @ velocity, atol=1e-6)
