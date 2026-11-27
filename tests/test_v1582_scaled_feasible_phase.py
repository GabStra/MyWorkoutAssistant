"""v1582 scaled feasible phase: initialization, scaling, derivatives, counting.

No real optimizer is invoked: every solver test injects a stub minimize.
"""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from exercise_motion_pkg.controlled_motion import (
    REDUCED_COUPLED_PHASE1_HEADING_REFERENCE_DEGREES,
    ReducedCoupledScaledFeasibilityProgram,
    _reduced_phase1_independent_row_values,
    reduced_coupled_epigraph_branch_values_at_zero,
    reduced_coupled_scaled_derivative_check,
    reduced_coupled_zero_point_certificate,
    reduced_feasibility_model_constraint_check,
    reduced_primal_row_tolerance,
    solve_reduced_coupled_feasible_phase1,
)

RADIUS = 0.1
COLUMNS = 2


def _epigraph_branch(vector, floor=0.001, rhs=0.0, A=None):
    if A is None:
        A = [[1.0, 0.0], [0.0, 1.0], [0.0, 0.0]]
    return {
        'vector': list(vector), 'A': A, 'floorMeters': float(floor),
        'physicalRightHandSideMeters': float(rhs),
        'branch': 'magnitude',
    }


def _model(*, right_g0=15.2, right_limit=15.0, left_g0=13.0,
           left_limit=13.0, height_g0=0.001, height_limit=0.002,
           epigraph_vectors=(0.007445294253077334, 0.006)):
    return {
        'contactConstraints': [{
            'identity': {'clock': 'keyframe', 'side': 'right', 'frame': 0},
            'c0': [0.0001, 0.0, 0.0],
            'A': [[1.0, 0.0], [0.0, 1.0], [0.0, 0.0]],
            'limitMeters': 0.0005,
            'effectiveLimit': 0.00049,
        }],
        'temporalConstraints': [{
            'identity': {'motion': 'world', 'joint': 'pelvis'},
            'v0': [0.01, 0.0, 0.0],
            'V': [[0.5, 0.0], [0.0, 0.5], [0.0, 0.0]],
            'sampleCount': 10,
            'limit': 0.1,
            'effectiveLimit': 0.09,
        }],
        'scalarConstraints': [
            {'identity': {'family': 'heading', 'side': 'left',
                          'quantity': 'p95'},
             'units': 'degrees', 'kind': 'upper',
             'g0': left_g0, 'G': [10.0, 0.0], 'limit': left_limit},
            {'identity': {'family': 'heading', 'side': 'right',
                          'quantity': 'p95'},
             'units': 'degrees', 'kind': 'upper',
             'g0': right_g0, 'G': [20.0, -5.0], 'limit': right_limit},
            {'identity': {'family': 'height', 'quantity': 'ankle'},
             'units': 'meters', 'kind': 'upper',
             'g0': height_g0, 'G': [0.01, 0.0], 'limit': height_limit},
        ],
        'eventCeilingConstraints': [{
            'identity': {'joint': 'right_foot', 'metricSampleIndex': 15},
            'normKind': 'finite_vector_norm', 'branch': 'magnitude',
            'vector': [0.001, 0.0, 0.0],
            'A': [[1.0, 0.0], [0.0, 1.0], [0.0, 0.0]],
            'radiusMeters': 0.005,
            'physicalRightHandSideMeters': 0.004,
            'floorMeters': 0.001,
        }],
        'epigraphConstraints': [{
            'identity': {'family': 'event', 'joint': 'right_foot',
                         'metricSampleIndex': 15},
            'value0': max(epigraph_vectors),
            'gradient': [1.0, 0.0],
            'normBranches': {
                'magnitude': _epigraph_branch([epigraph_vectors[0], 0.0, 0.0], floor=0.001),
                'vector': _epigraph_branch(
                    [epigraph_vectors[1], 0.0, 0.0], floor=0.002,
                    rhs=0.0, A=[[0.5, 0.0], [0.0, 0.5], [0.0, 0.0]]),
            },
        }],
        'primaryObjective': {'baselineValue': max(epigraph_vectors)},
    }


