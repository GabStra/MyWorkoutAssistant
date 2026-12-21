import copy

import numpy as np
import pytest

from exercise_motion_pkg.coupled_feasibility import (
    coupled_feasibility_preserved, coupled_minimax_step, coupled_restoration_backtrack,
    coupled_temporal_margins,
    coupled_restoration_iteration,
    coupled_source_target_directions,
    coupled_source_support_direction,
    coupled_inferred_timing_margins,
    coupled_source_foot_margins,
    coupled_support_chain_direction,
    coupled_key_material_corrections,
    coupled_knee_excursion_margins,
    coupled_source_support_margins,
    inferred_scene_rotation_contacts_allowed,
    coupled_surface_restoration,
)


def _snapshot():
    support = [{'frameIndex': 0, 'active': True, 'clearancePassed': True,
                'contactWithinFiniteFootprint': True}]
    return {'keySupport': copy.deepcopy(support), 'denseSupport': copy.deepcopy(support),
            'material': {('left', 'keyframe', 0., 'stationary', 'a'): (.0004, .0005, True)},
            'physical': {'hinge': np.array([.1, -.1])},
            'temporal': {'jerk': True}, 'policyFailures': {'existing'}}


def test_inferred_scene_rotation_rejects_observed_or_uncovered_contacts():
    from types import SimpleNamespace

    names = ['left_ankle', 'left_foot', 'right_ankle']
    fit = np.array([[True, False, False], [True, False, False]])
    source = np.array([[True, True, False], [True, True, False]])
    authority = SimpleNamespace(joint_name='left_ankle', fit_frames=(0, 1),
                                material_episode={'worldXyzObserved': False})
    assert inferred_scene_rotation_contacts_allowed(names, fit, source, [authority])
    observed_foot = fit.copy(); observed_foot[0, 1] = True
    assert not inferred_scene_rotation_contacts_allowed(names, observed_foot, source, [authority])
    uncovered = source.copy(); uncovered[0, 2] = True
    assert not inferred_scene_rotation_contacts_allowed(names, fit, uncovered, [authority])
    authority.material_episode['worldXyzObserved'] = True
    assert not inferred_scene_rotation_contacts_allowed(names, fit, source, [authority])


def test_surface_restoration_rechecks_other_families():
    class Layout:
        pose_size, timing_start = 0, 8

        def bounds(self):
            return np.full(8, -2.), np.full(8, 2.)

    initial = np.zeros(8)

    def evaluate(state, *, derivative=False, blocked=False):
        surface = float(state[0])
        return ({'support': np.array([surface - 1.]),
                 'relaxedSupport': np.array([surface - 1.]),
                 'source': np.array([-surface if blocked else .001])}, True)

    def evaluate_support(state):
        groups, _ = evaluate(state)
        return {key: groups[key] for key in ('support', 'relaxedSupport')}

    accepted = coupled_surface_restoration(initial, Layout(), evaluate, evaluate_support=evaluate_support)
    assert accepted['status'] == 'proposal'
    assert accepted['state'][0] > 0.
    rejected = coupled_surface_restoration(
        initial, Layout(), lambda state, **kwargs: evaluate(state, blocked=True, **kwargs),
        evaluate_support=evaluate_support)
    assert rejected['status'] == 'no_improving_proposal'
    np.testing.assert_array_equal(rejected['state'], initial)


def test_relaxed_support_is_soft_but_exact_geometry_and_coverage_are_hard():
    baseline = {'support': np.array([-1.]), 'relaxedSupport': np.array([-.5]),
                'supportCoverage': np.array([.1])}

    def evaluate(state, *, break_coverage=False):
        x = float(state[0])
        return ({'support': np.array([-1. + x]),
                 'relaxedSupport': np.array([-.5 - x]),
                 'supportCoverage': np.array([.1 - x if break_coverage else .1])}, True)

    initial, direction = np.array([0.]), np.array([1.])
    assert coupled_restoration_backtrack(initial, direction, baseline, evaluate)['status'] == 'no_improving_proposal'
    accepted = coupled_restoration_backtrack(
        initial, direction, baseline, evaluate, soft_families=('relaxedSupport',))
    assert accepted['status'] == 'proposal' and accepted['state'][0] == 1.
    rejected = coupled_restoration_backtrack(
        initial, direction, baseline, lambda state: evaluate(state, break_coverage=True),
        fractions=(1.,), soft_families=('relaxedSupport',))
    assert rejected['status'] == 'no_improving_proposal'
    jacobians = {'support': np.array([[1.]]), 'relaxedSupport': np.array([[-1.]]),
                 'supportCoverage': np.array([[0.]])}
    proposal = coupled_minimax_step(
        baseline, jacobians, np.array([0.]), np.array([1.]), soft_families=('relaxedSupport',))
    assert proposal['status'] == 'proposal' and proposal['step'][0] > .99


def test_joint_source_support_margins_match_final_path_and_travel_gates():
    from exercise_motion_pkg.controlled_motion import _source_support_relative_fit_evidence

    observations = [
        {'supportGroup': 'foot', 'leftFrame': frame, 'rightFrame': frame,
         'alpha': 0., 'centerJointIndices': [1], 'supportJointIndex': 0,
         'sourceDelta': [x, 1.], 'confidenceWeight': 1.}
        for frame, x in enumerate((1., 1.3, 1.6))
    ]
    constraint = {'available': True, 'supportRelativeObservations': observations,
                  'projection': np.array([[1., 0., 0.], [0., 1., 0.]]),
                  'normalization': 1.}
    points = np.zeros((3, 2, 3))
    points[:, 1, :2] = [[1., 1.], [1.1, 1.], [1.2, 1.]]
    for candidate in (points, points.copy()):
        if candidate is not points:
            candidate[:, 1, 0] = [1., 1.3, 1.6]
        evidence = _source_support_relative_fit_evidence(candidate, constraint)
        vectors = []
        margins = coupled_source_support_margins(candidate, constraint, vectors_out=vectors)
        assert bool(np.all(margins >= 0.)) == evidence['passed']
        assert 1. - np.linalg.norm(vectors[0]) == pytest.approx(margins[0])
    assert coupled_source_support_margins(points, {'available': False}) is None


