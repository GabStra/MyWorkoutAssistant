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
