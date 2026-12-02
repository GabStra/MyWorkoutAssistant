"""Focused regressions for the receipt-driven scaled Phase-I entry point.

The retained receipt is the v1582 producer certificate; the current source
authority is the minimal affine-coordinate fix receipt.  These tests exercise
the real SciPy boundary and the stored nonzero witness without any optimizer.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'scripts/replay_scaled_feasible_phase.py'
PRODUCER = ROOT / '.scratch/v1582-scaled-feasible-phase/run-report.json'
FIX_RECEIPT = (ROOT / '.scratch/workflow-execution-fix/target-certificate'
               / 'source-fix-receipt-target-certificate.json')
MODEL = ROOT / '.scratch/v1582-scaled-feasible-phase/model-complete.json'
JACOBIAN = ROOT / '.scratch/v1582-scaled-feasible-phase/residual-jacobian.npy'
RADIUS = 0.03
STEP = ROOT / '.scratch/workflow-execution-fix/seeded-phase-run-01/phase1-step.json'
TRIAL_STEP = (ROOT / '.scratch/workflow-execution-fix/event-interior-start'
              / 'run-01' / 'event-restoration-step.json')
JOINT_STEP = (ROOT / '.scratch/workflow-execution-fix/joint-closure'
              / 'run-01' / 'joint-closure-step.json')


def test_actual_detector_union_retained_domain_and_derivative():
    import scripts.replay_scaled_feasible_phase as cli

    directory = ROOT / '.scratch/workflow-execution-fix/hard-feasible-closure/run-01'
    fixture = json.loads((directory / 'exact-replay-fixture.json').read_text())
    producer = json.loads(PRODUCER.read_text())
    inputs = dict(model=json.loads(MODEL.read_text()),
                  candidateSha256=producer['identity']['candidateSha256'],
                  solverInputSha256=producer['identity']['solverInputSha256'],
                  modelSha256=cli.file_sha256(MODEL),
                  jacobianSha256=producer['operators']['residualJacobianSha256'],
                  basisSha256=producer['operators']['basisSha256'])
    frozen, _ = cli._load_saved_exact_events(
        ROOT / '.scratch/workflow-execution-fix/exact-event-constraints/corrected-caps-run-01/joint-closure-step.json',
        inputs)
    with np.load(directory / 'origin-operators.npz') as archive:
        origin, basis = archive['origin'], archive['basis']
    provider = cli.cm.ExactEventVectors(
        inputs['model'], event_signed_vectors=frozen.call, q0=origin, basis=basis)
    provider.cover_production_domain()
    assert len(provider.positions) == len(fixture['positions'])
    z = np.zeros(basis.shape[1])
    values, jacobian = provider.closure_constraints(z, derivative=True)
    domain = provider.separate_domain(z, set())
    assert [tuple((p['joint'], p['metricSampleIndex'])) for p, v in
            zip(provider.positions, values) if v < 0.] == domain['severeIdentities']
    assert len(domain['severeIdentities']) == 9
    direction = np.linspace(-1., 1., z.size)
    direction /= np.linalg.norm(direction)
    eps = 1e-6
    numerical = (provider.closure_constraints(eps * direction)
                 - provider.closure_constraints(-eps * direction)) / (2. * eps)
    np.testing.assert_allclose(jacobian @ direction, numerical, atol=1e-4, rtol=2e-3)


def test_actual_detector_union_allows_gate_open_when_both_branches_safe():
    from exercise_motion_pkg import controlled_motion as cm

    identity = {'joint': 'test', 'metricSampleIndex': 0}
    # Gate .01, candidate .02: old gate-closed proxy rejects, actual detector
    # accepts because both source-relative branches are within their floors.
    sample = dict(identity, available=True, signedCandidateResidualMeters=[.02, 0., 0.],
                  signedAddedResidualMeters=[.001, 0., 0.],
                  candidateResidualMeters=.02, referenceResidualMeters=.019,
                  addedResidualMeters=.001, magnitudeBranchFloorMeters=.005,
                  vectorBranchFloorMeters=.005)
    provider = cm.ExactEventVectors(
        {}, event_signed_vectors=lambda q, p: dict(
            available=True, fixedSamples=[sample], events=[],
            bodyScaleMeters=1., evaluationFps=30.),
        q0=np.zeros(1), basis=np.ones((1, 1)))
    provider.cover_production_domain()
    assert provider.closure_constraints(np.zeros(1))[0] > 0.
    assert cm.reduced_event_branch_violation(sample, body_scale=1.)['value'] == 0.
    sample['signedAddedResidualMeters'] = [.006, 0., 0.]
    sample['addedResidualMeters'] = .006
    provider.cache.clear()
    assert provider.closure_constraints(np.zeros(1))[0] < 0.
    assert cm.reduced_event_branch_violation(sample, body_scale=1.)['value'] > 0.


def test_retained_nonzero_material_frame_coordinate_owner():
    from exercise_motion_pkg.foot_geometry import _sample_material_foot_geometry, foot_scale_from_pose
    from exercise_motion_pkg.contact_interpolation import native_material_playback_residuals

    directory = ROOT / '.scratch/workflow-execution-fix/nonlinear-union-closure/run-01'
    candidate = json.loads((directory / 'closure/validated-candidate.json').read_text())
    report = json.loads((directory / 'closure/immutable25-report.json').read_text())
    before = json.loads((directory / 'closure/best-proof.json').read_text())
    submitted = json.loads((directory / 'closure/selected-candidate.json').read_text())['candidatePayload']
    assert submitted['fixedRig']['coordinates'] == candidate['fixedRig']['coordinates']
    names = candidate['jointNames']
    points = np.asarray([[frame['joints'][name] for name in names] for frame in candidate['frames']])
    cursors = np.arange(len(points))
    with np.load(directory / 'origin-operators.npz') as archive:
        old_q = archive['q0'].reshape(np.asarray(candidate['fixedRig']['coordinates']).shape)
    measurements = []
    for coordinates in (old_q, candidate['fixedRig']['coordinates']):
        payload = dict(candidate, fixedRig=dict(candidate['fixedRig'], coordinates=coordinates))
        geometry = _sample_material_foot_geometry(payload, cursors, points)
        vectors, metrics = native_material_playback_residuals(
            points, names, np.asarray(candidate['fixedRig']['offsets']),
            candidate['fixedRig']['contactFootTracks'], cursors, wrap=False,
            interpolation=candidate['fixedRig'].get('interpolation'), return_metrics=True,
            key_side_axes={side: value['lateral'] for side, value in geometry.items()},
            native_geometry=candidate['nativeFootGeometry'],
            foot_scale=foot_scale_from_pose(points[0], names))
        measurements.append((vectors, metrics))
    for item in before['quantities']['contact']:
        np.testing.assert_array_equal(
            measurements[0][0][item['identity']['frame'], :3], item['vector'])
    expected = report['contactConstraintEvidence']['nativeMaterialProof']['raw'][
        'metrics']['keyframeStationaryMaximumErrorMeters']
    assert measurements[1][1]['keyframeStationaryMaximumErrorMeters'] == expected
    assert measurements[0][1]['keyframeStationaryMaximumErrorMeters'] < expected
    assert expected > .0005


def test_actual_height_derivative_does_not_use_model_secant():
    """Real production sampler: the wider stencil changes the active maximum."""
    from exercise_motion_pkg import controlled_motion as cm
    from exercise_motion_pkg.rig_playback import final_pose_contract_state

    directory = ROOT / '.scratch/workflow-execution-fix/derivative-full-closure'
    fixture = json.loads((directory / 'height-fixture.json').read_text())
    with np.load(directory / 'direction-fixture.npz') as archive:
        q, basis, direction = (archive[k] for k in ('q', 'basis', 'direction'))
    width = len(fixture['sampling']['coordinates'][0])

    def actual_height(coordinates):
        state = final_pose_contract_state(
            fixture['sampling'], coordinates.reshape(-1, width),
            fixture['contract'], cyclic=fixture['cyclic'],
            subframe_cursors=np.asarray(fixture['cursors']))
        key = cm.height_only_contract_residuals(
            state['keyframePoints'], fixture['contract'], heights=state['heights'])
        sub = cm.height_only_contract_sample_residuals(
            state['subframePoints'], fixture['contract'], state['heights'],
            episode_ids=state['subframeEpisodeIds'],
            active=state['subframeRelativeActive'])
        return max(np.max(abs(key)), np.max(abs(sub)))

    assert actual_height(q) == pytest.approx(fixture['height'], abs=1e-14)
    eps = 1e-6
    numeric = (actual_height(q + eps*basis@direction) -
               actual_height(q - eps*basis@direction)) / (2*eps)
    predictions = []
    for step in (cm.REDUCED_COUPLED_FEASIBILITY_MODEL_STEP,
                 cm.REDUCED_ACTUAL_CONSTRAINT_DERIVATIVE_STEP):
        gradient = np.asarray([
            (actual_height(q + step*b) - actual_height(q - step*b))/(2*step)
            for b in basis.T])
        predictions.append(gradient @ direction)
    assert abs(predictions[0] - numeric) > .002 * abs(numeric)
    assert predictions[1] == pytest.approx(numeric, abs=1e-9, rel=2e-3)


def test_production_surfaces_reject_anchor_safe_retained_candidate():
    from exercise_motion_pkg import controlled_motion as cm

    root = ROOT / '.scratch/workflow-execution-fix'
    for relative, feasible in (
        ('derivative-full-closure/run/closure', False),
        ('residual-refresh-closure/run-03/step-03', True)):
        directory = root / relative
        payload = json.loads((directory / 'validated-candidate.json').read_text())
        report = json.loads((directory / 'immutable25-report.json').read_text())
        constraints = cm.ProductionSurfaceConstraints(payload)
        values, evidence = constraints(
            np.asarray(payload['fixedRig']['coordinates']), evidence=True)
        assert evidence['shoes'] == report['playback']['materialShoes']
        assert bool(np.all(values >= 0)) is feasible
        # The failed surface gate is independent of the passing 0.5mm anchors.
        assert report['checks']['contacts']
        assert constraints.ids[0] == 'surface:shoe:penetration'
        assert (values[0] >= 0) == feasible
        assert len(constraints.cursors) == report['playback']['sampleCount']


def test_surface_restoration_retained_nonlinear_contact_counterexample():
    """The old proposed point satisfies its tangent model, not real contacts."""
    from exercise_motion_pkg import controlled_motion as cm

    root = ROOT / '.scratch/workflow-execution-fix/derivative-full-closure'
    directory = root / 'surface-run/closure'
    policy = json.loads((directory / 'policy.json').read_text())
    with np.load(directory / 'latest-derivatives.npz') as stored:
        q, y, values, matrix = (stored[k] for k in
                                ('q', 'y', 'values', 'constraintJacobian'))
    with np.load(directory / 'last.npz') as stored:
        trial_y, trial_values = stored['y'], stored['values']
    predicted = values + matrix @ (trial_y - y)
    assert not any(policy['elastic'])
    assert np.min(predicted) > 0.
    assert np.min(trial_values) < -100.
    assert policy['rows'][np.argmin(trial_values)].startswith('contact:')
    payload = json.loads((root / 'run/closure/validated-candidate.json').read_text())
    surface = cm.ProductionSurfaceConstraints(payload)
    np.testing.assert_allclose(surface(q), values[-len(surface.ids):], atol=1e-12)
    with np.load(root / 'run/origin-operators.npz') as stored:
        basis = stored['basis']
    direction = np.arange(1., len(y) + 1.)
    direction[::2] *= -1.
    direction /= np.linalg.norm(direction)
    eps = cm.REDUCED_ACTUAL_CONSTRAINT_DERIVATIVE_STEP
    displacement = policy['radius'] * basis @ direction
    actual = (surface(q + eps * displacement) -
              surface(q - eps * displacement)) / (2. * eps)
    np.testing.assert_allclose(
        matrix[-len(surface.ids):] @ direction, actual, atol=1e-4, rtol=2e-3)


def test_immutable_validation_preserves_unplaced_solved_candidate():
    from exercise_motion_pkg import controlled_motion as cm
    from exercise_motion_pkg.rig_playback import decode_rig

    directory = ROOT / '.scratch/workflow-execution-fix/coupled-surface-closure/validation-recovery'
    before = json.loads((directory / 'validation-attempt.json').read_text())
    after = json.loads((directory / 'corrected-validation-attempt.json').read_text())
    candidate = before['candidatePayload']
    assert candidate == after['candidatePayload']
    assert candidate.get('scenePlacement') is None
    points = np.asarray([[f['joints'][n] for n in candidate['jointNames']]
                         for f in candidate['frames']])
    np.testing.assert_allclose(decode_rig(
        candidate['fixedRig'], np.asarray(candidate['fixedRig']['coordinates'])),
        points, atol=1e-14, rtol=0)
    with pytest.raises(ValueError, match='geometry exceeds'):
        cm._preserve_immutable_validation_candidate(
            candidate, candidate, before['measuredCandidate'], before['report'])
    preserved = cm._preserve_immutable_validation_candidate(
        candidate, candidate, after['measuredCandidate'], after['report'])
    assert preserved['fixedRig'] == candidate['fixedRig']
    assert preserved['frames'] == candidate['frames']
    assert preserved.get('scenePlacement') is None
    assert after['preservationPassed']
    assert len(after['report']['checks']) == 25
    assert all(value is True for value in after['report']['checks'].values())


def test_direct_policy_retained_fixture_and_compact_trace():
    import scripts.replay_scaled_feasible_phase as cli

    producer = json.loads(PRODUCER.read_text())
    inputs = {
        'model': json.loads(MODEL.read_text()),
        'candidateSha256': producer['identity']['candidateSha256'],
        'solverInputSha256': producer['identity']['solverInputSha256'],
        'modelSha256': cli.file_sha256(MODEL),
        'jacobianSha256': producer['operators']['residualJacobianSha256'],
        'basisSha256': producer['operators']['basisSha256'],
    }
    frozen, _ = cli._load_saved_exact_events(
        ROOT / '.scratch/workflow-execution-fix/exact-event-constraints/corrected-caps-run-01/joint-closure-step.json',
        inputs)
    summary = json.loads((ROOT / '.scratch/workflow-execution-fix/residual-refresh-closure/final-summary.json').read_text())
    for name in ('candidate', 'cachedAll25', 'completeModel', 'completeOperators'):
        assert cli.file_sha256(ROOT / summary[name]) == summary['fileSha256'][summary[name]]
    candidate = json.loads((ROOT / summary['candidate']).read_text())
    guards = json.loads((ROOT / summary['candidate']).with_name('actual-candidate-guards.json').read_text())
    q = np.asarray(candidate['fixedRig']['coordinates']).reshape(-1)
    raw = frozen.call(q, 'production_domain')
    samples = {(s['joint'], s['metricSampleIndex']): s for s in raw['fixedSamples']}
    for row in guards['events']['rows']:
        identity = row['identity']
        sample = samples[(identity['joint'], identity['metricSampleIndex'])]
        for suffix in ('Candidate', 'Added', 'Reference'):
            np.testing.assert_array_equal(
                sample['signed' + suffix + 'ResidualMeters'],
                row['candidateSigned' + suffix + 'ResidualMeters'])
    certificate = json.loads((ROOT / summary['candidate']).with_name('selected-step.json').read_text())['certificate']
    before = json.dumps(certificate, sort_keys=True)
    trace = cli._compact_trial_trace(
        np.r_[np.zeros(102), .4], True, certificate,
        {'passed': True, 'newIdentities': []})
    assert all(not isinstance(v, (dict, list)) for v in trace.values())
    assert json.dumps(certificate, sort_keys=True) == before
    assert len(json.dumps(trace)) < 400
    # Exercise both complete arm constructors and the SAME value callback used
    # live, with actual retained producer quantities (valid only at this exact
    # origin). Events still run through the real frozen FK/PCHIP provider.
    replay_context = json.loads((ROOT / '.scratch/workflow-execution-fix/direct-policy-comparison/run-01/context.json').read_text())
    fresh = json.loads((ROOT / summary['completeModel']).read_text())
    selected_step = json.loads((ROOT / summary['candidate']).with_name('selected-step.json').read_text())
    selected_pose = json.loads((ROOT / summary['candidate']).with_name('selected-candidate.json').read_text())
    saved = json.loads((ROOT / '.scratch/workflow-execution-fix/exact-event-constraints/corrected-caps-run-01/joint-closure-step.json').read_text())
    with np.load(ROOT / summary['completeOperators']) as archive:
        origin, basis, residual, jacobian = (
            archive[k].copy() for k in ('origin', 'basis', 'residual', 'jacobian'))
    np.testing.assert_array_equal(origin, q)
    anchor = (np.asarray(selected_step['acceptanceAnchorOriginalZ'])
              - np.asarray(selected_pose['totalOriginalZ']))
    quantities = replay_context['baselineQuantities']
    acceptance = {
        'leftHeadingDegrees': quantities['heading']['left'],
        'rightHeadingDegrees': quantities['heading']['right'],
        'headingDeficitDegrees': saved['closureDeficits']['headingDegrees'],
        'eventDeficit': saved['closureDeficits']['event'],
        'originalH0': cli.cm._reduced_phase1_heading_state(inputs['model'])['h0Degrees'],
        'fullCost': summary['fullCost']}

    def retained_value(point, value):
        np.testing.assert_array_equal(point, origin)
        return value

    sink = {'localQuantities': lambda point: retained_value(point, quantities),
            'residual': lambda point: retained_value(point, residual)}
    failed = guards['events']['candidateIdentityKeys']
    outputs = []
    for redistribute in (False, True):
        provider = cli.cm.ExactEventVectors(
            inputs['model'], event_signed_vectors=frozen.call, q0=origin, basis=basis)
        provider.cover_production_domain()
        assert len(provider.positions) == len(samples)
        assert provider.separate_domain(np.zeros(basis.shape[1]), failed)['passed']
        program, rows, left = cli._direct_policy_program(
            fresh, inputs['model'], provider, anchor, acceptance, .03,
            residual, jacobian, saved['restorationHSeedDegrees'], failed,
            redistribute=redistribute)
        trial = cli._direct_policy_trial(
            program, rows, left, provider, origin, basis, np.zeros(basis.shape[1]),
            sink, failed)
        assert program.exact_events is provider
        assert len(rows) == len(trial['values'])
        assert trial['domain']['passed']
        assert sorted(trial['domain']['severeIdentities']) == sorted(map(tuple, failed))
        outputs.append({row.row_id: value for row, value in zip(rows, trial['values'])})
        layout = cli.cm.restoration_row_layout(rows, trial['values'], failed)
        initial_rows = cli.cm.restoration_constraint_values(layout, trial['values'], 1.)
        assert np.min(initial_rows) >= -1e-12
        assert np.any(layout['elastic'])
        for i, row in enumerate(rows):
            if row.family in ('cost_finite_quadratic', 'contact', 'temporal',
                              'event_neighbour_gate', 'event_neighbour_branch'):
                assert not layout['elastic'][i]
        if redistribute:
            corrected_dir = ROOT / '.scratch/workflow-execution-fix/direct-policy-comparison/hard-restoration-01/corrected'
            corrected_proof = json.loads((corrected_dir / 'first-trial-proof.json').read_text())
            with np.load(corrected_dir / 'first-trial.npz') as archive:
                first = {key: archive[key].copy() for key in archive.files}
            first_y = first['w'][:-1]
            def first_value(q, value):
                np.testing.assert_array_equal(q, first['q'])
                return value
            replayed = cli._direct_policy_trial(
                program, rows, left, provider, origin, basis, first_y,
                {'localQuantities': lambda q: first_value(q, corrected_proof['quantities']),
                 'residual': lambda q: first_value(q, first['residual'])}, failed)
            np.testing.assert_allclose(replayed['values'], first['actualValues'], rtol=0., atol=1e-12)
            origin_matrix = np.asarray([row.gradient(np.r_[np.zeros(102), 0.])[:-1]
                                        for row in rows])
            linear = trial['values'] + origin_matrix @ first_y + layout['tolerance']
            actual = replayed['values'] + layout['tolerance']
            hard_failures = [
                {'id': row.row_id, 'linear': float(linear[i]), 'actual': float(actual[i]),
                 'origin': float(trial['values'][i] + layout['tolerance'][i])}
                for i, row in enumerate(rows)
                if not layout['elastic'][i] and actual[i] < -1e-10]
            print('FIRST_TRIAL_CAUSAL_REPLAY', json.dumps(hard_failures))
            assert hard_failures
            assert all(row['linear'] >= -1e-10 for row in hard_failures)
            point_dir = ROOT / '.scratch/workflow-execution-fix/direct-policy-comparison/run-03/B'
            nonzero_proof = json.loads((point_dir / 'last-trial-proof.json').read_text())
            with np.load(point_dir / 'last-trial.npz') as archive:
                point_q, point_y, point_r, point_values = (
                    archive[k].copy() for k in ('q', 'y', 'residual', 'values'))
            with np.load(point_dir / 'latest-complete-derivatives.npz') as archive:
                np.testing.assert_array_equal(point_q, archive['q'])
                current_J = archive['jacobian'].copy()
                current_G = archive['constraintJacobian'].copy()
            def nonzero_value(q, value):
                np.testing.assert_array_equal(q, point_q)
                return value
            actual = cli._direct_policy_trial(
                program, rows, left, provider, origin, basis, point_y,
                {'localQuantities': lambda q: nonzero_value(q, nonzero_proof['quantities']),
                 'residual': lambda q: nonzero_value(q, point_r)}, failed)
            np.testing.assert_allclose(actual['values'], point_values, rtol=0., atol=1e-12)
            restored = cli.cm.restoration_constraint_values(layout, actual['values'], 100.)
            hard = ~layout['elastic']
            np.testing.assert_array_equal(
                restored[hard], (actual['values'] + layout['tolerance'])[hard])
            assert np.min(restored[hard]) < -1.
            augmented = cli.cm.restoration_constraint_jacobian(layout, current_G)
            # Independent original-unit expression for EVERY row/slack column.
            for i, row in enumerate(rows):
                is_goal = (row.restoration_role is cli.cm.RestorationRowRole.TARGET
                           and trial['values'][i] < 0.
                           and ('joint' not in row.identity
                                or (row.identity['joint'], row.identity['metricSampleIndex'])
                                in set(map(tuple, failed))))
                divisor = -trial['values'][i] if is_goal else 1.
                np.testing.assert_array_equal(augmented[i, :-1], current_G[i] / divisor)
                assert augmented[i, -1] == float(is_goal)
            cost_index = next(i for i, row in enumerate(rows)
                              if row.family == 'cost_finite_quadratic')
            np.testing.assert_allclose(
                current_G[cost_index], -.03 * (point_r @ current_J) / summary['fullCost'],
                rtol=4e-15, atol=1e-15)
            assert restored[cost_index] < 0.  # Cannot buy cost with any slack.
    for key in outputs[1]:
        if key != 'heading:left':
            assert outputs[0][key] == outputs[1][key]
    removed = set(outputs[0]) - set(outputs[1])
    assert removed and all(key.startswith('event_ceiling:') for key in removed)
    assert outputs[1]['heading:left'] > outputs[0]['heading:left']
    with pytest.raises(TypeError, match='exact_events'):
        cli.cm.ReducedCoupledScaledFeasibilityProgram.nonlinear_program({})
    with pytest.raises(ValueError, match='complete exact'):
        cli.cm.ReducedCoupledScaledFeasibilityProgram.nonlinear_program({}, exact_events=None)


def test_hard_feasible_backtracking_rejects_curvature_and_new_identities():
    from exercise_motion_pkg import controlled_motion as cm
    layout = {'elastic': np.array([False, True]), 'scales': np.ones(2),
              'tolerance': np.zeros(2)}
    def evaluate(y):
        x = float(y[0])
        return {'values': np.array([.1 - x*x, x - 1.]),
                'domain': {'passed': x <= .2}, 'y': y}
    point, trace = cm.backtrack_hard_feasible_progress(np.ones(1), evaluate, layout)
    assert float(point['y'][0]) == .125
    assert [row['admitted'] for row in trace] == [False, False, False, True]
    point, trace = cm.backtrack_hard_feasible_progress(-np.ones(1), evaluate, layout)
    assert point is None
    assert len(trace) == 16


def test_direct_policy_semantics_keep_clear_and_actual_nonlinearity():
    from types import SimpleNamespace
    from exercise_motion_pkg import controlled_motion as cm
    assert cm.reduced_probe_deadline(480., 180., now=125.) == 180.
    assert cm.solve_fence_blocks_next_unit(
        now=125., deadline=120., last_unit_seconds=.1)
    assert not cm.solve_fence_blocks_next_unit(
        now=125., deadline=cm.reduced_probe_deadline(480., 180., now=125.),
        last_unit_seconds=.1)
    for active in (120., 481., float('inf')):
        with pytest.raises(ValueError, match='deadline'):
            cm.reduced_probe_deadline(480., active, now=125.)

    program = cm.ReducedCoupledScaledFeasibilityProgram.__new__(
        cm.ReducedCoupledScaledFeasibilityProgram)
    failed = {'joint': 'arbitrary_joint', 'metricSampleIndex': 37}
    clear = {'joint': 'another_joint', 'metricSampleIndex': 8}
    failed_row = SimpleNamespace(family='event_ceiling', identity=failed)
    clear_row = SimpleNamespace(family='event_ceiling', identity=clear)
    strict = SimpleNamespace(family='event_neighbour_gate', identity=failed)
    program.rows = [failed_row, clear_row, strict]
    assert program.direct_policy_rows([('arbitrary_joint', 37)]) == program.rows
    assert program.direct_policy_rows(
        [('arbitrary_joint', 37)], redistribute_failed=True) == [clear_row, strict]
    heading = SimpleNamespace(family='heading_left', scale=1/15.,
                              extra={'side': 'left', 'limit': 14.5})
    contact = SimpleNamespace(family='contact', scale=1., denominator=4.,
                              identity={'joint': 'support'})
    cost = SimpleNamespace(family='cost_finite_quadratic')
    program.sequential_acceptance = {'fullCost': 10.}
    quantities = {'contact': [{'identity': contact.identity, 'vector': [3., 0., 0.]}],
                  'temporal': [], 'heading': {'left': 14.8}, 'height': 0.}
    rows = [heading, contact, cost]
    a = program.nonlinear_values([0.], rows, quantities, [5.])
    b = program.nonlinear_values([0.], rows, quantities, [5.], left_heading_limit=15.)
    assert a[0] < 0 < b[0]
    np.testing.assert_array_equal(a[1:], b[1:])
    assert a[1] == -1.25  # actual support norm, not an old affine value
    assert a[2] == -.25  # same actual full-cost ceiling in both policies


def test_execution_context_preserves_exact_origin_reference_and_absolute_lease():
    import time
    from exercise_motion_pkg import controlled_motion as cm

    reference = {'jointNames': ['root'], 'rootJoint': 'root', 'fps': 30.,
                 'referenceFps': 30., 'bodyHeight': 1.,
                 'referenceTracks': {'root': [[0., 0., 0.]]}}
    config = {'coordinateWidth': 3, 'frameCount': 1, 'basisSha256': 'basis'}
    origin = np.array([np.nextafter(1., np.inf), 0., 0.])
    deadline = time.perf_counter() + 60.
    live = cm.ReducedExecutionContext(
        origin, reference, source_identity='source', configuration=config,
        deadline=deadline, mode='live')
    frozen = cm.ReducedExecutionContext(
        live.coordinates, live.event_context, source_identity='source',
        configuration=live.snapshot['configuration'], deadline=None, mode='frozen')
    np.testing.assert_array_equal(frozen.coordinates, origin)
    assert live.snapshot['deadline'] == deadline
    origin[0] = 0.
    reference['fps'] = 15.
    config['basisSha256'] = 'changed'
    assert live.coordinates[0] == np.nextafter(1., np.inf)
    assert live.event_context['fps'] == 30.
    assert live.snapshot['configuration']['basisSha256'] == 'basis'
    with pytest.raises(ValueError):
        live.coordinates[0] = 9.
    with pytest.raises(ValueError, match='incomplete'):
        cm.ReducedExecutionContext(
            origin, {}, source_identity='source', configuration=config,
            deadline=deadline, mode='resume')
    with pytest.raises(ValueError, match='deadline'):
        cm.ReducedExecutionContext(
            origin, live.event_context, source_identity='source', configuration=config,
            deadline=time.perf_counter() - 1., mode='resume')


def test_chunked_exact_derivatives_match_retained_nonzero_production():
    import time
    import scripts.replay_scaled_feasible_phase as cli

    producer = json.loads(PRODUCER.read_text(encoding='utf-8'))
    original = json.loads(MODEL.read_text(encoding='utf-8'))
    inputs = {
        'model': original,
        'candidateSha256': producer['identity']['candidateSha256'],
        'solverInputSha256': producer['identity']['solverInputSha256'],
        'modelSha256': cli.file_sha256(MODEL),
        'jacobianSha256': producer['operators']['residualJacobianSha256'],
        'basisSha256': producer['operators']['basisSha256'],
    }
    path = ROOT / '.scratch/workflow-execution-fix/exact-event-constraints/corrected-caps-run-01/joint-closure-step.json'
    batched, fixture = cli._load_saved_exact_events(path, inputs)
    scalar = cli.cm.ExactEventVectors(
        original, event_signed_vectors=lambda q, p: batched.call(q, p),
        q0=batched.q0, basis=batched.basis, step=batched.step)
    for provider in (batched, scalar):
        provider.cover_production_domain()
    z = np.asarray(fixture['probeZ'])
    assert np.linalg.norm(z) > 0 and z.size == 102
    identity = batched.positions[0]
    elapsed = {}
    for label, provider in (('scalar', scalar), ('batch', batched)):
        started = time.perf_counter()
        provider.vectors(z, identity, 'vector', derivative=True)
        elapsed[label] = time.perf_counter() - started
    maximum = 0.
    for identity in batched.positions:
        for branch in ('magnitude', 'vector'):
            a, da = batched.vectors(z, identity, branch, derivative=True)
            b, db = scalar.vectors(z, identity, branch, derivative=True)
            np.testing.assert_array_equal(a, b)
            np.testing.assert_allclose(da, db, rtol=1e-7, atol=1e-9)
            maximum = max(maximum, float(np.max(np.abs(da - db))))
    count = dict(batched.stats)
    batched.vectors(z, identity, 'vector', derivative=True)
    assert batched.stats['directionalBatchCalls'] == count['directionalBatchCalls']
    assert batched.stats['directionalPoses'] == 204
    batched.deadline = time.perf_counter() - 1
    with pytest.raises(TimeoutError):
        batched.vectors(z + .00001, identity, 'vector', derivative=True)
    print({'seconds': elapsed, 'maximumDerivativeError': maximum,
           'columns': z.size, 'identities': len(batched.positions),
           'batchStats': batched.stats})


def test_derived_rebake_identity_reaches_immutable_preservation_owner():
    import copy
    from exercise_motion_pkg import controlled_motion as cm
    from exercise_motion_pkg.artifact_state import validate_artifact_state
    from exercise_motion_pkg.sequence_stabilization import pose_digest

    directory = ROOT / '.scratch/workflow-execution-fix/exact-event-constraints/corrected-caps-evaluate-03'
    candidate = json.loads((directory / 'evaluated-candidate.json').read_text(
        encoding='utf-8'))['candidatePayload']
    report = json.loads((directory / 'immutable25-report.json').read_text(encoding='utf-8'))
    before_pose = pose_digest(candidate)
    before_source = cm.controlled_motion_fit_source_evidence_digest(candidate)
    parent = copy.deepcopy(candidate)
    # Reproduce the same actual preservation callable that stopped readiness.
    with pytest.raises(ValueError, match='Cyclic rebake identity'):
        cm._preserve_immutable_validation_candidate({}, candidate, candidate, copy.deepcopy(report))
    provenance = cm.bind_derived_fit_artifact_state(parent, candidate)
    validate_artifact_state(candidate['artifactState'], movement_payload=candidate)
    preserved = cm._preserve_immutable_validation_candidate(
        {}, candidate, candidate, copy.deepcopy(report))
    assert pose_digest(preserved) == before_pose
    assert cm.controlled_motion_fit_source_evidence_digest(preserved) == before_source
    assert provenance['sourceSelectionEvidencePreserved']
    assert provenance['physicalApproval'] is False
    assert 'controlledMotionFit' not in candidate
    assert parent['artifactState'] != candidate['artifactState']
    assert report['checks']['playback'] is False


def test_sequential_progress_does_not_require_improving_a_closed_target():
    import scripts.replay_scaled_feasible_phase as cli

    events = {'noGrowthPassed': True, 'noNewIdentities': True,
              'strictMaximumDecrease': True}
    assert cli._sequential_actual_progress(
        {'left': 14., 'right': 14.9}, {'left': 14., 'right': 14.9}, events)
    events['strictMaximumDecrease'] = False
    assert cli._sequential_actual_progress(
        {'left': 14., 'right': 15.2}, {'left': 14., 'right': 15.1}, events)
    assert not cli._sequential_actual_progress(
        {'left': 14., 'right': 15.2}, {'left': 14., 'right': 15.2}, events)
    events['strictMaximumDecrease'] = True
    assert not cli._sequential_actual_progress(
        {'left': 14., 'right': 15.2}, {'left': 14., 'right': 15.3}, events)


@pytest.mark.parametrize('lost_check', [None, 'jerk', 'contacts', 'sourceArticulation'])
def test_sequential_actual_gate_rejects_quality_loss_despite_model_policy(
        lost_check, monkeypatch, tmp_path):
    import copy
    import scripts.replay_scaled_feasible_phase as cli

    directory = ROOT / '.scratch/workflow-execution-fix/in-context-closure/run-03/step-03'
    candidate = json.loads((directory / 'validated-candidate.json').read_text(encoding='utf-8'))
    measured = json.loads((directory / 'immutable25-report.json').read_text(encoding='utf-8'))
    original_checks = copy.deepcopy(measured['checks'])
    if lost_check:
        measured['checks'][lost_check] = False
    events = {'noGrowthPassed': True, 'noNewIdentities': True,
              'strictMaximumDecrease': True}
    monkeypatch.setattr(cli, '_actual_event_comparison', lambda *a: events)
    before, after = np.array([0.]), np.array([1.])
    sink = {
        'residual': lambda q: np.array([np.sqrt(4000. if q[0] == 0. else 3000.)]),
        'readinessMetrics': lambda *a, **k: {'headingP95Degrees': {'left': 14., 'right': 15.25}},
        'headingP95': lambda q: {'left': 14., 'right': 15.3},
        'intraEvents': lambda q: [1],
    }
    actual = {'physicalEvaluation': {'fullCost': {'actual': {'candidate': 2000.}}},
              'immutable25': {'baseline': {'checks': original_checks},
                              'candidate': {'checks': original_checks}}}
    result = {}
    preserved = cli._evaluate_sequential_candidate(
        {'solverInputSha256': 'fixed-source'}, {'sink': sink}, actual,
        before, after, candidate, tmp_path, result,
        immutable_measure=lambda payload: (payload, measured))
    assert preserved is (lost_check is None)
    assert result['physicalResult']['admitted'] is False
    assert result['physicalResult']['lostPasses'] == ([] if lost_check is None else [lost_check])


def test_sequential_origin_admission_uses_actual_not_inner_reserve():
    import copy
    import scripts.replay_scaled_feasible_phase as cli

    directory = ROOT / '.scratch/workflow-execution-fix/in-context-closure/run-04'
    origin = json.loads((directory / 'origin-immutable25.json').read_text(encoding='utf-8'))
    readiness = json.loads((directory / 'readiness.json').read_text(encoding='utf-8'))
    certificate = readiness['independentRows'][0]['certificate']
    assert certificate['allRowsAgreeWithIndependentZSpace']
    assert certificate['feasibilityFailureIds'] == ['contact:12']
    candidate, measured = origin['candidatePayload'], origin['report']
    required = origin['requiredChecks']
    assert cli._sequential_actual_preservation(
        candidate, candidate, measured, required, actual_guards_passed=True)['passed']
    assert not cli._sequential_actual_preservation(
        candidate, candidate, measured, required, actual_guards_passed=False)['passed']
    outside = copy.deepcopy(measured)
    outside['checks']['contacts'] = False
    assert not cli._sequential_actual_preservation(
        candidate, candidate, outside, required, actual_guards_passed=True)['passed']


@pytest.mark.parametrize('candidate_path', [
    '.scratch/goal-contact-continuation/back-publication-v680/finalized-candidate.json',
    '.scratch/workflow-execution-fix/residual-refresh-closure/run-03/step-03/validated-candidate.json',
])
def test_shared_pose_finalizer_matches_retained_production_serialization(candidate_path):
    import copy
    from exercise_motion_pkg import controlled_motion as cm
    from exercise_motion_pkg.foot_geometry import shoe_orientation_tracks

    payload = json.loads((ROOT / candidate_path).read_text(encoding='utf-8'))
    expected, actual = copy.deepcopy(payload), copy.deepcopy(payload)
    points = np.asarray([[frame['joints'][name] for name in payload['fixedRig']['jointNames']]
                         for frame in payload['frames']])
    # Independent retained production expression, not the new finalizer's output.
    if 'materialFrames' in expected['fixedRig']:
        from exercise_motion_pkg.native_material_frames import publish_material_frames
        publish_material_frames(expected, canonicalize_reference=False)
    else:
        tracks = shoe_orientation_tracks(expected, points)
        for index, frame in enumerate(expected['frames'] if tracks else []):
            frame['shoeOrientation'] = {
                side: {'forward': values['forward'][index].tolist(),
                       'side': values['side'][index].tolist(),
                       **({'modelMirroredFrom': values['modelMirroredFrom']}
                          if values.get('modelMirroredFrom') else {})}
                for side, values in tracks.items()}
    cm.refresh_motion_bounds(expected)
    cm.finalize_candidate_pose(actual, points, canonicalize_reference=False)
    assert actual == expected
    assert actual['fixedRig']['coordinates'] == payload['fixedRig']['coordinates']
    assert cm.controlled_motion_fit_source_evidence_digest(actual) == cm.controlled_motion_fit_source_evidence_digest(payload)


def test_complete_checkpoint_rejects_interruption_and_coordinate_roundtrip(tmp_path):
    import shutil
    import scripts.replay_scaled_feasible_phase as cli

    summary = json.loads((ROOT / '.scratch/workflow-execution-fix/residual-refresh-closure/final-summary.json').read_text())
    directory = (ROOT / summary['candidate']).parent
    for name in ('validated-candidate.json', 'immutable25-report.json',
                 'selected-candidate.json', 'actual-candidate-guards.json'):
        shutil.copyfile(directory / name, tmp_path / name)
    shutil.copyfile(ROOT / summary['completeModel'], tmp_path / 'refreshed-model.json')
    with np.load(ROOT / summary['completeOperators']) as archive:
        arrays = {key: archive[key].copy() for key in archive.files}
    inputs = {'basis': arrays['basis'], 'solverInputSha256': 'retained-source'}
    fixture = json.loads((ROOT / '.scratch/workflow-execution-fix/exact-event-constraints/corrected-caps-run-01/exact-replay-fixture.json').read_text())
    configuration = {'phase': 'joint_closure', 'eventContext': fixture['eventContext'],
                     'basisSha256': cli.sha256_array(arrays['basis'])}
    cli._accepted_checkpoint(tmp_path, inputs, configuration=configuration)
    with pytest.raises(cli.ReplayError):
        cli._verify_accepted_checkpoint(tmp_path, inputs)
    # One ULP is geometrically irrelevant but not the accepted coordinate identity.
    wrong = dict(arrays, origin=arrays['origin'].copy())
    wrong['origin'][0] = np.nextafter(wrong['origin'][0], np.inf)
    np.savez(tmp_path / 'refreshed-operators.npz', **wrong)
    with pytest.raises(cli.ReplayError, match='exact accepted coordinates'):
        cli._accepted_checkpoint(tmp_path, inputs, complete=True, configuration=configuration)
    assert not (tmp_path / 'checkpoint-complete.json').exists()
    np.savez(tmp_path / 'refreshed-operators.npz', **arrays)
    cli._accepted_checkpoint(tmp_path, inputs, complete=True,
                             configuration=configuration)
    assert cli._verify_accepted_checkpoint(tmp_path, inputs)['complete']
    with pytest.raises(cli.ReplayError, match='source mismatched'):
        cli._verify_accepted_checkpoint(tmp_path, dict(inputs, solverInputSha256='different'))


def test_exact_retained_resume_origin_identity_at_zero_and_nonzero(tmp_path):
    import scripts.replay_scaled_feasible_phase as cli
    receipt = tmp_path / 'source.json'
    receipt.write_text(json.dumps({
        'afterSha256': cli.file_sha256(ROOT / 'exercise_motion_pkg/controlled_motion.py')}))
    inputs = cli.load_producer_inputs(PRODUCER, fix_receipt_path=receipt)
    step_path = ROOT / '.scratch/workflow-execution-fix/exact-event-constraints/corrected-caps-run-01/joint-closure-step.json'
    directory = ROOT / '.scratch/workflow-execution-fix/in-context-closure/run-05/step-06'
    selected = json.loads((directory / 'selected-candidate.json').read_text())
    candidate = json.loads((directory / 'validated-candidate.json').read_text())
    provider, _ = cli._load_saved_exact_events(step_path, inputs)
    origin = np.asarray(candidate['fixedRig']['coordinates']).reshape(-1)
    expansion = np.asarray(selected['totalOriginalZ'])
    proof = cli._verify_retained_origin_identity(
        inputs, step_path, candidate, origin, provider.q0, inputs['basis'], expansion)
    assert proof['serializedPoseDigest'] == '2c84d40841a83944a91be1fac422392dd09882dd582dde25403a7341cea2a472'
    assert proof['changedCoordinates'] > 0
    model, residual, jacobian, numerical_origin, _ = cli._load_exact_origin_refresh(
        ROOT / '.scratch/workflow-execution-fix/residual-refresh-closure/run-02',
        inputs, origin, provider.q0, expansion)
    assert jacobian.shape == (len(residual), inputs['basis'].shape[1])
    np.testing.assert_array_equal(model['sequentialDomain']['originOriginalZ'], expansion)
    assert np.max(np.abs(numerical_origin - origin)) <= 1e-14
    with pytest.raises(cli.ReplayError, match='exact retained origin'):
        cli._verify_retained_origin_identity(
            inputs, step_path, candidate, provider.q0 + inputs['basis'] @ expansion,
            provider.q0, inputs['basis'], expansion)
    context = {'rig': provider.frozen_rig, 'count': len(candidate['frames']),
               'width': provider.frozen_rig.width}
    derived, _ = cli._serialize_saved_candidate(
        inputs, context, origin + 1e-4 * inputs['basis'][:, 0])
    assert cli.pose_digest(derived) != cli.pose_digest(candidate)
    assert (cli.cm.controlled_motion_fit_source_evidence_digest(derived)
            == cli.cm.controlled_motion_fit_source_evidence_digest(candidate))


def test_residual_directional_chunks_preserve_all_rows_and_columns():
    from exercise_motion_pkg import controlled_motion as cm
    def residual(q):
        return np.r_[q ** 2, np.sin(q), q.sum()]
    chunks = []
    def batch(probes):
        chunks.append(len(probes))
        return np.stack([residual(q) for q in probes])
    residual.directional_batch = batch
    origin = np.linspace(.1, .7, 7)
    basis = np.arange(7 * 19, dtype=float).reshape(7, 19) / 133
    scalar = cm.residual_directional_jacobian(
        lambda q: residual(q), origin, basis, step=1e-5, deadline=float('inf'))
    batched = cm.residual_directional_jacobian(
        residual, origin, basis, step=1e-5, deadline=float('inf'))
    assert chunks == [16, 16, 6]
    for a, b in zip(scalar, batched):
        np.testing.assert_array_equal(a, b)
    with pytest.raises(TimeoutError):
        cm.residual_directional_jacobian(
            residual, origin, basis, step=1e-5, deadline=0.)


def test_sequential_refresh_uses_actual_origin_and_preserves_caps():
    from exercise_motion_pkg import controlled_motion as cm
    model = {
        'contactConstraints': [{'identity': {'point': 'support'}, 'limitMeters': 2.,
                                'effectiveLimit': 1.8}],
        'temporalConstraints': [],
        'scalarConstraints': [{'identity': {'family': 'height'}, 'limit': .002}],
    }
    expected_origin = 1.04
    def factory(origin, basis, radius, deadline, *, exact_events_only):
        assert exact_events_only
        assert np.array_equal(origin, [expected_origin])
        assert radius == .03
        return {
            'status': 'ready',
            'contactConstraints': [
                {'identity': {'point': 'support'}, 'limitMeters': 9.,
                 'effectiveLimit': 8.8, 'marginMeters': .2, 'c0': [origin[0] ** 2],
                 'A': [[2 * origin[0]]]}],
            'temporalConstraints': [],
            'scalarConstraints': [{'identity': {'family': 'height'}, 'limit': .1}],
        }
    fresh, origin, residual, jacobian = cm.reduced_sequential_local_model(
        model, model_factory=factory, residual=lambda q: q ** 2,
        q0=np.array([1.]), basis=np.eye(1), expansion_z=np.array([.04]),
        radius=.03, deadline=float('inf'))
    assert fresh['contactConstraints'][0]['limitMeters'] == 2.
    assert fresh['contactConstraints'][0]['effectiveLimit'] == 1.8
    assert fresh['scalarConstraints'][0]['limit'] == .002
    assert fresh['sequentialDomain']['warmStartDelta'] == [0.]
    np.testing.assert_allclose(residual, origin ** 2)
    np.testing.assert_allclose(jacobian, [[2.08]], rtol=1e-8)
    expected_origin = np.nextafter(expected_origin, np.inf)
    fresh, origin, _, _ = cm.reduced_sequential_local_model(
        model, model_factory=factory, residual=lambda q: q ** 2,
        q0=np.array([1.]), basis=np.eye(1), expansion_z=np.array([.04]),
        radius=.03, deadline=float('inf'),
        origin_coordinates=np.array([expected_origin]))
    np.testing.assert_array_equal(origin, [expected_origin])
    assert fresh['sequentialDomain']['exactOriginCoordinatesPreserved']


def test_event_admission_uses_physical_limit_not_proposal_reserve():
    from exercise_motion_pkg import controlled_motion as cm

    row = {'normKind': 'finite_vector_norm',
           'identity': {'joint': 'support', 'metricSampleIndex': 0},
           'branch': 'magnitude', 'vector': [.75, 0., 0.],
           'A': [[0.], [0.], [0.]], 'radiusMeters': .5,
           'physicalRightHandSideMeters': 1.}
    model = {'eventCeilingConstraints': [row]}
    result = cm.reduced_feasibility_model_constraint_check(
        np.zeros(1), model, radius=1., heading_mode='final')
    event = next(item for item in result['rows'] if item['family'] == 'finite_vector_norm')
    assert result['passed'] and event['physicalPassed']
    assert event['proposalSlackMeters'] == -.25
    row['vector'] = [1.01, 0., 0.]
    result = cm.reduced_feasibility_model_constraint_check(
        np.zeros(1), model, radius=1., heading_mode='final')
    assert not result['passed']


def test_refresh_reserve_is_local_not_a_new_physical_threshold():
    import copy
    from exercise_motion_pkg import controlled_motion as cm

    root = ROOT / '.scratch/workflow-execution-fix/in-context-closure/run-02'
    fresh = json.loads((root / 'step-01/refreshed-model.json').read_text(encoding='utf-8'))
    previous = json.loads((root / 'program-model.json').read_text(encoding='utf-8'))
    row = fresh['contactConstraints'][12]
    actual = float(np.linalg.norm(row['c0']))
    assert actual > row['effectiveLimit']  # Saved failure, not a synthetic symptom.
    assert actual < row['limitMeters']
    for scale in (0.1, 1., 10.):
        f, p = copy.deepcopy(fresh), copy.deepcopy(previous)
        for model in (f, p):
            for contact in model['contactConstraints']:
                for key in ('limitMeters', 'effectiveLimit', 'marginMeters',
                            'measuredLinearizationErrorMeters'):
                    contact[key] *= scale
                contact['c0'] = (np.asarray(contact['c0']) * scale).tolist()
                contact['A'] = (np.asarray(contact['A']) * scale).tolist()
        fixed = cm.bind_sequential_physical_limits(f, p)
        rebound = fixed['contactConstraints'][12]
        assert rebound['limitMeters'] == p['contactConstraints'][12]['limitMeters']
        assert rebound['effectiveLimit'] == rebound['limitMeters'] - rebound['marginMeters']
        assert np.linalg.norm(rebound['c0']) < rebound['effectiveLimit']
        # A finite displacement outside the actual physical limit remains
        # outside the proposal ball too; no physical epsilon was introduced.
        out = np.asarray(rebound['c0'])
        out *= (rebound['limitMeters'] + rebound['marginMeters']) / np.linalg.norm(out)
        assert np.linalg.norm(out) > rebound['limitMeters'] > rebound['effectiveLimit']


def test_sequential_saved_program_and_contraction_without_capture():
    import scripts.replay_scaled_feasible_phase as cli
    directory = ROOT / '.scratch/workflow-execution-fix/sequential-local-model/run-01'
    retained = json.loads((directory / 'readiness.json').read_text())
    contracted = cli._contract_sequential_domain(retained, .0075)
    assert contracted['allAvailableInDomainNonEventRowsPass']
    assert not contracted['readyForSolve']
    endpoint = next(p for p in contracted['points'] if p['point'] == 'run03_endpoint')
    assert not endpoint['inside'] and len(endpoint['failedRows']) == 7
    original = json.loads(MODEL.read_text())
    fresh = json.loads((directory / 'model-complete.json').read_text())
    fresh = cli.cm.contract_reduced_sequential_model(fresh, .0075)
    assert cli._contract_sequential_domain(
        retained, .0075, model=fresh)['allAvailableInDomainNonEventRowsPass']
    assert fresh['contactConstraints'][12]['limitMeters'] == .0005
    actual = json.loads((ROOT / '.scratch/workflow-execution-fix/exact-event-constraints'
                        '/corrected-caps-evaluate-03/run-report.json').read_text())
    step_path = ROOT / '.scratch/workflow-execution-fix/exact-event-constraints/corrected-caps-run-01/joint-closure-step.json'
    step = json.loads(step_path.read_text())
    # The fixture loader checks saved input identities, not current code hashes.
    producer = json.loads(PRODUCER.read_text())
    identity = producer['identity']
    fixture_inputs = {
        'model': original, 'candidateSha256': identity['candidateSha256'],
        'solverInputSha256': identity['solverInputSha256'],
        'modelSha256': cli.file_sha256(MODEL),
        'jacobianSha256': producer['operators']['residualJacobianSha256'],
        'basisSha256': producer['operators']['basisSha256'],
    }
    old_provider, _ = cli._load_saved_exact_events(step_path, fixture_inputs)
    with np.load(directory / 'operators.npz') as archive:
        origin = archive['modelOrigin'].copy()
        basis = archive['basis'].copy()
        anchor = archive['acceptanceAnchorZ'] - archive['expansionZ']
    provider = cli.cm.ExactEventVectors(original, event_signed_vectors=old_provider.call,
                                       q0=origin, basis=basis)
    provider.cover_production_domain()
    accepted = {(r['identity']['joint'], int(r['identity']['metricSampleIndex']))
                for r in original['eventCeilingConstraints']}
    assert provider.separate_domain(np.zeros(basis.shape[1]), accepted)['passed']
    rejected = json.loads((directory.parent / 'contracted-run-01/selected-step.json').read_text())
    separation = provider.separate_domain(rejected['localDelta'], accepted)
    assert separation['detectorEquivalent'] and not separation['passed']
    assert separation['newIdentities']
    current = actual['physicalEvaluation']['candidate']['headingP95Degrees']
    acceptance = {
        'leftHeadingDegrees': current['left'], 'rightHeadingDegrees': current['right'],
        'headingDeficitDegrees': step['closureDeficits']['headingDegrees'],
        'eventDeficit': step['closureDeficits']['event'],
        'originalH0': cli.cm._reduced_phase1_heading_state(original)['h0Degrees'],
        'fullCost': actual['physicalEvaluation']['fullCost']['actual']['candidate'],
    }
    model = cli.cm.bind_sequential_exact_events(fresh, original, provider, anchor, acceptance)
    r = np.load(directory / 'residual.npy')
    J = np.load(directory / 'residual-jacobian.npy')
    program = cli.cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=.0075, residual=r, jacobian=J,
        phase=cli.cm.REDUCED_COUPLED_JOINT_CLOSURE,
        restoration_anchor_z=anchor, restoration_h_seed=step['restorationHSeedDegrees'],
        exact_events=provider)
    for point in retained['comparisons']:
        delta = np.asarray(point['delta'])
        if np.linalg.norm(delta) > .0075:
            continue
        certificate = cli._verify_saved_agreement(
            {'model': model, 'baselineResidual': r, 'jacobian': J}, program,
            delta, program.restoration_h_seed, t=1., anchor_z=anchor,
            h_seed=program.restoration_h_seed)
        assert certificate['allRowsAgreeWithIndependentZSpace'], certificate['agreementFailureIds']
        assert certificate['rowCount'] == len(program.rows)
        if not np.any(delta):
            assert certificate['allRowsFeasibleAtSavedPoint'], certificate['feasibilityFailureIds']
    rejected_certificate = cli._verify_saved_agreement(
        {'model': model, 'baselineResidual': r, 'jacobian': J}, program,
        np.asarray(rejected['localDelta']), program.restoration_h_seed,
        t=rejected['scaledLocalCoefficients'][-1], anchor_z=anchor,
        h_seed=program.restoration_h_seed)
    assert rejected_certificate['allRowsAgreeWithIndependentZSpace']
    assert not rejected_certificate['allRowsFeasibleAtSavedPoint']
    probe = next(np.asarray(p['delta']) for p in retained['comparisons']
                 if p['point'] == 'local_direction')
    x = np.r_[probe / .0075, 1.]
    direction = np.cos(np.arange(program.dimension, dtype=float) + 1.)
    direction /= np.linalg.norm(direction)
    finite = (program.values(x + 1e-5 * direction)
              - program.values(x - 1e-5 * direction)) / 2e-5
    np.testing.assert_allclose(program.jacobian(x) @ direction, finite,
                               rtol=1e-3, atol=1e-6)
    late = json.loads((ROOT / '.scratch/workflow-execution-fix/event-domain-coverage'
                      / 'recovered-run-01/trace.json').read_text())[-1]
    late_z = .0075 * np.asarray(late['scaledLocalCoefficients'][:-1])
    late_certificate = cli._verify_saved_agreement(
        {'model': model, 'baselineResidual': r, 'jacobian': J}, program,
        late_z, program.restoration_h_seed,
        t=late['scaledLocalCoefficients'][-1], anchor_z=anchor,
        h_seed=program.restoration_h_seed)
    assert late_certificate['allRowsAgreeWithIndependentZSpace']
    assert not late_certificate['allRowsFeasibleAtSavedPoint']
    assert any(row['family'] == 'event_neighbour_gate' and not row['feasible']
               for row in late_certificate['rows'])
    with pytest.raises(ValueError, match='requires exact'):
        cli.cm.ReducedCoupledScaledFeasibilityProgram(
            model, radius=.0075, residual=r, jacobian=J,
            phase=cli.cm.REDUCED_COUPLED_JOINT_CLOSURE,
            restoration_anchor_z=anchor)


@pytest.mark.parametrize('joint,index', [('left_wrist', 5), ('right_foot', 9)])
def test_full_detector_domain_crossing_and_source_motion(joint, index):
    from exercise_motion_pkg import controlled_motion as cm
    from exercise_motion_pkg.temporal_quality import (
        intra_clip_detector_domain, intra_clip_event_signed_vectors)
    names = ['pelvis', joint, 'neck']
    source = np.zeros((32, 3, 3))
    source[:, 2, 1] = 1.
    def capture(points, reference):
        domain = intra_clip_detector_domain(points, names, fps=30., knot_count=16)
        assert {p['joint'] for p in domain} == {joint}
        raw = intra_clip_event_signed_vectors(
            {n: points[:, j].tolist() for j, n in enumerate(names)},
            root_joint='pelvis', fps=30., body_height=1.,
            reference_tracks={n: reference[:, j].tolist() for j, n in enumerate(names)},
            reference_fps=30., fixed_positions=domain)
        severe = {(s['joint'], s['metricSampleIndex']) for s in raw['fixedSamples']
                  if cm.reduced_event_branch_violation(
                      s, body_scale=1., evaluation_fps=30.)['value'] > 0}
        actual = {(s['joint'], s['metricSampleIndex']) for s in raw['events']
                  if s['introducedByProcessing']} & {
                      (p['joint'], p['metricSampleIndex']) for p in domain}
        assert severe == actual
        return severe
    inside = source.copy()
    inside[index, 1, 0] = .001
    crossing = source.copy()
    crossing[index, 1, 0] = .03
    assert not capture(inside, source)
    assert capture(crossing, source)
    assert not capture(crossing, crossing)  # legitimate source articulation


@pytest.mark.parametrize('scale', [1e-3, 1., 1e3])
def test_strict_detector_inner_cap_implication_and_scale(scale):
    from exercise_motion_pkg import controlled_motion as cm
    threshold = .01 * scale
    contract = cm.strict_detector_inner_cap(threshold)
    cap = contract['innerCapMeters']
    tolerance = contract['normalizedTolerance']
    assert tolerance == pytest.approx(2e-6)
    assert cap / scale == pytest.approx(
        cm.strict_detector_inner_cap(.01)['innerCapMeters'], rel=1e-15)
    assert contract['maxAcceptedNormMeters'] < threshold
    # Both sides of the actual strict boundary, not merely a zero vector.
    for norm, accepted in [(cap, True), (np.nextafter(threshold, np.inf), False)]:
        assert (1. - norm ** 2 / cap ** 2 >= -tolerance) == accepted
    # Both source-relative branches are jointly necessary when the gate opens.
    reference = np.array([.02 * scale, 0., 0.])
    sample = {
        'candidateResidualMeters': float(np.linalg.norm(reference)),
        'referenceResidualMeters': float(np.linalg.norm(reference)),
        'addedResidualMeters': 0.,
        'magnitudeBranchFloorMeters': float(np.linalg.norm(reference)) / 3.,
        'vectorBranchFloorMeters': 1.4 * float(np.linalg.norm(reference))}
    assert cm.reduced_event_branch_violation(
        sample, body_scale=scale, evaluation_fps=30.)['value'] == 0.
    for field, floor in [('candidateResidualMeters', 'magnitudeBranchFloorMeters'),
                         ('addedResidualMeters', 'vectorBranchFloorMeters')]:
        changed = dict(sample)
        changed[field] = (sample['referenceResidualMeters'] if field.startswith('candidate')
                          else 0.) + 2. * sample[floor]
        assert cm.reduced_event_branch_violation(
            changed, body_scale=scale, evaluation_fps=30.)['value'] > 0.


def test_admitted_warm_start_keeps_exact_scalar_and_original_anchor():
    import scripts.replay_scaled_feasible_phase as cli
    directory = ROOT / '.scratch/workflow-execution-fix/exact-event-constraints'
    path = directory / 'corrected-caps-run-01/joint-closure-step.json'
    saved = json.loads(path.read_text())
    actual = json.loads((directory / 'corrected-caps-evaluate-03/run-report.json').read_text())
    x = cli._admitted_warm_start(saved, actual, path, RADIUS)
    assert np.array_equal(x, saved['scaledCoefficients'])
    assert x[-1] == saved['rho']
    assert not np.array_equal(RADIUS * x[:-1], saved['restorationAnchorZ'])
    actual['status'] = 'evaluated_saved_rejected_regression'
    with pytest.raises(cli.ReplayError, match='hash-bound'):
        cli._admitted_warm_start(saved, actual, path, RADIUS)


def test_saved_exact_evaluator_preserves_producer_rows(monkeypatch, tmp_path):
    import scripts.replay_scaled_feasible_phase as cli

    directory = ROOT / '.scratch/workflow-execution-fix/exact-event-constraints'
    receipt = tmp_path / 'source-fix.json'
    receipt.write_text(json.dumps({
        'afterSha256': cli.file_sha256(ROOT / 'exercise_motion_pkg/controlled_motion.py')}))
    inputs = cli.load_producer_inputs(PRODUCER, fix_receipt_path=receipt)
    args = cli.build_parser().parse_args([
        '--mode', 'evaluate-saved', '--producer-receipt', str(PRODUCER),
        '--saved-step', str(directory / 'corrected-caps-run-01/joint-closure-step.json'),
        '--output-dir', str(tmp_path)])
    step = json.loads(Path(args.saved_step).read_text())
    affine = cli.cm.ReducedCoupledScaledFeasibilityProgram(
        inputs['model'], radius=inputs['radius'],
        residual=inputs['baselineResidual'], jacobian=inputs['jacobian'],
        phase=cli.cm.REDUCED_COUPLED_JOINT_CLOSURE,
        restoration_anchor_z=step['restorationAnchorZ'],
        restoration_h_seed=step['restorationHSeedDegrees'])
    old = cli._verify_saved_agreement(
        inputs, affine, np.asarray(step['coefficients']),
        step['restorationHSeedDegrees'], t=step['rho'],
        anchor_z=np.asarray(step['restorationAnchorZ']),
        h_seed=step['restorationHSeedDegrees'])
    assert old['feasibilityFailureIds'] == [
        'event_ceiling:right_foot:15:magnitude',
        'epigraph:right_foot:14:magnitude']

    def no_capture(*args):
        raise RuntimeError('regression stops before physical capture')

    monkeypatch.setattr(cli, '_capture_context', no_capture)
    report = cli._evaluate_saved(args, inputs, cli._base_report(args), None)
    assert report['status'] == 'evaluated_saved_capture_failed'
    assert report['exactReplay']['candidateAndAnchorVectorsExact']
    agreement = report['modelPointAgreement']
    assert agreement['rowCount'] == 119
    assert agreement['allRowsAgreeWithIndependentZSpace']
    assert agreement['allRowsFeasibleAtSavedPoint']
    provider, fixture = cli._load_saved_exact_events(args.saved_step, inputs)
    q = provider.q0 + provider.basis @ np.asarray(step['coefficients'])
    assert cli._canonical_sha256(provider.call(q)) != cli._canonical_sha256(
        provider.samples(step['coefficients'])['raw'])

    def stop_before_readiness(*args, **kwargs):
        raise RuntimeError('same-point live boundary passed')

    context = {
        'q0': provider.q0, 'baseResidual': inputs['baselineResidual'],
        'sink': {'eventSignedVectors': provider.call,
                 'eventContext': fixture['eventContext'],
                 'readinessMetrics': stop_before_readiness}}
    with pytest.raises(RuntimeError, match='same-point live boundary passed'):
        cli._evaluate_saved(args, inputs, cli._base_report(args), None,
                            context=context)
    retained = json.loads((tmp_path / 'evaluation-context.json').read_text())
    assert retained['liveFrozenVectorsExact']


def test_exact_event_rows_share_nonlinear_values_derivatives_and_deadline():
    from exercise_motion_pkg import controlled_motion as cm

    identity = {'joint': 'joint', 'metricSampleIndex': 2}
    model = {'epigraphConstraints': [{'identity': identity}]}
    calls = []

    def exact(q, positions):
        calls.append(q.copy())
        vector = np.array([q[0] ** 2, np.sin(q[1]), q[0] * q[1]])
        reference = np.array([.01, .02, -.03])
        return {'fixedSamples': [{
            **identity, 'signedCandidateResidualMeters': vector.tolist(),
            'signedAddedResidualMeters': (vector - reference).tolist(),
            'signedReferenceResidualMeters': reference.tolist()}]}

    provider = cm.ExactEventVectors(
        model, event_signed_vectors=exact, q0=[.1, .2],
        basis=np.eye(2), step=1e-6)
    x = np.array([.2, -.3, .7])
    common = dict(identity=identity, vector=[9., 9., 9.],
                  A=np.zeros((3, 2)), units='meters', physical_units='meters',
                  scale=1., extra={'radius': .03, 'branch': 'magnitude',
                                  'effectiveLimit': .2, 'physicalLimit': .2})
    ceiling = cm._SquaredBallFeasibilityRow(
        **common, row_id='ceiling', family='event_ceiling', denominator=.04)
    epigraph = cm._NormEpigraphFeasibilityRow(
        **{**common, 'extra': {**common['extra'], 'branch': 'vector'}},
        row_id='epigraph', family='epigraph_branch', rhs=.1, floor=.02,
        t_index=2, scalar_coefficient=2.)
    for row in (ceiling, epigraph):
        row.exact_events = provider
    q = np.array([.1, .2]) + .03 * x[:2]
    v = np.array([q[0] ** 2, np.sin(q[1]), q[0] * q[1]])
    J = np.array([[2 * q[0], 0.], [0., np.cos(q[1])], [q[1], q[0]]])
    assert ceiling.value(x) == pytest.approx(1 - v @ v / .04)
    np.testing.assert_allclose(ceiling.gradient(x)[:2],
                               -2 * .03 * v @ J / .04, atol=1e-9)
    added = v - [.01, .02, -.03]
    assert epigraph.value(x) == pytest.approx(
        2 * x[2] - (np.linalg.norm(added) - .1) / .02)
    np.testing.assert_allclose(epigraph.gradient(x),
        np.r_[-.03 * added @ J / np.linalg.norm(added) / .02, 2.], atol=1e-9)
    assert len(calls) == 5
    ceiling.value(x.copy())
    epigraph.gradient(x.copy())
    assert len(calls) == 5
    with pytest.raises(NotImplementedError):
        ceiling.hessian(x)
    provider.deadline = 0.
    with pytest.raises(TimeoutError):
        ceiling.value(x + .01)

    # Saved fully evaluated real trial: the former affine-anchor caps admitted
    # this point, but the unchanged actual run03 no-growth check rejected it.
    import scripts.replay_scaled_feasible_phase as cli
    root = ROOT / '.scratch/workflow-execution-fix/exact-event-constraints'
    fixture = json.loads((root / 'run-02/exact-replay-fixture.json').read_text())
    old_trials = json.loads((root / 'audit-01/all-trials.json').read_text())
    trial = next(row for row in old_trials if row['traceIndex'] == 24)
    assert trial['admissibleModelPoint']
    anchor_raw = json.loads((root / 'run-02/selected-exact-vectors.json').read_text())['anchor']
    model = json.loads(MODEL.read_text())
    anchor = np.asarray(fixture['anchorZ'])
    z = np.asarray(trial['coefficients'])
    # This regression consumes saved production vectors, not another capture.
    def saved_vectors(q, positions):
        if np.array_equal(q, anchor):
            return anchor_raw
        np.testing.assert_allclose(q, z, rtol=0, atol=1e-18)
        return trial['exactVectors']
    provider = cm.ExactEventVectors(
        model, event_signed_vectors=saved_vectors,
        q0=np.zeros(z.size), basis=np.eye(z.size))
    r = np.asarray(json.loads(PRODUCER.read_text())['jacobian']['baselineResidual'])
    J = np.load(JACOBIAN)
    saved = json.loads((root / 'run-02/joint-closure-step.json').read_text())
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=RADIUS, residual=r, jacobian=J,
        phase=cm.REDUCED_COUPLED_JOINT_CLOSURE,
        restoration_anchor_z=anchor, restoration_h_seed=saved['restorationHSeedDegrees'],
        exact_events=provider)
    agreement = cli._verify_saved_agreement(
        {'model': model, 'jacobian': J, 'baselineResidual': r}, program, z,
        program.restoration_h_seed, t=trial['scaledCoefficients'][-1],
        anchor_z=anchor, h_seed=program.restoration_h_seed)
    assert agreement['allRowsAgreeWithIndependentZSpace']
    assert agreement['rowCount'] == 119
    assert not agreement['allRowsFeasibleAtSavedPoint']
    assert len(agreement['feasibilityFailureIds']) == 4
    assert all(row.startswith('event_ceiling:') for row in agreement['feasibilityFailureIds'])
    after = {(s['joint'], s['metricSampleIndex']): s
             for s in trial['exactVectors']['fixedSamples']}
    # Every protected identity, both branches, independent dimensionless
    # inequality. No generic meter-row tolerance may widen the actual guard.
    checked = 0
    for row in agreement['rows']:
        if row['family'] != 'event_ceiling':
            continue
        _, joint, index, branch = row['id'].split(':')
        cap = program.event_caps[(joint, int(index), branch)]
        vector = after[(joint, int(index))][
            'signedCandidateResidualMeters' if branch == 'magnitude'
            else 'signedAddedResidualMeters']
        norm = np.linalg.norm(vector)
        actual_branch = (norm - cap['physicalRightHandSideMeters']) / cap['floorMeters']
        expected = (
            actual_branch <= cap['actualAnchorViolation'] + cap['actualAllowance']
            and norm <= cap['oldCapMeters'] + cm.reduced_primal_row_tolerance(cap['oldCapMeters']))
        assert row['feasible'] == expected
        checked += 1
    assert checked == len(model['eventCeilingConstraints'])


def test_event_local_expansion_is_not_acceptance_anchor():
    from exercise_motion_pkg import controlled_motion as cm

    model = {'epigraphConstraints': [
        {'identity': {'joint': 'joint', 'metricSampleIndex': 2}}],
        'physicalCap': 0.125}
    original = json.dumps(model, sort_keys=True)
    q0 = np.array([0.1, 0.2])
    basis = np.array([[1., 0.2], [0.3, 1.]])
    expansion = np.array([0.02, -0.01])
    anchor = np.array([0.001, 0.002])

    def vectors(q, positions):
        candidate = np.array([q[0] ** 2, q[1] ** 2, q[0] * q[1]])
        reference = np.array([0.01, 0.02, 0.03])
        return {'fixedSamples': [{
            **positions[0],
            'signedCandidateResidualMeters': candidate.tolist(),
            'signedReferenceResidualMeters': reference.tolist(),
            'signedAddedResidualMeters': (candidate - reference).tolist()}]}

    local = cm.reduced_event_local_vector_model(
        model, event_signed_vectors=vectors, q0=q0, basis=basis,
        expansion_z=expansion, acceptance_anchor_z=anchor,
        local_radius=0.01, original_radius=0.03)
    assert json.dumps(model, sort_keys=True) == original
    assert local['restorationAnchorZ'] == anchor.tolist()
    assert local['eventExpansionZ'] == expansion.tolist()
    assert not local['expansionIsAcceptedIncumbent']
    q = q0 + basis @ expansion
    analytic = np.array([[2*q[0], 0.], [0., 2*q[1]], [q[1], q[0]]]) @ basis
    np.testing.assert_allclose(local['rows'][0]['Jevent'], analytic, atol=1e-10)
    z = expansion + np.array([0.002, -0.003])
    predicted = cm.reduced_event_local_vector_prediction(local, local['rows'][0], z)
    np.testing.assert_allclose(
        predicted['candidate'],
        np.array([q[0]**2, q[1]**2, q[0]*q[1]]) + analytic @ (z-expansion))
    assert cm.reduced_event_local_domain_slacks(local, anchor)['localRadius'] < 0
    assert cm.reduced_event_local_domain_slacks(local, z)['localRadius'] > 0
    assert cm.reduced_event_local_domain_slacks(local, [0.04, 0.])['originalRadius'] < 0


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run_cli(output_dir: Path, *extra: str) -> subprocess.CompletedProcess:
    command = [
        sys.executable, str(CLI),
        '--producer-receipt', str(PRODUCER),
        '--fix-receipt', str(FIX_RECEIPT),
        '--output-dir', str(output_dir),
        *extra,
    ]
    return subprocess.run(command, cwd=str(ROOT), text=True,
                          capture_output=True, timeout=300)


def test_cli_preflight_retained_receipt_ready_and_zero_optimizer(tmp_path):
    before = {path: _sha(path) for path in (MODEL, JACOBIAN)}
    result = _run_cli(tmp_path / 'preflight', '--mode', 'preflight')
    assert result.returncode == 0, result.stderr + result.stdout
    report = json.loads((tmp_path / 'preflight/run-report.json').read_text())
    assert report['status'] == 'preflight_ready'
    boundary = report['boundary']
    assert boundary['ready'] is True
    assert boundary['algebraApiReady'] is True
    checks = boundary['algebraChecks']
    assert checks['weightedHessian']['checkedRows'] >= 100
    assert checks['weightedHessian']['oneArgumentRejected'] is True
    assert checks['iterationCallback']['twoArgumentCallAccepted'] is True
    assert checks['iterationCallback']['traceEntriesRecorded'] >= 1
    assert checks['constraintPreparation']['preparedCount'] == 106
    assert report['counters']['optimizerCalls'] == 0
    assert report['counters']['captures'] == 0
    assert report['counters']['modelBuilds'] == 0
    assert before == {path: _sha(path) for path in (MODEL, JACOBIAN)}


def test_cli_certificate_only_retained_nonzero_witness(tmp_path):
    result = _run_cli(tmp_path / 'certificate', '--mode', 'certificate-only')
    assert result.returncode == 0, result.stderr + result.stdout
    report = json.loads((tmp_path / 'certificate/run-report.json').read_text())
    certificate = report['certificateOnly']
    assert report['status'] == 'certificate_ready'
    assert certificate['rowCount'] == 118
    assert certificate['allRowsAgreeWithIndependentZSpace'] is True
    assert certificate['allRowsFeasibleAtWitness'] is True
    witness = certificate['witness']
    assert witness['activeCeilingIndices'] == [0, 2, 4, 6, 8, 11, 13, 15, 17]
    assert witness['activeGradientRank'] == 12
    assert witness['h'] == pytest.approx(0.3720874337385351, rel=0, abs=1e-15)
    assert witness['coefficientNorm'] == pytest.approx(1e-4, rel=1e-12)
    assert certificate['affineColumn44']['matched'] is True
    assert certificate['affineColumn44']['programDerivative'] == pytest.approx(
        0.14703977622286146, rel=1e-12)
    continuation = certificate['phase1ContinuationGate']
    assert continuation['passed'] is True
    assert continuation['continuation']['hDecrease'] is True
    assert continuation['continuation']['leftNonGrowth'] is True
    assert certificate['finalStrictGate']['passed'] is False
    assert certificate['finalStrictGate']['rows']  # serialized strict rows
    failed = [row for row in certificate['finalStrictGate']['rows']
              if not row['passed']]
    assert any((row.get('identity') or {}).get('side') == 'right'
               for row in failed)
    assert report['counters']['optimizerCalls'] == 0
    assert report['counters']['captures'] == 0
    # Stored-matrix witness margins from the retained receipt.
    by_family = {}
    for row in certificate['rows']:
        if row['physical'] is not None:
            by_family.setdefault(row['family'], []).append(row['physical'])
    assert min(by_family['contact']) == pytest.approx(
        3.506229334441287e-05, rel=1e-9)
    assert min(by_family['temporal']) == pytest.approx(
        0.00013017033054497744, rel=1e-9)
    assert min(by_family['event_ceiling']) == pytest.approx(
        2.946934904494297e-06, rel=1e-9)


def test_cli_preflight_blocks_missing_producer_receipt(tmp_path):
    output = tmp_path / 'missing'
    command = [
        sys.executable, str(CLI), '--mode', 'preflight',
        '--producer-receipt', str(tmp_path / 'does-not-exist.json'),
        '--output-dir', str(output),
    ]
    result = subprocess.run(command, cwd=str(ROOT), text=True,
                            capture_output=True, timeout=120)
    assert result.returncode == 2
    report = json.loads((output / 'run-report.json').read_text())
    assert report['status'] == 'preflight_blocked_identity'
    assert report['counters']['optimizerCalls'] == 0
    assert report['counters']['captures'] == 0


def test_cli_preflight_blocks_stale_candidate_identity(tmp_path):
    receipt = json.loads(PRODUCER.read_text())
    receipt['identity']['candidateSha256'] = '0' * 64
    receipt['artifactsDir'] = str(PRODUCER.parent)
    stale_receipt = tmp_path / 'stale-receipt.json'
    stale_receipt.write_text(json.dumps(receipt), encoding='utf-8')
    output = tmp_path / 'stale'
    command = [
        sys.executable, str(CLI), '--mode', 'preflight',
        '--producer-receipt', str(stale_receipt),
        '--fix-receipt', str(FIX_RECEIPT),
        '--output-dir', str(output),
    ]
    result = subprocess.run(command, cwd=str(ROOT), text=True,
                            capture_output=True, timeout=120)
    assert result.returncode == 2
    report = json.loads((output / 'run-report.json').read_text())
    assert report['status'] == 'preflight_blocked_identity'
    assert any('candidate is stale' in failure
               for failure in report['failures'])
    assert report['counters']['optimizerCalls'] == 0


def test_cli_run_requires_explicit_deadline(tmp_path):
    result = _run_cli(tmp_path / 'run', '--mode', 'run',
                      '--phase', 'phase1-continuation')
    assert result.returncode == 2
    report = json.loads((tmp_path / 'run/run-report.json').read_text())
    assert report['status'] == 'blocked_explicit_deadline_required'
    assert report['counters']['optimizerCalls'] == 0
    assert report['counters']['captures'] == 0


def test_shared_affine_rows_apply_radius_once_and_report_radius():
    from exercise_motion_pkg import controlled_motion as cm
    model = json.loads(MODEL.read_text())
    program = cm.ReducedCoupledScaledFeasibilityProgram(model, radius=RADIUS)
    affine = [row for row in program.rows if row.is_affine]
    heading_rows = {row.row_id: row for row in affine}
    for row_id in ('heading:left', 'heading:right:elastic', 'height'):
        row = heading_rows[row_id]
        assert row.extra['radius'] == RADIUS
    fallback = [row for row in affine
                if row.row_id.startswith('epigraph:')
                and row.row_id.endswith(':linear')]
    for row in fallback:
        assert row.extra['radius'] == RADIUS
        assert 'gradientOriginal' in row.extra
    right = heading_rows['heading:right:elastic']
    x = program.initial_x()
    direction = np.zeros(program.column_count)
    direction[44] = 0.01
    x[:program.column_count] = direction
    gradient = np.asarray(right.extra['gradientOriginal'], dtype=float)
    expected_slack = (15.0 + x[program.column_count]
                      - (float(right.extra['baselineValue'])
                         + float(gradient @ (RADIUS * direction)))) / 15.
    assert float(right.value(x)) == pytest.approx(expected_slack, rel=1e-12)
    physical = right.physical(x, program.dimension)
    assert physical['radius'] == RADIUS
    assert physical['slack'] == pytest.approx(
        expected_slack * 15., rel=1e-12, abs=1e-12)
    # Column 44 now carries exactly one radius factor.
    assert float(right.gradient(x)[44]) == pytest.approx(
        -RADIUS * gradient[44] / 15., rel=1e-12)
    with pytest.raises(ValueError):
        right.extra.pop('radius')
        right.physical(x, program.dimension)

def _seeded_step(tmp_path, seed_report: Path):
    """Drive the shared solver with a fake optimizer; no solve is performed."""
    from exercise_motion_pkg import controlled_motion as cm
    model = json.loads(MODEL.read_text())
    jacobian = np.load(JACOBIAN)
    residual = json.loads(PRODUCER.read_text())['jacobian']['baselineResidual']
    residual = np.asarray(residual, dtype=float)
    seen = {}
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=RADIUS, residual=residual, jacobian=jacobian)

    def fake_minimize(fun, x0, **kwargs):
        seen['x0'] = np.asarray(x0, dtype=float).copy()
        seen['bounds'] = kwargs['bounds']
        seen['keepFeasible'] = [
            bool(np.all(np.asarray(item.keep_feasible)))
            for item in kwargs['constraints']]
        raise StopIteration('probe only: no optimizer step is taken')

    # Load the seed through the CLI helper so the receipt binding is the same
    # code path the run mode uses.
    sys.path.insert(0, str(ROOT / 'scripts'))
    import replay_scaled_feasible_phase as replay
    inputs = replay.load_producer_inputs(PRODUCER, fix_receipt_path=FIX_RECEIPT)
    seed = replay.load_seed_point(seed_report, inputs, program)
    seen['seed'] = seed
    seen['report'] = cm.solve_reduced_coupled_feasible_phase1(
        residual=residual, jacobian=jacobian, model=model, radius=RADIUS,
        feasibility_preserving=True, initial_point=seed['x'],
        minimize_function=fake_minimize)
    return seen


def test_seeded_certificate_start_is_strictly_interior_and_not_a_result(
        tmp_path):
    from exercise_motion_pkg import controlled_motion as cm
    certificate_dir = tmp_path / 'certificate'
    result = _run_cli(certificate_dir, '--mode', 'certificate-only')
    assert result.returncode == 0, result.stderr + result.stdout
    seen = _seeded_step(tmp_path, certificate_dir / 'run-report.json')

    model = json.loads(MODEL.read_text())
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=RADIUS,
        residual=np.asarray(json.loads(PRODUCER.read_text())['jacobian']
                            ['baselineResidual'], dtype=float),
        jacobian=np.load(JACOBIAN))
    assert len(program.rows) == 118
    seed = seen['seed']
    # The optimizer is started exactly at the receipt-bound witness ...
    assert np.array_equal(seen['x0'], seed['x'])
    # ... h stays inside the ORIGINAL [0, h0] bound, not a redefined target.
    assert seen['bounds'][-1] == (0., program.h0)
    assert 0. < seed['h'] < program.h0
    # Every row is keep_feasible at a strictly interior seed, so SciPy takes
    # each barrier slack from the true row slack instead of max(-1.5*c0, 1).
    assert all(seen['keepFeasible'])
    mask, boundary, _ = cm.reduced_coupled_phase1_keep_feasible_mask(
        program, seed['x'])
    assert boundary == []
    assert seed['minNormalizedSlack'] > 0.
    # The probe raises before any step, so this only proves the boundary was
    # crossed with the seed: no feasible iterate, therefore no result.
    probe = seen['report']
    assert probe['seedPoint']['strictlyInterior'] is True
    assert probe['primalFeasible'] is False

    # A continuation point is not a completed movement: the seed is recorded
    # but never retained as the Phase-I result.
    report = cm.solve_reduced_coupled_feasible_phase1(
        residual=np.asarray(json.loads(PRODUCER.read_text())['jacobian']
                            ['baselineResidual'], dtype=float),
        jacobian=np.load(JACOBIAN), model=model, radius=RADIUS,
        feasibility_preserving=True, initial_point=seed['x'],
        minimize_function=lambda fun, x0, **kwargs: _SeedOnlyResult(x0))
    assert report['seedPoint']['used'] is True
    assert report['seedPoint']['strictlyInterior'] is True
    assert report['retention']['seedH'] == pytest.approx(seed['h'], abs=0.)
    assert report['retention']['retainedImprovedOverSeed'] is False
    assert report['primalFeasible'] is False
    assert report['status'] == 'phase1_primal_infeasible'
    assert 'continuation point' in report['reason']
    assert 'coefficients' not in report


class _SeedOnlyResult:
    """Mimic a solver that returns the seed unchanged."""

    def __init__(self, x):
        self.x = np.asarray(x, dtype=float).copy()
        self.success = True
        self.status = 1
        self.message = 'seed returned unchanged'
        self.nit = 1
        self.constr_violation = 0.
        self.optimality = 0.


def test_cli_seed_receipt_rejects_a_non_strict_seed(tmp_path):
    certificate_dir = tmp_path / 'certificate'
    result = _run_cli(certificate_dir, '--mode', 'certificate-only')
    assert result.returncode == 0, result.stderr + result.stdout
    seed = json.loads((certificate_dir / 'run-report.json').read_text())
    # Move the seed onto the boundary: h = h0 is the zero point again.
    seed['certificateOnly']['witness']['h'] = 0.3731635582967119
    tampered = tmp_path / 'tampered-seed.json'
    tampered.write_text(json.dumps(seed), encoding='utf-8')
    output = tmp_path / 'blocked'
    blocked = _run_cli(output, '--mode', 'preflight',
                       '--seed-receipt', str(tampered))
    assert blocked.returncode == 2
    report = json.loads((output / 'run-report.json').read_text())
    assert report['status'] == 'preflight_blocked_seed'
    assert any('strictly inside' in failure for failure in report['failures'])
    assert report['counters']['optimizerCalls'] == 0
    assert report['counters']['captures'] == 0



def _load_saved_step_and_program():
    from exercise_motion_pkg import controlled_motion as cm
    model = json.loads(MODEL.read_text())
    jacobian = np.load(JACOBIAN)
    residual = np.asarray(json.loads(PRODUCER.read_text())['jacobian']
                          ['baselineResidual'], dtype=float)
    step = json.loads(STEP.read_text())
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=float(step['radius']), residual=residual,
        jacobian=jacobian)
    return cm, model, residual, jacobian, step, program


def test_run_mode_reconstructs_all_118_rows_at_original_z_not_scaled_y():
    """The saved nonzero point must be checked in original z space, not y.

    Regression for the seeded-run false rejection: run mode previously passed
    ``scaledCoefficients`` (y = z/radius) as z, inflating contact rows by
    1/radius. All 118 program rows, the independent z-space reconstruction and
    the original model equations must agree at the saved z, while the genuine
    wrong-argument contact values must still be rejected (negative control).
    """
    cm, model, residual, jacobian, step, program = (
        _load_saved_step_and_program())
    radius = float(step['radius'])
    y = np.asarray(step['scaledCoefficients'][:-1], dtype=float)
    z = np.asarray(step['coefficients'], dtype=float)
    h = float(step['scaledCoefficients'][-1])
    assert np.array_equal(z, radius * y)
    assert not np.allclose(z, y)
    sys.path.insert(0, str(ROOT / 'scripts'))
    import replay_scaled_feasible_phase as replay
    z_mode, h_mode = replay._original_coefficients(step, program)
    assert np.array_equal(z_mode, z)
    assert h_mode == h

    x = np.concatenate([z / radius, [h]])
    certificate = program.certificate(x)
    rows = {row['id']: row for row in certificate['rows']}
    independent = cm._reduced_phase1_independent_row_values(
        model, z=z, t=float(step['t0']), radius=radius,
        residual=residual, jacobian=jacobian, h=h)
    assert len(certificate['rows']) == 118
    assert len(independent) == 118
    max_difference = 0.0
    for item in independent:
        row = rows[item['id']]
        difference = abs(float(row['normalizedSlack']) / float(row['scale'])
                         - float(item['value']))
        max_difference = max(max_difference, difference)
        tolerance = cm.reduced_primal_row_tolerance(
            item.get('effectiveLimit', item.get('limit', 1.)),
            dimensionless=item['family'] in (
                'dimensionless', 'normalized_branch_threshold'))
        assert float(item['value']) >= -tolerance, item['id']
    assert max_difference < 1e-9

    # Distinct stored contact caps are each respected in metres by the row
    # builder; the caps differ, so this is not a single-row tautology.
    contact0 = rows['contact:0']['physical']
    contact12 = rows['contact:12']['physical']
    assert contact0['normMeters'] <= contact0['effectiveLimit']
    assert contact12['normMeters'] <= contact12['effectiveLimit']
    assert abs(contact0['effectiveLimit']
               - contact12['effectiveLimit']) > 1e-6

    # Negative control: the OLD wrong argument (y) is a genuine violation.
    wrong = {item['id']: item for item in
             cm._reduced_phase1_independent_row_values(
                 model, z=y, t=float(step['t0']), radius=radius,
                 residual=residual, jacobian=jacobian, h=h)}
    assert wrong['contact:0']['value'] < -1.0
    assert wrong['contact:12']['value'] < -1.0

    gate = cm.reduced_feasibility_model_constraint_check(
        z, model, radius=radius,
        baseline_cost=0.5 * float(residual @ residual),
        jacobian=jacobian, residual=residual,
        heading_mode='phase1_elastic', h=h, h0=program.h0)
    assert gate['passed'] is True
    assert gate['radiusPassed'] is True
    wrong_gate = cm.reduced_feasibility_model_constraint_check(
        y, model, radius=radius,
        baseline_cost=0.5 * float(residual @ residual),
        jacobian=jacobian, residual=residual,
        heading_mode='phase1_elastic', h=h, h0=program.h0)
    assert wrong_gate['passed'] is False


def test_contact_row_applies_radius_once_for_distinct_radii_and_limits():
    """Physical contact norm is radius-invariant when z is held fixed."""
    from exercise_motion_pkg import controlled_motion as cm
    model = json.loads(MODEL.read_text())
    step = json.loads(STEP.read_text())
    z = np.asarray(step['coefficients'], dtype=float)
    h = float(step['scaledCoefficients'][-1])
    row_ids = ('contact:0', 'contact:12')
    norms = {}
    for radius in (0.03, 0.05):
        program = cm.ReducedCoupledScaledFeasibilityProgram(model, radius=radius)
        x = np.concatenate([z / radius, [h]])
        contact_rows = {row.row_id: row for row in program.rows
                        if row.family == 'contact'}
        for index, item in enumerate(model['contactConstraints']):
            row_id = 'contact:%d' % index
            if row_id not in row_ids:
                continue
            row = contact_rows[row_id]
            expected = float(np.linalg.norm(
                np.asarray(item['c0'], dtype=float)
                + np.asarray(item['A'], dtype=float) @ z))
            reported = row.physical(x, program.dimension)['normMeters']
            assert reported == pytest.approx(expected, rel=1e-12, abs=1e-12)
            assert float(item['effectiveLimit']) == row.extra['effectiveLimit']
            norms.setdefault(row_id, []).append(reported)
    for values in norms.values():
        assert values[0] == pytest.approx(values[1], rel=1e-12, abs=1e-12)


def test_cli_evaluate_saved_physical_zero_optimizer(tmp_path, monkeypatch):
    """The saved model point is evaluated physically with zero optimizer calls.

    The exact saved z is decoded through ``_original_coefficients`` (cross
    checked against radius * scaledCoefficients), applied as q = q0 + B z
    through the captured production rig, persisted with provenance, and run
    through the unchanged immutable 25 owner against the original generation
    fit report, never the candidate itself.
    """
    import scipy.optimize
    sys.path.insert(0, str(ROOT / 'scripts'))
    import replay_scaled_feasible_phase as replay

    calls = {'minimize': 0}

    def forbidden_minimize(*args, **kwargs):
        calls['minimize'] += 1
        raise AssertionError('evaluate-saved must never call an optimizer')

    monkeypatch.setattr(scipy.optimize, 'minimize', forbidden_minimize)
    out = tmp_path / 'evaluate'
    code = replay.main([
        '--mode', 'evaluate-saved',
        '--producer-receipt', str(PRODUCER),
        '--fix-receipt', str(FIX_RECEIPT),
        '--saved-step', str(STEP),
        '--output-dir', str(out),
    ])
    assert code == 0
    assert calls['minimize'] == 0
    report = json.loads((out / 'run-report.json').read_text())
    assert report['status'] == 'evaluated_saved_phase1_retained'
    assert report['counters']['optimizerCalls'] == 0
    assert report['counters']['captures'] == 1
    assert report['counters']['full25Validations'] == 1
    assert report['counters']['modelBuilds'] == 0
    assert report['counters']['jacobianAcquisitions'] == 0
    assert report['counters']['fullFits'] == 0

    agreement = report['modelPointAgreement']
    assert agreement['rowCount'] == 118
    assert agreement['agreementFailureIds'] == []
    assert agreement['allRowsAgreeWithIndependentZSpace'] is True
    assert agreement['allRowsFeasibleAtSavedPoint'] is True
    assert agreement['finalStrictModelGate']['passed'] is False

    saved = report['savedStep']
    assert saved['sha256'] == _sha(STEP)
    assert saved['hDegrees'] == pytest.approx(0.36974851240543466, abs=0)
    assert saved['coefficientNorm'] == pytest.approx(
        0.00022955155897589, rel=1e-12)
    assert saved['scaledCoefficientNorm'] == pytest.approx(
        0.007651718632529666, rel=1e-12)
    assert saved['zEqualsRadiusScaledCoefficients'] is True

    coord = report['coordinateApplication']
    assert coord['basisShape'] == [3843, 102]
    assert coord['q0MaxAbsDifferenceFromParentCoordinatesMeters'] < 1e-12
    assert coord['baselineResidualMaxAbsDifference'] == 0.
    assert coord['deltaL2NormMeters'] == pytest.approx(
        0.0007019203039074119, rel=1e-12)

    candidate = report['evaluatedCandidate']
    assert Path(candidate['path']).is_file()
    provenance = candidate['provenance']
    for key in ('parentCandidateSha256', 'producerReceiptSha256',
                'sourceInputSha256', 'codeSha256', 'modelSha256',
                'basisSha256', 'jacobianSha256', 'savedStepSha256',
                'zSha256', 'q0Sha256', 'qNewSha256'):
        assert provenance[key], key
    assert provenance['rig']['jointNames'][:3] == [
        'pelvis', 'left_hip', 'right_hip']
    assert provenance['sampled']['frameJointNamesMatchRig'] is True
    assert provenance['sampled']['shoeOrientationFrameCount'] == 61
    assert provenance['sampled']['shoeOrientationPreserved'] is True
    assert provenance['material']['referenceCoordinatesPreserved'] is True
    assert provenance['material']['referenceBoneSidesPreserved'] is True
    assert provenance['clock']['fpsPreserved'] is True
    assert provenance['clock']['loopPreserved'] is True

    deltas = report['physicalEvaluation']['deltas']
    assert deltas['heightDeltaMillimeters'] == pytest.approx(
        -0.001134893535592596, abs=1e-12)
    assert deltas['rightHeadingDeltaDegrees'] == pytest.approx(
        -0.0034145892329515704, abs=1e-12)
    assert deltas['leftHeadingDeltaDegrees'] == pytest.approx(
        -0.0008216453086298259, abs=1e-12)
    assert deltas['usefulPhysicalProgress'] is True
    assert deltas['rightClosed'] is False

    immutable = report['immutable25']
    assert immutable['candidate']['counts'] == {
        'total': 25, 'passed': 23, 'failed': 2, 'unavailable': 0}
    assert immutable['candidate']['failedChecks'] == [
        'playback', 'sourceFootContactArticulation']
    assert immutable['lostBaselinePasses'] == []
    assert immutable['newFailureChecks'] == []
    assert immutable['baseline']['counts']['passed'] == 23
    assert immutable['candidate']['cameraHeading']['bySide']['right'][
        'absoluteAngularResidualP95Degrees'] == pytest.approx(
            15.36974896906376, rel=1e-12)

    physical = report['physicalEvaluation']
    assert physical['fixedEventNonIncrease']['rowCount'] == 9
    assert physical['fixedEventNonIncrease']['passed'] is True
    assert physical['playbackIntraClip']['baselineEventCount'] == 9
    assert physical['playbackIntraClip']['proposalEventCount'] == 9
    assert physical['playbackIntraClip']['regressions'] == []
    assert all(row['passed'] for row in physical['rawContactMaterial'])
    assert physical['fullCost']['nonIncrease'] is True
    assert physical['strictHeadingGatePassed'] is False

    decision = report['decision']
    assert decision['phase1Retained'] is True
    assert decision['all25Pass'] is False
    assert decision['noFixedEventGrowthOrNewIdentities'] is True
    assert decision['usable'] is False
    assert decision['promoted'] is False
    assert decision['baselineRemainsAcceptanceAuthority'] is True


def test_cli_evaluate_saved_requires_step_and_rejects_inconsistent_z(tmp_path):
    missing = tmp_path / 'missing'
    result = _run_cli(missing, '--mode', 'evaluate-saved')
    assert result.returncode == 2
    report = json.loads((missing / 'run-report.json').read_text())
    assert report['status'] == 'blocked_explicit_saved_step_required'
    assert report['counters']['optimizerCalls'] == 0
    assert report['counters']['captures'] == 0

    step = json.loads(STEP.read_text())
    step['scaledCoefficients'][0] += 1e-4
    tampered = tmp_path / 'tampered-step.json'
    tampered.write_text(json.dumps(step), encoding='utf-8')
    blocked = tmp_path / 'blocked'
    result = _run_cli(blocked, '--mode', 'evaluate-saved',
                      '--saved-step', str(tampered))
    assert result.returncode == 2
    report = json.loads((blocked / 'run-report.json').read_text())
    assert report['status'] == 'evaluated_saved_blocked_error'
    assert any('radius * scaledCoefficients' in failure
               for failure in report['failures'])
    assert report['counters']['optimizerCalls'] == 0
    assert report['counters']['captures'] == 0




def _restoration_inputs():
    from exercise_motion_pkg import controlled_motion as cm
    model = json.loads(MODEL.read_text(encoding='utf-8'))
    step = json.loads(STEP.read_text(encoding='utf-8'))
    z = np.asarray(step['coefficients'], dtype=float)
    h_seed = float(step['headingElasticDegrees'])
    start = cm.reduced_coupled_event_restoration_initial_point(
        model, radius=RADIUS, anchor_z=z, h_seed=h_seed)
    jacobian = np.load(JACOBIAN)
    residual = np.asarray(
        json.loads(PRODUCER.read_text(encoding='utf-8'))['jacobian']
        ['baselineResidual'], dtype=float)
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=RADIUS, residual=residual, jacobian=jacobian,
        initial_point=start['x'], phase=cm.REDUCED_COUPLED_EVENT_RESTORATION,
        restoration_anchor_z=z, restoration_h_seed=h_seed)
    return cm, model, step, z, h_seed, start, program


def test_event_restoration_objective_is_t_from_all_finite_branches():
    cm, model, step, z, h_seed, start, program = _restoration_inputs()
    state = cm.reduced_coupled_event_branch_values_at_state(model, z)
    assert start['tModelMax'] == pytest.approx(state['t'], rel=0, abs=0.)
    assert start['tModelMax'] > 7.0
    assert start['tStart'] == pytest.approx(
        start['tModelMax'] + cm.REDUCED_COUPLED_EVENT_RESTORATION_T_LIFT)
    assert program.dimension == 103
    assert program.t_index == 102
    assert program.objective(start['x']) == pytest.approx(start['tStart'])
    gradient = program.objective_gradient(start['x'])
    assert gradient[102] == 1.
    assert np.count_nonzero(gradient[:102]) == 0
    certificate = program.certificate(start['x'])
    assert certificate['feasible'] is True
    assert certificate['tVariable'] is True
    assert certificate['t'] == pytest.approx(start['tStart'])
    assert certificate['headingElastic']['hDegrees'] == pytest.approx(h_seed)


def test_event_restoration_both_model_branch_caps_and_neighbour_guards():
    cm, model, step, z, h_seed, start, program = _restoration_inputs()
    ceilings = [row for row in program.rows if row.family == 'event_ceiling']
    assert len(ceilings) == 18
    identities = {}
    for row in ceilings:
        key = (row.identity['joint'], int(row.identity['metricSampleIndex']))
        identities.setdefault(key, set()).add(row.extra['branch'])
        assert row.extra['capTightened'] is True
        assert row.extra['effectiveLimit'] <= row.extra['oldCapMeters'] + 1e-15
        assert row.extra['modelVhat'] > 0.
    assert len(identities) == 9
    assert all(branches == {'magnitude', 'vector'}
               for branches in identities.values())
    neighbours = [row for row in program.rows
                  if row.family == 'event_neighbour_gate']
    assert len(neighbours) == 10
    for row in neighbours:
        assert row.extra['capDomain'] == 'detector_gate_closed_actual_norm_guard'
        assert row.extra['effectiveLimit'] > 0.
        assert row.extra['changesAtAnchor'] <= cm.REDUCED_COUPLED_EVENT_GATE_RATIO


def test_event_restoration_independent_rows_agree_and_cost_is_anchored():
    import scripts.replay_scaled_feasible_phase as cli
    cm, model, step, z, h_seed, start, program = _restoration_inputs()
    jacobian = np.load(JACOBIAN)
    residual = np.asarray(
        json.loads(PRODUCER.read_text(encoding='utf-8'))['jacobian']
        ['baselineResidual'], dtype=float)
    independent = cli._independent_row_values(
        model, z, start['tStart'], h_seed, RADIUS, jacobian, residual,
        phase=cm.REDUCED_COUPLED_EVENT_RESTORATION, anchor_z=z, h_seed=h_seed)
    program_rows = cli._program_row_values(
        program, z, start['tStart'], h_seed)
    compared = cli._compare_independent_certificate(
        program, independent, program_rows)
    assert len(compared) == 118
    assert all(row['agreementPassed'] for row in compared)
    assert all(row['feasible'] for row in compared)
    cost = next(row for row in independent
                if row['id'] == 'full_cost:nonincrease')
    assert cost['semantics'] == 'finite_quadratic_half_squared_residual_vs_anchor'
    # At the anchor the finite relative cost bound is exactly on its boundary.
    assert abs(cost['physical']) < 1e-9
    assert cost['fullCost'] == pytest.approx(cost['anchorCost'], rel=1e-12)


def test_event_restoration_derivative_and_solver_mask_are_honest():
    cm, model, step, z, h_seed, start, program = _restoration_inputs()
    derivative = cm.reduced_coupled_scaled_derivative_check(
        program, start['x'], step=1e-6)
    assert derivative['passed'] is True
    assert derivative['nonsmoothRowIds'] == []
    mask, boundary, _ = cm.reduced_coupled_phase1_keep_feasible_mask(
        program, start['x'])
    assert boundary  # tightened caps make the recovered start a boundary
    assert all(mask[row] is False for row in boundary)
    certificate = program.certificate(start['x'])
    assert certificate['feasible'] is True
    assert all(row['normalizedSlack'] >= -float(row['tolerance'])
               for row in certificate['rows'])


def test_event_restoration_curvature_aware_seed_is_certified():
    """Least-curvature direction + finite-cost interior step yields a strict seed.

    The equal-margin least-norm ray alone closes the finite cost row before the
    elastic heading reaches its tolerance.  Selecting the least-curvature member
    of the same affine family ``G d = 1`` and taking a step inside the finite
    cost interior interval gives a strictly interior, event-improving start,
    proven from stored algebra only (no optimizer, model rebuild or capture).
    """
    cm, model, step, z, h_seed, start, program = _restoration_inputs()
    seed = cm.reduced_coupled_event_restoration_interior_seed(
        program, start['x'])
    assert seed['certified'] is True
    assert seed['source'] == 'fixed_anchor_curvature_aware_finite_step'
    assert seed['strictlyInterior'] is True
    assert seed['tStrictlyBetweenMaxima'] is True
    assert seed['rowCount'] == len(program.rows)
    assert seed['activeRowCount'] == 12
    assert seed['gradientRank'] == 12
    assert 'full_cost:nonincrease' in seed['activeRowIds']
    assert seed['linearSystemResidual'] < 1e-9
    assert seed['linearSystemMarginMin'] > 0.
    selection = seed['curvatureSelection']
    assert selection['mode'] == 'curvature_aware_least_curvature'
    assert selection['fallbackToEqualMargin'] is False
    assert 0. < selection['curvatureReductionFactor'] < 1.
    assert selection['curvatureSquared'] < selection[
        'equalMarginCurvatureSquared']
    # The exact finite cost slope is -C(anchor) because the row rate is one.
    assert seed['costDirectionalLinearL'] == pytest.approx(
        -seed['costAnchorValueCa'], rel=1e-9)
    low, high = seed['costInteriorInterval']
    assert 0. < low < high
    assert seed['alphaLowerBound'] is not None
    assert seed['alphaUpperBound'] is not None
    assert seed['alphaLowerBound'] <= seed['alpha'] <= seed['alphaUpperBound']
    assert seed['modelBranchMaxDecrease'] > 0.
    assert seed['componentBoundMinSlack'] > 0.
    assert seed['radiusSlack'] > 0.
    assert seed['tBoundSlack'] > 0.
    assert seed['attempts']
    assert any(attempt['strictlyInterior'] for attempt in seed['attempts'])


def test_cli_event_restoration_certificate_certifies_curvature_aware_seed(
        tmp_path):
    """No optimizer runs; the report carries a certified curvature-aware seed.

    The old linear-row interior seed is still rejected by the live finite cost
    row, proving the cost bound is genuine rather than relaxed.
    """
    output = tmp_path / 'restoration'
    result = _run_cli(output, '--mode', 'event-restoration-certificate',
                      '--saved-step', str(STEP))
    assert result.returncode == 0, result.stderr + result.stdout
    report = json.loads((output / 'run-report.json').read_text())
    assert report['status'] == 'event_restoration_certificate_ready'
    assert report['counters']['optimizerCalls'] == 0
    block = report['eventRestoration']
    assert block['ready'] is True
    seed = block['interiorSeed']
    assert seed['certified'] is True
    assert seed['strictlyInterior'] is True
    assert seed['curvatureSelection']['mode'] == (
        'curvature_aware_least_curvature')
    assert seed['alphaLowerBound'] <= seed['alpha'] <= seed['alphaUpperBound']
    assert seed['independentRowCheck']['rowCount'] == 118
    assert seed['independentRowCheck'][
        'allRowsAgreeWithIndependentZSpace'] is True
    assert seed['independentRowCheck']['allRowsFeasibleAtSeed'] is True

    sys.path.insert(0, str(ROOT / 'scripts'))
    import replay_scaled_feasible_phase as cli
    inputs = cli.load_producer_inputs(PRODUCER, fix_receipt_path=FIX_RECEIPT)
    model = json.loads(MODEL.read_text(encoding='utf-8'))
    step = json.loads(STEP.read_text(encoding='utf-8'))
    z = np.asarray(step['coefficients'], dtype=float)
    h_seed = float(step['headingElasticDegrees'])
    program = cli.cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=RADIUS, residual=inputs['baselineResidual'],
        jacobian=inputs['jacobian'],
        phase=cli.cm.REDUCED_COUPLED_EVENT_RESTORATION,
        restoration_anchor_z=z, restoration_h_seed=h_seed)
    old = json.loads((ROOT / '.scratch/workflow-execution-fix'
                      / 'event-interior-start' / 'certificate-final'
                      / 'run-report.json').read_text(encoding='utf-8'))
    old_seed = old['eventRestoration']['interiorSeed']
    x_old = np.concatenate([np.asarray(old_seed['z'], dtype=float) / RADIUS,
                            [float(old_seed['t'])]])
    certificate = program.certificate(x_old)
    assert 'full_cost:nonincrease' in certificate['excludedRows']
    cost = next(row for row in certificate['rows']
                if row['id'] == 'full_cost:nonincrease')
    assert cost['normalizedSlack'] < -float(cost['tolerance'])


def test_cli_event_restoration_certificate_zero_optimizer(tmp_path):
    result = _run_cli(tmp_path / 'restoration', '--mode',
                      'event-restoration-certificate',
                      '--saved-step', str(STEP))
    assert result.returncode == 0, result.stderr + result.stdout
    report = json.loads((tmp_path / 'restoration/run-report.json').read_text())
    assert report['status'] == 'event_restoration_certificate_ready'
    block = report['eventRestoration']
    assert block['ready'] is True
    assert block['interiorSeed']['certified'] is True
    assert block['program']['dimension'] == 103
    assert block['startSource']['tModelMaxAtAnchor'] > 7.0
    assert block['startSource']['tLift'] == pytest.approx(1e-3)
    assert block['startSource']['tLiftIsProgress'] is False
    assert block['initialization']['feasible'] is True
    assert block['initialization']['strictlyInterior'] is False
    assert block['initialization']['boundaryRows']
    assert block['everyEventHasBothBranchCeilings'] is True
    assert block['rowFamilies']['event_ceiling'] == 18
    assert block['rowFamilies']['event_neighbour_gate'] == 10
    assert block['rowFamilies']['cost_finite_quadratic'] == 1
    assert block['activeBranch']['gradientNormZ'] > 0.
    assert block['activeBranch']['directionalTDerivative'] < 0.
    assert block['derivativeCheck']['passed'] is True
    assert block['independentRowCheck']['allRowsAgreeWithIndependentZSpace'] is True
    assert block['independentRowCheck']['allRowsFeasibleAtStart'] is True
    probe = block['solverProbe']
    assert probe['status'] == 'boundary_probe_complete'
    assert probe['realScipyMinimizeCalls'] == 0
    assert probe['data']['objective']['passed'] is True
    assert probe['data']['constraintPreparation']['passed'] is True
    assert probe['data']['weightedHessian']['passed'] is True
    assert probe['data']['iterationCallback']['passed'] is True
    assert report['counters']['optimizerCalls'] == 0
    assert report['counters']['captures'] == 0
    assert report['counters']['modelBuilds'] == 0


def test_event_restoration_actual_guard_is_separate_from_model_caps():
    from exercise_motion_pkg import controlled_motion as cm
    baseline = [{'identity': {'joint': 'right_foot', 'metricSampleIndex': 15},
                 'value': 0.8798275264908256}]
    candidate_ok = [{'identity': {'joint': 'right_foot',
                                  'metricSampleIndex': 15},
                     'value': 0.8798275264908256}]
    candidate_growth = [{'identity': {'joint': 'right_foot',
                                      'metricSampleIndex': 15},
                         'value': 0.9}]
    rows = cm.reduced_event_actual_no_growth_guard(baseline, candidate_ok)
    assert rows[0]['nonIncrease'] is True
    rows = cm.reduced_event_actual_no_growth_guard(baseline, candidate_growth)
    assert rows[0]['nonIncrease'] is False
    rows = cm.reduced_event_actual_no_growth_guard(baseline, [])
    assert rows[0]['nonIncrease'] is False
    assert rows[0]['missingCandidate'] is True


def test_phase_aware_decode_distinguishes_h_from_t():
    import scripts.replay_scaled_feasible_phase as cli
    cm, model, step, z, h_seed, start, program = _restoration_inputs()
    phase1 = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=RADIUS)
    decoded_phase1 = cli._decode_step_coefficients(step, phase1)
    assert decoded_phase1['scalar'] == 'h'
    assert decoded_phase1['h'] == pytest.approx(
        float(step['headingElasticDegrees']))
    decoded_restoration = cli._decode_step_coefficients(
        dict(step, scaledCoefficients=start['x'].tolist(),
             coefficients=z.tolist()), program)
    assert decoded_restoration['scalar'] == 't'
    assert decoded_restoration['t'] == pytest.approx(start['tStart'])
    assert decoded_restoration['h'] == pytest.approx(h_seed)
    with pytest.raises(cli.ReplayError):
        cli._original_coefficients(step, program)


def test_run_event_restoration_blocks_without_deadline_or_step(tmp_path):
    result = _run_cli(tmp_path / 'no-deadline', '--mode', 'run',
                      '--phase', 'event-restoration',
                      '--saved-step', str(STEP))
    assert result.returncode == 2
    report = json.loads(
        (tmp_path / 'no-deadline/run-report.json').read_text())
    assert report['status'] == 'blocked_explicit_deadline_required'
    assert report['counters']['optimizerCalls'] == 0
    result = _run_cli(tmp_path / 'no-step', '--mode', 'run',
                      '--phase', 'event-restoration',
                      '--deadline-seconds', '30')
    assert result.returncode == 2
    report = json.loads((tmp_path / 'no-step/run-report.json').read_text())
    assert report['status'] == 'blocked_explicit_saved_step_required'
    assert report['counters']['optimizerCalls'] == 0


def _restoration_finite_cost_inputs():
    cm, model, step, z, h_seed, start, program = _restoration_inputs()
    jacobian = np.load(JACOBIAN)
    residual = np.asarray(
        json.loads(PRODUCER.read_text(encoding='utf-8'))['jacobian']
        ['baselineResidual'], dtype=float)
    trial = np.asarray(
        json.loads(TRIAL_STEP.read_text(encoding='utf-8'))['coefficients'],
        dtype=float)
    return cm, model, step, z, h_seed, start, program, jacobian, residual, trial


def test_finite_cost_row_rejects_retained_linear_counterexample():
    """The retained trial passes the linear proxy but fails finite model cost.

    Stored arrays: anchor full cost 2203.687365, trial full cost 2377.921493,
    linear Jtr.(z-z*) = -0.975902, quadratic contribution +174.234.
    """
    (cm, model, step, z, h_seed, start, program,
     jacobian, residual, trial) = _restoration_finite_cost_inputs()
    row = next(row for row in program.rows
               if row.row_id == 'full_cost:nonincrease')
    assert row.family == 'cost_finite_quadratic'
    x_anchor = start['x']
    x_trial = np.concatenate([trial / program.radius, [start['tStart']]])
    anchor_physical = row.physical(x_anchor, program.dimension)
    trial_physical = row.physical(x_trial, program.dimension)
    assert anchor_physical['modelCostSlack'] == pytest.approx(0., abs=1e-9)
    assert trial_physical['fullCost'] > trial_physical['anchorCost']
    assert trial_physical['modelCostSlack'] < 0.
    # Row value is the positive-normalized finite cost bound, not a tolerance
    # fudge: the retained step is rejected by a large negative relative slack.
    assert row.value(x_trial) < -1e-3
    anchor_cost = anchor_physical['anchorCost']
    anchor_gate = cm.reduced_feasibility_model_constraint_check(
        z, model, radius=program.radius, baseline_cost=anchor_cost,
        jacobian=jacobian, residual=residual, anchor_z=z,
        heading_mode='event_restoration')
    assert anchor_gate['fullCostQuadraticPassed'] is True
    assert anchor_gate['passed'] is True
    trial_gate = cm.reduced_feasibility_model_constraint_check(
        trial, model, radius=program.radius, baseline_cost=anchor_cost,
        jacobian=jacobian, residual=residual, anchor_z=z)
    # The old linear proxy passes; the finite quadratic model does not.
    assert trial_gate['fullCostLinearPassed'] is True
    assert trial_gate['fullCostLinearChange'] < 0.
    assert trial_gate['fullCostQuadraticPassed'] is False
    assert trial_gate['fullCostModelSlack'] < 0.
    assert trial_gate['passed'] is False
    # Passing feasible case for the same row: a tiny descent on the exact cost
    # gradient strictly decreases finite model cost.
    Jtr = jacobian.T @ residual
    JtJ = jacobian.T @ jacobian
    cost_gradient = Jtr + JtJ @ z
    z_descent = z - 1e-6 * cost_gradient / np.linalg.norm(cost_gradient)
    descent_gate = cm.reduced_feasibility_model_constraint_check(
        z_descent, model, radius=program.radius, baseline_cost=anchor_cost,
        jacobian=jacobian, residual=residual, anchor_z=z)
    assert descent_gate['fullCostQuadraticPassed'] is True
    assert descent_gate['fullCostModelSlack'] > 0.


def test_finite_cost_row_original_z_space_agrees_at_distinct_radii():
    """Program row, original-z equation and CLI reconstruction agree exactly.

    Checked at the zero cost reference (anchor) and the retained trial for two
    distinct radii; the value is radius-invariant because z = radius*y.
    """
    from scripts import replay_scaled_feasible_phase as cli
    (cm, model, step, z, h_seed, start, program,
     jacobian, residual, trial) = _restoration_finite_cost_inputs()
    Jtr = jacobian.T @ residual
    JtJ = jacobian.T @ jacobian
    values = {}
    for radius in (0.03, 0.05):
        prog = cm.ReducedCoupledScaledFeasibilityProgram(
            model, radius=radius, residual=residual, jacobian=jacobian,
            initial_point=np.concatenate([z / radius, [start['tStart']]]),
            phase=cm.REDUCED_COUPLED_EVENT_RESTORATION,
            restoration_anchor_z=z, restoration_h_seed=h_seed)
        row = next(r for r in prog.rows
                   if r.row_id == 'full_cost:nonincrease')
        anchor_residual = residual + jacobian @ z
        anchor_cost = 0.5 * float(anchor_residual @ anchor_residual)
        for label, point in (('anchor', z), ('trial', trial)):
            x = np.concatenate([point / radius, [start['tStart']]])
            independent = cli._independent_row_values(
                model, point, start['tStart'], h_seed, radius, jacobian,
                residual, phase=cm.REDUCED_COUPLED_EVENT_RESTORATION,
                anchor_z=z, h_seed=h_seed)
            cost_independent = next(
                r for r in independent if r['id'] == 'full_cost:nonincrease')
            program_value = float(row.value(x))
            assert cost_independent['normalized'] == pytest.approx(
                program_value, rel=1e-12, abs=1e-15)
            assert cost_independent['physical'] == pytest.approx(
                row.physical(x, prog.dimension)['modelCostSlack'],
                rel=1e-12, abs=1e-12)
            values.setdefault(label, []).append(program_value)
            # Original z-space equation: (anchorCost - cost(z)) / anchorCost.
            candidate_cost = 0.5 * float(
                (residual + jacobian @ point) @ (residual + jacobian @ point))
            assert program_value == pytest.approx(
                (anchor_cost - candidate_cost) / anchor_cost,
                rel=1e-12, abs=1e-15)
    # Radius must not change the physical/relative cost value at fixed z.
    assert values['anchor'][0] == pytest.approx(values['anchor'][1],
                                                rel=0., abs=1e-14)
    assert values['trial'][0] == pytest.approx(values['trial'][1],
                                               rel=0., abs=1e-14)


def test_finite_cost_row_gradient_and_hessian_match_original_z_space():
    """Analytic y-gradient/Hessian equal the transformed z=radius*y equations."""
    (cm, model, step, z, h_seed, start, program,
     jacobian, residual, trial) = _restoration_finite_cost_inputs()
    Jtr = jacobian.T @ residual
    JtJ = jacobian.T @ jacobian
    anchor_residual = residual + jacobian @ z
    anchor_cost = 0.5 * float(anchor_residual @ anchor_residual)
    for radius in (0.03, 0.05):
        prog = cm.ReducedCoupledScaledFeasibilityProgram(
            model, radius=radius, residual=residual, jacobian=jacobian,
            initial_point=np.concatenate([z / radius, [start['tStart']]]),
            phase=cm.REDUCED_COUPLED_EVENT_RESTORATION,
            restoration_anchor_z=z, restoration_h_seed=h_seed)
        row = next(r for r in prog.rows
                   if r.row_id == 'full_cost:nonincrease')
        x = np.concatenate([trial / radius, [start['tStart']]])
        gradient = row.gradient(x)
        expected_gradient = np.zeros(prog.dimension, dtype=float)
        expected_gradient[:prog.column_count] = (
            -radius * (Jtr + JtJ @ trial) / anchor_cost)
        np.testing.assert_allclose(gradient, expected_gradient,
                                   rtol=1e-11, atol=0.)
        hessian = row.hessian(x)
        expected_hessian = np.zeros((prog.dimension, prog.dimension))
        expected_hessian[:prog.column_count, :prog.column_count] = (
            -(radius ** 2) * JtJ / anchor_cost)
        np.testing.assert_allclose(hessian, expected_hessian,
                                   rtol=1e-11, atol=0.)
    derivative = cm.reduced_coupled_scaled_derivative_check(
        program, start['x'], step=1e-6)
    assert derivative['passed'] is True

# --- v1604/v1605 joint normalized closure experiment -------------------------

def _joint_closure_inputs():
    import scripts.replay_scaled_feasible_phase as cli
    inputs = cli.load_producer_inputs(PRODUCER, fix_receipt_path=FIX_RECEIPT)
    cm = cli.cm
    model = inputs['model']
    radius = inputs['radius']
    phase1 = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=radius, residual=inputs['baselineResidual'],
        jacobian=inputs['jacobian'])
    step = json.loads(STEP.read_text(encoding='utf-8'))
    z, h = cli._original_coefficients(step, phase1)
    start = cli._joint_closure_start(inputs, model, radius, z, h)
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=radius, residual=inputs['baselineResidual'],
        jacobian=inputs['jacobian'], initial_point=start['xStart'],
        phase=cm.REDUCED_COUPLED_JOINT_CLOSURE,
        restoration_anchor_z=z, restoration_h_seed=h)
    return cm, inputs, model, z, h, start, program


def test_joint_closure_covers_all_finite_event_branches_and_rho_bounds():
    cm, inputs, model, z, h, start, program = _joint_closure_inputs()
    deficits = program.closure_deficits
    assert program.dimension == 103
    assert program.rho_index == 102
    assert program.bounds()[-1] == (0., 1.)
    x = start['xStart']
    assert program.objective(x) == pytest.approx(float(x[program.rho_index]))
    assert 0. < float(x[program.rho_index]) <= 1.
    assert float(x[program.rho_index]) > start['rhoStart']['maxRowRatio']
    # Every mandatory finite event branch (positive and non-positive) has a
    # rho row; the per-identity ceiling uses the max violation so an
    # initially non-positive branch can still become positive.
    epigraph = [row for row in program.rows
                if row.family == 'epigraph_branch']
    assert len(epigraph) == 22
    assert len(deficits['branches']) == 22
    assert deficits['positiveBranchCount'] == 13
    assert any(entry['anchorValue'] <= 0. for entry in deficits['branches'])
    for row in epigraph:
        assert row.t_index == program.rho_index
        assert row.scalar_coefficient == pytest.approx(
            deficits['eventDeficit'], rel=0, abs=1e-15)
    # Preserved original guards.
    families = {}
    for row in program.rows:
        families[row.family] = families.get(row.family, 0) + 1
    assert families['contact'] == 14
    assert families['temporal'] == 49
    assert families['event_ceiling'] == 18
    assert families['event_neighbour_gate'] == 10
    assert families['heading_left'] == 1
    assert families['heading_right_elastic'] == 1
    assert families['heading_right_closure'] == 1
    assert families['height'] == 1
    assert families['cost_finite_quadratic'] == 1
    assert families['radius'] == 1
    certificate = program.certificate(x)
    assert certificate['feasible'] is True
    assert certificate['excludedRows'] == []
    assert certificate['rho'] == pytest.approx(float(x[program.rho_index]))
    derivative = cm.reduced_coupled_scaled_derivative_check(program, x, step=1e-6)
    assert derivative['passed'] is True
    assert derivative['nonsmoothRowIds'] == []


def test_cli_joint_closure_certificate_zero_optimizer(tmp_path):
    result = _run_cli(tmp_path / 'joint', '--mode', 'joint-closure-certificate',
                      '--saved-step', str(STEP))
    assert result.returncode == 0, result.stderr + result.stdout
    report = json.loads((tmp_path / 'joint/run-report.json').read_text())
    assert report['status'] == 'joint_closure_certificate_ready'
    assert report['counters']['optimizerCalls'] == 0
    assert report['counters']['captures'] == 0
    certificate = report['jointClosureCertificate']
    assert certificate['rowCount'] == 119
    assert certificate['initialization']['feasible'] is True
    assert certificate['initialization']['strictlyInterior'] is True
    assert certificate['independentRowCheck']['allRowsAgreeWithIndependentZSpace']
    assert certificate['independentRowCheck']['allRowsFeasibleAtStart']
    assert certificate['derivativeCheck']['passed'] is True
    assert certificate['algebraApiReady'] is True
    row_map = certificate['rowMap']
    assert row_map['originalEventRestorationRowCount'] == 118
    assert row_map['jointClosureRowCount'] == 119
    assert row_map['rowCountExplained'] is True
    assert row_map['removedEpigraphBranchRows']['count'] == 0
    assert row_map['everyFiniteBranchAccountedFor'] is True
    assert row_map['allFiniteEventBranchesCovered']['count'] == 22
    assert row_map['allFiniteEventBranchesCovered']['initiallyNonPositive'] == 9
    assert row_map['bothHeadingNonGrowthRowsPreserved'] is True
    assert row_map['allOriginalEventCeilingsPreserved'] is True
    assert row_map['preservedFamilyCounts']['event_ceiling'] == 18
    assert row_map['preservedFamilyCounts']['contact'] == 14
    assert row_map['preservedFamilyCounts']['temporal'] == 49
    assert row_map['gateClosedNeighbourGuardFamilyCounts'] == {
        'event_neighbour_gate': 10}


# --- v1607 useful-target supporting-bound separation certificate --------------

def test_joint_experiment_screen_roundoff_is_not_a_physical_tolerance():
    from scripts.replay_scaled_feasible_phase import _joint_experiment_screen
    result = _joint_experiment_screen(
        15.369748512360283, 15.332576191741216,
        7.443759768000514, 6.699383791200464)
    assert result['passed']
    assert result['boundaryWithRoundoff']
    assert not result['event']['strictPassed']
    assert 0 < result['event']['rawExcess'] < 2e-15
    # A real target shortfall must not disappear into physical gate tolerances.
    assert not _joint_experiment_screen(
        15.369748512360283, 15.332576191741216,
        7.443759768000514, 6.699383791200464 + 1e-10)['passed']


def _supporting_fixture():
    """x=(x0,x1) in [-1,1]^2, f=x0, one affine row c=1-x0>=0 (x0<=1)."""
    gradients = np.array([[-1.0, 0.0]])
    row_values = np.array([1.0])
    objective_gradient = np.array([1.0, 0.0])
    point = np.array([0.0, 0.0])
    lower = np.array([-1.0, -1.0])
    upper = np.array([1.0, 1.0])
    return gradients, row_values, objective_gradient, point, lower, upper, 0.0


def test_supporting_bound_small_fixture_is_a_valid_lower_bound():
    import scripts.replay_scaled_feasible_phase as cli
    (gradients, row_values, objective_gradient,
     point, lower, upper, f0) = _supporting_fixture()
    lp = cli.cm._reduced_coupled_supporting_bound_lp(
        gradients, row_values, objective_gradient, point, lower, upper, f0,
        time_limit=5.0)
    assert lp['solved'] is True
    assert lp['minWeight'] >= -1e-12
    # True minimum of x0 under x0<=1 on [-1,1] is -1; the bound may not exceed it.
    assert lp['bound'] <= -1.0 + 1e-9
    assert lp['bound'] == pytest.approx(-1.0, abs=1e-8)
    # Direct supporting inequality on feasible box samples: f(x) >= L.
    rng = np.random.default_rng(0)
    for _ in range(500):
        sample = rng.uniform(-1.0, 1.0, size=2)
        if 1.0 - sample[0] < 0.0:      # only feasible points
            continue
        assert sample[0] >= lp['bound'] - 1e-9
    # -1 is far below the 0.9 target, so this fixture cannot exclude it.
    assert lp['bound'] <= 0.9


def test_negative_multiplier_pseudo_certificate_is_rejected():
    import scripts.replay_scaled_feasible_phase as cli
    (gradients, row_values, objective_gradient,
     point, lower, upper, f0) = _supporting_fixture()
    # A naive unconstrained KKT fit uses lambda = -1 on the only row.
    naive_weight = -1.0
    naive_residual = objective_gradient - gradients.T @ np.array([naive_weight])
    naive_box = np.minimum(naive_residual * (lower - point),
                           naive_residual * (upper - point)).sum()
    naive_bound = f0 - float(row_values @ np.array([naive_weight])) + float(naive_box)
    # The negative-multiplier "proof" claims 1.0 although the true minimum is -1.
    assert naive_bound > -1.0 + 0.5
    lp = cli.cm._reduced_coupled_supporting_bound_lp(
        gradients, row_values, objective_gradient, point, lower, upper, f0,
        time_limit=5.0)
    assert lp['minWeight'] >= -1e-12           # nonnegativity enforced
    assert lp['bound'] < naive_bound           # cannot use the invalid weight
    assert lp['bound'] <= -1.0 + 1e-9          # remains a genuine lower bound


def test_supporting_bound_small_fixture_excludes_a_reachable_low_target():
    import scripts.replay_scaled_feasible_phase as cli
    # x0 in [-2,2]; 1.2 <= x0 <= 1.5; f=x0. True minimum is 1.2.
    gradients = np.array([[1.0, 0.0], [-1.0, 0.0]])
    row_values = np.array([0.1, 0.2])          # at point x0=1.3
    objective_gradient = np.array([1.0, 0.0])
    point = np.array([1.3, 0.0])
    lower = np.array([-2.0, -2.0])
    upper = np.array([2.0, 2.0])
    lp = cli.cm._reduced_coupled_supporting_bound_lp(
        gradients, row_values, objective_gradient, point, lower, upper, 1.3,
        time_limit=5.0)
    assert lp['solved'] is True
    assert lp['minWeight'] >= -1e-12
    assert lp['bound'] <= 1.2 + 1e-9            # valid lower bound
    assert lp['bound'] == pytest.approx(1.2, abs=1e-7)
    assert lp['bound'] > 0.9                    # excludes the 0.9 target


def test_independent_target_rows_match_program_at_saved_joint_point():
    import scripts.replay_scaled_feasible_phase as cli
    cm = cli.cm
    inputs = cli.load_producer_inputs(PRODUCER, fix_receipt_path=FIX_RECEIPT)
    step = json.loads(JOINT_STEP.read_text(encoding='utf-8'))
    x0 = np.asarray(step['scaledCoefficients'], dtype=float)
    anchor = np.asarray(step['restorationAnchorZ'], dtype=float)
    h_seed = float(step['restorationHSeedDegrees'])
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        inputs['model'], radius=inputs['radius'],
        residual=inputs['baselineResidual'], jacobian=inputs['jacobian'],
        initial_point=x0, phase=cm.REDUCED_COUPLED_JOINT_CLOSURE,
        restoration_anchor_z=anchor, restoration_h_seed=h_seed)
    column = program.column_count
    independent = cli._independent_target_rows(
        inputs['model'], inputs['radius'], inputs['radius'] * x0[:column],
        float(x0[column]), inputs['jacobian'], inputs['baselineResidual'],
        anchor_z=anchor)
    ids = [row['id'] for row in independent]
    assert len(ids) == 119
    assert len(set(ids)) == 119
    assert set(ids) == {row.row_id for row in program.rows}
    values = {row['id']: row['value'] for row in independent}
    gradients = {row['id']: row['gradient'] for row in independent}
    certificate = program.certificate(x0)
    program_values = {row['id']: row['normalizedSlack']
                      for row in certificate['rows']}
    program_gradients = program.jacobian(x0)
    for index, row in enumerate(program.rows):
        assert values[row.row_id] == pytest.approx(
            program_values[row.row_id], rel=0, abs=1e-9)
        np.testing.assert_allclose(
            gradients[row.row_id], program_gradients[index],
            rtol=1e-9, atol=1e-9)


def test_independent_verifier_matches_program_bound_on_saved_certificate():
    """Regression: emitted weights are program-ordered; the independent rows
    must be reordered into that order before the bound is recomputed."""
    import scripts.replay_scaled_feasible_phase as cli
    run_dir = (ROOT / '.scratch/workflow-execution-fix/target-certificate'
               / 'run-01')
    certificate = json.loads((run_dir / 'target-certificate.json').read_text(
        encoding='utf-8'))
    report = json.loads((run_dir / 'run-report.json').read_text(
        encoding='utf-8'))
    inputs = cli.load_producer_inputs(PRODUCER, fix_receipt_path=FIX_RECEIPT)
    step = json.loads(JOINT_STEP.read_text(encoding='utf-8'))
    independent = cli._independent_target_separation_bound(
        inputs['model'], inputs['radius'], inputs['baselineResidual'],
        inputs['jacobian'], step, certificate)
    assert independent['checks']['passed'] is True
    assert independent['checks']['coordinateConsistency'] is True
    assert independent['bound'] == pytest.approx(
        report['targetSeparationCertificate']['boundProgram'],
        rel=0, abs=1e-9)
    assert independent['boundRobust'] <= 0.9


def test_measured_vector_reserve_real_nonzero_joint_rows():
    """All saved identities, both norms, independent meter tightening."""
    import copy
    import scripts.replay_scaled_feasible_phase as cli
    cm = cli.cm
    fix = ROOT / '.scratch/workflow-execution-fix/vector-error-restoration/source-fix-receipt.json'
    inputs = cli.load_producer_inputs(PRODUCER, fix_receipt_path=fix)
    model = inputs['model']
    original = copy.deepcopy(model)
    evidence = json.loads((ROOT / '.scratch/workflow-execution-fix/direct-joint-feasibility/saved-stage-diagnostic.json').read_text())
    reserves = cm.reduced_event_vector_error_reserves(evidence['rows'])
    step = json.loads((ROOT / '.scratch/workflow-execution-fix/direct-joint-feasibility/verified/joint-closure-step.json').read_text())
    anchor = np.asarray(step['restorationAnchorZ'])
    x = np.asarray(step['scaledCoefficients'])
    old_caps = cm.reduced_coupled_event_no_growth_caps_at_state(original, anchor)
    for item in model['eventCeilingConstraints']:
        identity = item['identity']
        key = (identity['joint'], int(identity['metricSampleIndex']))
        item['measuredVectorErrorReserveMeters'] = reserves[key]
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=inputs['radius'], residual=inputs['baselineResidual'],
        jacobian=inputs['jacobian'], initial_point=x,
        phase=cm.REDUCED_COUPLED_JOINT_CLOSURE,
        restoration_anchor_z=anchor,
        restoration_h_seed=step['restorationHSeedDegrees'])
    assert len(program.rows) == 119
    z = inputs['radius'] * x[:program.column_count]
    actual = dict(zip([row.row_id for row in program.rows], program.values(x)))
    for item in model['eventCeilingConstraints']:
        identity = item['identity']
        key = (identity['joint'], int(identity['metricSampleIndex']))
        branch_key = (*key, item['branch'])
        limit = old_caps[branch_key]['capMeters'] - reserves[key]
        vector = np.asarray(item['vector']) + np.asarray(item['A']) @ z
        assert actual['event_ceiling:%s:%s:%s' % branch_key] == pytest.approx(
            1. - float(vector @ vector) / limit ** 2, abs=1e-12)
    independent = cli._independent_target_rows(
        model, inputs['radius'], z, x[program.rho_index], inputs['jacobian'],
        inputs['baselineResidual'], anchor_z=anchor)
    for row in independent:
        assert actual[row['id']] == pytest.approx(row['value'], abs=1e-9)
    assert cm.reduced_coupled_scaled_derivative_check(program, x, step=1e-6)['passed']
    # The previously rejected point must no longer pass the proposal.
    assert min(actual.values()) < -1e-6
    with pytest.raises(ValueError, match='invalid'):
        cm.reduced_event_vector_error_reserves([{
            'identity': {'joint': 'test', 'metricSampleIndex': 0},
            'branches': [{'candidateVectorErrorNormMeters': float('nan'),
                          'anchorVectorErrorNormMeters': 0.}]}])
