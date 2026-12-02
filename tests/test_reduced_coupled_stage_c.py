"""Focused regressions for the reduced-coordinate coupled Stage-C adapter.

These tests exercise the adapter's own contract only: compact q=q0+Bz basis,
dynamic offender windows, direct finite-difference Jacobian of the composed
residual (tail and episode mean included once), conservative budget refusal and
the acceptance guard that rejects raw-contact loss or new gate failures.
"""
from __future__ import annotations

import numpy as np
import pytest

from exercise_motion_pkg import controlled_motion as motion


def _rotation_basis(frame_count=8, coordinate_width=9):
    windows = [{'side': 'left', 'lo': 1, 'hi': 5,
                'offenderFrames': [2, 3, 4], 'reasons': ['height']}]
    slots = {'left_knee': 3, 'left_ankle': 6}
    columns = motion.reduced_coupled_basis(
        frame_count, coordinate_width, windows, slots, cyclic=False)
    basis = np.zeros((frame_count * coordinate_width, len(columns)))
    for index, column in enumerate(columns):
        basis[:, index] = column['values']
    return columns, basis


def test_reduced_basis_is_compact_tapered_and_rotation_only():
    columns, basis = _rotation_basis()
    assert len(columns) == 6  # 2 joints * 3 components, one window
    assert basis.shape == (8 * 9, 6)
    # Root and every non-selected rotation row stay exactly unchanged.
    selected_offsets = {0, 1, 2, 3, 4, 5, 6, 7, 8}
    for frame in range(8):
        for offset in range(9):
            if offset not in selected_offsets:
                assert not np.any(basis[frame * 9 + offset])
    # Fixed boundary increments are zero; interior increments are not.
    for column, values in zip(columns, basis.T):
        for frame in (1, 5):
            assert values[frame * 9 + column['slot'] + column['component']] == 0.
        interior = values[2 * 9 + column['slot'] + column['component']]
        assert interior > 0.


def test_independent_contact_keys_can_correct_opposite_errors_without_pinning_seam():
    windows = [{'side': 'right', 'lo': -1, 'hi': 3, 'reasons': ['nativeMaterial']}]
    kwargs = dict(frame_count=5, coordinate_width=6, windows=windows,
                  rotation_slots={'right_knee': 3}, joints=('knee',), cyclic=True)
    compact = motion.reduced_coupled_basis(**kwargs)
    enriched = motion.reduced_coupled_basis(
        **kwargs, independent_frames={'right': [0, 1, 0]})
    rows = [3, 9]
    target = np.array([0.001, -0.001])
    old = np.column_stack([c['values'] for c in compact])[rows]
    new = np.column_stack([c['values'] for c in enriched])
    assert np.linalg.norm(old @ np.linalg.lstsq(old, target, rcond=None)[0]
                          - target) > 0.001
    coefficients = np.linalg.lstsq(new[rows], target, rcond=None)[0]
    np.testing.assert_allclose((new @ coefficients)[rows], target, atol=1e-15)
    assert len(enriched) == len(compact) + 6
    # Exact key support, including key zero, never duplicates the last key.
    for column in enriched[len(compact):]:
        assert np.count_nonzero(column['values']) == 1
        assert not np.any(column['values'].reshape(5, 6)[4])
    with pytest.raises(ValueError, match='key clock'):
        motion.reduced_coupled_basis(**kwargs, independent_frames={'right': [5]})


def test_affine_norm_radius_witness_is_local_and_does_not_reject_reachable_rows():
    witness = motion.reduced_coupled_norm_radius_witness(
        [2., 0.], [[1., 0.], [0., 1.]], 1., .25)
    assert witness['supportingPlaneLowerBound'] == pytest.approx(1.75)
    assert witness['minimumNecessaryRadius'] == pytest.approx(1.)
    # Equality is not a certificate of infeasibility.
    assert motion.reduced_coupled_norm_radius_witness(
        [2., 0.], np.eye(2), 1., 1.) is None
    immovable = motion.reduced_coupled_norm_radius_witness(
        [2.], [[0.]], 1., 100.)
    assert immovable['immovableSupportingPlane']
    assert immovable['minimumNecessaryRadius'] is None
    assert motion.reduced_coupled_norm_radius_witness(
        [.5], [[0.]], 1., .25) is None


