import json
from pathlib import Path

import numpy as np
import pytest
from scipy.sparse import csr_matrix

from exercise_motion_pkg.controlled_motion import FixedRig
from exercise_motion_pkg.coupled_support_objective import (
    CoupledSupportObjective, coupled_pose_component_blocks,
)
from exercise_motion_pkg.coupled_support_state import (
    CoupledSupportState, native_torso_support_coordinate_dependencies,
)
from exercise_motion_pkg.rig_playback import _native_sampling_rig, sample_rig
from exercise_motion_pkg.support_geometry import audit_inferred_support_source, inferred_support_fit_contract


def test_coupled_state_keeps_inferred_material_positions_with_pose_and_timing(monkeypatch):
    import exercise_motion_pkg.coupled_support_state as state_module

    contract = {'fitFrameCount': 3, 'requirement': ['back'],
                'surfaceHalfExtentBoundsMeters': {'exclusiveMinimum': .01, 'inclusiveMaximum': 2.},
                'activationBounds': [0., 1.]}
    monkeypatch.setattr(state_module, 'inferred_support_fit_contract',
                        lambda *_args, **_kwargs: contract)
    anchor = {'side': 'left', 'anchorId': 'reviewed-stance', 'worldXyzObserved': False,
              'targetWorld': [1., 0., 2.], 'surfaceNormal': [0., 1., 0.]}
    layout = CoupledSupportState({}, source_audit={}, fit_contract=contract,
                                 coordinate_width=3, material_anchors=[anchor],
                                 material_anchor_limit=.12)
    surface = {'center': [0., 0., 0.], 'normal': [0., 1., 0.],
               'axisU': [1., 0., 0.], 'halfExtents': [.2, .3]}
    state = layout.pack(np.zeros((3, 3)), surface, [.2, .4, .6])
    state[layout.timing_end:] = [.03, -.04]
    _, _, weights = layout.unpack(state)
    np.testing.assert_array_equal(weights, [.2, .4, .6])
    target = np.asarray(layout.material_targets(state)[0]['targetWorld'])
    assert target[1] == 0.
    assert np.linalg.norm(target - anchor['targetWorld']) == pytest.approx(.05)
    exposed = layout.material_anchors
    exposed[0]['targetWorld'][0] = 100.
    exposed[0]['worldXyzObserved'] = True
    np.testing.assert_array_equal(layout.material_targets(state)[0]['targetWorld'], target)
    assert layout.material_anchors[0]['worldXyzObserved'] is False
    retained = layout.replace_coordinates(state, np.ones((3, 3)))
    np.testing.assert_array_equal(retained[layout.timing_start:], state[layout.timing_start:])
    invalid = state.copy(); invalid[-1] = .121
    with pytest.raises(ValueError, match='bounds'):
        layout.material_targets(invalid)
    with pytest.raises(ValueError, match='authority'):
        CoupledSupportState({}, source_audit={}, fit_contract=contract, coordinate_width=3,
                            material_anchors=[{**anchor, 'worldXyzObserved': True}],
                            material_anchor_limit=.12)


def test_inferred_scene_rotation_keeps_pose_surface_and_material_coupled(monkeypatch):
    import exercise_motion_pkg.coupled_support_state as state_module
    from scipy.spatial.transform import Rotation

    contract = {'fitFrameCount': 3, 'requirement': ['back'],
                'surfaceHalfExtentBoundsMeters': {'exclusiveMinimum': .01, 'inclusiveMaximum': 2.},
                'activationBounds': [0., 1.]}
    monkeypatch.setattr(state_module, 'inferred_support_fit_contract',
                        lambda *_args, **_kwargs: contract)
    anchors = [{'side': side, 'anchorId': side, 'worldXyzObserved': False,
                'targetWorld': [x, 0., 0.], 'surfaceNormal': [0., 1., 0.]}
               for side, x in (('left', -.2), ('right', .2))]
    layout = CoupledSupportState({}, source_audit={}, fit_contract=contract,
                                 coordinate_width=6, material_anchors=anchors,
                                 material_anchor_limit=.12)
    surface = {'center': [0., .3, -.4], 'normal': [0., 1., 0.],
               'axisU': [1., 0., 0.], 'halfExtents': [.2, .3]}
    coordinates = np.zeros((3, 6)); coordinates[:, 0] = .1
    state = layout.pack(coordinates, surface, [.2, .4, .6])
    rig = type('Rig', (), {'root': 0, 'slots': {0: 3}})()
    angle = .05
    transformed = layout.rotate_inferred_scene(state, rig, angle)
    pose, moved_surface, timing = layout.unpack(transformed)
    rotation = Rotation.from_rotvec([0., angle, 0.])
    np.testing.assert_allclose(pose[:, :3], rotation.apply(coordinates[:, :3]), atol=1e-12)
    np.testing.assert_allclose(moved_surface['center'], rotation.apply(surface['center']), atol=1e-12)
    np.testing.assert_allclose([item['targetWorld'] for item in layout.material_targets(transformed)],
                               rotation.apply([item['targetWorld'] for item in anchors]), atol=1e-12)
    np.testing.assert_array_equal(timing, [.2, .4, .6])
    np.testing.assert_array_equal(layout.material_targets(state)[0]['targetWorld'], anchors[0]['targetWorld'])


