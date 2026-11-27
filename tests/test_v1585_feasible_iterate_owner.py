"""v1585: feasibility-preserving Phase-I retention/keep-feasible tests.

These tests exercise the actual SciPy PreparedConstraint/CanonicalConstraint
keep-feasible domain and the iteration-retention/timeout accounting through a
fake optimizer.  No real ``minimize`` invocation is made.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from scipy.optimize import LinearConstraint, NonlinearConstraint
from scipy.optimize._constraints import PreparedConstraint
from scipy.optimize._trustregion_constr.canonical_constraint import (
    CanonicalConstraint,
)

from exercise_motion_pkg import controlled_motion as cm

ROOT = Path(__file__).resolve().parents[1]
MODEL_PATH = ROOT / '.scratch/v1582-scaled-feasible-phase/model-complete.json'
RADIUS = 0.03


@pytest.fixture(scope='module')
def model():
    return json.loads(MODEL_PATH.read_text(encoding='utf-8'))


@pytest.fixture(scope='module')
def program(model):
    return cm.ReducedCoupledScaledFeasibilityProgram(model, radius=RADIUS)


def _synthetic_model():
    return {
        'contactConstraints': [{
            'identity': {'family': 'synthetic_contact'},
            'effectiveLimit': 1.0,
            'limitMeters': 1.0,
            'c0': [0.0, 0.0, 0.0],
            'A': [[1.0, 0.0], [0.0, 1.0], [0.0, 0.0]],
        }],
        'temporalConstraints': [],
        'scalarConstraints': [
            {'identity': {'family': 'heading', 'side': 'right'},
             'g0': 15.2, 'G': [1.0, 0.0], 'limit': 15.0},
            {'identity': {'family': 'heading', 'side': 'left'},
             'g0': 0.0, 'G': [1.0, 0.0], 'limit': 0.0},
            {'identity': {'family': 'height'},
             'g0': 0.0, 'G': [0.0, 1.0], 'limit': 1.0},
        ],
        'eventCeilingConstraints': [],
        'epigraphConstraints': [],
        'primaryObjective': {},
    }


def _affine_ids(program):
    return [row.row_id for row in program.rows if row.is_affine]


def test_keep_feasible_mask_excludes_certified_boundary_rows(program):
    mask, boundary, certificate = cm.reduced_coupled_phase1_keep_feasible_mask(
        program, program.initial_x())
    assert certificate['feasible'] is True
    # Boundary/roundoff rows cannot be keep-feasible for the IPM barrier.
    assert 'heading:right:elastic' in boundary
    assert 'heading:left' in boundary
    assert 'event_ceiling:right_foot:15:magnitude' in boundary
    for row_id in boundary:
        assert mask[row_id] is False
    # Strictly interior hard rows are legitimately keep-feasible.
    for row_id in ('radius:euclidean', 'height'):
        assert mask[row_id] is True, row_id
    assert any(mask[row_id] for row_id in _affine_ids(program)
               if row_id not in boundary)


def test_actual_scipy_constraints_carry_per_row_keep_feasible_domain(program):
    x0 = program.initial_x()
    mask, boundary, _ = cm.reduced_coupled_phase1_keep_feasible_mask(program, x0)
    constraints = program.constraints(keep_feasible=True,
                                      keep_feasible_mask=mask)
    affine_rows = [row for row in program.rows if row.is_affine]
    nonlinear_rows = [row for row in program.rows if not row.is_affine]

    linear = [item for item in constraints if isinstance(item, LinearConstraint)]
    assert len(linear) == 1
    np.testing.assert_array_equal(
        np.asarray(linear[0].keep_feasible, dtype=bool),
        np.asarray([mask[row.row_id] for row in affine_rows], dtype=bool))

    nonlinear = [item for item in constraints
                 if isinstance(item, NonlinearConstraint)]
    assert len(nonlinear) == len(nonlinear_rows)
    for item, row in zip(nonlinear, nonlinear_rows):
        assert bool(item.keep_feasible) == bool(mask[row.row_id]), row.row_id

    # Real SciPy prepared/canonical path: the canonical keep_feasible vector
    # mirrors the row domain and constructing it at the exact boundary is safe
    # because boundary rows are not marked keep-feasible.
    for item in constraints:
        prepared = PreparedConstraint(item, x0, sparse_jacobian=False)
        canonical = CanonicalConstraint.from_PreparedConstraint(prepared)
        eq_values, ineq_values = canonical.fun(x0)
        assert np.all(np.isfinite(eq_values))
        assert np.all(np.isfinite(ineq_values))
        assert canonical.keep_feasible.size == canonical.n_ineq
    boundary_nonlinear = [row.row_id for row in nonlinear_rows
                          if row.row_id in boundary]
    assert boundary_nonlinear
    for row_id in boundary_nonlinear:
        assert mask[row_id] is False


def test_default_constraints_remain_unchanged(program):
    default = program.constraints()
    flagged = program.constraints(keep_feasible=False)
    assert len(default) == len(flagged)
    linear = [item for item in default if isinstance(item, LinearConstraint)][0]
    assert not np.any(np.asarray(linear.keep_feasible, dtype=bool))
    for item in default:
        if isinstance(item, NonlinearConstraint):
            assert bool(item.keep_feasible) is False


def test_jacobian_and_weighted_hessian_still_match_rows(program):
    x = program.initial_x()
    for item in program.constraints(keep_feasible=True,
                                    keep_feasible_mask={
                                        row.row_id: False for row in program.rows}):
        if not isinstance(item, NonlinearConstraint):
            continue
        jac = np.asarray(item.jac(x), dtype=float).reshape(-1)
        assert np.all(np.isfinite(jac))
        hess = np.asarray(item.hess(x, np.asarray([1.5])), dtype=float)
        assert hess.shape == (program.dimension, program.dimension)
        assert np.all(np.isfinite(hess))


class _State:
    def __init__(self, x, nit):
        self.x = np.asarray(x, dtype=float)
        self.nit = int(nit)
        self.tr_radius = 0.5
        self.barrier_parameter = 1e-3
        self.optimality = 0.01
        self.constr_violation = 0.0


class _Result:
    def __init__(self, x, success=False, status=0, nit=0):
        self.x = np.asarray(x, dtype=float)
        self.success = success
        self.status = status
        self.nit = nit
        self.message = 'fake optimizer termination'
        self.constr_violation = 0.0
        self.optimality = 0.5


def _fake_minimize(sequence, final_x, raise_error=None):
    def fake(fun, x0, jac=None, hess=None, bounds=None, constraints=None,
             options=None, callback=None):
        assert options['maxiter'] > 0
        fun(x0)
        jac(x0)
        for nit, x in enumerate(sequence, start=1):
            if callback is not None:
                state = _State(x, nit)
                # Actual SciPy trust-constr contract: callback(x, state).
                callback(state.x, state)
        if raise_error is not None:
            raise raise_error
        return _Result(final_x, nit=len(sequence))
    return fake


def test_fake_optimizer_retains_best_certified_iterate_not_last():
    model = _synthetic_model()
    program = cm.ReducedCoupledScaledFeasibilityProgram(model, radius=RADIUS)
    x0 = program.initial_x()
    right = next(row for row in program.rows
                 if row.row_id == 'heading:right:elastic')
    assert abs(right.value(x0)) <= 1e-12
    feasible_improved = x0.copy()
    feasible_improved[0] = -1.0
    feasible_improved[2] = 0.18
    infeasible_last = x0.copy()
    infeasible_last[0] = 1.5
    infeasible_last[2] = 0.05
    assert program.certificate(feasible_improved)['feasible'] is True
    assert program.certificate(infeasible_last)['feasible'] is False

    counter = {}
    report = cm.solve_reduced_coupled_feasible_phase1(
        residual=None, jacobian=None, model=model, radius=RADIUS,
        max_iterations=5, feasibility_preserving=True,
        optimizer_call_counter=counter,
        minimize_function=_fake_minimize(
            [x0, feasible_improved, infeasible_last], infeasible_last))

    assert counter['optimizerCalls'] == 1
    assert report['status'] == 'phase1_primal_feasible'
    assert report['retainedBestPrimal'] is True
    assert report['retainedBestSource'] == 'callback'
    assert report['headingElasticDegrees'] == pytest.approx(0.18)
    assert report['lastOptimizerPrimalFeasible'] is False
    np.testing.assert_allclose(
        np.asarray(report['scaledCoefficients'], dtype=float),
        feasible_improved)
    assert report['trace']
    entry = report['trace'][0]
    for key in ('hDegrees', 'maxPrimalViolation', 'worstRow',
                'trustRadius', 'barrierParameter', 'optimality', 'retained'):
        assert key in entry
    assert report['retention']['bestSource'] == 'callback'
    # The raw minimum-h observed iterate is the infeasible last one; the
    # retained best is the independently certified feasible iterate.
    assert report['retention']['observedMinHFeasible'] is False
    assert report['retention']['bestH'] == pytest.approx(0.18)


def test_fake_optimizer_timeout_retains_feasible_iterate_and_counts_call():
    model = _synthetic_model()
    program = cm.ReducedCoupledScaledFeasibilityProgram(model, radius=RADIUS)
    x0 = program.initial_x()
    feasible_improved = x0.copy()
    feasible_improved[0] = -1.0
    feasible_improved[2] = 0.18
    counter = {}
    report = cm.solve_reduced_coupled_feasible_phase1(
        residual=None, jacobian=None, model=model, radius=RADIUS,
        max_iterations=5, feasibility_preserving=True,
        optimizer_call_counter=counter,
        minimize_function=_fake_minimize(
            [x0, feasible_improved], None, raise_error=TimeoutError('late')))
    assert counter['optimizerCalls'] == 1
    assert report['status'] == 'phase1_primal_feasible_deadline_retained'
    assert report['headingElasticDegrees'] == pytest.approx(0.18)
    assert report['retention']['recordedIterations'] >= 2


def test_fake_optimizer_exception_keeps_attempt_counted():
    model = _synthetic_model()
    counter = {}
    report = cm.solve_reduced_coupled_feasible_phase1(
        residual=None, jacobian=None, model=model, radius=RADIUS,
        max_iterations=5, feasibility_preserving=True,
        optimizer_call_counter=counter,
        minimize_function=_fake_minimize([], None,
                                         raise_error=RuntimeError('boom')))
    assert counter['optimizerCalls'] == 1
    assert report['status'] == 'solver_error'
    assert 'boom' in report['error']