def test_joint_step_models_trajectory_rms_norm_not_only_tangent():
    margins = {'support': np.array([-1.]), 'trajectoryFit': np.array([0.])}
    jacobians = {'support': np.array([[1.]]), 'trajectoryFit': np.array([[1.]])}
    vector = np.array([1., 0.])
    vector_jacobian = np.array([[-1.], [5.]])
    result = coupled_minimax_step(
        margins, jacobians, np.array([0.]), np.array([1.]),
        trajectory_vector=vector, trajectory_jacobian=vector_jacobian)
    assert result['status'] == 'proposal'
    assert result['trajectoryCutCount'] > 0
    step = result['step'][0]
    assert .05 < step < .08
    assert np.linalg.norm(vector + vector_jacobian[:, 0] * step) <= 1. + 1e-6
    with pytest.raises(ValueError, match='trajectory vector model'):
        coupled_minimax_step(margins, jacobians, np.array([0.]), np.array([1.]),
                             trajectory_vector=np.zeros(2), trajectory_jacobian=vector_jacobian)


def test_joint_step_models_multiple_contact_norm_families():
    margins = {'support': np.array([-1.]), 'jointContact': np.array([0.]),
               'canonicalStance': np.array([0.])}
    jacobians = {key: np.array([[1.]]) for key in margins}
    vector = np.array([[1., 0., 0.]])
    vector_jacobian = np.array([[[-1.], [5.], [0.]]])
    models = {name: (vector, vector_jacobian) for name in ('jointContact', 'canonicalStance')}
    result = coupled_minimax_step(
        margins, jacobians, np.array([0.]), np.array([1.]), extra_norm_models=models)
    assert result['status'] == 'proposal'
    assert all(result['extraCutCounts'][name] > 0 for name in models)
    assert np.linalg.norm(vector[0] + vector_jacobian[0, :, 0] * result['step'][0]) <= 1. + 1e-6


def test_source_support_travel_rows_retain_both_sides_when_minimum_switches():
    from exercise_motion_pkg.controlled_motion import _source_support_relative_fit_evidence

    observations = [
        {'supportGroup': side, 'leftFrame': frame, 'rightFrame': frame,
         'alpha': 0., 'centerJointIndices': [0], 'supportJointIndex': joint,
         'sourceDelta': np.array([1. + frame * .3, 1.]), 'confidenceWeight': 1.}
        for side, joint in (('left', 1), ('right', 2)) for frame in range(3)
    ]
    constraint = {'available': True, 'supportRelativeObservations': observations,
                  'projection': np.array([[1., 0., 0.], [0., 1., 0.]]),
                  'normalization': 1.}
    points = np.zeros((3, 3, 3))
    points[:, 0, :2] = [[1., 1.], [1.12, 1.], [1.24, 1.]]
    points[:, 1, 0] = [0., .01, .02]
    points[:, 2, 0] = [0., -.01, -.02]
    first = coupled_source_support_margins(points, constraint)
    points[:, 1, 0], points[:, 2, 0] = points[:, 2, 0].copy(), points[:, 1, 0].copy()
    second = coupled_source_support_margins(points, constraint)
    assert len(first) == len(second) == 3
    assert first[1] < first[2] and second[2] < second[1]
    evidence = _source_support_relative_fit_evidence(points, constraint)
    assert min(second[1:]) == pytest.approx(
        evidence['minimumRelevantTravelRetentionRatio'] / evidence['minimumTravelRetentionRatio'] - 1.)


def test_coupled_feasibility_rejects_lost_passing_constraints():
    baseline = _snapshot()
    assert coupled_feasibility_preserved(baseline, copy.deepcopy(baseline))[0]
    for edit in (
        lambda s: s['denseSupport'][0].update(clearancePassed=False),
        lambda s: s['keySupport'][0].update(active=False),
        lambda s: s['material'].update({next(iter(s['material'])): (.0005, .0005, True)}),
        lambda s: s['physical']['hinge'].__setitem__(0, -.01),
        lambda s: s['temporal'].update(jerk=False),
        lambda s: s['policyFailures'].add('new'),
    ):
        trial = copy.deepcopy(baseline)
        edit(trial)
        assert not coupled_feasibility_preserved(baseline, trial)[0]


def test_coupled_feasibility_rejects_changed_material_authority():
    baseline = _snapshot()
    trial = copy.deepcopy(baseline)
    trial['material'].clear()
    assert coupled_feasibility_preserved(baseline, trial) == (False, 'material_contact_coverage_changed')


