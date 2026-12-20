import numpy as np
import pytest

from exercise_motion_pkg.coupled_symmetric_basis import CoupledSmoothBasis
from exercise_motion_pkg.controlled_motion import FixedRig
from exercise_motion_pkg.smpl_joint_names import SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS
from exercise_motion_pkg.rig_playback import canonical_pose_margins


def _symmetric_rig(frame_count=24):
    names = list(SMPL_JOINT_NAMES)
    parents = list(SMPL_JOINT_PARENTS)
    rel = {
        'pelvis': [0.0, 0.9, 0.0],
        'left_hip': [-0.08, -0.08, 0.0], 'right_hip': [+0.08, -0.08, 0.0],
        'spine1': [0.0, 0.12, 0.0], 'spine2': [0.0, 0.14, 0.0], 'spine3': [0.0, 0.06, 0.0],
        'neck': [0.0, 0.16, 0.0], 'head': [0.0, 0.14, 0.0],
        'left_collar': [-0.06, 0.10, 0.0], 'right_collar': [+0.06, 0.10, 0.0],
        'left_shoulder': [-0.14, 0.02, 0.0], 'right_shoulder': [+0.14, 0.02, 0.0],
        'left_elbow': [-0.26, -0.04, 0.0], 'right_elbow': [+0.26, -0.04, 0.0],
        'left_wrist': [-0.24, -0.02, 0.0], 'right_wrist': [+0.24, -0.02, 0.0],
        'left_hand': [-0.08, 0.0, 0.0], 'right_hand': [+0.08, 0.0, 0.0],
        'left_knee': [0.0, -0.40, 0.0], 'right_knee': [0.0, -0.40, 0.0],
        'left_ankle': [0.0, -0.40, 0.0], 'right_ankle': [0.0, -0.40, 0.0],
        'left_foot': [0.0, -0.04, 0.14], 'right_foot': [0.0, -0.04, 0.14],
    }
    base = np.zeros((frame_count, len(names), 3), dtype=float)
    for i, (name, parent) in enumerate(zip(names, parents)):
        offset = np.asarray(rel[name], dtype=float)
        base[:, i] = offset if parent < 0 else base[:, parent] + offset
    t = np.linspace(0.0, 2.0 * np.pi, frame_count, endpoint=False)
    base[:, 0, 1] += 0.1 * np.sin(t)
    base[:, names.index('left_knee'), 2] += 0.03 * np.cos(t)
    base[:, names.index('right_knee'), 2] += 0.05 * np.cos(t)
    base[:, names.index('left_elbow'), 1] += 0.04 * np.sin(t)
    return FixedRig(base, names)


def test_coupled_smooth_basis_enforces_exact_symmetry_and_cyclic_periodicity():
    rig = _symmetric_rig(24)
    basis = CoupledSmoothBasis(
        rig, rig.initial, cyclic=True,
        execution={'legs': 'mirrored', 'torso': 'sagittal'},
        mirror_arms=True, harmonics=4,
    )
    assert basis.sagittal_torso is True
    assert basis.mirrored_legs is True
    assert basis.mirrored_arms is True
    q = basis.decode(basis.base_coeffs)
    pts = rig.decode(q)
    margins = canonical_pose_margins(
        pts, rig.names, {'legs': 'mirrored', 'torso': 'sagittal', 'arms': 'mirrored'}
    )
    assert float(np.min(margins)) >= 0.00049
    # Exact cyclic periodicity at wrap boundary 0 == N.
    q_ends = basis.decode(basis.base_coeffs, cursors=np.array([0.0, 24.0]))
    np.testing.assert_allclose(q_ends[0], q_ends[1], atol=1e-12)


def test_coupled_smooth_basis_preserves_asymmetric_exercises():
    rig = _symmetric_rig(24)
    basis = CoupledSmoothBasis(
        rig, rig.initial, cyclic=False, execution={}, mirror_arms=False, harmonics=3,
    )
    assert basis.sagittal_torso is False
    assert basis.mirrored_legs is False
    assert basis.mirrored_arms is False
    assert basis.spatial_count == rig.width


