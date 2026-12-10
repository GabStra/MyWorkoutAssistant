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