def test_joint_restoration_can_trade_rows_without_worsening_family_maxima():
    # One shared motion couples support, feet and anatomy. Moving only the
    # first coordinate helps support but hurts the foot; a coordinated second
    # coordinate offsets that loss. A previously passing row may become worse
    # while the material family's worst violation improves.
    margins = {'support': np.array([-1.]),
               'material': np.array([-1., .1]),
               'physical': np.array([.2])}
    jacobians = {'support': np.array([[1., 0.]]),
                 'material': np.array([[-1., 2.], [0., -1.]]),
                 'physical': np.array([[0., -1.]])}
    result = coupled_minimax_step(margins, jacobians, [-1., -1.], [1., 1.])
    assert result['status'] == 'proposal'
    step = result['step']
    assert step[0] > 0. and step[1] > 0.
    assert result['modeled']['support'] < 1.
    assert result['modeled']['material'] < 1.
    assert (margins['physical'] + jacobians['physical'] @ step >= -1e-8).all()


def test_joint_material_model_keeps_tangential_vector_motion():
    margins = {'support': np.array([-1.]), 'material': np.array([-.1])}
    jacobians = {'support': np.array([[1.]]), 'material': np.array([[1.]])}
    vectors = np.array([[1.1, 0., 0.]])
    vector_jacobian = np.array([[[-1.], [3.], [0.]]])
    result = coupled_minimax_step(margins, jacobians, np.array([0.]), np.array([1.]),
                                 material_vectors=vectors, material_jacobian=vector_jacobian)
    assert result['status'] == 'proposal'
    assert result['materialCutCount'] > 0
    modeled_vector = vectors[0] + vector_jacobian[0] @ result['step']
    assert np.linalg.norm(modeled_vector) <= 1. + result['modeled']['material'] + 1e-7
    assert result['step'][0] > 0.


def test_canonical_pose_vector_rows_match_playback_margins(monkeypatch):
    import exercise_motion_pkg.controlled_motion as controlled
    from exercise_motion_pkg.coupled_feasibility import coupled_joint_and_canonical_margins

    points = np.zeros((2, 1, 3))
    reference = np.array([[[.0003, .0004, 0.]], [[0., .0006, .0008]]])
    from exercise_motion_pkg.fitting.anatomy import fit_geometry
    monkeypatch.setattr(fit_geometry, 'canonical_bilateral_reference',
                        lambda samples, names, execution: reference)
    vectors = []
    margins = coupled_joint_and_canonical_margins(
        points, points, np.zeros((2, 1), dtype=bool), points, ['joint'],
        {'legs': 'mirrored'}, canonical_vectors_out=vectors)
    assert len(vectors) == 1
    np.testing.assert_allclose(1. - np.linalg.norm(vectors[0], axis=1),
                               margins['canonicalPose'])
    np.testing.assert_allclose(margins['canonicalPose'], [0., -1.], atol=1e-12)


def test_joint_iteration_models_canonical_pose_vector_curvature():
    def evaluate(state):
        x = float(state[0])
        vector = np.array([[1.1 - x, 3. * x, 0.]])
        return ({'support': np.array([-1. + x]),
                 'canonicalPose': 1. - np.linalg.norm(vector, axis=1),
                 '_canonicalPoseVectors': vector}, True)

    result = coupled_restoration_iteration(
        np.array([0.]), np.ones((1, 1)), np.array([0.]), np.array([1.]), evaluate)
    assert result['status'] == 'proposal'
    assert 0. < result['state'][0] < .25
    assert evaluate(result['state'])[0]['canonicalPose'][0] >= -.1 - 1e-7


def test_smooth_working_set_rechecks_omitted_rows_and_native_norms():
    guard = np.r_[np.zeros(20), .2]
    margins = {'support': np.array([-1.]), 'material': np.array([-.1]),
               'trajectoryFit': np.array([1.]), 'guard': guard}
    jacobians = {'support': np.array([[1.]]), 'material': np.array([[1.]]),
                 'trajectoryFit': np.array([[0.]]),
                 'guard': np.r_[np.ones(20), -1.][:, None]}
    result = coupled_minimax_step(
        margins, jacobians, np.array([0.]), np.array([1.]),
        material_vectors=np.array([[1.1, 0., 0.]]),
        material_jacobian=np.array([[[-1.], [0.], [0.]]]),
        trajectory_vector=np.zeros(1), trajectory_jacobian=np.zeros((1, 1)))
    assert result['status'] == 'proposal'
    assert result['modelSolver'] == 'smooth_working_set'
    assert result['modelRounds'] > 1
    assert 0. < result['step'][0] <= .2 + 1e-7
    assert (guard + jacobians['guard'] @ result['step'] >= -1e-7).all()


def test_balanced_norm_objective_can_improve_one_family_without_regressing_others():
    margins = {'support': np.array([-1.]), 'material': np.array([-1.]),
               'other': np.array([-1.]), 'guard': np.array([1.]),
               'trajectoryFit': np.array([1.])}
    jacobians = {'support': np.array([[1., 0.]]), 'material': np.array([[1., 0.]]),
                 'other': np.array([[0., .25]]), 'guard': np.array([[-1., -1.]]),
                 'trajectoryFit': np.zeros((1, 2))}
    kwargs = {'material_vectors': np.array([[2., 0., 0.]]),
              'material_jacobian': np.array([[[-1., 0.], [0., 0.], [0., 0.]]]),
              'trajectory_vector': np.zeros(1), 'trajectory_jacobian': np.zeros((1, 2))}
    fair = coupled_minimax_step(margins, jacobians, np.zeros(2), np.ones(2), **kwargs)
    balanced = coupled_minimax_step(margins, jacobians, np.zeros(2), np.ones(2),
                                    objective_mode='balanced', **kwargs)
    assert fair['status'] == balanced['status'] == 'proposal'
    assert balanced['step'][0] > fair['step'][0] + .5
    assert (margins['guard'] + jacobians['guard'] @ balanced['step'] >= -1e-7).all()
    assert (margins['other'] + jacobians['other'] @ balanced['step'] >= -1. - 1e-7).all()


