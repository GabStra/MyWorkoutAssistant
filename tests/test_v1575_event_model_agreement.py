"""v1575: per-original-event no-growth ceilings and matched-step agreement.

These lock the v1576-proven omission: the minimax epigraph permits an
individual original event to grow, so every original positive fixed row needs
independent ceilings on BOTH underlying branches, and shared admission must
reject actual fixed growth. They also lock the composed branch gradient through
the real owning detector/rig chain and the raw-vs-applied step accounting.

No test here runs an optimizer, fit, model call, reconstruction or render.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg import controlled_motion as cm

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / '.scratch/v1567-feasible-continuation/continuation-proposal-candidate.json'
SOLVER_INPUT = ROOT / '.scratch/v1557-coupled-cached-fit/fit-run/fit-returned-payload.json'
STEP = ROOT / '.scratch/v1574-integrated-event-restoration/restoration-step.json'
EXPECTED_CANDIDATE_SHA = 'df392f97b7e89471eb953606246ad292cdaa86ac3f22e5afec2cfde6f67e3e94'
EXPECTED_STEP_SHA = '4755d6d63ca6d079a8c5ba706748505327f62ef634e9689a0ffd226471b4b4c7'


def _sample(joint, index, *, candidate, reference, mag_floor, vec_floor,
            scale=1.0, fps=30.0, available=True):
    candidate = np.asarray(candidate, dtype=float)
    reference = np.asarray(reference, dtype=float)
    added = candidate - reference
    return {
        'joint': joint, 'metricSampleIndex': int(index), 'available': available,
        'missing': not available, 'bodyScaleMeters': scale, 'evaluationFps': fps,
        'signedCandidateResidualMeters': candidate.tolist(),
        'signedReferenceResidualMeters': reference.tolist(),
        'signedAddedResidualMeters': added.tolist(),
        'candidateResidualMeters': float(np.linalg.norm(candidate)),
        'referenceResidualMeters': float(np.linalg.norm(reference)),
        'addedResidualMeters': float(np.linalg.norm(added)),
        'magnitudeBranchFloorMeters': float(mag_floor),
        'vectorBranchFloorMeters': float(vec_floor),
        'magnitudeBranchSlackMeters': float(
            np.linalg.norm(candidate) - np.linalg.norm(reference) - mag_floor),
        'vectorBranchSlackMeters': float(np.linalg.norm(added) - vec_floor),
    }


def test_no_growth_helper_uses_integer_identity_gated_truth_and_missing_fails_closed():
    reference = [0.0, 0.0, 0.0]
    baseline = [
        _sample('right_foot', 15, candidate=[0.10, 0., 0.], reference=reference,
                mag_floor=0.05, vec_floor=0.05),
        _sample('left_hand', 14, candidate=[0.20, 0., 0.], reference=reference,
                mag_floor=0.05, vec_floor=0.05),
        _sample('right_ankle', 13, candidate=[0.01, 0., 0.], reference=reference,
                mag_floor=0.05, vec_floor=0.05),
    ]
    candidate = [
        _sample('right_foot', 15, candidate=[0.20, 0., 0.], reference=reference,
                mag_floor=0.05, vec_floor=0.05),   # grows
        _sample('left_hand', 14, candidate=[0.0, 0., 0.], reference=reference,
                mag_floor=0.05, vec_floor=0.05),    # cleared
        _sample('right_ankle', 13, candidate=[0.01, 0., 0.], reference=reference,
                mag_floor=0.05, vec_floor=0.05),
        _sample('left_hand', 13, candidate=[0.99, 0., 0.], reference=reference,
                mag_floor=0.05, vec_floor=0.05),   # no baseline row -> ignored
    ]
    rows = cm.reduced_event_no_growth_violations(baseline, candidate)
    by_id = {(row['identity']['joint'], row['identity']['metricSampleIndex']): row
             for row in rows}
    # Only positive baseline rows are constrained: the below-gate ankle is not.
    assert set(by_id) == {('right_foot', 15), ('left_hand', 14)}
    assert by_id[('right_foot', 15)]['nonIncrease'] is False
    assert by_id[('right_foot', 15)]['baselineBranch'] == 'magnitude'
    assert by_id[('left_hand', 14)]['nonIncrease'] is True  # a clear is a decrease
    assert cm.reduced_event_no_growth_passed(rows) is False
    # A missing candidate row is not a zero/clear.
    missing = cm.reduced_event_no_growth_violations(
        baseline, [_sample('right_foot', 15, candidate=[0.1, 0., 0.],
                           reference=reference, mag_floor=0.05, vec_floor=0.05,
                           available=False)])
    assert missing[0]['missingCandidate'] is True
    assert missing[0]['nonIncrease'] is False


def _capture():
    if not (CANDIDATE.exists() and SOLVER_INPUT.exists()):
        pytest.skip('retained v1567 candidate / solver input not present')
    assert hashlib.sha256(CANDIDATE.read_bytes()).hexdigest() == EXPECTED_CANDIDATE_SHA
    candidate = json.loads(CANDIDATE.read_text(encoding='utf-8'))
    solver_input = json.loads(SOLVER_INPUT.read_text(encoding='utf-8'))
    sink = {}
    try:
        with cm.capture_reduced_coupled_probe(sink):
            cm.validate_retained_rejected_candidate(
                {'candidatePayload': candidate['candidatePayload'], 'report': {}},
                solver_input, timeout_seconds=360.)
    except cm.ReducedCoupledProbeCaptured:
        pass
    assert sink.get('rig') is not None
    return sink


def _raw_branch(sample, branch, scale, fps):
    violation = cm.reduced_event_branch_violation(
        sample, body_scale=scale, evaluation_fps=fps)
    if violation is None or not violation['gateOpen']:
        return None
    return (violation['magnitudeExcessRatio'] if branch == 'magnitude'
            else violation['vectorExcessRatio'])


def test_model_emits_both_branch_ceilings_and_gradient_matches_actual_chain():
    sink = _capture()
    q0 = np.asarray(sink['baselineCoordinates'], dtype=float).reshape(-1)
    problem = sink['extendedProblem'](q0)
    basis = problem['basis'][:, :8]
    model = sink['feasibilityModelFactory'](
        q0, basis, 0.02, time.monotonic() + 120.)
    assert model['status'] == 'ready'
    epigraph = model['epigraphConstraints']
    ceilings = model['eventCeilingConstraints']
    assert len(epigraph) == 21
    positive = [row for row in epigraph if row['value0'] > 0.]
    assert len(positive) == 9
    # Nine original events x both underlying branches.
    assert model['eventCeilingConstraintCount'] == 18
    positive_keys = {(row['identity']['joint'], row['identity']['metricSampleIndex'])
                     for row in positive}
    ceil_ids = {(row['identity']['joint'], row['identity']['metricSampleIndex'],
                 row['branch']) for row in ceilings}
    assert ceil_ids == {(key[0], key[1], branch)
                        for key in positive_keys
                        for branch in ('magnitude', 'vector')}
    for row in ceilings:
        assert row['kind'] == 'upper'
        assert len(row['G']) == basis.shape[1]
        assert row['limit'] == pytest.approx(row['baselineViolation'])
        # The ceiling baseline is the raw branch quantity, not a fabricated 0.
        assert np.isfinite(row['g0'])
        assert row['g0'] <= row['limit'] + 1e-12

    # Composed branch gradient through the real detector/rig chain: compare the
    # analytic G@z to a branch-aware central difference along the same direction.
    z = np.cos(np.arange(basis.shape[1]) * 0.9)
    direction = basis @ z
    h = 1e-5
    positions = [{'joint': row['identity']['joint'],
                  'metricSampleIndex': int(row['identity']['metricSampleIndex'])}
                 for row in epigraph]

    def fixed(coords):
        got = sink['eventSignedVectors'](coords, positions)
        return got, { (str(s['joint']), int(s['metricSampleIndex'])): s
                      for s in got.get('fixedSamples') or [] if s.get('available') }

    base_got, base = fixed(q0)
    scale = base_got.get('bodyScaleMeters'); fps = base_got.get('evaluationFps')
    _, plus = fixed(q0 + h * direction)
    _, minus = fixed(q0 - h * direction)
    checked = 0
    for row in ceilings:
        key = (row['identity']['joint'], row['identity']['metricSampleIndex'])
        branch = row['branch']
        if key not in base or key not in plus or key not in minus:
            continue
        b0 = _raw_branch(base[key], branch, scale, fps)
        bp = _raw_branch(plus[key], branch, scale, fps)
        bm = _raw_branch(minus[key], branch, scale, fps)
        if b0 is None or bp is None or bm is None:
            continue
        analytic = float(np.asarray(row['G'], dtype=float) @ z)
        fd = float((bp - bm) / (2 * h))
        assert abs(analytic - fd) <= 2e-3 * max(1., abs(fd))
        checked += 1
    assert checked == 18, 'both branches of every original row must be verifiable'


@pytest.mark.skipif(not (STEP.exists() and CANDIDATE.exists()),
                    reason='persisted v1574 step not present')
def test_shared_admission_rejects_persisted_fixed_growth_at_applied_step():
    assert hashlib.sha256(STEP.read_bytes()).hexdigest() == EXPECTED_STEP_SHA
    step = json.loads(STEP.read_text(encoding='utf-8'))
    sink = _capture()
    q0 = np.asarray(sink['baselineCoordinates'], dtype=float).reshape(-1)
    basis = sink['extendedProblem'](q0)['basis']
    z = np.asarray(step['coefficients'], dtype=float)
    # Matched-step receipt: the persisted coefficients are exactly 1/8 of the
    # raw solver step (three admission halvings).
    assert step['solver']['stepNorm'] / float(np.linalg.norm(z)) == pytest.approx(8.0)
    assert step['admission']['backtrackCount'] == 3
    admission = sink['feasibilityAdmission'](
        q0 + basis @ z, baseline_coordinates=q0)
    assert admission['fixedEventNonIncreasePassed'] is False
    assert admission['feasible'] is False
    rows = {(row['identity']['joint'], row['identity']['metricSampleIndex']): row
            for row in admission['fixedEventNonIncrease']['rows']}
    for key in (('right_foot', 15), ('left_hand', 14), ('left_wrist', 14)):
        assert rows[key]['nonIncrease'] is False
    for key in (('right_foot', 14), ('right_ankle', 14), ('right_hand', 14)):
        assert rows[key]['nonIncrease'] is True
    # The unchanged zero-step is not rejected by the new event gate.
    baseline_admission = sink['feasibilityAdmission'](q0, baseline_coordinates=q0)
    assert baseline_admission['fixedEventNonIncreasePassed'] is True


def test_owning_step_forwards_ceilings_and_persists_raw_applied_scale(monkeypatch):
    sink = _capture()
    q0 = np.asarray(sink['baselineCoordinates'], dtype=float).reshape(-1)
    basis = sink['extendedProblem'](q0)['basis'][:, :8]
    model = sink['feasibilityModelFactory'](
        q0, basis, 0.02, time.monotonic() + 120.)
    residual = np.asarray(sink['residual'](q0), dtype=float)
    jacobian = np.zeros((residual.size, basis.shape[1]))
    seen = {}

    def fake_solver(**kwargs):
        seen['scalar'] = kwargs['scalar_constraints']
        return {'status': 'completed', 'optimizerCalled': True,
                'coefficients': [0.001] * basis.shape[1]}

    monkeypatch.setattr(cm, 'solve_reduced_coupled_feasible_step', fake_solver)
    report = sink['feasibilityStep'](
        q0=q0, basis=basis, base_residual=residual, jacobian=jacobian,
        options={'radius': 0.02, 'prebuiltModel': model,
                 'feasibilityMaxIterations': 1, 'admissionBacktracks': 0},
        deadline=time.monotonic() + 120.)
    no_growth = [row for row in seen['scalar']
                 if row['identity']['family'] == 'event_no_growth']
    assert len(no_growth) == 18
    assert report['rawSolverStepNorm'] > 0.
    assert report['appliedCoefficientScale'] == pytest.approx(1.0)
    predictions = report['eventRowPredictions']
    assert predictions['appliedCoefficientScale'] == pytest.approx(1.0)
    assert len(predictions['rows']) == 21
    for row in predictions['rows']:
        assert np.isfinite(row['predictedRawSolver'])
        assert np.isfinite(row['predictedApplied'])
        assert np.isfinite(row['predictedHalf'])
