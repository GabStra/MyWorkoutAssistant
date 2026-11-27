"""v1574: integrated event-restoration ownership regressions.

These lock the missing integration identified by v1573: the shared feasibility
model and its small constrained solver must themselves consume the fixed-sample
event slack family (primary minimax), the heading-progress, relative-height and
full-cost non-increase scalars, and the finite world-D3 boundary. They also
lock the fixed-position exposure (a cleared event stays measured; a missing
sample is unavailable, never zero) and the analytic event-violation gradient
against a branch-aware finite difference.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.controlled_motion import (
    reduced_event_branch_violation,
    reduced_event_violation_gradient,
    solve_reduced_coupled_feasible_step,
    world_jerk_feasibility_constraint,
)
from exercise_motion_pkg.temporal_quality import (
    intra_clip_event_signed_vectors,
    metric_grid_signed_vectors,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).parent / 'fixtures' / 'wood_knot_source_aware_reference.json'
CANDIDATE = ROOT / '.scratch/v1567-feasible-continuation/continuation-proposal-candidate.json'
SOLVER_INPUT = ROOT / '.scratch/v1557-coupled-cached-fit/fit-run/fit-returned-payload.json'
EXPECTED_CANDIDATE_SHA = 'df392f97b7e89471eb953606246ad292cdaa86ac3f22e5afec2cfde6f67e3e94'


def _fixture():
    return json.loads(FIXTURE.read_text(encoding='utf-8'))


def _tracks(points, reference, names):
    doubled = np.concatenate([points, points], axis=0)
    doubled_reference = np.concatenate([reference, reference, reference[:1]], axis=0)
    return ({name: doubled[:, index].tolist() for index, name in enumerate(names)},
            {name: doubled_reference[:, index].tolist() for index, name in enumerate(names)})


def _exposure(points, reference, names, fps, body, fixed_positions=None):
    tracks, ref_tracks = _tracks(points, reference, names)
    return intra_clip_event_signed_vectors(
        tracks, root_joint='pelvis', fps=fps, body_height=body,
        reference_tracks=ref_tracks, reference_fps=fps,
        fixed_positions=fixed_positions)


def _damaged_fixture():
    fixture = _fixture()
    names = fixture['jointNames']
    joints = np.asarray(fixture['joints'])
    reference = np.asarray(fixture['reference'])
    counter = fixture['orthogonalCounterexample']
    column = names.index(counter['joint'])
    damaged = joints.copy()
    damaged[counter['frame'], column] += np.asarray(counter['impulseMeters'])
    return fixture, names, joints, reference, counter, column, damaged


def test_cleared_event_and_neighbour_stay_measured_never_zero_filled():
    fixture, names, joints, reference, counter, column, damaged = _damaged_fixture()
    baseline = _exposure(damaged, reference, names, fixture['fps'],
                         fixture['bodyHeightMeters'])
    detected = [event for event in baseline['events']
                if event['introducedByProcessing']]
    assert detected, 'fixture must produce an introduced impulse event'
    event = detected[0]
    center = int(event['metricSampleIndex'])
    positions = [{'joint': event['joint'], 'metricSampleIndex': center + offset}
                 for offset in (-1, 0, 1)]
    fixed = _exposure(damaged, reference, names, fixture['fps'],
                      fixture['bodyHeightMeters'], positions)
    by_index = {sample['metricSampleIndex']: sample
                for sample in fixed['fixedSamples']}
    for offset in (-1, 0, 1):
        sample = by_index[center + offset]
        assert sample['available'] is True
        assert sample['missing'] is False
        assert 'signedAddedResidualMeters' in sample
        violation = reduced_event_branch_violation(
            sample, body_scale=fixed['bodyScaleMeters'],
            evaluation_fps=fixed['evaluationFps'])
        assert violation is not None
        assert np.isfinite(violation['value'])
    # A cleared event (clean track) is still measured at the same fixed
    # position and reports a finite value; it is never replaced by a zero row.
    cleared = _exposure(joints, reference, names, fixture['fps'],
                        fixture['bodyHeightMeters'], positions)
    cleared_sample = {sample['metricSampleIndex']: sample
                      for sample in cleared['fixedSamples']}[center]
    assert cleared_sample['available'] is True
    assert cleared_sample['missing'] is False
    assert 'signedAddedResidualMeters' in cleared_sample


def test_event_violation_gradient_matches_branch_aware_finite_difference():
    fixture, names, joints, reference, counter, column, damaged = _damaged_fixture()
    base = _exposure(damaged, reference, names, fixture['fps'],
                     fixture['bodyHeightMeters'])
    event = [item for item in base['events'] if item['introducedByProcessing']][0]
    position = [{'joint': event['joint'],
                 'metricSampleIndex': int(event['metricSampleIndex'])}]
    fixed = _exposure(damaged, reference, names, fixture['fps'],
                      fixture['bodyHeightMeters'], position)
    sample = fixed['fixedSamples'][0]
    violation = reduced_event_branch_violation(
        sample, body_scale=fixed['bodyScaleMeters'],
        evaluation_fps=fixed['evaluationFps'])
    assert violation['gateOpen'] is True
    assert violation['value'] == max(violation['magnitudeViolation'],
                                     violation['vectorViolation'])

    move = np.array([0.002, -0.001, 0.0015])
    eps = 1e-6

    def perturbed(scale):
        points = damaged.copy()
        points[counter['frame'], column] += scale * move
        return points

    def value_at(scale):
        exposure = _exposure(perturbed(scale), reference, names, fixture['fps'],
                             fixture['bodyHeightMeters'], position)
        item = exposure['fixedSamples'][0]
        metric = reduced_event_branch_violation(
            item, body_scale=exposure['bodyScaleMeters'],
            evaluation_fps=exposure['evaluationFps'])
        return 0. if metric is None else metric['value']

    finite_difference = (value_at(eps) - value_at(-eps)) / (2. * eps)

    def candidate_vector(scale):
        points = perturbed(scale)
        tracks, _ = _tracks(points, reference, names)
        vectors = metric_grid_signed_vectors(
            tracks, root_joint='pelvis', fps=fixture['fps'],
            body_height=fixture['bodyHeightMeters'],
            positions=position)
        return np.asarray(vectors['samples'][0]['signedCandidateResidualMeters'],
                          dtype=float)

    derivative = (candidate_vector(eps) - candidate_vector(-eps)) / (2. * eps)
    gradient = reduced_event_violation_gradient(
        sample, derivative.reshape(3, 1), violation)
    assert abs(float(gradient[0]) - finite_difference) < 1e-6


def test_scalar_height_heading_cost_and_jerk_boundary_are_consumed():
    rng = np.random.default_rng(7)
    jacobian = rng.normal(size=(4, 3))
    residual = rng.normal(size=4) * 0.1
    epigraph = [
        {'identity': {'family': 'event', 'joint': 'right_foot',
                      'metricSampleIndex': 14}, 'units': 'normalized_branch_threshold',
         'value0': 3.0, 'gradient': [1.0, 0.0, 0.0]},
        {'identity': {'family': 'event', 'joint': 'right_ankle',
                      'metricSampleIndex': 13}, 'units': 'normalized_branch_threshold',
         'value0': 1.5, 'gradient': [0.0, 1.0, 0.0]},
    ]
    scalars = [
        {'identity': {'family': 'heading', 'side': 'right'}, 'units': 'degrees',
         'kind': 'upper', 'g0': 15.3, 'G': [0.4, 0.0, 0.0], 'limit': 15.0,
         'margin': 0.0},
        {'identity': {'family': 'height'}, 'units': 'meters', 'kind': 'upper',
         'g0': 0.001, 'G': [0.0, 0.0, 0.4], 'limit': 0.002, 'margin': 0.0},
    ]
    solved = solve_reduced_coupled_feasible_step(
        residual=residual, jacobian=jacobian, contact_constraints=[],
        temporal_constraints=[], scalar_constraints=scalars,
        epigraph_constraints=epigraph, enforce_full_cost_nonincrease=True,
        radius=10.0, max_iterations=200)
    assert solved['status'] == 'completed'
    assert solved['feasible'] is True
    assert solved['solverSuccess'] is True
    assert solved['primaryObjectiveInitial'] == pytest.approx(3.0)
    assert solved['primaryObjectiveFinal'] is not None
    assert solved['primaryObjectiveFinal'] < solved['primaryObjectiveInitial']
    assert len(solved['epigraphSlacks']) == len(epigraph)
    assert len(solved['scalarSlacks']) == len(scalars)
    assert all(row['slack'] >= -1e-6 for row in solved['epigraphSlacks'])
    assert all(row['slack'] >= -1e-6 for row in solved['scalarSlacks'])
    assert solved['fullCostNonIncrease'] is True

    # Finite world-D3 boundary: the inactive production hinge still exposes a
    # real vector/RMS/slack, and the actual RMS boundary is the feasibility cut.
    frames = 8
    points = np.zeros((frames, 2, 3))
    points[:, :, 0] = np.linspace(0., 1., frames)[:, None]
    d3 = np.zeros((frames - 3, frames))
    for row in range(frames - 3):
        d3[row, row:row + 4] = [1., -3., 3., -1.]
    vector = d3 @ points.reshape(frames, -1)
    rms = float(np.sqrt(np.mean(vector ** 2)))
    generous = world_jerk_feasibility_constraint(points, d3, rms * 1.1)
    tight = world_jerk_feasibility_constraint(points, d3, rms * 0.9)
    assert generous['sampleCount'] == vector.size
    assert generous['rms'] == pytest.approx(rms)
    assert generous['feasible'] is True and generous['slack'] > 0.
    assert tight['feasible'] is False and tight['slack'] < 0.


@pytest.mark.skipif(not (CANDIDATE.exists() and SOLVER_INPUT.exists()),
                    reason='retained v1567 candidate / solver input not present')
def test_owning_model_and_solver_consume_all_families_and_minimax_objective():
    from exercise_motion_pkg import controlled_motion as cm
    from exercise_motion_pkg.controlled_motion import reduced_coupled_jacobian

    assert hashlib.sha256(CANDIDATE.read_bytes()).hexdigest() == EXPECTED_CANDIDATE_SHA
    candidate = json.loads(CANDIDATE.read_text(encoding='utf-8'))
    solver_input = json.loads(SOLVER_INPUT.read_text(encoding='utf-8'))
    sink = {}
    captured = False
    try:
        with cm.capture_reduced_coupled_probe(sink):
            cm.validate_retained_rejected_candidate(
                {'candidatePayload': candidate['candidatePayload'], 'report': {}},
                solver_input, timeout_seconds=360.)
    except cm.ReducedCoupledProbeCaptured:
        captured = True
    assert captured, 'owner closure must expose the reduced feasibility probe'

    q0 = np.asarray(sink['baselineCoordinates'], dtype=float).reshape(-1)
    problem = sink['extendedProblem'](q0)
    assert problem.get('extended') is True
    assert problem['eventCount'] == 9
    basis = problem['basis'][:, :6]
    model = sink['feasibilityModelFactory'](
        q0, basis, 0.02, __import__('time').monotonic() + 120.)
    assert model['status'] == 'ready'
    epigraph = model['epigraphConstraints']
    scalars = model['scalarConstraints']
    assert epigraph, 'model must carry the fixed-sample event family'
    families = {row['identity']['family'] for row in scalars}
    assert families == {'heading', 'height'}
    assert {row['identity'].get('side') for row in scalars
            if row['identity']['family'] == 'heading'} == {'left', 'right'}
    primary = model['primaryObjective']
    assert primary['kind'] == 'minimax_normalized_positive_event_violation'
    assert primary['rowCount'] == len(epigraph)
    assert primary['eventCount'] == 9
    assert primary['baselineValue'] > 0.
    positive = [row for row in epigraph if row['value0'] > 0.]
    assert len(positive) == 9, 'exactly the nine original identities bind at baseline'
    assert max(row['value0'] for row in epigraph) == pytest.approx(
        primary['baselineValue'])
    manifest = model['constraintManifest']
    event_rows = [row for row in manifest
                  if row['family'] == 'fixed_sample_event_slack']
    assert len(event_rows) == len(epigraph)
    assert all(row['id'] and row['units'] and row.get('margin') is not None
               for row in event_rows)
    assert any(row['family'] == 'heading_progress' for row in manifest)
    assert any(row['family'] == 'relative_height_floor' for row in manifest)
    assert any(row['family'] == 'secondary_full_cost_nonincrease' for row in manifest)

    residual = np.asarray(sink['residual'](q0), dtype=float).reshape(-1)
    jacobian = reduced_coupled_jacobian(
        sink['residual'], q0, basis, step=1e-6,
        deadline=__import__('time').monotonic() + 30.,
        baseline_residual=residual)['jacobian']
    report = sink['feasibilityStep'](
        q0=q0, basis=basis, base_residual=residual, jacobian=jacobian,
        options={'radius': 0.02, 'feasibilityMaxIterations': 8,
                 'admissionBacktracks': 1},
        deadline=__import__('time').monotonic() + 30.)
    assert report['optimizerCalled'] is True
    solved = report['solver']
    assert len(solved['epigraphSlacks']) == len(epigraph)
    # The solver consumes the heading/height scalars plus the independent
    # per-original-event no-growth ceilings (v1575/v1576 contract).
    assert (len(solved['scalarSlacks'])
            == len(scalars) + len(model['eventCeilingConstraints']))
    assert solved['primaryObjectiveInitial'] == pytest.approx(primary['baselineValue'])
    assert report['constraintManifest'] is not None
    assert report['primaryObjective']['rowCount'] == len(epigraph)