def test_joint_iteration_falls_back_when_balanced_model_is_unavailable(monkeypatch):
    import exercise_motion_pkg.coupled_smooth_minimax as smooth
    original = smooth.smooth_minimax_step

    def solver(*args, **kwargs):
        return None if kwargs.get('objective_mode') == 'balanced' else original(*args, **kwargs)

    monkeypatch.setattr(smooth, 'smooth_minimax_step', solver)

    def evaluate(state):
        x = float(state[0])
        return {'support': np.array([-1. + x]), 'material': np.array([-.1 + x]),
                'trajectoryFit': np.array([1.]),
                '_materialVectors': np.array([[1.1 - x, 0., 0.]]),
                '_trajectoryVector': np.array([0.])}, True

    result = coupled_restoration_iteration(
        np.array([0.]), np.ones((1, 1)), np.array([0.]), np.array([.5]), evaluate)
    assert result['status'] == 'proposal'
    assert result['model']['objectiveMode'] == 'fair'


def test_joint_iteration_seeks_per_side_heading_interior_without_changing_gate():
    def evaluate(state):
        x, y = state
        headings = {'sourceFoot:left': np.array([x]), 'sourceFoot:right': np.array([y])}
        return {
            **headings, 'material': np.array([-.2 + x - y]),
            'trajectoryFit': np.array([1.]),
            '_materialVectors': np.array([[1.2 - x + y, 0., 0.]]),
            '_trajectoryVector': np.array([0.]),
        }, bool(min(x, y) >= 0.)

    outcome = coupled_restoration_iteration(
        np.zeros(2), np.eye(2), np.zeros(2), np.array([.1, .1]), evaluate)
    assert outcome['model']['objectiveMode'] == 'heading_interior'
    assert np.min(outcome['state']) >= .001 - 1e-8
    assert evaluate(outcome['state'])[0]['material'][0] > -.2

    # An unreachable search interior must not reject an otherwise valid fit.
    fallback = coupled_restoration_iteration(
        np.zeros(2), np.eye(2), np.zeros(2), np.array([.1, .0005]), evaluate)
    assert fallback['status'] == 'proposal'
    assert fallback['model']['objectiveMode'] != 'heading_interior'
    assert evaluate(fallback['state'])[1]


def test_restoration_backtracks_actual_nonlinear_constraints():
    baseline = {'support': np.array([-1.]), 'material': np.array([-1.])}

    def evaluate(state):
        x = state[0]
        # Full step helps support but worsens material; half helps both.
        return ({'support': np.array([-1. + x]),
                 'material': np.array([-1. + x - 1.5 * x * x])}, True)

    result = coupled_restoration_backtrack(np.array([0.]), np.array([1.]), baseline, evaluate)
    assert result['status'] == 'proposal'
    assert result['attempts'][0]['fraction'] == 1.
    assert result['attempts'][1]['fraction'] == .5
    assert result['state'][0] == .5

    rejected = coupled_restoration_backtrack(
        np.array([0.]), np.array([1.]), baseline,
        lambda state: (evaluate(state)[0], False))
    assert rejected['status'] == 'no_improving_proposal'
    assert rejected['state'][0] == 0.


def test_temporal_margins_detect_joint_spike_against_reference_limits():
    reference = np.zeros((8, 2, 3))
    points = reference.copy()
    assert (coupled_temporal_margins(points, reference, fps=30., jerk_limit=.001) > 0.).all()
    points[3, 1, 0] = .02
    margins = coupled_temporal_margins(points, reference, fps=30., jerk_limit=.001)
    assert margins[0] < 0.  # world jerk
    assert margins[1] > 0.  # unaffected joint
    assert margins[2] < 0.  # spiking joint


def test_restoration_discontinuity_rows_use_final_source_relative_detector():
    from exercise_motion_pkg.coupled_feasibility import coupled_discontinuity_margins
    from exercise_motion_pkg.temporal_quality import track_discontinuity_metrics

    names = ['pelvis', 'left_wrist']
    reference = np.zeros((20, 2, 3))
    reference[:, 1, 1] = 1.
    points = reference.copy()
    points[10, 1, 0] = .03
    source = {name: reference[:, index] for index, name in enumerate(names)}
    tracks = {name: points[:, index] for index, name in enumerate(names)}
    final = track_discontinuity_metrics(tracks, root_joint='pelvis', fps=30.,
                                        body_height=1., reference_tracks=source, reference_fps=30.)
    margins = coupled_discontinuity_margins(points, names, root_joint='pelvis',
                                             fps=30., reference_tracks=source)
    assert final['severe'] is True
    assert np.min(margins) < 0.
    assert np.min(coupled_discontinuity_margins(reference, names, root_joint='pelvis',
                                               fps=30., reference_tracks=source)) >= 0.


def test_joint_iteration_remeasures_coupled_proposal():
    def evaluate(state):
        x, y = state
        return ({'support': np.array([-1. + x]),
                 'material': np.array([-1. - x + 2. * y]),
                 'physical': np.array([.2 - y])}, True)
    result = coupled_restoration_iteration(np.zeros(2), np.eye(2),
                                           np.array([-1., -1.]), np.array([1., 1.]), evaluate)
    assert result['status'] == 'proposal'
    assert result['state'][0] > 0. and result['state'][1] > 0.