def test_material_axes_preserves_stationary_local_binding_across_cyclic_wrap():
    """Full-cycle stationary bindings [0, N-1] must hold on wrap cursors [N-1, N)."""
    from exercise_motion_pkg.native_material_frames import material_axes

    rig = _symmetric_rig(12)
    n = len(rig.initial)
    ref_coords = rig.initial.copy()
    # Deliberately give raw referenceBoneSides a tilted roll so any wrap-seam
    # dropout back to raw referenceBoneSides produces a clear discontinuity.
    tilted_left = np.tile(np.array([0.85, 0.52, 0.0]), (n, 1))
    tilted_right = np.tile(np.array([-0.85, 0.52, 0.0]), (n, 1))
    rig_dict = {
        'jointNames': list(rig.names),
        'parents': list(rig.parents),
        'order': list(rig.order),
        'offsets': rig.offsets.tolist(),
        'rotationJointNames': [rig.names[j] for j in rig.active],
        'coordinates': ref_coords.tolist(),
        'interpolation': 'linear',
        'materialFrames': {
            'version': 1,
            'referenceCoordinates': ref_coords.tolist(),
            'referenceBoneSides': {
                'left_ankle->left_foot': tilted_left.tolist(),
                'right_ankle->right_foot': tilted_right.tolist(),
            },
            'stationaryLocalBindings': {
                'left_ankle->left_foot': [{
                    'startFrame': 0, 'endFrame': n - 1, 'anchorId': 'l0',
                    'activeFrames': list(range(n)), 'localSideAxis': [1.0, 0.0, 0.0],
                }],
                'right_ankle->right_foot': [{
                    'startFrame': 0, 'endFrame': n - 1, 'anchorId': 'r0',
                    'activeFrames': list(range(n)), 'localSideAxis': [-1.0, 0.0, 0.0],
                }],
            },
        },
    }
    cursors = np.arange(n * 4, dtype=float) / 4.0
    axes = material_axes(rig_dict, cursors, wrap=True)
    for side in ('left', 'right'):
        # All wrap subframes (n-1 + 0.25/0.5/0.75) must stay horizontal (y ~= 0)
        # with no jump back to the tilted raw referenceBoneSides (y ~= 0.52).
        assert np.max(np.abs(axes[side][-4:, 1])) < 1e-6


def test_coupled_smooth_basis_unwraps_two_pi_rotvec_discontinuities():
    """2*pi axis-angle flips must unwrap before Fourier projection."""
    from scipy.spatial.transform import Rotation

    rig = _symmetric_rig(24)
    q = rig.initial.copy()
    slot = rig.slots[rig.names.index('right_knee')]
    t = np.linspace(0.0, 2.0 * np.pi, len(q), endpoint=False)
    # Smooth rotation crossing pi rad so raw rotvecs jump by ~2*pi when negated/wrapped.
    angles_rad = np.pi - 0.15 + 0.30 * np.sin(t)
    q[:, slot:slot + 3] = np.column_stack((angles_rad, np.zeros_like(angles_rad), np.zeros_like(angles_rad)))
    # Inject 2*pi wraps where angle > pi (equivalent 3D rotation, ~2*pi jump in coordinates).
    wrap_mask = angles_rad > np.pi
    q[wrap_mask, slot] -= 2.0 * np.pi

    basis = CoupledSmoothBasis(rig, q, cyclic=True, execution={}, mirror_arms=False, harmonics=6)
    q_rec = basis.decode(basis.base_coeffs)
    R_orig = Rotation.from_rotvec(q[:, slot:slot + 3]).as_matrix()
    R_rec = Rotation.from_rotvec(q_rec[:, slot:slot + 3]).as_matrix()
    assert float(np.max(np.abs(R_orig - R_rec))) < 1e-3