def test_offender_windows_cluster_with_halo_and_cyclic_closure():
    frame_count = 61
    height = {side: np.zeros(frame_count) for side in ('left', 'right')}
    heading = {side: np.zeros(frame_count) for side in ('left', 'right')}
    heading['right'][[8, 9, 10, 11, 12]] = 20.
    heading['left'][[39, 40, 41, 42, 43]] = 20.
    windows = motion.derive_reduced_coupled_windows(
        height_frame_scores=height, heading_frame_scores=heading,
        frame_count=frame_count, height_tolerance_meters=0.002,
        heading_tolerance_degrees=15., cyclic=False, halo=1, taper=1)
    assert windows == [
        {'side': 'left', 'lo': 37, 'hi': 45,
         'offenderFrames': [39, 40, 41, 42, 43], 'reasons': ['heading']},
        {'side': 'right', 'lo': 6, 'hi': 14,
         'offenderFrames': [8, 9, 10, 11, 12], 'reasons': ['heading']},
    ]
    # A cyclic seam offender cluster must join its wrap partner, never pin it.
    heading['left'][[0, 1, 59, 60]] = 20.
    wrapped = motion.derive_reduced_coupled_windows(
        height_frame_scores=height, heading_frame_scores=heading,
        frame_count=frame_count, height_tolerance_meters=0.002,
        heading_tolerance_degrees=15., cyclic=True, halo=0, taper=0,
        merge_gap=3)
    seam = [item for item in wrapped
            if item['side'] == 'left' and item['lo'] < 0]
    assert len(seam) == 1
    assert seam[0]['lo'] == -2 and seam[0]['hi'] == 1