def test_joint_iteration_keeps_combined_directions_inside_state_bounds():
    def evaluate(state):
        if not 0. <= state[0] <= 1.:
            raise ValueError('state outside bounds')
        return {'support': np.array([-2. + state[0]])}, True

    result = coupled_restoration_iteration(
        np.array([0.]), np.array([[1., 1.]]), np.zeros(2), np.ones(2), evaluate,
        state_bounds=(np.array([0.]), np.array([1.])))
    assert result['status'] == 'proposal'
    assert 0. < result['state'][0] <= 1.


def test_derivative_probes_cannot_bypass_independent_trial_gate():
    calls = {'full': 0, 'derivative': 0}

    def full(state):
        calls['full'] += 1
        return {'support': np.array([-1. + state[0]])}, bool(state[0] == 0.)

    def derivative(state):
        calls['derivative'] += 1
        return {'support': np.array([-1. + state[0]])}, True

    result = coupled_restoration_iteration(
        np.array([0.]), np.ones((1, 1)), np.array([0.]), np.array([1.]),
        full, evaluate_derivative=derivative)
    assert result['status'] == 'no_improving_proposal'
    assert result['state'][0] == 0.
    assert calls['derivative'] == 1 and calls['full'] > 1


def test_joint_iteration_reduces_trust_region_after_nonlinear_mismatch():
    def evaluate(state):
        x = state[0]
        return {'support': np.array([-1. + x - 100. * x * x])}, True

    result = coupled_restoration_iteration(
        np.array([0.]), np.ones((1, 1)), np.array([0.]), np.array([1.]), evaluate)
    assert result['status'] == 'proposal'
    assert len(result['trustTrials']) > 1
    assert 0. < result['state'][0] < .01
    assert evaluate(result['state'])[0]['support'][0] > -1.


def test_joint_iteration_refines_source_heading_using_real_trial():
    def evaluate(state):
        x = float(state[0])
        return {'support': np.array([-1. + x]),
                'sourceFoot:right': np.array([.001 - x * x])}, True

    result = coupled_restoration_iteration(
        np.array([0.]), np.ones((1, 1)), np.array([0.]), np.array([1.]), evaluate)
    assert result['status'] == 'proposal'
    assert result['trustTrials'][0]['sourceFootSecantRefinements'] > 0
    assert result['state'][0] > 0.
    assert evaluate(result['state'])[0]['sourceFoot:right'][0] >= 0.


def test_joint_iteration_refines_nonlinear_support_without_relaxing_it():
    def evaluate(state):
        x, y = state
        return {'support': np.array([-1. + x - 2. * y * y]),
                'travel': np.array([-1. + y])}, True

    result = coupled_restoration_iteration(
        np.zeros(2), np.eye(2), np.zeros(2), np.ones(2), evaluate)
    assert result['status'] == 'proposal'
    assert 'support' in result['trustTrials'][0]['refinedFamilies']
    margins, _ = evaluate(result['state'])
    assert margins['support'][0] >= -1. - 1e-8
    assert margins['travel'][0] > -1.


def test_source_aware_sole_direction_can_correct_roll(monkeypatch):
    from scipy.sparse import csr_matrix
    from scipy.spatial.transform import Rotation
    import exercise_motion_pkg.controlled_motion as motion
    from exercise_motion_pkg.coupled_feasibility import coupled_canonical_contact_direction

    class Rig:
        names = ['pelvis', 'left_ankle', 'left_foot', 'right_ankle', 'right_foot']
        width = 2

        def decode(self, coordinates):
            return np.array([[[0., 0., 0.], [0., 0., -.2], [1., 0., -.2],
                              [0., 0., .2], [1., 0., .2]]])

        def fk_jacobian(self, coordinates):
            return csr_matrix((len(self.names) * 3, 2))

        def global_rotations(self, coordinates):
            matrices = [np.eye(3)[None, :, :] for _ in self.names]
            matrices[2] = Rotation.from_rotvec([[coordinates[0, 0], 0., 0.]]).as_matrix()
            matrices[4] = Rotation.from_rotvec([[coordinates[0, 1], 0., 0.]]).as_matrix()
            return matrices

    rig, coordinates = Rig(), np.zeros((1, 2))
    points = rig.decode(coordinates)
    from exercise_motion_pkg import fit_geometry
    monkeypatch.setattr(fit_geometry, 'canonical_bilateral_reference', lambda *args: points)
    normals = {'left': np.array([0., 2., 0.]), 'right': np.array([0., 2., 0.])}
    direction = coupled_canonical_contact_direction(
        rig, coordinates, {'legs': 'mirrored'}, points, np.ones((1, 5), dtype=bool),
        {'left': np.zeros((1, 3)), 'right': np.zeros((1, 3))},
        source_projection=np.array([[1., 0., 0.], [0., 1., 0.]]),
        sole_axes={side: np.array([[0., .2, .98]]) for side in normals}, sole_normals=normals)
    assert direction is not None and np.all(direction > 0.)
    np.testing.assert_array_equal(normals['left'], [0., 2., 0.])