def test_material_state_jacobian_includes_pose_and_playback_dependence(monkeypatch):
    class Layout:
        pose_size, timing_start, timing_end, size = 1, 1, 2, 3
        contract = {'cycleFrameRange': [0, 0]}
        source_torso_binding = {}
        material_anchors = [{}]

        def _validate(self, value):
            return np.asarray(value, dtype=float)

        def bounds(self):
            return np.array([-np.inf, 0., -.12]), np.array([np.inf, 1., .12])

        def support_jacobian(self, _state, *, columns, **_kwargs):
            return csr_matrix((1, len(columns)))

        def dense_support_jacobian(self, _state, *, columns, **_kwargs):
            return csr_matrix((2, len(columns)))

    binding = {'anchor': 0.}
    def bind(state):
        binding['anchor'] = state[-1]
    def support(_self, state, **_kwargs):
        bind(state)
        return np.array([state[0] + binding['anchor'], 0., 0.])
    monkeypatch.setattr(CoupledSupportObjective, 'support_rows', support)
    objective = CoupledSupportObjective(
        layout=Layout(), initial_state=np.array([0., 1., .02]),
        pose_basis=np.ones((1, 1)), anchor_frame=0, payload={}, source_audit={}, rig=None,
        pose_residual=lambda q: q + binding['anchor'],
        pose_jacobian=lambda q: csr_matrix([[1.]]),
        playback_sampler=lambda *_args, **_kwargs: None, cursors=np.array([0.]),
        cyclic=False, support_weight=2., bind_state=bind)
    value = objective.initial.copy()
    objective.residual(value)
    jacobian = objective.jacobian(value).toarray()
    np.testing.assert_allclose(jacobian[:, -1], [1., 2., 0., 0.], atol=1e-8)
    assert binding['anchor'] == value[-1]


def test_scipy_jacobian_callback_follows_an_accepted_residual_before_timeout():
    from exercise_motion_pkg.controlled_motion import solve_trajectory

    residual_calls, jacobian_calls = [], []

    def residual(values):
        residual_calls.append(values.copy())
        return values - np.asarray([1., 2.])

    def jacobian(values):
        jacobian_calls.append(values.copy())
        if len(jacobian_calls) == 2:
            raise TimeoutError('interrupt after accepted step')
        return csr_matrix(np.eye(2))

    with pytest.raises(TimeoutError):
        solve_trajectory(residual, np.asarray([.1, .1]), csr_matrix(np.eye(2, dtype=bool)), 5,
                         local_jacobian=jacobian)
    assert len(jacobian_calls) == 2
    assert np.array_equal(jacobian_calls[-1], residual_calls[-1])
    target = np.asarray([1., 2.])
    assert np.linalg.norm(jacobian_calls[-1] - target) < np.linalg.norm(jacobian_calls[0] - target)