def test_solve_coupled_forefoot_pivot_proposal_maintains_coherent_pivot_and_floor():
    from exercise_motion_pkg.coupled_symmetric_basis import solve_coupled_forefoot_pivot_proposal

    rig = _symmetric_rig(16)
    q0 = rig.initial.copy()
    pts0 = rig.decode(q0)
    payload = {
        'jointNames': list(rig.names),
        'frames': [
            {'joints': {n: pts0[i, j].tolist() for j, n in enumerate(rig.names)}}
            for i in range(len(pts0))
        ],
        'nativeFootGeometry': {
            'version': 1,
            'source': 'named_smpl_rest_heel_and_toe_vertices',
            'modelSha256': '98e65c74ad9b998783132f00880d1025a8d64b158e040e6ef13a557e5098bc42',
            'sides': {
                side: {
                    'ankleToFootJointLengthMeters': 0.145,
                    'heelFromAnkleLocalMeters': [-0.037, -0.02 if side == 'left' else 0.02, -0.057],
                    'toeFromAnkleLocalMeters': [0.181, 0.01 if side == 'left' else -0.01, 0.013],
                    'footProfile': {
                        'version': 4,
                        'widthMeters': 0.108,
                        'widthMethod': 'model_region_lateral_extent_v1',
                        'confidence': 'model-derived',
                    },
                }
                for side in ('left', 'right')
            },
        },
        'fixedRig': {
            'jointNames': list(rig.names),
            'coordinates': q0.tolist(),
            'boneSides': {},
        },
    }
    floor_y = float(np.min(pts0[:, [rig.names.index('left_foot'), rig.names.index('right_foot')], 1])) - 0.02
    q_opt, receipt = solve_coupled_forefoot_pivot_proposal(
        initial_coordinates=q0, rig=rig, payload=payload,
        floor_y=floor_y, source_joints=pts0, cyclic=True, harmonics=4, max_nfev=16,
    )
    assert q_opt.shape == q0.shape
    assert receipt['status'] == 'completed'
    assert receipt['sourceApproval'] is False
    for side in ('left', 'right'):
        assert receipt['bySide'][side]['minimumShoeClearanceMm'] >= 0.0
        assert receipt['bySide'][side]['forefootLateralSpanMm'] < 5.0
    assert receipt['allMarginsClear'] is True


def test_detect_forefoot_pivot_motion_distinguishes_heel_lift_from_flat_stance():
    from exercise_motion_pkg.coupled_symmetric_basis import detect_forefoot_pivot_motion

    rig = _symmetric_rig(16)
    pts_flat = rig.decode(rig.initial.copy())
    # Make legs strictly stationary near y=0 so flat stance has zero heel pitch/rise.
    names = list(rig.names)
    for side in ('left', 'right'):
        ai, fi = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
        pts_flat[:, ai, 1] = 0.08
        pts_flat[:, fi, 1] = 0.02
        pts_flat[:, ai, 2] = 0.0
        pts_flat[:, fi, 2] = 0.14
    flat_res = detect_forefoot_pivot_motion(pts_flat, names, floor_y=0.0)
    assert flat_res['detected'] is False

    # Raise ankle by 40 mm in mid-cycle while forefoot stays near floor (calf raise kinematics).
    pts_lift = pts_flat.copy()
    t = np.sin(np.linspace(0.0, np.pi, len(pts_lift))) ** 2
    for side in ('left', 'right'):
        ai = names.index(f'{side}_ankle')
        pts_lift[:, ai, 1] = 0.08 + 0.04 * t
    lift_res = detect_forefoot_pivot_motion(pts_lift, names, floor_y=0.0)
    assert lift_res['detected'] is True
    assert set(lift_res['sides']) == {'left', 'right'}


