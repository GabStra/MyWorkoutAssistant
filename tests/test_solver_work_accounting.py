"""Focused regressions for truthful solver work and polish readiness."""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest
from scipy.sparse import csr_matrix

from exercise_motion_pkg import controlled_motion as motion


def test_solve_trajectory_reports_residual_jacobian_counts_and_wall_time(monkeypatch):
    ticks = iter(np.linspace(0., 10., 100000))
    monkeypatch.setattr(motion, 'monotonic', lambda: float(next(ticks)))
    pattern = csr_matrix(np.ones((1, 1)))
    solved = motion.solve_trajectory(
        lambda values: np.asarray([values[0] - 1.]),
        np.asarray([0.]), pattern, 6)
    work = solved['solverWork']
    assert work['status'] == 'completed'
    assert work['residualEvaluationCount'] >= 1
    assert work['jacobianEvaluationCount'] >= 1
    assert work['jacobianProbeResidualCount'] >= 1
    assert work['residualWallSeconds'] > 0.
    assert work['jacobianWallSeconds'] > 0.
    assert work['totalWallSeconds'] > 0.
    assert solved['residualEvaluationCount'] == work['residualEvaluationCount']


def test_unreported_solver_work_is_null_not_zero():
    unreported = motion.solver_work_report(SimpleNamespace())
    assert unreported['reported'] is False
    assert unreported['status'] == 'unreported'
    assert unreported['residualEvaluationCount'] is None
    assert unreported['jacobianEvaluationCount'] is None
    assert unreported['jacobianWallSeconds'] is None

    not_started = motion.solver_work_report({'solverWork': {
        'status': 'not_started', 'reported': False,
        'evaluations': None, 'residualEvaluationCount': 0,
        'jacobianEvaluationCount': 0, 'residualWallSeconds': 0.,
        'jacobianWallSeconds': 0., 'totalWallSeconds': 0.}})
    assert not_started['reported'] is False
    assert not_started['evaluations'] is None
    assert not_started['residualEvaluationCount'] == 0


def test_bounded_polish_readiness_never_extends_the_budget():
    measured = 55.
    validation = 25.
    insufficient = motion.bounded_polish_readiness(
        measured_work_unit_seconds=measured,
        validation_seconds=validation,
        reserve_seconds=25.,
        available_seconds=60.)
    assert insufficient['status'] == 'not_started_insufficient_budget'
    assert insufficient['started'] is False
    assert insufficient['requiredSeconds'] == pytest.approx(80.)
    assert insufficient['shortfallSeconds'] == pytest.approx(20.)
    assert insufficient['budgetExtended'] is False
    assert insufficient['optimizerCalled'] is False

    ready = motion.bounded_polish_readiness(
        measured_work_unit_seconds=measured,
        validation_seconds=validation,
        reserve_seconds=25.,
        available_seconds=90.)
    assert ready['status'] == 'ready'
    assert ready['started'] is True
    assert ready['shortfallSeconds'] == 0.


def test_bounded_polish_readiness_distinguishes_unmeasured_from_zero():
    unmeasured = motion.bounded_polish_readiness(
        measured_work_unit_seconds=None, validation_seconds=25.,
        reserve_seconds=25., available_seconds=200.)
    assert unmeasured['status'] == 'not_started_unmeasured_work_unit'
    assert unmeasured['measuredWorkUnitSeconds'] is None
    assert unmeasured['requiredSeconds'] is None

    zero = motion.bounded_polish_readiness(
        measured_work_unit_seconds=0., validation_seconds=25.,
        reserve_seconds=25., available_seconds=200.)
    assert zero['status'] == 'not_started_zero_work_unit'
    assert zero['started'] is False


def test_deferred_polish_uses_measured_evaluation_and_requires_progress_for_full_solve():
    work = {'jacobianWallSeconds': 149.62, 'jacobianEvaluationCount': 32,
            'totalWallSeconds': 219.59, 'evaluations': 37}
    readiness = motion.bounded_polish_readiness(
        measured_work_unit_seconds=motion.measured_polish_unit_seconds(work),
        validation_seconds=22.2, reserve_seconds=25., available_seconds=29.08)
    assert readiness['status'] == 'ready'
    refinement = {'initialFailedChecks': ['bodySupport', 'playback'],
                  'evaluationsPerBlock': 5, 'blocks': []}
    assert motion.continuation_evaluations(refinement, 37) == 5
    block = {'failedChecks': ['bodySupport', 'playback'],
             'acceptanceProgress': {'improved': False}}
    refinement['blocks'].append(block)
    assert motion.continuation_evaluations(refinement, 37) == 0
    block['failedChecks'] = []
    block['acceptanceProgress']['improved'] = True
    assert motion.continuation_evaluations(refinement, 37) == 37
