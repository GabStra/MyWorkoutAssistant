"""v1580: retained finite-vector ceiling counterexample and trial identity.

No optimizer, model build, capture, fit or reconstruction runs here. The
fixtures are the exact stored v1578 rows and the raw solver coefficient vector;
the evaluated directional scale is explicitly raw/32.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.controlled_motion import (
    reduced_event_branch_violation,
    reduced_event_no_growth_violations,
    reduced_feasibility_model_constraint_check,
    reduced_feasibility_trial_record,
    solve_reduced_coupled_feasible_step,
)

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / '.scratch/v1578-measured-ceiling-restoration/model-constraints.json'
STEP = ROOT / '.scratch/v1578-measured-ceiling-restoration/restoration-step.json'
EVALUATED_SCALE = 1. / 32.
RADIUS = 0.03


def _load():
    if not (MODEL.exists() and STEP.exists()):
        pytest.skip('retained v1578 model/step evidence not present')
    model = json.loads(MODEL.read_text(encoding='utf-8'))
    step = json.loads(STEP.read_text(encoding='utf-8'))
    row = next(
        item for item in model['epigraphConstraints']
        if item['identity']['joint'] == 'right_foot'
        and item['identity']['metricSampleIndex'] == 15)
    raw = np.asarray(step['rawSolverCoefficients'], dtype=float)
    return model, step, row, raw, raw * EVALUATED_SCALE


def _finite(row, z):
    C = np.asarray(row['candidateDerivative'], dtype=float)
    c = np.asarray(row['signedCandidateResidualMeters'], dtype=float)
    r = np.asarray(row['signedReferenceResidualMeters'], dtype=float)
    added = np.asarray(row['signedAddedResidualMeters'], dtype=float)
    m = float(row['magnitudeBranchFloorMeters'])
    w = float(row['vectorBranchFloorMeters'])
    v0 = float(row['value0'])
    magnitude = {
        'vector': c, 'A': C, 'floor': m,
        'physical': float(np.linalg.norm(r)) + m,
        'cap': float(np.linalg.norm(r)) + m * (1. + v0),
    }
    vector = {
        'vector': added, 'A': C, 'floor': w,
        'physical': w, 'cap': w * (1. + v0),
    }
    for spec in (magnitude, vector):
        affine = spec['vector'] + spec['A'] @ z
        spec['affine'] = affine
        spec['norm'] = float(np.linalg.norm(affine))
        spec['violation'] = (spec['norm'] - spec['physical']) / spec['floor']
        spec['unsquaredSlackMeters'] = spec['cap'] - spec['norm']
        spec['squaredSlack'] = spec['cap'] ** 2 - spec['norm'] ** 2
    return magnitude, vector


def test_scalar_tangent_passes_but_finite_vector_rejects_stored_raw_over_32():
    _, _, row, _, z = _load()
    C = np.asarray(row['candidateDerivative'], dtype=float)
    c = np.asarray(row['signedCandidateResidualMeters'], dtype=float)
    m = float(row['magnitudeBranchFloorMeters'])
    v0 = float(row['value0'])
    d = C @ z
    # The stored scalar tangent ceiling only imposes c.d <= 0 and passes.
    assert float(c @ d) <= 1e-12
    assert float(np.asarray(row['magnitudeGradient'], dtype=float) @ z) <= 1e-12
    magnitude, vector = _finite(row, z)
    # The discarded positive quadratic term makes the true finite magnitude
    # bound fail at the same evaluated raw/32 point.
    assert magnitude['squaredSlack'] < 0.
    assert magnitude['unsquaredSlackMeters'] < 0.
    assert magnitude['unsquaredSlackMeters'] == pytest.approx(-1.536613297263567e-7, rel=1e-6)
    assert magnitude['violation'] > v0
    assert magnitude['violation'] - v0 == pytest.approx(
        -magnitude['unsquaredSlackMeters'] / m, rel=1e-6)
    # Both branches are represented; the vector branch remains finite-feasible.
    assert vector['unsquaredSlackMeters'] > 0.
    assert vector['violation'] < v0
    assert vector['violation'] == pytest.approx(-0.31038247258611984, rel=1e-9)


def test_c_to_g_parity_both_branches_and_squared_unsquared_parity():
    _, _, row, _, z = _load()
    C = np.asarray(row['candidateDerivative'], dtype=float)
    c = np.asarray(row['signedCandidateResidualMeters'], dtype=float)
    added = np.asarray(row['signedAddedResidualMeters'], dtype=float)
    m = float(row['magnitudeBranchFloorMeters'])
    w = float(row['vectorBranchFloorMeters'])
    g_magnitude = (c / np.linalg.norm(c)) @ C / m
    g_vector = (added / np.linalg.norm(added)) @ C / w
    assert np.allclose(g_magnitude, row['magnitudeGradient'], atol=1e-12, rtol=0.)
    assert np.allclose(g_vector, row['vectorGradient'], atol=1e-12, rtol=0.)
    magnitude, vector = _finite(row, z)
    for spec in (magnitude, vector):
        # Denominator used by the gradient is the unchanged floor; the norm
        # constraint itself is checked unsquared, never by the squared slack.
        assert np.sign(spec['squaredSlack']) == np.sign(
            spec['unsquaredSlackMeters'])
        assert (spec['cap'] - spec['norm']) == pytest.approx(
            spec['squaredSlack'] / (spec['cap'] + spec['norm']), rel=1e-10)


def test_finite_norm_gradient_matches_directional_fd():
    _, _, row, _, z = _load()
    C = np.asarray(row['candidateDerivative'], dtype=float)
    c = np.asarray(row['signedCandidateResidualMeters'], dtype=float)
    added = np.asarray(row['signedAddedResidualMeters'], dtype=float)
    m = float(row['magnitudeBranchFloorMeters'])
    w = float(row['vectorBranchFloorMeters'])
    direction = np.cos(np.arange(C.shape[1]) * 0.7)
    h = 1e-7

    def violation(spec_vector, floor, physical, point):
        affine = spec_vector + C @ point
        return (float(np.linalg.norm(affine)) - physical) / floor

    for spec_vector, floor, physical in (
            (c, m, float(np.linalg.norm(
                np.asarray(row['signedReferenceResidualMeters'], dtype=float))) + m),
            (added, w, w)):
        affine = spec_vector + C @ z
        norm = max(float(np.linalg.norm(affine)), 1e-12)
        analytic = float((affine @ C) / (norm * floor) @ direction)
        fd = (violation(spec_vector, floor, physical, z + h * direction)
              - violation(spec_vector, floor, physical, z - h * direction)) / (2. * h)
        assert analytic == pytest.approx(fd, rel=5e-5, abs=1e-9)


def test_zero_step_finite_bounds_feasible_and_exhausted_trial_identity():
    _, _, row, raw, _ = _load()
    magnitude, vector = _finite(row, np.zeros_like(raw))
    assert magnitude['unsquaredSlackMeters'] >= -1e-12
    assert vector['unsquaredSlackMeters'] > 0.
    # Exhausted bounded backtrack: every persisted trial is the exact evaluated
    # z at its own scale; the last receipt is never an extra-halved untested z.
    scales = [1.0, 0.5, 0.25, 0.125]
    records = []
    for index, scale in enumerate(scales):
        evaluated = raw * scale
        records.append(reduced_feasibility_trial_record(
            'trial-%02d' % index, raw, scale, evaluated, 'sha-%d' % index,
            {'passed': False}, admission=None, admitted=False))
    assert [record['evaluatedScale'] for record in records] == scales
    for record in records:
        assert np.allclose(record['rawZ'], raw)
        assert np.allclose(
            record['evaluatedZ'], np.asarray(record['rawZ']) * record['evaluatedScale'])
        assert record['promotable'] is False
        assert record['admitted'] is False
    assert len({record['trialId'] for record in records}) == len(records)
    # The stored v1578 receipt is the defect being fixed: serialized
    # coefficients are raw/64 while the last actual admission was raw/32.
    stored = json.loads(STEP.read_text(encoding='utf-8'))
    serialized = np.asarray(stored['coefficients'], dtype=float)
    raw_stored = np.asarray(stored['rawSolverCoefficients'], dtype=float)
    assert np.linalg.norm(serialized) / np.linalg.norm(raw_stored) == pytest.approx(1. / 64.)
    assert stored['admission']['appliedCoefficientScale'] == pytest.approx(1. / 32.)


def test_whole_primal_checker_rejects_raw_contact_and_radius_violations():
    model = {
        'contactConstraints': [{
            'identity': {'family': 'contact', 'side': 'right'},
            'c0': [0.0005381292551024969, 0., 0.],
            'A': [[0., 0.], [0., 0.], [0., 0.]],
            'effectiveLimit': 0.00048185300006740395,
        }],
        'temporalConstraints': [],
        'scalarConstraints': [],
        'eventCeilingConstraints': [],
    }
    rejected = reduced_feasibility_model_constraint_check(
        np.zeros(2), model, radius=RADIUS)
    assert rejected['passed'] is False
    assert rejected['rows'][0]['slackMeters'] < 0.
    over_radius = reduced_feasibility_model_constraint_check(
        np.array([0.05, 0.]), model, radius=RADIUS)
    assert over_radius['radiusPassed'] is False
    assert over_radius['passed'] is False
    feasible_model = dict(model)
    feasible_model['contactConstraints'] = [{
        'identity': {'family': 'contact', 'side': 'right'},
        'c0': [0., 0., 0.], 'A': [[0., 0.], [0., 0.], [0., 0.]],
        'effectiveLimit': 0.00048185300006740395,
    }]
    assert reduced_feasibility_model_constraint_check(
        np.zeros(2), feasible_model, radius=RADIUS)['passed'] is True


def _sample(candidate):
    c = np.asarray(candidate, dtype=float)
    reference = np.array([0.0028393381705962423, 0.0014261059698261191,
                          0.0033604023069735423])
    magnitude_floor = 0.002344164651821539
    vector_floor = 0.011720823259107695
    added = c - reference
    return {
        'joint': 'right_foot', 'metricSampleIndex': 15, 'available': True,
        'missing': False, 'bodyScaleMeters': 0.7813882172738464,
        'evaluationFps': 30.0,
        'signedCandidateResidualMeters': c.tolist(),
        'signedReferenceResidualMeters': reference.tolist(),
        'signedAddedResidualMeters': added.tolist(),
        'candidateResidualMeters': float(np.linalg.norm(c)),
        'referenceResidualMeters': float(np.linalg.norm(reference)),
        'addedResidualMeters': float(np.linalg.norm(added)),
        'magnitudeBranchFloorMeters': magnitude_floor,
        'vectorBranchFloorMeters': vector_floor,
        'magnitudeBranchSlackMeters': float(
            np.linalg.norm(c) - np.linalg.norm(reference) - magnitude_floor),
        'vectorBranchSlackMeters': float(np.linalg.norm(added) - vector_floor),
    }


def test_admission_rejects_stored_actual_growth():
    baseline_candidate = np.array([0.008855207712726715, -0.0005593785653913441,
                                   -0.0017025299274599781])
    baseline = _sample(baseline_candidate)
    baseline_violation = reduced_event_branch_violation(
        baseline, body_scale=baseline['bodyScaleMeters'],
        evaluation_fps=baseline['evaluationFps'])
    assert baseline_violation['value'] > 0.
    reference = np.asarray(baseline['signedReferenceResidualMeters'])
    magnitude_floor = baseline['magnitudeBranchFloorMeters']
    actual_v0 = 0.8813228377418727
    target_norm = (float(np.linalg.norm(reference)) + magnitude_floor
                   + magnitude_floor * actual_v0)
    candidate = baseline_candidate / np.linalg.norm(baseline_candidate) * target_norm
    rows = reduced_event_no_growth_violations([baseline], [_sample(candidate)],
                                              body_scale=0.7813882172738464,
                                              evaluation_fps=30.0)
    assert len(rows) == 1
    assert rows[0]['candidateViolation'] == pytest.approx(actual_v0, rel=1e-9)
    assert rows[0]['nonIncrease'] is False
    assert rows[0]['candidateBranches']['gateOpen'] is True
    assert rows[0]['candidateSignedCandidateResidualMeters'] is not None


def test_solver_euclidean_radius_is_not_shadowed_by_ceiling_cap():
    residual = np.zeros(3)
    jacobian = np.zeros((3, 2))
    epigraph = [{
        'identity': {'family': 'event', 'joint': 'right_foot',
                     'metricSampleIndex': 15},
        'units': 'normalized_branch_threshold',
        'value0': 0.5,
        'gradient': [0., 0.],
        'normBranches': {'magnitude': {
            'branch': 'magnitude',
            'vector': [0.01, 0., 0.],
            'A': [[0., 0.], [0., 0.], [0., 0.]],
            'floorMeters': 0.001,
            'physicalRightHandSideMeters': 0.02,
            'capRightHandSideMeters': 0.005,
        }},
    }]
    solved = solve_reduced_coupled_feasible_step(
        residual=residual, jacobian=jacobian, contact_constraints=[],
        temporal_constraints=[], scalar_constraints=[],
        epigraph_constraints=epigraph, radius=0.03, max_iterations=20)
    assert solved['status'] == 'completed'
    # The Euclidean coefficient radius is the authorized 0.03 and must not be
    # overwritten by the per-row finite ceiling cap (0.005).
    assert solved['radius'] == pytest.approx(0.03)
    assert solved['radiusRespected'] is True
    assert solved['stepNorm'] <= 0.03 * (1. + 1e-9)