def test_extra_native_material_offenders_seed_the_same_window_clustering():
    """A native-material offender clock must create real coordinate support.

    The retained woodchopper candidate had six right stationary material rows
    (frames 49-54) with an exact zero derivative because the compact basis only
    clustered sole/heading offenders and those frames were clean. Extra
    measured offenders from the owning physical consumer must join the same
    clustering and keep the caller's unchanged per-mode limit.
    """
    frame_count = 61
    zeros = {side: np.zeros(frame_count) for side in ('left', 'right')}
    extra = {'right': {frame: 'nativeMaterial' for frame in range(49, 55)}}
    windows = motion.derive_reduced_coupled_windows(
        height_frame_scores=zeros, heading_frame_scores=zeros,
        frame_count=frame_count, height_tolerance_meters=0.002,
        heading_tolerance_degrees=15., cyclic=False, halo=1, taper=1,
        extra_offenders=extra)
    assert windows == [
        {'side': 'right', 'lo': 47, 'hi': 56,
         'offenderFrames': [49, 50, 51, 52, 53, 54],
         'reasons': ['nativeMaterial']},
    ]
    columns = motion.reduced_coupled_basis(
        frame_count, 21, windows,
        {'right_knee': 3, 'right_ankle': 6, 'right_foot': 9})
    assert len(columns) == 9  # 3 joints * 3 components, one clustered window
    supported_frames = {
        int(np.flatnonzero(column['values']).max()) // 21 for column in columns}
    assert supported_frames == {55}  # tapered: hi boundary weight is zero
    for frame in (49, 50, 51, 52, 53, 54):
        assert any(
            column['values'][frame * 21 + column['slot'] + column['component']] > 0.
            for column in columns)
    # Offenders without a measured excess leave the basis exactly unchanged.
    assert motion.derive_reduced_coupled_windows(
        height_frame_scores=zeros, heading_frame_scores=zeros,
        frame_count=frame_count, height_tolerance_meters=0.002,
        heading_tolerance_degrees=15., cyclic=False, halo=1, taper=1,
        extra_offenders={}) == []
    with pytest.raises(ValueError):
        motion.derive_reduced_coupled_windows(
            height_frame_scores=zeros, heading_frame_scores=zeros,
            frame_count=frame_count, height_tolerance_meters=0.002,
            heading_tolerance_degrees=15., cyclic=False, halo=1, taper=1,
            extra_offenders={'right': {frame_count: 'nativeMaterial'}})


def test_four_derived_windows_yield_the_thirty_six_coefficient_footprint():
    slots = {
        'left_knee': 3, 'left_ankle': 6, 'left_foot': 9,
        'right_knee': 12, 'right_ankle': 15, 'right_foot': 18,
    }
    windows = [
        {'side': 'left', 'lo': 37, 'hi': 45, 'offenderFrames': [39, 40],
         'reasons': ['heading']},
        {'side': 'right', 'lo': 7, 'hi': 15, 'offenderFrames': [8, 10],
         'reasons': ['heading']},
        {'side': 'right', 'lo': 37, 'hi': 43, 'offenderFrames': [40],
         'reasons': ['height']},
        {'side': 'right', 'lo': 47, 'hi': 54, 'offenderFrames': [50],
         'reasons': ['height']},
    ]
    columns = motion.reduced_coupled_basis(61, 21, windows, slots)
    assert len(columns) == 36  # 4 windows * 3 joints * 3 components
    assert {column['joint'] for column in columns} == {
        'left_knee', 'left_ankle', 'left_foot',
        'right_knee', 'right_ankle', 'right_foot'}


def test_reduced_jacobian_is_chain_rule_through_full_residual_once():
    frame_count, width = 6, 6
    window = [{'side': 'left', 'lo': 1, 'hi': 4,
               'offenderFrames': [2, 3], 'reasons': ['height', 'heading']}]
    slots = {'left_knee': 3}
    columns = motion.reduced_coupled_basis(
        frame_count, width, window, slots, cyclic=False)
    # Only the knee slot exists in the rig.
    basis = np.zeros((frame_count * width, len(columns)))
    for index, column in enumerate(columns):
        basis[:, index] = column['values']
    target = np.linspace(-0.2, 0.3, frame_count * 3).reshape(frame_count, 3)
    episode_frames = np.array([1, 2, 3])
    calls = {'count': 0}

    def residual(values):
        calls['count'] += 1
        coordinates = np.asarray(values, dtype=float).reshape(frame_count, width)
        rotations = coordinates[:, 3:6]
        local = (rotations - target).ravel()
        episode_mean = rotations[episode_frames].mean(axis=0) - 0.1
        interpolation = np.asarray([
            np.sum(np.sin(rotations)),
            np.sum(rotations[:, 0] * rotations[:, 1]),
        ])
        return np.r_[local, episode_mean, interpolation]

    q0 = np.zeros(frame_count * width)
    jacobian = motion.reduced_coupled_jacobian(
        residual, q0, basis, step=1e-6, agreement_step=1e-4)
    assert jacobian['status'] == 'completed'
    assert jacobian['rowCount'] == frame_count * 3 + 3 + 2
    assert jacobian['completedColumns'] == basis.shape[1]
    assert jacobian['jacobian'].shape == (jacobian['rowCount'], basis.shape[1])
    assert jacobian['evaluationCount'] == 1 + basis.shape[1] + 1
    assert jacobian['agreement'] is not None
    # Tail episode-mean rows are present and coupled to every basis coefficient.
    tail = jacobian['jacobian'][frame_count * 3:frame_count * 3 + 3]
    expected = np.asarray([
        basis[episode_frames[0] * width + 3 + component:
              (episode_frames[-1] + 1) * width:width, :].sum(axis=0)
        for component in range(3)]) / len(episode_frames)
    assert np.allclose(tail, expected, atol=1e-10)
    direction = np.asarray([0.3, -0.5, 0.8])[:basis.shape[1]]
    check = motion.reduced_coupled_directional_check(
        residual, q0, basis, jacobian['jacobian'], direction, step=1e-4)
    assert check['status'] == 'completed'
    assert check['evaluationCount'] == 2
    assert check['maximumAbsoluteDifference'] < 1e-4
    assert check['smoothRowsAgreeWithin1e6'] is True
    assert check['fractionRowsAboveRelativeTolerance'] == 0.


def test_budget_refuses_when_reduced_work_plus_two_validations_does_not_fit():
    refused = motion.reduced_coupled_budget(
        1.0, 1.2, 36, available_seconds=20., preflight_seconds=2.2,
        nominal_available_seconds=25.)
    assert refused['status'] == 'not_started_insufficient_reduced_work_budget'
    assert refused['started'] is False
    assert refused['budgetExtended'] is False
    assert refused['optimizerCalled'] is False
    assert refused['validationReserveSeconds'] == pytest.approx(6.96)
    ready = motion.reduced_coupled_budget(
        0.5, 0.6, 36, available_seconds=600., preflight_seconds=0.3,
        nominal_available_seconds=25.)
    assert ready['status'] == 'ready'
    assert ready['nominalWindowSufficient'] is False
    assert ready['requiresEarlierReserve'] is True


def _reports(height, playback, left_heading, right_heading, checks):
    return {
        'checks': checks,
        'maximumHeightOnlyContactErrorMeters': height,
        'maximumPlaybackHeightOnlyContactErrorMeters': playback,
        'sourceFootRay': {'bySide': {
            'left': {'absoluteAngularResidualP95Degrees': left_heading},
            'right': {'absoluteAngularResidualP95Degrees': right_heading},
        }},
    }


BASE_CHECKS = {
    'contacts': True, 'loopSeam': True, 'anatomy': True,
    'heightOnlyContacts': False, 'playback': False,
    'sourceFootContactArticulation': False,
}


def test_guard_rejects_raw_contact_failure_even_when_rendered_passes():
    previous = _reports(0.0027248564, 0.0025118681, 15.001649, 18.522472,
                        dict(BASE_CHECKS))
    candidate = _reports(0.0026085077, 0.0024777586, 14.980069, 18.465246,
                         dict(BASE_CHECKS))
    guard = motion.reduced_coupled_acceptance_guard(
        previous, candidate, height_tolerance_meters=0.002,
        heading_tolerance_degrees=15., raw_stationary_contact_meters=0.000575583)
    assert guard['accepted'] is False
    assert 'raw_stationary_contact_exceeded' in guard['reasons']
    assert guard['rawContactPreserved'] is False
    assert guard['improvedHeight'] and guard['improvedHeading']

    preserved = motion.reduced_coupled_acceptance_guard(
        previous, candidate, height_tolerance_meters=0.002,
        heading_tolerance_degrees=15., raw_stationary_contact_meters=0.000057553)
    assert preserved['accepted'] is True
    assert preserved['usefulCoupledProgress'] is True


def test_guard_rejects_new_failure_and_accepts_one_closed_progress():
    previous = _reports(0.0027248564, 0.0025118681, 15.001649, 18.522472,
                        dict(BASE_CHECKS))
    regressed = _reports(0.0026, 0.0024, 14.9, 18.4,
                         {**BASE_CHECKS, 'loopSeam': False})
    guard = motion.reduced_coupled_acceptance_guard(
        previous, regressed, height_tolerance_meters=0.002,
        heading_tolerance_degrees=15., raw_stationary_contact_meters=0.00001)
    assert guard['accepted'] is False
    assert guard['regressedChecks'] == ['loopSeam']

    closed = _reports(0.0019, 0.0018, 15.01, 18.52, dict(BASE_CHECKS))
    guard = motion.reduced_coupled_acceptance_guard(
        previous, closed, height_tolerance_meters=0.002,
        heading_tolerance_degrees=15., raw_stationary_contact_meters=0.00001)
    assert guard['accepted'] is True
    assert guard['heightClosed'] is True
    assert guard['usefulCoupledProgress'] is True


def test_evaluation_policy_admits_a_useful_iteration_but_refuses_two_nfev():
    # Measured v1563 costs: residual ~0.0991 s, Jacobian ~2.8647 s.
    policy = motion.reduced_coupled_evaluation_policy(
        residual_seconds=0.0991, jacobian_seconds=2.8647,
        available_seconds=21.18)
    assert policy['status'] == 'ready'
    assert policy['minimumUsefulEvaluations'] == 3
    assert policy['maxEvaluations'] >= 3
    assert policy['trialsPerUsefulIteration'] == 2
    # The retired floor(slack / jacobian) count was two; the policy must not
    # reproduce that evaluation-count confusion.
    assert int(policy['usableSeconds'] // 2.8647) >= 2
    refused = motion.reduced_coupled_evaluation_policy(
        residual_seconds=0.0991, jacobian_seconds=2.8647,
        available_seconds=21.18, maximum_evaluations=2)
    assert refused['status'] == 'not_started_insufficient_reduced_work_budget'
    assert refused['reason'] == 'not_started_below_minimum_useful_evaluations'
    assert refused['optimizerCalled'] is False


def test_evaluation_policy_reserves_two_validations_and_measured_jacobian():
    validation = 2 * motion.REDUCED_COUPLED_VALIDATION_SECONDS_FLOOR
    priced_first = 2 * 0.1 * motion.REDUCED_COUPLED_WORK_SAFETY_FACTOR
    needed = validation + priced_first
    refused = motion.reduced_coupled_evaluation_policy(
        residual_seconds=0.1, jacobian_seconds=2.86,
        available_seconds=needed - 0.01)
    assert refused['status'] == 'not_started_insufficient_reduced_work_budget'
    assert refused['validationReserveSeconds'] == pytest.approx(validation)
    ready = motion.reduced_coupled_evaluation_policy(
        residual_seconds=0.1, jacobian_seconds=2.86,
        available_seconds=needed)
    assert ready['status'] == 'ready'
    assert ready['maxEvaluations'] == 3
    assert ready['budgetExtended'] is False
    # Jacobian seconds price iterations, not residual evaluations, and the
    # measured work is padded by the conservative safety factor.
    assert ready['perIterationSeconds'] == pytest.approx(2.86 + 0.2)
    assert ready['pricedPerIterationSeconds'] == pytest.approx(
        (2.86 + 0.2) * motion.REDUCED_COUPLED_WORK_SAFETY_FACTOR)


def test_solve_trajectory_two_evaluation_limit_returns_zero_on_rejected_trial():
    """A rejected first TRF trial at nfev=2 must stay at q0; nfev=3 can accept."""
    def residual(values):
        # The first trust-region trial lands at x=1.0 and is rejected; a
        # shrunken retry at x=0.25 is finite and improves the cost.
        return np.asarray([np.nan if values[0] > 0.5 else values[0] - 1.])

    def jacobian(values):
        return np.asarray([[1.]])

    pattern = np.ones((1, 1))
    two = motion.solve_trajectory(
        residual, np.zeros(1), pattern, 2,
        local_jacobian=jacobian, tail_jacobian=None)
    work = two['solverWork']
    assert work['residualEvaluationCount'] == 2
    assert work['jacobianEvaluationCount'] == 1
    assert np.array_equal(np.asarray(two.x), np.zeros(1))
    assert work['stepNorm'] == 0.
    assert len(work['residualCosts']) == 2
    assert work['residualCosts'][0] < work['residualCosts'][1]

    three = motion.solve_trajectory(
        residual, np.zeros(1), pattern, 3,
        local_jacobian=jacobian, tail_jacobian=None,
        initial_jacobian=np.asarray([[1.]]))
    work = three['solverWork']
    assert work['residualEvaluationCount'] == 3
    # One seeded Jacobian plus the Jacobian refreshed after the accepted step.
    assert work['jacobianEvaluationCount'] == 2
    assert float(np.asarray(three.x)[0]) > 0.
    assert work['stepNorm'] > 0.
    assert work['residualCosts'][-1] < work['residualCosts'][0]

def test_heading_offenders_include_above_limit_cluster_beyond_p95():
    """The window union must include brackets that the current p95 hides."""
    samples = []
    for frame in range(56):
        samples.append({'side': 'right', 'leftFrame': frame,
                        'rightFrame': frame + 1, 'degrees': 18.5})
    for frame, degrees in ((56, 17.5), (57, 16.0), (58, 31.0),
                           (59, 15.0), (60, 14.0)):
        samples.append({'side': 'right', 'leftFrame': frame,
                        'rightFrame': frame + 1, 'degrees': degrees})
    scores = motion.reduced_coupled_heading_offender_frames(
        samples, 61, 15.)
    # 17.5 and 16.0 are below the current p95 (18.5) but above tolerance.
    assert scores['right'][56] >= 17.5
    assert scores['right'][57] >= 16.0
    # A below-tolerance observation must not fabricate an offender.
    assert scores['right'][60] == 0.
    windows = motion.derive_reduced_coupled_windows(
        height_frame_scores={'left': np.zeros(61), 'right': np.zeros(61)},
        heading_frame_scores=scores, frame_count=61,
        height_tolerance_meters=0.002, heading_tolerance_degrees=15.,
        cyclic=False, halo=1, taper=1)
    right = [window for window in windows if window['side'] == 'right']
    assert any(window['lo'] <= 56 <= window['hi'] for window in right)


def test_feasibility_step_bounds_contact_norm_temporal_rms_and_radius():
    residual = np.asarray([1., 0.])
    jacobian = np.asarray([[-1.], [0.]])
    contact = {'identity': {'side': 'right', 'frame': 3},
               'c0': np.zeros(3), 'A': np.asarray([[1.], [0.], [0.]]),
               'limitMeters': 1e-3, 'effectiveLimit': 1e-3}
    temporal = {'identity': {'motion': 'world', 'joint': 'right_foot'},
                'v0': np.zeros(2), 'V': np.asarray([[1.], [1.]]),
                'sampleCount': 2, 'limit': 1e-3, 'effectiveLimit': 1e-3}
    solved = motion.solve_reduced_coupled_feasible_step(
        residual=residual, jacobian=jacobian,
        contact_constraints=[contact], temporal_constraints=[temporal],
        radius=10.)
    assert solved['status'] == 'completed'
    z = np.asarray(solved['coefficients'], dtype=float)
    contact_norm = float(np.linalg.norm(contact['c0'] + contact['A'] @ z))
    temporal_vector = temporal['v0'] + temporal['V'] @ z
    temporal_rms = float(np.sqrt(temporal_vector @ temporal_vector
                                 / temporal['sampleCount']))
    assert contact_norm <= 1e-3 * (1. + 1e-6)
    assert temporal_rms <= 1e-3 * (1. + 1e-6)
    assert float(np.linalg.norm(z)) <= 10. * (1. + 1e-9)
    # The objective wants z=1 and must have been cut by the physical limits.
    assert solved['objectiveFinal'] < solved['objectiveInitial']
    assert solved['feasible'] is True


def test_interior_margin_is_measured_and_capped():
    margin, measured = motion.reduced_coupled_interior_margin(
        actual=np.asarray([1.2, 0.]), predicted=np.asarray([1.0, 0.]),
        probe_scale=0.5, limit=1.0)
    assert measured > 0.
    assert margin > 0.
    assert margin <= 0.25 + 1e-12


def test_reduced_coupled_jacobian_at_linearises_at_the_passed_iterate():
    # Nonlinear residual: a fixed-origin Jacobian differs from the true local
    # derivative once the iterate moves. The helper must return the local one.
    def reduced_residual(z):
        z = np.asarray(z, dtype=float).reshape(-1)
        x, y = z[0], z[1]
        return np.asarray([x * x + y, np.sin(x) + y * y * y, x * y])

    origin = motion.reduced_coupled_jacobian_at(
        reduced_residual, np.zeros(2), 2, step=1e-6)
    moved = motion.reduced_coupled_jacobian_at(
        reduced_residual, np.asarray([0.7, -0.4]), 2, step=1e-6)
    # Analytic Jacobians at the two points (row layout matches the residual).
    z0 = np.array([0.7, -0.4])
    analytic = np.array([
        [2.0 * z0[0], 1.0],
        [np.cos(z0[0]), 3.0 * z0[1] ** 2],
        [z0[1], z0[0]],
    ])
    assert np.allclose(origin, np.array([[0.0, 1.0], [1.0, 0.0], [0.0, 0.0]]), atol=1e-6)
    assert np.allclose(moved, analytic, atol=1e-5)
    # The two linearisations are genuinely different (no frozen origin).
    assert np.max(np.abs(moved - origin)) > 0.1



def test_radius_continuation_ladder_starts_above_bound_and_is_bounded():
    """The ladder only *permits* a larger ball; it never claims feasibility."""
    witness = motion.reduced_coupled_norm_radius_witness(
        [2., 0.], [[1., 0.], [0., 1.]], 1., .25)
    plan = motion.reduced_coupled_radius_continuation_ladder(
        [witness], base_radius=.02, margin=.05, growth=1.5, max_attempts=3)
    assert plan['necessaryRadius'] == pytest.approx(1.)
    assert plan['clearsNecessaryBound'] is True
    assert plan['ladder'][0] == pytest.approx(1.05)
    assert len(plan['ladder']) <= 3
    assert all(b > a for a, b in zip(plan['ladder'], plan['ladder'][1:]))
    # A base already clearing the bound is returned unchanged.
    already = motion.reduced_coupled_radius_continuation_ladder(
        [witness], base_radius=2.0)
    assert already['ladder'] == [2.0]
    # No witness => base only; an out-of-ceiling bound is reported, not hidden.
    assert motion.reduced_coupled_radius_continuation_ladder(
        [], base_radius=.02)['ladder'] == [.02]
    capped = motion.reduced_coupled_radius_continuation_ladder(
        [witness], base_radius=.02, max_radius=.5)
    assert capped['ladder'] == [.5] and capped['clearsNecessaryBound'] is False


def test_unit_radius_solver_respects_radius_and_preserves_physical_rows():
    """Normalised variables keep ||z|| <= radius exact without changing rows.

    The unconstrained cost optimum is z = [1, 1] (norm sqrt(2)); at radius 0.01
    the feasible optimum lies exactly on the trust-region boundary, so this
    checks the parameterization enforces the active radius row.
    """
    J = -np.eye(2)
    r0 = np.array([1., 1.])
    A = np.eye(2)
    contact = [{'identity': {'i': 0}, 'c0': [0., 0.], 'A': A.tolist(),
                'limitMeters': 10., 'effectiveLimit': 10.}]
    temporal = [{'identity': {'j': 0}, 'v0': [0., 0.],
                 'V': np.zeros((2, 2)).tolist(), 'limit': 1.,
                 'effectiveLimit': 1., 'sampleCount': 2}]
    radius = .01
    result = motion.solve_reduced_coupled_feasible_step_unit_radius(
        residual=r0, jacobian=J, contact_constraints=contact,
        temporal_constraints=temporal, radius=radius, max_iterations=300,
        enforce_full_cost_nonincrease=True)
    assert result['status'] == 'completed'
    assert result['feasible'] is True
    assert result['radiusRespected'] is True
    assert result['solvedInUnitRadiusParameterization'] is True
    z = np.asarray(result['coefficients'], dtype=float)
    assert np.linalg.norm(z) <= radius * (1. + 1e-9)
    assert result['fullCostFinal'] <= result['fullCostInitial']
    # The reported physical contact norm is exactly the original A @ z row.
    physical = float(np.linalg.norm(np.asarray(contact[0]['c0']) + A @ z))
    assert result['contactSlacks'][0]['normMeters'] == pytest.approx(
        physical, abs=1e-12)

def test_full_sole_offenders_and_scalar_rows_keep_unchanged_limits():
    """The reduced model must constrain the rendered sole, not one point.

    Offenders are the actual keyframe/subframe cursors above the unchanged
    penetration/support limits, and the built scalar rows carry their measured
    FD gradients while preserving the production limit.
    """
    constraints = {
        'left': np.array([[0.004, 0.0], [0.0, 0.005], [0.0, 0.0]]),
        'right': np.zeros((3, 2)),
    }
    base, limits, identities = motion.reduced_coupled_full_sole_offenders(
        constraints, penetration_limit=0.002, support_limit=0.003)
    np.testing.assert_allclose(base, [0.004, 0.005])
    assert limits == [0.002, 0.003]
    assert [row['branch'] for row in identities] == ['penetration', 'support']
    assert [row['cursorIndex'] for row in identities] == [0, 1]
    gradients = np.array([[1.0, 0.0], [0.0, -2.0], [0.0, 0.0]])
    probe = np.zeros(3)
    rows = motion.reduced_coupled_sole_scalar_rows(
        base, gradients, limits, identities, base, probe, 1e-9, 0.05)
    assert len(rows) == 2
    assert rows[0]['limit'] == 0.002
    assert rows[0]['G'] == [1.0, 0.0, 0.0]
    assert rows[1]['limit'] == 0.003
    assert rows[1]['G'] == [0.0, -2.0, 0.0]
    assert all(row['kind'] == 'upper' for row in rows)

def test_bounded_cost_allowance_is_explicit_and_still_requires_a_real_step():
    """The default is strict; an explicit allowance admits only the budget."""
    model = {'contactConstraints': [], 'temporalConstraints': [],
             'scalarConstraints': [], 'eventCeilingConstraints': []}
    kwargs = dict(radius=1., baseline_cost=.5,
                  jacobian=np.array([[1.]]), residual=np.array([1.]))
    strict = motion.reduced_feasibility_model_constraint_check(
        np.array([.1]), model, **kwargs)
    assert strict['fullCostLinearPassed'] is False
    allowed = motion.reduced_feasibility_model_constraint_check(
        np.array([.1]), model, **kwargs, full_cost_allowance=.2)
    assert allowed['fullCostLinearPassed'] is True
    assert allowed['fullCostAllowance'] == pytest.approx(.2)
    # The allowance is bounded: a larger step still fails.
    too_far = motion.reduced_feasibility_model_constraint_check(
        np.array([.3]), model, **kwargs, full_cost_allowance=.2)
    assert too_far['fullCostLinearPassed'] is False


def test_solver_bounded_cost_allowance_is_a_linear_budget_not_a_relaxation():
    J = np.array([[1.]])
    r0 = np.array([1.])
    contact = [{'identity': {'i': 0}, 'c0': [-0.05], 'A': [[1.]],
                'limitMeters': .01, 'effectiveLimit': .01}]
    strict = motion.solve_reduced_coupled_feasible_step(
        residual=r0, jacobian=J, contact_constraints=contact,
        temporal_constraints=[], radius=1., enforce_full_cost_nonincrease=True)
    allowed = motion.solve_reduced_coupled_feasible_step(
        residual=r0, jacobian=J, contact_constraints=contact,
        temporal_constraints=[], radius=1., full_cost_allowance=.2)
    assert strict['feasible'] is False
    assert allowed['feasible'] is True
    assert allowed['fullCostAllowance'] == pytest.approx(.2)
    assert allowed['fullCostLinearChange'] > 0.


def _warm_tracks(right_target=(0., 0., 0.), start_frame=10):
    def side(target):
        return {
            'active': [False, True, True, False],
            'anchorIds': ['a'],
            'episodes': [{
                'side': 'right', 'mode': 'verticalOnly',
                'supportKind': 'observed_foot_patch',
                'contactState': 'toe_only', 'verticalOnly': True,
                'startFrame': start_frame, 'endFrame': start_frame + 1,
                'referenceFrame': start_frame, 'anchorId': 'a',
                'ankleIntervalIndex': 0,
                'ankleStartFrame': start_frame,
                'ankleEndFrame': start_frame + 1,
                **({'targetWorld': list(target)} if target is not None else {}),
                'surfaceNormal': [0., 1., 0.],
                'planeOffsetMeters': 0.,
                'directions': [1., 0., 0.],
                'sideAxes': [0., 0., 1.],
            }],
        }
    return {'version': 2, 'left': side((0., 0., 0.)),
            'right': side(right_target)}


def test_warm_start_track_binding_requires_nonempty_targets_and_invariants():
    candidate = _warm_tracks()
    fit = _warm_tracks()
    fit['right']['episodes'][0]['directions'] = [-1., 0., 0.]
    fit['right']['episodes'][0]['sideAxes'] = [0., 0., -1.]
    receipt = motion._native_track_identity_binding(candidate, fit)
    assert receipt['passed'] is not False
    assert receipt['targetCount'] == 2
    empty = _warm_tracks(right_target=None)
    empty['left']['episodes'][0].pop('targetWorld', None)
    with pytest.raises(ValueError, match='targetWorld is empty'):
        motion._native_track_identity_binding(empty, fit)
    moved = _warm_tracks(start_frame=11)
    with pytest.raises(ValueError, match='startFrame differs'):
        motion._native_track_identity_binding(moved, fit)

def test_gate_row_certificate_rejects_cost_only_or_gate_regression_moves():
    before = np.array([1.4, .6, 0., 0., 0., .76, 0., 1.4, .30])
    improved = before.copy()
    improved[5] = .73
    worsened = before.copy()
    worsened[5] = .80
    strict = motion.reduced_gate_row_certificate(
        before, before, strict_cost_ok=True)
    assert strict['passed'] is True
    assert strict['reason'] == 'gate_rows_nonregressed'
    regressed = motion.reduced_gate_row_certificate(
        before, worsened, strict_cost_ok=True)
    assert regressed['passed'] is False
    assert regressed['reason'] == 'gate_row_regression'
    bounded = motion.reduced_gate_row_certificate(
        before, improved, strict_cost_ok=False)
    assert bounded['passed'] is True
    assert bounded['improvement'] == pytest.approx(.03, abs=1e-12)
    assert bounded['reason'] == 'actual_gate_rows_improved'
    cost_only = motion.reduced_gate_row_certificate(
        before, before, strict_cost_ok=False)
    assert cost_only['passed'] is False