def test_real_hip_coupled_objective_matches_directional_derivatives():
    root = Path(__file__).parents[1] / '.scratch/hip-complete-cycle'
    receipt = root / 'normal-selector/barbell-hip-thrust-001-5s8sapgu-lk/fit-0e7dda-f19b4821f44a-997ea0.json'
    diagnostic_path = root / 'inferred-bench-sensitivity/candidate-native-probe.json'
    if not receipt.is_file() or not diagnostic_path.is_file():
        pytest.skip('retained hip input and diagnostic sampler are unavailable')
    payload = json.loads(receipt.read_text(encoding='utf-8'))['payload']
    diagnostic = json.loads(diagnostic_path.read_text(encoding='utf-8'))
    names = payload['jointNames']
    points = np.asarray([[frame['joints'][name] for name in names] for frame in payload['frames']])
    mapping = payload['sourcePoseCameraReference']['sourceTimelineMapping']
    audit = audit_inferred_support_source(
        payload, points, names, exercise_motion_contract=payload['exerciseMotionContract'],
        source_foot_support_evidence=payload['sourceFootSupportEvidence'],
        source_pose=payload['sourcePoseReference'], selected_video_path=mapping['selectedSegmentPath'])
    contract = inferred_support_fit_contract(
        payload, source_audit=audit, requirement=('upper_back', 'center', 'bench'))
    rig = FixedRig(points, names)
    blocks = coupled_pose_component_blocks(rig, prioritize_feet=True)
    assert {'left_ankle', 'right_ankle', 'left_foot', 'right_foot', 'neck'} <= set(blocks[0][0])
    assert set(range(rig.width)) == {component for _, components in blocks for component in components}
    root_components = set(range(3)) | set(range(rig.slots[rig.root], rig.slots[rig.root] + 3))
    for joint_names, components in blocks:
        assert root_components <= set(components)
        if any(name.startswith('left_') for name in joint_names):
            for name in joint_names:
                if (name.startswith('left_')
                        and ('right_' + name[5:]) in {rig.names[j] for j in rig.active}):
                    assert 'right_' + name[5:] in joint_names
    layout = CoupledSupportState(payload, source_audit=audit, fit_contract=contract,
                                 coordinate_width=rig.width)
    sampling = _native_sampling_rig(diagnostic)
    coordinates = np.asarray(sampling['coordinates'], dtype=float)
    np.testing.assert_allclose(sampling['offsets'], rig.offsets)
    surface = {'center': [.2, .4, -.1], 'normal': [0., 1., 0.],
               'axisU': [1., 0., 0.], 'halfExtents': [.35, .2]}
    weights = np.full(len(points), .2)
    weights[28] = 1.
    initial = layout.pack(coordinates, surface, weights)
    basis = np.zeros((layout.pose_size, 5))
    basis[28 * rig.width, 0] = 1.
    support_mask = native_torso_support_coordinate_dependencies(rig)
    for index, name in enumerate(('left_ankle', 'right_foot', 'left_wrist', 'right_hand'), 1):
        column = 28 * rig.width + rig.slots[names.index(name)]
        basis[column, index] = 1.
        assert not support_mask[column]

    def sampler(q, positions, *, wrap):
        return sample_rig({**sampling, 'coordinates': q}, positions, wrap=wrap)

    objective = CoupledSupportObjective(
        layout=layout, initial_state=initial, pose_basis=basis, anchor_frame=28,
        payload=payload, source_audit=audit, rig=rig,
        pose_residual=lambda q: q[:1],
        pose_jacobian=lambda q: csr_matrix(([1.], ([0], [0])), shape=(1, layout.pose_size)),
        playback_sampler=sampler, cursors=np.arange(len(points) * 4, dtype=float) / 4.,
        cyclic=True, support_weight=10., pose_support_mask=support_mask,
        activation_preference_meters=.002)
    objective.residual(objective.initial)
    jacobian = objective.jacobian(objective.initial).toarray()
    np.testing.assert_array_equal(objective.last_jacobian_state, initial)
    assert objective.last_jacobian_cost is not None
    assert jacobian.shape == (len(objective.residual(objective.initial)), objective.size)
    assert objective.anchor_column not in objective.latent_columns
    assert objective.state(objective.initial)[objective.anchor_column] == 1.
    timing = objective.pose_columns + np.flatnonzero(
        objective.latent_columns == layout.timing_start + 27)[0]
    for column in (0, 1, 2, 3, 4, objective.pose_columns + 1, timing):
        plus, minus = objective.initial.copy(), objective.initial.copy()
        plus[column] += 2e-5
        minus[column] -= 2e-5
        measured = (objective.residual(plus) - objective.residual(minus)) / 4e-5
        np.testing.assert_allclose(jacobian[:, column], measured, atol=2e-4, rtol=3e-2)
    # Exercise the real SciPy callback signature with the just-measured
    # Jacobian; one evaluation checks the integration without another probe sweep.
    objective.jacobian = lambda variables: csr_matrix(jacobian)
    solved, solved_state = objective.solve(1)
    assert solved.nfev == 1
    assert solved_state[objective.anchor_column] == 1.