def test_zero_epigraph_initializes_to_assembled_branch_max():
    model = _model()
    values = reduced_coupled_epigraph_branch_values_at_zero(model)
    assert values['t0'] == pytest.approx(7.445294253077334, rel=1e-15)
    assert len(values['rows']) == 2
    # Known counterexample: t=0 is infeasible for the same assembled branches.
    at_zero = _reduced_phase1_independent_row_values(
        model, z=np.zeros(COLUMNS), t=0.0, radius=RADIUS)
    epigraph = [row for row in at_zero if row['family'] == 'epigraph_branch']
    assert min(row['value'] for row in epigraph) < -7.0
    at_t0 = _reduced_phase1_independent_row_values(
        model, z=np.zeros(COLUMNS), t=values['t0'], radius=RADIUS)
    epigraph_t0 = [row for row in at_t0 if row['family'] == 'epigraph_branch']
    assert min(row['value'] for row in epigraph_t0) >= -1e-12
    program = ReducedCoupledScaledFeasibilityProgram(model, radius=RADIUS)
    certificate = program.certificate()
    assert certificate['minimax']['t0'] == pytest.approx(values['t0'])
    assert certificate['bounds']['t'] == pytest.approx(values['t0'])


def test_heading_elastic_initialization_and_strict_final_admission_unchanged():
    model = _model(right_g0=15.373163558296712, right_limit=15.0)
    program = ReducedCoupledScaledFeasibilityProgram(model, radius=RADIUS)
    assert program.h0 == pytest.approx(0.373163558296712, rel=1e-12)
    assert program.initial_x()[COLUMNS] == pytest.approx(program.h0)
    certificate = program.certificate()
    right_row = next(row for row in certificate['rows']
                     if row['id'] == 'heading:right:elastic')
    assert right_row['normalizedSlack'] == pytest.approx(0.0, abs=1e-12)
    # Phase I continuation is explicit; the final strict gate is untouched.
    assert certificate['headingElastic']['finalStrictAdmissionLimitDegrees'] == (
        REDUCED_COUPLED_PHASE1_HEADING_REFERENCE_DEGREES)
    assert certificate['headingElastic']['finalAdmissionUnchanged'] is True
    assert certificate['headingElastic']['elasticRightLimitDegrees'] == (
        pytest.approx(15.373163558296712))
    # Left heading remains the unchanged hard model row at its own limit.
    left_row = next(row for row in certificate['rows']
                    if row['id'] == 'heading:left')
    assert left_row['physical']['limit'] == pytest.approx(13.0)
    # If the baseline already passes, the harder existing row is preserved.
    passing = _model(right_g0=14.9, right_limit=14.89)
    passing_program = ReducedCoupledScaledFeasibilityProgram(
        passing, radius=RADIUS)
    assert passing_program.h0 == pytest.approx(0.0)
    assert passing_program.strict_right_limit == pytest.approx(14.89)


def test_scaled_jacobian_and_hessian_match_finite_differences():
    model = _model()
    residual = np.array([0.3, -0.2, 0.1])
    jacobian = np.array([[1.0, 0.0], [0.0, 1.0], [0.5, -0.5]])
    program = ReducedCoupledScaledFeasibilityProgram(
        model, radius=RADIUS, residual=residual, jacobian=jacobian)
    check = reduced_coupled_scaled_derivative_check(
        program, step=1e-6, relative_tolerance=1e-4,
        absolute_tolerance=1e-7)
    assert check['nonsmoothRowIds'] == []
    assert check['maximumRelativeJacobianError'] < 1e-5
    assert check['maximumRelativeHessianError'] < 1e-3
    assert all(row['jacobianPassed'] and row['hessianPassed']
               for row in check['rows'])
    # Scaling is explicit and objective is normalized h only.
    rows = {row.row_id: row for row in program.rows}
    assert rows['heading:left'].scale == pytest.approx(1. / 15.)
    assert rows['height'].scale == pytest.approx(1. / 0.002)
    assert program.objective(np.array([0.0, 0.0, 3.0])) == pytest.approx(0.2)
    assert program.objective_gradient(np.zeros(3))[COLUMNS] == pytest.approx(
        1. / 15.)