def test_native_marker_direction_uses_rotational_lever_arm():
    from scipy.sparse import csr_matrix
    from scipy.spatial.transform import Rotation
    from exercise_motion_pkg.coupled_feasibility import coupled_native_marker_direction

    class Rig:
        names = ['left_ankle', 'left_foot', 'right_ankle', 'right_foot']

        def decode(self, coordinates):
            return np.array([[[0., 0., -.2], [1., 0., -.2],
                              [0., 0., .2], [1., 0., .2]]])

        def fk_jacobian(self, coordinates):
            return csr_matrix((12, 2))

        def global_rotations(self, coordinates):
            values = [np.eye(3)[None, :, :] for _ in self.names]
            values[1] = Rotation.from_rotvec([[coordinates[0, 0], 0., 0.]]).as_matrix()
            values[3] = Rotation.from_rotvec([[coordinates[0, 1], 0., 0.]]).as_matrix()
            return values

    rig, q = Rig(), np.zeros((1, 2))
    points = rig.decode(q)
    snapshot = {'material': {}, 'materialVectors': {}, 'materialPoints': {}}
    for index, side in enumerate(('left', 'right')):
        key = (side, 'keyframe', 0., 'stationary', side)
        snapshot['material'][key] = (.1, 1., True)
        snapshot['materialVectors'][key] = np.array([0., .1, 0.])
        snapshot['materialPoints'][key] = points[0, index * 2] + [0., 0., 1.]
    direction = coupled_native_marker_direction(
        rig, q, snapshot, np.ones((1, 4), dtype=bool), points,
        np.array([[1., 0., 0.], [0., 1., 0.]]))
    assert direction is not None and np.all(direction > 0.)


def test_source_headroom_direction_preserves_pinned_joint_in_local_model():
    from scipy.sparse import eye
    from exercise_motion_pkg.coupled_feasibility import coupled_source_headroom_direction

    class Rig:
        def decode(self, coordinates):
            return coordinates.reshape(1, 2, 3)

        def fk_jacobian(self, coordinates):
            return eye(6, format='csr')

    q = np.zeros((1, 6))
    target = np.ones((1, 2, 3))
    direction = coupled_source_headroom_direction(Rig(), q, target, np.array([[True, False]]))
    assert direction is not None
    assert np.linalg.norm(direction[0, :3]) < .2 * np.linalg.norm(direction[0, 3:])
    assert np.linalg.norm(target - direction.reshape(1, 2, 3)) < np.linalg.norm(target)


def test_source_target_direction_uses_current_rig_jacobian():
    from scipy.sparse import eye

    class LinearRig:
        root = 0

        def decode(self, coordinates):
            return coordinates[:, None, :]

        def fk_jacobian(self, coordinates):
            return eye(coordinates.size, format='csr')

    coordinates = np.zeros((8, 3))
    target = np.zeros((8, 1, 3))
    target[:, 0, 0] = np.sin(np.linspace(0., np.pi, 8))
    directions = dict(coupled_source_target_directions(LinearRig(), coordinates, target))
    assert 'source_target' in directions and 'source_root_travel' in directions
    assert np.sum(directions['source_target'] * target[:, 0]) > 0.
    assert abs(float(np.mean(directions['source_root_travel'][:, 0]))) < 1e-12


def test_source_support_direction_improves_observed_path_with_planted_foot():
    from scipy.sparse import block_diag, csr_matrix
    from exercise_motion_pkg.controlled_motion import _source_support_relative_fit_rows

    class LinearRig:
        names = ['pelvis', 'left_ankle']

        def decode(self, coordinates):
            return np.stack((coordinates[:, :3], coordinates[:, :3] + coordinates[:, 3:]), axis=1)

        def fk_jacobian(self, coordinates):
            block = np.block([[np.eye(3), np.zeros((3, 3))], [np.eye(3), np.eye(3)]])
            return block_diag([csr_matrix(block)] * len(coordinates), format='csr')

    observations = [
        {'supportGroup': 'foot', 'leftFrame': frame, 'rightFrame': frame,
         'alpha': 0., 'centerJointIndices': [0], 'supportJointIndex': 1,
         'sourceDelta': np.array([x, 0.]), 'confidenceWeight': 1.}
        for frame, x in enumerate((0., .1, .2, .3))
    ]
    constraint = {'available': True, 'supportRelativeMaterialMotion': True,
                  'supportRelativeObservations': observations, 'supportRelativeWeight': 1.,
                  'projection': np.array([[1., 0., 0.], [0., 1., 0.]]),
                  'normalization': 1.}
    rig = LinearRig()
    coordinates = np.zeros((4, 6))
    pinned = np.tile([False, True], (len(coordinates), 1))
    direction = coupled_source_support_direction(rig, coordinates, constraint, pinned)
    candidate = rig.decode(coordinates + .01 * direction)
    assert np.linalg.norm(_source_support_relative_fit_rows(candidate, constraint)) < np.linalg.norm(
        _source_support_relative_fit_rows(rig.decode(coordinates), constraint))
    assert np.max(np.abs(candidate[:, 1])) < 1e-5
    assert coupled_source_support_direction(rig, coordinates, {'available': False}, pinned) is None


def test_inferred_timing_restoration_cannot_hide_active_contact():
    baseline_active = np.array([True, True, False])
    baseline = {'timingHypothesis': coupled_inferred_timing_margins(
        np.array([.57, .9, .2]), baseline_active),
        'support': np.array([-1.])}

    def evaluate(state):
        weights = np.array([.57 - .14 * state[0], .9, .2 + .3 * state[0]])
        return ({'timingHypothesis': coupled_inferred_timing_margins(weights, baseline_active),
                 'support': np.array([-1. + state[0]])},
                bool(np.all(~baseline_active | (weights >= .5))))

    result = coupled_restoration_backtrack(np.array([0.]), np.array([1.]), baseline, evaluate)
    assert result['status'] == 'proposal'
    assert result['state'][0] < .5
    assert evaluate(result['state'])[0]['timingHypothesis'].min() >= 0.


