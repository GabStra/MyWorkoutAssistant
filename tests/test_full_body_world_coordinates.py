"""Deterministic chart checks: no solve, candidate export or reconstruction."""
from copy import deepcopy

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.controlled_motion import FixedRig
from exercise_motion_pkg.coupled_trajectory_initialization import (
    FullBodyWorldCoordinates, ProductionTrajectory, _sample_playback_domain,
)
from exercise_motion_pkg.rig_playback import decode_rig, sample_rig_pose_coordinates


def owner_from_payload(payload):
    """Load exact retained encoding, without inferring rotations from positions."""
    rig = FixedRig.__new__(FixedRig)
    rig.names = payload["jointNames"]
    rig.parents = payload["parents"]
    rig.order = payload["order"]
    rig.root = rig.parents.index(-1)
    rig.active = [rig.names.index(name) for name in payload["rotationJointNames"]]
    rig.slots = {j: 3+3*i for i, j in enumerate(rig.active)}
    rig.fixed = set(rig.order)-set(rig.active)
    rig.offsets = np.asarray(payload["offsets"])
    rig.initial = np.asarray(payload["coordinates"])
    rig.width = rig.initial.shape[1]
    rig.material_frames = deepcopy(payload.get("materialFrames"))
    points = rig.decode(rig.initial)
    return ProductionTrajectory(
        rig, rig.initial, [{"sourceHingeContext": (None, None, points)}],
        np.zeros(points.shape[:2], bool), points, project=lambda q, tracks: q,
        tracks=deepcopy(payload.get("contactFootTracks", {})),
        geometry=payload.get("_nativeFootGeometryForSampling"),
        scale=payload.get("_nativeFootScaleForSampling", 1.),
        floor_y=0., cyclic=True, height_episodes=None,
        region_observations={"regions": []},
    )


@pytest.fixture
def payload():
    from test_continuous_contact_transition import _fixture_rig
    return _fixture_rig()


def controls_for(chart):
    return np.r_[chart.initial.ravel(), chart.tail]


def test_full_body_identity_preserves_owner_branches_tail_and_socket_map(payload):
    p = owner_from_payload(payload)
    value = np.zeros(p.pose_size+2*len(p.anchor_groups))
    pose = value[:p.pose_size].reshape(p.count, p.width)
    pose[:, 3:6] = [3.2, .03, -.02]  # nonprincipal retained owner branch
    value[p.pose_size:] = .001
    chart = FullBodyWorldCoordinates(p, value)
    expanded = chart.expand(controls_for(chart))
    np.testing.assert_array_equal(expanded, value)
    np.testing.assert_array_equal(p.pose_coordinates(expanded), p.pose_coordinates(value))
    for mode in (False, True):
        np.testing.assert_array_equal(
            p.rig.decode(p.pose_coordinates(expanded), project_socket=mode),
            p.rig.decode(p.pose_coordinates(value), project_socket=mode))
    controls = controls_for(chart)
    controls[:p.pose_size].reshape(p.count, p.width)[:, chart.columns[p.joints[0]]] = 1e-7
    changed = chart.expand(controls)
    assert np.max(abs(changed-value)) < 1e-5
    np.testing.assert_array_equal(changed[p.pose_size:], value[p.pose_size:])
    with pytest.raises(ValueError, match="finite"):
        chart.expand(np.full_like(controls, np.nan))