def test_zero_norm_epigraph_is_reported_not_smoothed():
    model = _model()
    spec = model['epigraphConstraints'][0]['normBranches']['magnitude']
    spec['vector'] = [0.0, 0.0, 0.0]
    program = ReducedCoupledScaledFeasibilityProgram(model, radius=RADIUS)
    nonsmooth = program.nonsmooth_row_ids(program.initial_x())
    assert nonsmooth == ['epigraph:right_foot:15:magnitude']
    check = reduced_coupled_scaled_derivative_check(program)
    assert check['passed'] is False
    assert check['nonsmoothRowIds'] == nonsmooth


def test_physical_row_tolerance_is_stricter_than_both_former_gates():
    limit = 0.00048185300006740395
    unified = reduced_primal_row_tolerance(limit)
    former_model = 1e-6 * max(1., abs(limit))
    former_solver = 1e-6 * max(abs(limit), 1e-9)
    assert unified <= former_model
    assert unified <= former_solver
    assert reduced_primal_row_tolerance(1.0, dimensionless=True) == 1e-6
    # The shared model check now uses that stricter physical tolerance.
    model = {
        'contactConstraints': [{
            'identity': {'side': 'right'},
            'c0': [limit + 4e-10, 0.0, 0.0],
            'A': [[0.0, 0.0], [0.0, 0.0], [0.0, 0.0]],
            'limitMeters': limit, 'effectiveLimit': limit,
        }],
        'temporalConstraints': [], 'scalarConstraints': [],
        'eventCeilingConstraints': [],
    }
    passed = reduced_feasibility_model_constraint_check(
        np.zeros(2), model, radius=RADIUS)
    assert passed['passed'] is True
    model['contactConstraints'][0]['c0'] = [limit + 1e-9, 0.0, 0.0]
    failed = reduced_feasibility_model_constraint_check(
        np.zeros(2), model, radius=RADIUS)
    assert failed['passed'] is False


def _stub(x_value):
    return SimpleNamespace(
        x=np.asarray(x_value, dtype=float), success=True, status=0,
        message='stub', nit=0, constr_violation=0., optimality=0.)


def test_optimizer_is_counted_before_minimize_and_on_exception():
    model = _model()
    residual = np.zeros(3)
    jacobian = np.zeros((3, COLUMNS))
    counter = {'optimizerCalls': 2}

    def _raise(*args, **kwargs):
        raise RuntimeError('stub failure')

    report = solve_reduced_coupled_feasible_phase1(
        residual=residual, jacobian=jacobian, model=model, radius=RADIUS,
        optimizer_call_counter=counter, minimize_function=_raise)
    assert report['status'] == 'solver_error'
    assert report['optimizerCalled'] is True
    assert report['optimizerCalls'] == 3
    assert counter['optimizerCalls'] == 3

    counter['optimizerCalls'] = 0
    x_ok = np.zeros(COLUMNS + 1)
    x_ok[COLUMNS] = 0.2
    report_ok = solve_reduced_coupled_feasible_phase1(
        residual=residual, jacobian=jacobian, model=model, radius=RADIUS,
        optimizer_call_counter=counter,
        minimize_function=lambda *a, **k: _stub(x_ok))
    assert report_ok['optimizerCalled'] is True
    assert counter['optimizerCalls'] == 1
    assert report_ok['status'] == 'phase1_primal_feasible'
    assert report_ok['secondaryObjectiveDeferred']['phaseIIAuthorized'] is False


def test_excluded_zero_point_does_not_count_an_optimizer_call():
    model = _model()
    model['contactConstraints'][0]['c0'] = [0.01, 0.0, 0.0]
    counter = {'optimizerCalls': 0}
    report = solve_reduced_coupled_feasible_phase1(
        residual=np.zeros(3), jacobian=np.zeros((3, COLUMNS)),
        model=model, radius=RADIUS, optimizer_call_counter=counter,
        minimize_function=lambda *a, **k: pytest.fail('optimizer must not run'))
    assert report['status'] == 'not_started_q0_excluded_by_effective_margins'
    assert report['optimizerCalled'] is False
    assert counter['optimizerCalls'] == 0
    assert 'contact:0' in report['excludedRows'][0]