def test_source_foot_direction_rejects_degenerate_observations(monkeypatch):
    import pytest
    from exercise_motion_pkg import fit_observations as motion
    monkeypatch.setattr(motion, '_source_foot_pose_constraint', lambda value, **kwargs: value)
    row = {'available': True, 'degenerateObservationCount': 0,
           'absoluteAngularResidualP95Degrees': 10., 'headingToleranceDegrees': 15.}
    monkeypatch.setattr(motion, '_source_foot_ray_fit_evidence',
                        lambda *args: {'bySide': {'left': row}})
    margins, _ = coupled_source_foot_margins(np.zeros((1, 1, 3)), {}, sampling_rig={})
    assert margins['left'] > 0.
    row['degenerateObservationCount'] = 1
    with pytest.raises(ValueError, match='degenerate'):
        coupled_source_foot_margins(np.zeros((1, 1, 3)), {}, sampling_rig={})


def test_support_chain_direction_compensates_a_planted_foot():
    from scipy.sparse import block_diag, csr_matrix

    class LinearRig:
        root = 0
        names = ['pelvis', 'left_ankle']

        def decode(self, coordinates):
            return np.stack((coordinates[:, :3], coordinates[:, :3] + coordinates[:, 3:]), axis=1)

        def fk_jacobian(self, coordinates):
            block = np.block([[np.eye(3), np.zeros((3, 3))], [np.eye(3), np.eye(3)]])
            return block_diag([csr_matrix(block)] * len(coordinates), format='csr')

    q = np.zeros((4, 6))
    rows = [{'active': True, 'minimumSignedDistance': .01} for _ in q]
    pinned = np.tile([False, True], (len(q), 1))
    direction = coupled_support_chain_direction(
        LinearRig(), q, {'normal': [0., 1., 0.]}, rows, pinned)
    change = LinearRig().decode(q + .01 * direction) - LinearRig().decode(q)
    assert np.all(change[:, 0, 1] < -.009)
    assert np.max(np.linalg.norm(change[:, 1], axis=1)) < .00001
    correction = np.tile([.01, 0., 0.], (len(q), 1))
    guided = coupled_support_chain_direction(
        LinearRig(), q, {'normal': [0., 1., 0.]}, rows, pinned,
        material_corrections={'left': correction})
    moved = LinearRig().decode(q + .01 * guided) - LinearRig().decode(q)
    assert np.all(moved[:, 0, 1] < 0.)
    assert np.all(moved[:, 1, 0] < -.009)


def test_upper_back_support_direction_guides_torso_with_planted_foot():
    from scipy.sparse import block_diag, csr_matrix

    class LinearRig:
        root = 0
        names = ['pelvis', 'left_shoulder', 'right_shoulder', 'neck', 'left_ankle']

        def decode(self, coordinates):
            root = coordinates[:, :3]
            upper = root + coordinates[:, 3:6]
            foot = root + coordinates[:, 6:9]
            return np.stack((root, upper, upper, upper, foot), axis=1)

        def fk_jacobian(self, coordinates):
            identity, zero = np.eye(3), np.zeros((3, 3))
            block = np.block([[identity, zero, zero],
                              [identity, identity, zero], [identity, identity, zero],
                              [identity, identity, zero], [identity, zero, identity]])
            return block_diag([csr_matrix(block)] * len(coordinates), format='csr')

    rig = LinearRig()
    coordinates = np.zeros((4, 9))
    pinned = np.tile([False, False, False, False, True], (len(coordinates), 1))
    rows = [{'active': True, 'minimumSignedDistance': .01} for _ in coordinates]
    direction = coupled_support_chain_direction(
        rig, coordinates, {'normal': [0., 1., 0.]}, rows, pinned,
        support_region='upper_back')
    moved = rig.decode(coordinates + .01 * direction)
    assert np.all(moved[:, 1:4, 1] < -.009)
    assert np.max(np.abs(moved[:, 4])) < 1e-5


def test_material_guidance_uses_exact_keyframe_vector_and_scale():
    key = ('left', 'keyframe', 1., 'stationary', 'a')
    dense = ('left', 'playback', 1.25, 'stationary', 'a')
    snapshot = {'material': {key: (.01, .001, True), dense: (.02, .002, True)},
                'materialVectors': {key: np.array([10., 0., 0.]),
                                    dense: np.array([10., 0., 0.])}}
    corrections = coupled_key_material_corrections(snapshot, 3)
    np.testing.assert_allclose(corrections['left'][1], [.01, 0., 0.])
    np.testing.assert_allclose(corrections['left'][0], 0.)
    np.testing.assert_allclose(corrections['right'], 0.)


def test_knee_excursion_margin_matches_independent_source_guard():
    from exercise_motion_pkg.controlled_motion import support_initialization_articulation_regressions
    names = ['left_hip', 'left_knee', 'left_ankle', 'right_hip', 'right_knee', 'right_ankle']
    reference = np.zeros((8, len(names), 3))
    reference[:, [0, 3], 1] = 1.
    source_angles = np.deg2rad(np.linspace(90., 140., len(reference)))
    reference[:, [2, 5], 0] = np.sin(source_angles)[:, None]
    reference[:, [2, 5], 1] = np.cos(source_angles)[:, None]
    candidate = reference.copy()
    reduced = np.deg2rad(np.linspace(90., 120., len(reference)))
    candidate[:, 5, 0] = np.sin(reduced)
    candidate[:, 5, 1] = np.cos(reduced)
    margins = coupled_knee_excursion_margins(candidate, reference, names)
    failures = {row['feature'] for row in support_initialization_articulation_regressions(
        reference, candidate, names)}
    assert margins['left_knee'] >= 0. and 'left_knee_excursion' not in failures
    assert margins['right_knee'] < 0. and 'right_knee_excursion' in failures
    interior = coupled_knee_excursion_margins(candidate, reference, names, interior=1e-4)
    assert interior['left_knee'] == pytest.approx(margins['left_knee'] - 1e-4)
    assert interior['right_knee'] == pytest.approx(margins['right_knee'] - 1e-4)


