import copy

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.rig_playback import sample_rig
from exercise_motion_pkg.source_coupled_coordinates import (
    SourceCoupledCoordinates, periodic_source_basis,
)
from exercise_motion_pkg.source_rig_serialization import build_source_rig_diagnostic
from test_full_body_world_coordinates import owner_from_payload
from test_source_rig_serialization import source_fixture


def test_periodic_local_basis_crosses_the_wrap_without_aliasing_distinct_keys():
    basis = periodic_source_basis(56, local_modes=[(0, 4), (0, 4)])
    assert basis.shape == (56, 4)
    assert basis[0, -1] == 1.
    assert basis[-1, -1] == pytest.approx(basis[1, -1])
    assert 0. < basis[-1, -1] < basis[0, -1]
    np.testing.assert_array_equal(basis[4:53, -1], 0.)


@pytest.mark.parametrize("owner", ["spine3", "left_collar", "right_collar"])
def test_source_branch_correction_matches_outgoing_fk_and_sampled_consumer(owner):
    payload, clip, retarget = source_fixture()
    encoded = build_source_rig_diagnostic(payload, clip, retarget)
    rig = encoded["fixedRig"]
    problem = owner_from_payload(rig)
    value = np.zeros(problem.pose_size + 2*len(problem.anchor_groups))
    basis = np.c_[np.ones(problem.count), np.linspace(-1., 1., problem.count)]
    chart = SourceCoupledCoordinates(problem, value, source_owners=[owner], basis=basis)
    np.testing.assert_array_equal(chart.expand(chart.initial), value)
    coefficients = np.array([[.03, -.02, .01], [.01, .02, -.03]])
    actual = problem.pose_coordinates(chart.expand(coefficients))

    # Independent outgoing-source FK: the changed source rotation belongs to
    # the parent of an incoming edge, including BOTH collars and the neck.
    names, parents = rig["jointNames"], rig["parents"]
    source_pose = np.asarray(retarget["poseAxisAngle"]).reshape(problem.count, -1, 3)
    outgoing = Rotation.from_rotvec(source_pose.reshape(-1, 3)).as_matrix().reshape(
        problem.count, len(names), 3, 3)
    joint = names.index(owner)
    outgoing[:, joint] = outgoing[:, joint] @ Rotation.from_rotvec(basis @ coefficients).as_matrix()
    source_world, points = {}, np.zeros((problem.count, len(names), 3))
    presentation = Rotation.from_euler("y", 35, degrees=True).as_matrix()
    q = np.asarray(rig["coordinates"])
    expected_q = q.copy()
    incoming = {}
    for j, parent in enumerate(parents):
        source_world[j] = outgoing[:, j] if parent < 0 else source_world[parent] @ outgoing[:, j]
        incoming[j] = presentation @ source_world[j if parent < 0 else parent]
        relative = incoming[j] if parent < 0 else np.swapaxes(incoming[parent], -1, -2) @ incoming[j]
        expected_q[:, 3+3*j:6+3*j] = Rotation.from_matrix(relative).as_rotvec()
        points[:, j] = q[:, :3] if parent < 0 else points[:, parent] + np.einsum(
            "fij,j->fi", incoming[j], rig["offsets"][j])
    np.testing.assert_allclose(problem.rig.decode(actual, project_socket=False), points, atol=2e-14)
    cursors = np.arange(problem.count*64)/64
    np.testing.assert_allclose(
        sample_rig({**rig, "coordinates": actual.tolist()}, cursors, wrap=True),
        sample_rig({**rig, "coordinates": expected_q.tolist()}, cursors, wrap=True),
        atol=2e-13)
    before = problem.rig.decode(q, project_socket=False)
    if owner == "spine3":
        for side in ("left", "right"):
            assert np.max(abs(points[:, names.index(side+"_hand")]-before[:, names.index(side+"_hand")])) > .001
    for side in ("left", "right"):
        for part in ("hip", "knee", "ankle", "foot"):
            np.testing.assert_allclose(points[:, names.index(side+"_"+part)],
                                       before[:, names.index(side+"_"+part)], atol=1e-14)


def test_source_chart_rejects_split_chest_branch_and_invalid_basis():
    payload, clip, retarget = source_fixture()
    rig = build_source_rig_diagnostic(payload, clip, retarget)["fixedRig"]
    changed = copy.deepcopy(rig)
    changed["coordinates"][0][3+3*rig["jointNames"].index("right_collar")] += .02
    p = owner_from_payload(changed)
    value = np.zeros(p.pose_size+2*len(p.anchor_groups))
    with pytest.raises(ValueError, match="source-consistent"):
        SourceCoupledCoordinates(p, value, source_owners=["spine3"], basis=np.ones((p.count, 1)))
    with pytest.raises(ValueError, match="full column rank"):
        SourceCoupledCoordinates(p, value, source_owners=["spine3"], basis=np.ones((p.count, 2)))


def test_root_chart_preserves_local_leg_pivots_but_does_not_claim_fixed_contacts():
    payload, clip, retarget = source_fixture()
    rig = build_source_rig_diagnostic(payload, clip, retarget)["fixedRig"]
    before = copy.deepcopy(rig)
    p = owner_from_payload(rig)
    value = np.zeros(p.pose_size+2*len(p.anchor_groups))
    # Nonprincipal retained owner increment must survive zero expansion exactly.
    value[:p.pose_size].reshape(p.count, p.width)[:, 3+3*p.joints.index(p.rig.root)] = 6.3
    chart = SourceCoupledCoordinates(
        p, value, source_owners=["spine3"], basis=np.ones((p.count, 1)), root_motion=True)
    np.testing.assert_array_equal(chart.expand(chart.initial), value)
    coefficients = chart.initial.copy()
    coefficients[0, :6] = [.01, .02, -.03, .003, -.004, .005]
    original = p.pose_coordinates(value)
    corrected = p.pose_coordinates(chart.expand(coefficients))
    np.testing.assert_allclose(corrected[:, :3]-original[:, :3],
                               np.tile(coefficients[0, :3], (p.count, 1)), atol=1e-14)
    for joint in p.rig.active:
        if joint == p.rig.root:
            continue
        slot = p.rig.slots[joint]
        np.testing.assert_allclose(
            Rotation.from_rotvec(corrected[:, slot:slot+3]).as_matrix(),
            Rotation.from_rotvec(original[:, slot:slot+3]).as_matrix(), atol=2e-14)
    assert np.max(abs(p.rig.decode(corrected)-p.rig.decode(original))) > .01
    assert rig == before