def check_compensation_and_directions(payload):
    p = owner_from_payload(payload)
    value = np.zeros(p.pose_size+2*len(p.anchor_groups))
    chart = FullBodyWorldCoordinates(p, value)
    original = p.pose_coordinates(value)
    np.testing.assert_array_equal(chart.expand(controls_for(chart)), value)
    controls = controls_for(chart)
    samples = controls[:p.pose_size].reshape(p.count, p.width)
    root_increment = np.zeros((p.count, 3))
    root_increment[:, 1] = .003*np.sin(2*np.pi*np.arange(p.count)/p.count)
    samples[:, chart.columns[p.rig.root]] = root_increment
    q = p.pose_coordinates(chart.expand(controls))
    expected_root = Rotation.from_rotvec(root_increment).as_matrix() @ chart.world[p.rig.root]
    errors = {}
    for projected in (False, True):
        before = p.rig.global_rotations(original, project_socket=projected)
        after = p.rig.global_rotations(q, project_socket=projected)
        np.testing.assert_allclose(after[p.rig.root], expected_root, atol=2e-14)
        # All active non-root frames, not merely upper-body bone directions.
        error = max(float(np.max(abs(after[j]-before[j])))
                    for j in p.joints if j != p.rig.root)
        assert error < 2e-13
        errors["socket" if projected else "raw"] = error
        for joint in p.rig.fixed:
            np.testing.assert_allclose(after[joint], after[p.rig.parents[joint]], atol=2e-14)

    joints = [p.rig.names.index(side+"_"+part)
              for side in ("left", "right") for part in ("elbow", "knee", "foot")]
    keys = [0, p.count//2]
    epsilon = 1e-6
    ranks = {}
    limb_ranks = {}

    def mapped_directions(x, mode):
        raw = p.pose_coordinates(chart.expand(x))
        if mode == "raw":
            points = p.rig.decode(raw, project_socket=False)
        elif mode == "socket":
            points = p.rig.decode(raw)
        else:
            retracted = p.retract_contacts(raw, p.contact_tracks(chart.expand(x)))
            from exercise_motion_pkg.contact_interpolation import refresh_contact_foot_tracks
            from exercise_motion_pkg.support_geometry import _native_side_axes_for_coordinates
            tracks = refresh_contact_foot_tracks(
                p.rig, p.rig.decode(retracted), p.contact_tracks(chart.expand(x)),
                side_axes=_native_side_axes_for_coordinates(p.rig, retracted, {}))
            compiled = {**payload, "coordinates": retracted, "contactFootTracks": tracks}
            cursors = np.r_[np.arange(p.count, dtype=float), np.asarray(keys)+.5]
            points, _, reach = _sample_playback_domain(compiled, cursors, cyclic=True)
            assert np.min(reach) > 0., "Jacobian probe outside contact domain"
            # Existing sampler owns socket projection even at exported keys.
            sampled_q = sample_rig_pose_coordinates(compiled, cursors, wrap=True)
            assert np.isfinite(decode_rig(compiled, sampled_q)).all()
        edges = np.stack([points[:, j]-points[:, p.rig.parents[j]] for j in joints], axis=1)
        return (edges/np.linalg.norm(edges, axis=-1, keepdims=True)).ravel()

    for mode in ("raw", "socket", "contact"):
        columns = []
        for key in keys:
            for joint in joints:
                for axis in range(3):
                    plus, minus = controls_for(chart), controls_for(chart)
                    index = key*p.width+chart.columns[joint].start+axis
                    plus[index] += epsilon
                    minus[index] -= epsilon
                    columns.append((mapped_directions(plus, mode)-mapped_directions(minus, mode))
                                   / (2*epsilon))
        jacobian = np.stack(columns, axis=1)
        singular = np.linalg.svd(jacobian, compute_uv=False)
        ranks[mode] = int(np.count_nonzero(singular > 1e-5))
        # Two independent directional DOFs per edge per key before contact.
        if mode != "contact":
            assert ranks[mode] == 2*len(joints)*len(keys)
        # Each limb has time-local direction control after the true contact map.
        for k in range(len(keys)):
            for j in range(len(joints)):
                block = jacobian[:, (k*len(joints)+j)*3:(k*len(joints)+j+1)*3]
                assert np.linalg.norm(block) > .01, (mode, k, joints[j])
        if mode == "contact":
            limb_ranks = {
                f"{key}:{p.rig.names[joint]}": int(np.linalg.matrix_rank(
                    jacobian[:, (k*len(joints)+j)*3:(k*len(joints)+j+1)*3], tol=1e-5))
                for k, key in enumerate(keys) for j, joint in enumerate(joints)}
            # Contact can remove incoming directions, but cannot collapse the
            # two separately controlled source keys into a constant correction.
            assert ranks[mode] == sum(limb_ranks.values())
    return {"worldFrameMaximumError": errors, "directionJacobianRank": ranks,
            "contactLimbRanks": limb_ranks,
            "directionJacobianColumns": len(columns), "sourceKeys": p.count}


def test_full_body_compensation_and_mapped_temporal_controllability(payload):
    check_compensation_and_directions(payload)


def test_full_body_invalid_reach_is_inadmissible(payload):
    p = owner_from_payload(payload)
    chart = FullBodyWorldCoordinates(p, np.zeros(p.pose_size+2*len(p.anchor_groups)))
    controls = controls_for(chart)
    controls[:p.pose_size].reshape(p.count, p.width)[:, 1] += 2.
    raw = p.pose_coordinates(chart.expand(controls))
    q = p.retract_contacts(raw, p.contact_tracks(chart.expand(controls)))
    compiled = {**payload, "coordinates": q}
    _, _, reach = _sample_playback_domain(compiled, np.array([.25, .5]), cyclic=True)
    assert np.all(reach < 0.)
    assert np.isfinite(reach).all()


def test_full_body_contact_retraction_matches_existing_material_solver(payload):
    from exercise_motion_pkg.contact_interpolation import sample_contact_foot_tracks
    p = owner_from_payload(payload)
    chart = FullBodyWorldCoordinates(p, np.zeros(p.pose_size+2*len(p.anchor_groups)))
    raw = p.pose_coordinates(chart.expand(controls_for(chart)))
    tracks = p.contact_tracks(chart.expand(controls_for(chart)))
    compiled = {**payload, "coordinates": raw, "contactFootTracks": tracks}
    expected = sample_contact_foot_tracks(
        compiled, np.arange(p.count, dtype=float), p.rig.decode(raw),
        wrap=True, preserve_keys=False, native_foot_geometry=p.geometry,
        foot_scale=p.scale)
    retracted = p.rig.decode(p.retract_contacts(raw, tracks))
    np.testing.assert_allclose(retracted, expected, atol=2e-12, rtol=0.)