def test_observed_forefoot_seed_uses_returning_image_rays_without_heel_rows():
    from exercise_motion_pkg.controlled_motion import _observed_forefoot_ray_cycle_sides

    count = 24
    names = ['left_ankle', 'right_ankle']
    payload = {
        'frames': [{} for _ in range(count)],
        'loop': {'enabled': True},
        'sourceCyclePreflight': [{
            'selection': {'startFrame': 0, 'stopFrameExclusive': count},
            'sourcePhase': {'required': True, 'passed': True},
        }],
    }
    rays = []
    for side_index, side in enumerate(('left', 'right')):
        sign = 1 if side == 'left' else -1
        for frame, angle in enumerate(sign * .4 * np.sin(np.linspace(0, np.pi, count)) ** 2):
            rays.append({'sourceSide': side, 'ankleJointIndex': side_index, 'leftFrame': frame,
                         'rightFrame': frame, 'alpha': 0., 'targetRay': [np.cos(angle), np.sin(angle)]})
    constraint = {'available': True, 'sourceFootRayObservations': rays}
    stationary = {'mode': 'stationary', 'regionRole': 'forefoot'}
    tracks = {'version': 2, 'left': {'episodes': [stationary]}, 'right': {'episodes': [stationary]}}

    assert _observed_forefoot_ray_cycle_sides(payload, constraint, tracks, names, count) == ['left', 'right']
    assert _observed_forefoot_ray_cycle_sides(payload, {**constraint, 'sourceFootRayObservations': rays[1:]},
                                             tracks, names, count) == ['right']
    tracks['right'] = {'episodes': [{**stationary, 'regionRole': 'full_sole'}]}
    assert _observed_forefoot_ray_cycle_sides(payload, constraint, tracks, names, count) == ['left']
    assert _observed_forefoot_ray_cycle_sides({**payload, 'sourceCyclePreflight': []}, constraint,
                                             tracks, names, count) == []
    payload['sourceFootSupportEvidence'] = {'sourcePoseDistalAnklePolicyVersion': 1,
                                            'feet': {'right': {'returningAnkleLiftSampleRange': [3, 20]}}}
    for row in rays:
        row['state'] = 'toe_only'
    tracks['right']['episodes'].append({'mode': 'verticalOnly', 'regionRole': 'forefoot'})
    assert _observed_forefoot_ray_cycle_sides(payload, constraint, tracks, names, count) == ['left', 'right']


def test_coupled_ray_evidence_uses_actual_exposure_pose_and_final_heading_gate(monkeypatch):
    from types import SimpleNamespace

    from exercise_motion_pkg import coupled_trajectory_initialization as coupled
    from exercise_motion_pkg import native_foot_observations as native

    angles = np.deg2rad([4., 7., 13., 19.])
    ankle = np.zeros((4, 3))
    toe = np.column_stack((np.cos(angles), np.sin(angles), np.zeros(4)))
    positions = np.zeros((4, 2, 3))
    axes = {'left': np.zeros((4, 3))}
    samples = np.array([0., .5, 1., 1.5])
    observation_rows = [dict(leftFrame=int(cursor), rightFrame=int(np.ceil(cursor)), alpha=cursor % 1.,
                             sourceSide='left', ankleJointIndex=0, footJointIndex=1,
                             targetRay=[1., 0.], headingOffsetRadians=0.) for cursor in samples]
    sampling_payload = {'contactFootTracks': 'verified'}

    def sample_bound(payload, cursors, *, cyclic):
        assert payload is sampling_payload and cyclic
        np.testing.assert_array_equal(cursors, samples)
        return positions, axes, np.ones(4)

    def markers(points, names, supplied_axes, rows, geometry):
        assert points is positions and supplied_axes is axes and rows is observation_rows
        return {'ankle': ankle, 'toe': toe, 'heel': ankle}

    monkeypatch.setattr(coupled, '_sample_playback_domain', sample_bound)
    monkeypatch.setattr(native, 'foot_markers_from_pose', markers)
    owner = SimpleNamespace(foot_rays={'projection': np.eye(2, 3), 'observations': observation_rows},
                            rig=SimpleNamespace(names=['left_ankle', 'left_foot']),
                            cyclic=True, geometry={})
    report, reach, cursors = coupled.ProductionTrajectory.foot_ray_evidence(owner, sampling_payload, positions)
    assert report['bySide']['left']['absoluteAngularResidualP95Degrees'] == pytest.approx(18.1)
    assert report['headingToleranceDegrees'] == 15.
    assert report['passed'] is False
    np.testing.assert_array_equal(reach, np.ones(4))
    np.testing.assert_array_equal(cursors, samples)