def test_zero_point_certificate_checks_independent_rows():
    model = _model()
    program = ReducedCoupledScaledFeasibilityProgram(model, radius=RADIUS)
    independent = _reduced_phase1_independent_row_values(
        model, z=np.zeros(COLUMNS), t=program.t0, radius=RADIUS,
        h=program.h0)
    certificate = reduced_coupled_zero_point_certificate(
        program, independent_values=independent)
    assert certificate['independentRowCheck']['passed'] is True
    assert certificate['passed'] is True
    assert certificate['epigraph']['t0'] == pytest.approx(program.t0)


def _finite_cost_synthetic_model():
    return {
        'contactConstraints': [{
            'identity': {'family': 'contact', 'side': 'right'},
            'c0': [0.0, 0.0, 0.0],
            'A': [[1.0, 0.0], [0.0, 1.0], [0.3, 0.2]],
            'limitMeters': 1.0, 'effectiveLimit': 1.0,
        }],
        'temporalConstraints': [],
        'scalarConstraints': [
            {'identity': {'family': 'heading', 'side': 'right'},
             'g0': 20.0, 'G': [1.0, 0.0], 'limit': 15.0, 'kind': 'upper'},
            {'identity': {'family': 'heading', 'side': 'left'},
             'g0': 10.0, 'G': [0.0, 1.0], 'limit': 11.0, 'kind': 'upper'},
            {'identity': {'family': 'height'},
             'g0': 0.0, 'G': [0.5, 0.5], 'limit': 0.002, 'kind': 'upper'},
        ],
        'eventCeilingConstraints': [],
        'epigraphConstraints': [],
    }


def test_finite_cost_row_is_generic_across_dimension_radius_and_phase1_mode():
    """Small 2-column Phase-I program: the finite row is generic, not model-specific.

    Covers a different dimension/radius/mode than the captured event program and
    both signs: a cost-decreasing step passes and a cost-increasing step fails.
    """
    model = _finite_cost_synthetic_model()
    residual = np.array([1.0, 2.0, -1.0])
    jacobian = np.array([[1.0, 0.0], [0.0, 1.0], [0.5, -0.5]])
    anchor_cost = 0.5 * float(residual @ residual)
    values = []
    for radius in (0.01, 0.1):
        program = ReducedCoupledScaledFeasibilityProgram(
            model, radius=radius, residual=residual, jacobian=jacobian)
        row = next(item for item in program.rows
                   if item.row_id == 'full_cost:nonincrease')
        assert row.family == 'cost_finite_quadratic'
        x_zero = np.zeros(program.dimension)
        assert row.value(x_zero) == pytest.approx(0., abs=1e-15)
        gradient = jacobian.T @ residual
        z_down = -1e-4 * gradient / np.linalg.norm(gradient)
        z_up = +1e-2 * gradient / np.linalg.norm(gradient)
        x_down = np.concatenate([z_down / radius, [0.0]])
        x_up = np.concatenate([z_up / radius, [0.0]])
        assert row.value(x_down) > 0.
        assert row.value(x_up) < 0.
        gate_down = reduced_feasibility_model_constraint_check(
            z_down, model, radius=radius, baseline_cost=anchor_cost,
            jacobian=jacobian, residual=residual)
        gate_up = reduced_feasibility_model_constraint_check(
            z_up, model, radius=radius, baseline_cost=anchor_cost,
            jacobian=jacobian, residual=residual)
        assert gate_down['fullCostQuadraticPassed'] is True
        assert gate_up['fullCostQuadraticPassed'] is False
        values.append(float(row.value(x_down)))
    # Same z must give the same relative cost row value at both radii.
    assert values[0] == pytest.approx(values[1], rel=0., abs=1e-14)