def test_inferred_outer_admission_requires_same_candidate_dense_readback(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, rig_playback

    candidate = {'jointNames': ['pelvis'], 'frames': [{'joints': {'pelvis': [0., 0., 0.]}}]}
    checks = {name: True for name in motion.REQUIRED_FIT_CHECKS}
    checks.update({name: True for name in motion.ADVISORY_FIT_CHECKS})
    checks['heightOnlyContacts'] = True
    checks['inferredBodySupportGeometry'] = True
    report = {'applied': True, 'checks': checks,
              'inferredBodySupportGeometry': {'passed': True, 'sourceApproval': False},
              'inferredSupportPreflight': {'status': 'source_audited_fit_contract_ready'},
              'outputPoseDigest': motion.pose_digest(candidate)}
    playback = {'passed': True, 'inferredBodySupport': {
        'applicable': True, 'passed': True, 'sourceApproval': False,
        'stored': {'passed': True}, 'densePlayback': {'passed': True}}}
    monkeypatch.setattr(rig_playback, 'validate_rig_playback', lambda value: playback)
    assert motion._verified_inferred_fit_admission(candidate, report)
    readiness = {'status': 'incomplete', 'rejectionReasons': ['body_surface_contact_geometry_unavailable']}

    def finalize(*, endpoints_passed=True, reasons=None):
        trial = report.copy()
        motion._finalize_diagnostic_inferred_support(
            candidate, trial, endpoints={'passed': endpoints_passed},
            readiness={**readiness, **({'rejectionReasons': reasons} if reasons else {})},
            unobserved_body_geometry=True)
        return trial

    admitted = finalize()
    assert admitted['applied'] and admitted['diagnosticSourceSupport']['sourceApproval'] is False
    assert not finalize(endpoints_passed=False)['applied']
    assert not finalize(reasons=[*readiness['rejectionReasons'], 'source_support_observation_invalid'])['applied']
    playback['inferredBodySupport']['densePlayback']['passed'] = False
    assert not motion._verified_inferred_fit_admission(candidate, report)
    assert not finalize()['applied']
    playback['inferredBodySupport']['densePlayback']['passed'] = True
    candidate['frames'][0]['joints']['pelvis'][0] = 1.
    assert not motion._verified_inferred_fit_admission(candidate, report)


def test_inferred_floor_outer_admission_requires_same_candidate_playback_proof(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion, rig_playback

    candidate = {
        'jointNames': ['pelvis'],
        'loop': {'enabled': True},
        'frames': [{'joints': {'pelvis': [0., 0., 0.]}}],
    }
    checks = {name: True for name in motion.REQUIRED_FIT_CHECKS}
    checks.update({name: True for name in motion.ADVISORY_FIT_CHECKS})
    checks['heightOnlyContacts'] = True
    report = {
        'applied': True,
        'checks': checks,
        'inferredFootMaterialSupport': {'geometryProvenance': 'inferred', 'acceptanceEligible': False},
        'sourceSupportAuthority': {
            'status': 'unresolved',
            'required': False,
            'reason': 'stationary_contact_evidence_unavailable',
            'candidateBoundInferredFloorProof': {'passed': True, 'sourceApproval': False},
        },
        'outputPoseDigest': motion.pose_digest(candidate),
    }
    playback = {
        'passed': True,
        'seamContinuous': True,
        'admissionChecks': {
            'contact': True,
            'heightOnlyContact': True,
            'storedHeightOnlyContact': True,
            'floor': True,
            'materialShoes': True,
            'nativeHeightOnlyMaterial': True,
        },
        'materialShoes': {'passed': True},
        'nativeHeightOnlyMaterialShoes': {'passed': True},
    }
    monkeypatch.setattr(rig_playback, 'validate_rig_playback', lambda value: playback)
    assert motion._verified_inferred_floor_fit_admission(candidate, report)

    readiness = {'status': 'ready', 'passed': True, 'rejectionReasons': []}
    admitted = dict(report)
    motion._finalize_diagnostic_inferred_support(
        candidate, admitted, endpoints={'passed': False, 'reason': 'source_video_mismatch'},
        readiness=readiness, unobserved_body_geometry=False,
    )
    assert admitted['applied'] is True
    assert admitted['diagnosticSourceSupport']['acceptanceEligible'] is True
    assert admitted['diagnosticSourceSupport']['provenance'] == 'candidate_bound_inferred_floor_support'
    assert admitted['diagnosticSourceSupport']['sourceApproval'] is False

    # Failing materialShoes or readiness or tampering rejects.
    playback['materialShoes']['passed'] = False
    assert not motion._verified_inferred_floor_fit_admission(candidate, report)
    playback['materialShoes']['passed'] = True
    bad_ready = dict(report)
    motion._finalize_diagnostic_inferred_support(
        candidate, bad_ready, endpoints={'passed': False},
        readiness={'status': 'incomplete', 'passed': False, 'rejectionReasons': ['x']},
        unobserved_body_geometry=False,
    )
    assert bad_ready['applied'] is False
    candidate['frames'][0]['joints']['pelvis'][0] = 2.0
    assert not motion._verified_inferred_floor_fit_admission(candidate, report)