def test_solve_coupled_forefoot_pivot_proposal_accepts_native_foot_tracks_shape():
    from exercise_motion_pkg.contact_interpolation import build_native_foot_contact_tracks
    from exercise_motion_pkg.coupled_symmetric_basis import solve_coupled_forefoot_pivot_proposal

    rig = _symmetric_rig(12)
    q0 = rig.initial.copy()
    pts0 = rig.decode(q0)
    floor_y = float(np.min(pts0[:, [rig.names.index('left_foot'), rig.names.index('right_foot')], 1])) - 0.025
    geom_sides = {
        side: {
            'ankleToFootJointLengthMeters': 0.145,
            'heelFromAnkleLocalMeters': [-0.037, -0.02 if side == 'left' else 0.02, -0.057],
            'toeFromAnkleLocalMeters': [0.181, 0.01 if side == 'left' else -0.01, 0.013],
            'footProfile': {
                'version': 4,
                'widthMeters': 0.108,
                'widthMethod': 'model_region_lateral_extent_v1',
                'confidence': 'model-derived',
            },
        }
        for side in ('left', 'right')
    }
    geom = {
        'version': 1,
        'source': 'named_smpl_rest_heel_and_toe_vertices',
        'modelSha256': '98e65c74ad9b998783132f00880d1025a8d64b158e040e6ef13a557e5098bc42',
        'sides': geom_sides,
    }
    pinned = np.zeros((len(pts0), len(rig.names)), dtype=bool)
    for side in ('left', 'right'):
        pinned[:, rig.names.index(f'{side}_foot')] = True
    side_axes = {
        side: np.broadcast_to(np.array([-1., 0., 0.]), (len(pts0), 3)).copy()
        for side in ('left', 'right')
    }
    evidence = {
        'contacts': [
            {
                'jointName': f'{side}_foot',
                'startFrame': 0,
                'endFrame': len(pts0) - 1,
                'regionRole': 'forefoot',
                'mode': 'stationary',
            }
            for side in ('left', 'right')
        ],
    }
    tracks, _ = build_native_foot_contact_tracks(
        {'jointNames': list(rig.names)}, pts0, pinned, side_axes, evidence, geom, floor=floor_y, cyclic=True,
    )
    payload = {
        'jointNames': list(rig.names),
        'frames': [
            {'joints': {n: pts0[i, j].tolist() for j, n in enumerate(rig.names)}}
            for i in range(len(pts0))
        ],
        'nativeFootGeometry': geom,
        'fixedRig': {
            'jointNames': list(rig.names),
            'coordinates': q0.tolist(),
            'boneSides': {},
            'contactFootTracks': tracks,
        },
    }
    q_opt, receipt = solve_coupled_forefoot_pivot_proposal(
        initial_coordinates=q0,
        rig=rig,
        payload=payload,
        floor_y=floor_y,
        source_joints=pts0,
        cyclic=True,
        harmonics=4,
        max_nfev=4,
        native_foot_tracks=tracks,
        source_approval=True,
    )
    assert receipt['status'] == 'completed'
    assert receipt['sourceApproval'] is True
    assert q_opt.shape == q0.shape


