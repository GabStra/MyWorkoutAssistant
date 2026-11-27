"""v1584: actual SciPy Hessian callback contract for the Phase-I program.

The v1583 failure bound SciPy's multiplier vector to the row-closure default,
so ``constraint.hess(x, v)`` crashed before any iteration. These tests use the
actual persisted v1582 model and SciPy's real ``NonlinearConstraint`` /
``PreparedConstraint`` / ``CanonicalConstraint`` path. They do not invoke an
optimizer.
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
def program():
    model = json.loads(MODEL_PATH.read_text(encoding='utf-8'))
    return cm.ReducedCoupledScaledFeasibilityProgram(model, radius=RADIUS)


def _nonlinear_pairs(program):
    constraints = [item for item in program.constraints()
                   if isinstance(item, NonlinearConstraint)]
    rows = [row for row in program.rows if not row.is_affine]
    assert len(constraints) == len(rows)
    return list(zip(constraints, rows))


def _multiplier(value):
    return np.asarray([value], dtype=float)


def test_actual_scipy_hess_contract_is_multiplier_weighted(program):
    x = program.initial_x()
    pairs = _nonlinear_pairs(program)
    assert pairs, 'model must expose nonlinear Phase-I rows'
    assert any(isinstance(item, LinearConstraint) for item in program.constraints())

    for constraint, row in pairs:
        base = np.asarray(row.hessian(x), dtype=float)
        assert base.shape == (program.dimension, program.dimension)
        for weight in (0.0, 1.0, -2.5):
            hessian = np.asarray(constraint.hess(x, _multiplier(weight)),
                                 dtype=float)
            assert hessian.shape == (program.dimension, program.dimension)
            assert np.issubdtype(hessian.dtype, np.floating)
            assert np.all(np.isfinite(hessian))
            np.testing.assert_allclose(
                hessian, weight * base, rtol=1e-12, atol=1e-12,
                err_msg='row %s' % row.row_id)

    # The real SciPy contract requires the multiplier argument; the former
    # one-argument closure must no longer be accepted.
    with pytest.raises(TypeError):
        pairs[0][0].hess(x)


def test_multiple_rows_keep_their_own_closure_identity(program):
    x = program.initial_x()
    pairs = _nonlinear_pairs(program)
    matrices = []
    for constraint, row in pairs:
        hessian = np.asarray(constraint.hess(x, _multiplier(1.0)), dtype=float)
        np.testing.assert_allclose(
            hessian, np.asarray(row.hessian(x), dtype=float),
            rtol=1e-12, atol=1e-12, err_msg='row %s' % row.row_id)
        matrices.append(hessian)
    # Guard against a late-binding closure that applies the last row to all.
    assert any(not np.array_equal(matrices[0], matrix)
               for matrix in matrices[1:])


def test_prepared_and_canonical_constraint_hess_path(program):
    x = program.initial_x()
    constraint, row = _nonlinear_pairs(program)[0]
    prepared = PreparedConstraint(constraint, x, sparse_jacobian=False)
    canonical = CanonicalConstraint.from_PreparedConstraint(prepared)
    # _greater_to_canonical maps v_ineq -> cfun.hess(x, -v_ineq), so pass
    # v_ineq = +2.5 to exercise a cfun multiplier of -2.5.
    weighted = np.asarray(
        canonical.hess(x, np.empty(0), np.asarray([2.5])), dtype=float)
    assert weighted.shape == (program.dimension, program.dimension)
    assert np.all(np.isfinite(weighted))
    np.testing.assert_allclose(
        weighted, -2.5 * np.asarray(row.hessian(x), dtype=float),
        rtol=1e-12, atol=1e-12)


def test_finite_difference_weighted_hess_vector(program):
    x = program.initial_x()
    direction = np.linspace(-0.5, 0.5, program.dimension, dtype=float)
    direction /= np.linalg.norm(direction)
    step = 1e-6
    weight = -1.75
    checked = 0
    for constraint, row in _nonlinear_pairs(program):
        if not (isinstance(row, (cm._SquaredBallFeasibilityRow,
                                 cm._NormEpigraphFeasibilityRow,
                                 cm._RadiusFeasibilityRow))):
            continue
        weighted = np.asarray(constraint.hess(x, _multiplier(weight)),
                              dtype=float)
        assert weighted.shape == (program.dimension, program.dimension)
        product = weighted @ direction
        finite_difference = weight * (
            row.gradient(x + step * direction)
            - row.gradient(x - step * direction)) / (2.0 * step)
        scale = max(1.0, float(np.max(np.abs(finite_difference), initial=0.0)))
        np.testing.assert_allclose(
            product, finite_difference, rtol=1e-4, atol=1e-5 * scale,
            err_msg='row %s' % row.row_id)
        checked += 1
    assert checked >= 3, 'expected contact, epigraph and radius rows'