def test_coupled_smooth_basis_allows_mirrored_legs_with_asymmetric_collars():
    rig = _symmetric_rig(16)
    offsets = np.asarray(rig.offsets, dtype=float).copy()
    l_col = rig.names.index('left_collar')
    r_col = rig.names.index('right_collar')
    offsets[l_col] = [-0.08, 0.10, 0.06]
    offsets[r_col] = [0.05, 0.09, 0.08]
    rig.offsets = offsets
    basis = CoupledSmoothBasis(
        rig, rig.initial, cyclic=True,
        execution={'legs': 'mirrored'}, mirror_arms=False, harmonics=4,
    )
    assert basis.mirrored_legs is True
    assert basis.mirrored_arms is False


def test_material_axes_stationary_binding_exit_keeps_calibrated_frame():
    """Fractional cursors leaving a stationary episode must not drop to raw axes."""
    from exercise_motion_pkg.native_material_frames import material_axes

    rig = _symmetric_rig(12)
    n = len(rig.initial)
    reference = rig.initial.copy()
    tilted = np.tile(np.array([0.85, 0.52, 0.0]), (n, 1))
    rig_dict = {
        'jointNames': list(rig.names),
        'parents': list(rig.parents),
        'order': list(rig.order),
        'offsets': rig.offsets.tolist(),
        'rotationJointNames': [rig.names[j] for j in rig.active],
        'coordinates': reference.tolist(),
        'interpolation': 'linear',
        'materialFrames': {
            'version': 1,
            'referenceCoordinates': reference.tolist(),
            'referenceBoneSides': {
                'left_ankle->left_foot': tilted.tolist(),
                'right_ankle->right_foot': (-tilted).tolist(),
            },
            'stationaryLocalBindings': {
                'left_ankle->left_foot': [{
                    'startFrame': 3, 'endFrame': 6, 'anchorId': 'l0',
                    'activeFrames': [3, 4, 5, 6], 'localSideAxis': [1.0, 0.0, 0.0],
                }],
                'right_ankle->right_foot': [{
                    'startFrame': 3, 'endFrame': 6, 'anchorId': 'r0',
                    'activeFrames': [3, 4, 5, 6], 'localSideAxis': [-1.0, 0.0, 0.0],
                }],
            },
        },
    }
    cursors = np.array([6.0, 6.001, 6.25, 6.5, 7.0])
    axes = material_axes(rig_dict, cursors, wrap=False)['left']
    assert abs(axes[0, 1]) < 1e-6
    # Before the fix the first fractional cursor jumped immediately toward the
    # raw tilted y=0.52 axis; it must stay continuous with the bound endpoint.
    assert abs(axes[1, 1]) < 0.02
    assert abs(axes[2, 1]) < 0.2


def test_ground_deadline_does_not_start_upper_polish(monkeypatch):
    from exercise_motion_pkg import coupled_symmetric_basis as smooth
    from exercise_motion_pkg.controlled_motion import _sampling_payload

    rig = _symmetric_rig(16)
    now = [0.]
    monkeypatch.setattr(smooth, 'monotonic', lambda: now[0])

    def expire(*args, **kwargs):
        now[0] = 1.
        raise TimeoutError

    monkeypatch.setattr(smooth, 'least_squares_pooled_fd', expire)
    monkeypatch.setattr(smooth, 'least_squares',
                        lambda *a, **k: pytest.fail('upper polish started after deadline'))
    proposal, report = smooth.solve_coupled_ground_smooth_proposal(
        initial_coordinates=rig.initial, rig=rig, payload={}, cyclic=True,
        floor_y=None, inferred_anchor_authorities=[], native_foot_tracks=None,
        source_projection_constraint={}, trajectory_fit_target=None, trajectory_fit_limit=None,
        gate_articulation_reference=None, support_articulation_reference=None,
        production_sampling_rig=lambda q: _sampling_payload(rig, q),
        hold_weights=np.ones(15), settling_limit=1e-6, deadline=1., harmonics=3)
    assert np.isfinite(proposal).all()
    assert report['status'] == 'deadline'
    assert not report['allMarginsClear']
