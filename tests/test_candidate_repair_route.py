"""Boundary regression for the separate production candidate-repair route."""

import ast
import copy
import inspect
import textwrap


def _candidate():
    return {
        'fps': 30.,
        'jointNames': ['pelvis'],
        'frames': [
            {'timeSec': 0., 'sourceTimeSec': 0., 'joints': {'pelvis': [0., 1., 0.]}},
            {'timeSec': 1. / 30., 'sourceTimeSec': 1. / 30.,
             'joints': {'pelvis': [0., 1.01, 0.]}},
        ],
        'fixedRig': {'coordinates': [[0., 1., 0.], [0., 1.01, 0.]],
                     'jointNames': ['pelvis']},
        'loop': {'enabled': False},
        'sourcePoseCameraReference': {'camera': {'id': 'candidate-camera'}},
        'sourceFootSupportEvidence': {'sourceVideoSha256': 'candidate-source'},
        'controlledMotionFit': {'applied': True, 'validationOnly': True},
    }


def test_immutable_validation_never_requests_candidate_repair(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    candidate = _candidate()
    frozen = copy.deepcopy(candidate)
    payload = copy.deepcopy(candidate)
    seen = {}
    report = {
        'applied': True,
        'validationOnly': True,
        'checks': dict.fromkeys(motion.REQUIRED_FIT_CHECKS, True),
    }

    def validated_fit(actual_payload, **kwargs):
        seen.update(kwargs)
        return copy.deepcopy(payload), copy.deepcopy(report)

    monkeypatch.setattr(motion, 'fit_controlled_motion', validated_fit)

    _, receipt = motion.validate_controlled_motion_candidate(payload, candidate)

    assert seen['max_evaluations'] == 0
    assert seen['_validation_candidate'] == frozen
    assert seen.get('_candidate_repair', False) is False
    assert candidate == frozen
    # The wrapper keeps measuring through the immutable path; it never opts
    # into the repair mode.
    assert receipt['validationOnly'] is True


def test_repair_route_binds_changed_proposal_and_clears_immutable_receipts(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    candidate = _candidate()
    frozen_candidate = copy.deepcopy(candidate)
    payload = copy.deepcopy(candidate)
    frozen_payload = copy.deepcopy(payload)
    repaired = copy.deepcopy(candidate)
    repaired['frames'][1]['joints']['pelvis'][1] = 1.02
    repaired['fixedRig']['coordinates'][1][1] = 1.02
    seen = {}
    report = {
        'applied': True,
        'validationOnly': True,
        'immutableCandidateUnchanged': True,
        'immutableCandidatePreservation': {'passed': True},
        'checks': dict.fromkeys(motion.REQUIRED_FIT_CHECKS, True),
        'candidateRepair': {
            'requested': True,
            'initialMeasurement': {'failedChecks': ['jerk']},
            'restoration': {'attempted': True, 'applied': True},
        },
    }

    def repaired_fit(actual_payload, **kwargs):
        seen.update(kwargs)
        return copy.deepcopy(repaired), copy.deepcopy(report)

    monkeypatch.setattr(motion, 'fit_controlled_motion', repaired_fit)

    result, receipt = motion.repair_controlled_motion_candidate(
        payload, candidate, timeout_seconds=120.)

    assert seen['max_evaluations'] == 0
    assert seen['_candidate_repair'] is True
    assert seen['_validation_candidate'] == frozen_candidate
    assert candidate == frozen_candidate
    assert payload == frozen_payload
    assert result == repaired
    assert 'immutableCandidateUnchanged' not in receipt
    assert 'immutableCandidatePreservation' not in receipt
    assert receipt['validationOnly'] is False
    assert receipt['candidateRepair']['geometryChanged'] is True
    assert receipt['candidateRepair']['resultBinding'] == 'measured_candidate'
    assert receipt['candidateRepair']['inputPoseDigest'] == motion.pose_digest(
        frozen_candidate)
    assert receipt['candidateRepair']['outputPoseDigest'] == motion.pose_digest(
        repaired)
    assert receipt['candidateRepair']['restoration']['applied'] is True


def test_repair_route_keeps_submitted_candidate_when_payload_blocked(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    candidate = _candidate()
    payload = copy.deepcopy(candidate)
    monkeypatch.setattr(
        motion, 'fit_controlled_motion',
        lambda *args, **kwargs: (
            payload, {'applied': False,
                      'reason': 'source_support_validation_unresolved'}))

    result, receipt = motion.repair_controlled_motion_candidate(payload, candidate)

    assert result == candidate
    assert receipt['candidateRepair']['resultBinding'] == (
        'submitted_candidate_before_measurement')
    assert receipt['applied'] is False


def test_repair_branch_uses_constrained_restoration_not_global_fit():
    from exercise_motion_pkg import controlled_motion as motion

    tree = ast.parse(textwrap.dedent(
        inspect.getsource(motion._fit_controlled_motion_impl)))
    branch = None
    for node in ast.walk(tree):
        if not isinstance(node, ast.If):
            continue
        if not any(isinstance(test, ast.Compare)
                   and isinstance(test.left, ast.Name)
                   and test.left.id == 'validation_candidate'
                   for test in ast.walk(node.test)):
            continue
        if any(
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Name)
                and call.func.id == 'validate_solution'
                and any(keyword.arg == 'allow_repairs'
                        and isinstance(keyword.value, ast.Constant)
                        and keyword.value.value is False
                        for keyword in call.keywords)
                for call in ast.walk(node)):
            branch = node
            break
    assert branch is not None

    called = {
        call.func.id
        for call in ast.walk(branch)
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
    }
    assert 'restore_temporal_gates_in_key_pin_tangent_space' in called
    assert 'solve_trajectory' not in called
    assert 'trajectory_solver' not in called
    assert any(
        isinstance(node, ast.If)
        and (
            (isinstance(node.test, ast.UnaryOp)
             and isinstance(node.test.op, ast.Not)
             and isinstance(node.test.operand, ast.Name)
             and node.test.operand.id == 'candidate_repair')
            or (isinstance(node.test, ast.Name)
                and node.test.id == 'candidate_repair')
        )
        for node in ast.walk(branch)
    )


def _rejected_fit_report(checks):
    return {
        'applied': False,
        'validationOnly': False,
        'reason': 'fit_validation_failed',
        'checks': dict(checks),
        'rootTravelEvidence': {
            'targetRangeMeters': 0.10260174418868191,
            'targetAuthority': 'fit_target',
            'targetAuthorityAvailable': True,
        },
        'solverInputPayloadDigest': 'a' * 64,
    }


def _checks(**overrides):
    """Complete canonical fit vector used by every production acceptance test."""
    from exercise_motion_pkg import controlled_motion as motion

    return {
        **dict.fromkeys(motion.CANDIDATE_REPAIR_REQUIRED_CHECKS, True),
        **overrides,
    }


def test_non_regression_requires_complete_remeasured_check_vector():
    from exercise_motion_pkg import controlled_motion as motion

    checks = _checks(contacts=False, jerk=False)
    repaired_checks = _checks()
    report = {
        'applied': True,
        'validationOnly': False,
        'checks': repaired_checks,
        'candidateRepair': {'initialMeasurement': {'checks': dict(checks)}},
    }

    accepted = motion.candidate_repair_non_regression(dict(checks), report)
    assert accepted['passed'] is True
    assert accepted['initialFailedChecks'] == ['contacts', 'jerk']

    dropped = motion.candidate_repair_non_regression(
        dict(checks),
        {**report, 'checks': {
            name: value for name, value in repaired_checks.items()
            if name != 'playback'}})
    assert dropped['passed'] is False
    assert dropped['missingChecks'] == ['playback']

    mismatched = motion.candidate_repair_non_regression(
        dict(checks),
        {**report, 'candidateRepair': {
            'initialMeasurement': {'checks': _checks(jerk=False)}}})
    assert mismatched['passed'] is False
    assert mismatched['reason'] == 'repaired_candidate_identity_mismatch'

    partial = motion.candidate_repair_non_regression(
        {'contacts': False, 'jerk': False},
        {**report, 'checks': {'contacts': True, 'jerk': True}})
    assert partial['passed'] is False
    assert partial['reason'] == 'initial_checks_incomplete'
    assert 'anatomy' in partial['missingChecks']

    cyclic = motion.candidate_repair_non_regression(
        _checks(), {**report, 'checks': _checks()}, cyclic=True)
    assert cyclic['passed'] is False
    assert cyclic['missingChecks'] == ['loopSeam']

    cyclic_checks = _checks(loopSeam=True)
    accepted_cyclic = motion.candidate_repair_non_regression(
        cyclic_checks,
        {**report,
         'checks': dict(cyclic_checks),
         'candidateRepair': {'initialMeasurement': {
             'checks': dict(cyclic_checks)}}},
        cyclic=True,
    )
    assert accepted_cyclic['passed'] is True


def test_failed_fit_boundary_repairs_captured_child_with_generation_target(monkeypatch):
    from exercise_motion_pkg import bake_and_rank, controlled_motion as motion

    rejected_checks = _checks(contacts=False, jerk=False)
    rejected_report = _rejected_fit_report(rejected_checks)
    child = _candidate()
    working = copy.deepcopy(child)
    working['frames'][1]['joints']['pelvis'][1] = 1.03
    repaired = copy.deepcopy(child)
    repaired['frames'][1]['joints']['pelvis'][1] = 1.02
    repair_report = {
        'applied': True,
        'validationOnly': False,
        'checks': _checks(),
        'candidateRepair': {'initialMeasurement': {'checks': dict(rejected_checks)}},
    }
    seen = {}

    def repair(payload, candidate, **kwargs):
        seen.update({'payload': payload, 'candidate': candidate, **kwargs})
        return copy.deepcopy(repaired), copy.deepcopy(repair_report)

    monkeypatch.setattr(motion, 'repair_controlled_motion_candidate', repair)

    result, receipt, evidence = bake_and_rank.repair_rejected_fit_candidate(
        working, child, rejected_report,
        timeout_seconds=25., source_payload_digest='a' * 64)

    assert result is not None
    assert result['frames'] == repaired['frames']
    assert receipt['applied'] is True
    assert evidence['applied'] is True
    assert evidence['nonRegression']['passed'] is True
    assert evidence['rootTravelTargetAuthority']['source'] == (
        'source_generation_fit_report')
    assert evidence['targetTrust'] == (
        motion.SAME_INVOCATION_GENERATION_FIT_REPORT)
    assert evidence['rootTravelTargetAuthority']['provenance']['trust'] == (
        motion.SAME_INVOCATION_GENERATION_FIT_REPORT)
    assert seen['candidate'] is child
    assert seen['payload'] is working
    assert seen['root_travel_target_meters'] == 0.10260174418868191
    assert seen['root_travel_target_authority']['targetRangeMeters'] == (
        0.10260174418868191)


def test_failed_fit_boundary_rejects_candidate_owned_or_missing_target(monkeypatch):
    from exercise_motion_pkg import bake_and_rank

    child = _candidate()
    report = _rejected_fit_report({'contacts': False})
    report['rootTravelEvidence'].pop('targetAuthority')
    report['rootTravelEvidence'].pop('targetAuthorityAvailable')
    monkeypatch.setattr(
        'exercise_motion_pkg.controlled_motion.repair_controlled_motion_candidate',
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError('repair must not run without independent authority')))

    result, receipt, evidence = bake_and_rank.repair_rejected_fit_candidate(
        copy.deepcopy(child), child, report, source_payload_digest='a' * 64)

    assert result is None
    assert receipt is None
    assert evidence['reason'] == (
        'source_conditioned_root_travel_authority_unavailable')


def test_failed_fit_boundary_runs_one_bounded_second_pass_after_progress(monkeypatch):
    from exercise_motion_pkg import bake_and_rank, controlled_motion as motion

    original_checks = _checks(contacts=False, jerk=False)
    rejected_report = _rejected_fit_report(original_checks)
    child = _candidate()
    improved = copy.deepcopy(child)
    improved['frames'][1]['joints']['pelvis'][1] = 1.02
    fixed = copy.deepcopy(child)
    fixed['frames'][1]['joints']['pelvis'][1] = 1.01
    improved_checks = _checks(jerk=False)
    fixed_checks = _checks()
    calls = []

    def repair(payload, candidate, **kwargs):
        calls.append(copy.deepcopy(candidate))
        if len(calls) == 1:
            return copy.deepcopy(improved), {
                'applied': False,
                'validationOnly': False,
                'checks': dict(improved_checks),
                'rangePreserved': True,
                'candidateRepair': {
                    'initialMeasurement': {'checks': dict(original_checks)}},
            }
        return copy.deepcopy(fixed), {
            'applied': True,
            'validationOnly': False,
            'checks': dict(fixed_checks),
            'candidateRepair': {
                'initialMeasurement': {'checks': dict(improved_checks)}},
        }

    monkeypatch.setattr(motion, 'repair_controlled_motion_candidate', repair)

    result, receipt, evidence = bake_and_rank.repair_rejected_fit_candidate(
        copy.deepcopy(child), child, rejected_report,
        timeout_seconds=25., source_payload_digest='a' * 64)

    assert len(calls) == 2
    assert calls[1]['frames'] == improved['frames']
    assert result['frames'] == fixed['frames']
    assert receipt['applied'] is True
    assert evidence['acceptedPass'] == 1
    assert evidence['passes'][0]['strictProgress']['passed'] is True
    assert evidence['nonRegression']['passed'] is True


def test_root_travel_is_eligible_for_the_anchored_leg_projection():
    from exercise_motion_pkg import controlled_motion as motion

    assert 'rootTravel' in motion.SOURCE_CONTACT_LEG_PROJECTION_ALLOWED_CHECKS


def test_repair_refuses_partial_rejected_vector_before_running_fit(monkeypatch):
    from exercise_motion_pkg import bake_and_rank

    child = _candidate()
    partial_report = _rejected_fit_report({'contacts': False, 'jerk': False})
    monkeypatch.setattr(
        'exercise_motion_pkg.controlled_motion.repair_controlled_motion_candidate',
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError('partial check vector must not reach the fitter')))

    result, receipt, evidence = bake_and_rank.repair_rejected_fit_candidate(
        copy.deepcopy(child), child, partial_report,
        source_payload_digest='a' * 64)

    assert result is None
    assert receipt is None
    assert evidence['reason'] == 'initial_checks_incomplete'
    assert 'anatomy' in evidence['missingChecks']


def test_repair_passes_share_one_remaining_caller_deadline(monkeypatch):
    import time

    from exercise_motion_pkg import bake_and_rank, controlled_motion as motion

    child = _candidate()
    rejected_report = _rejected_fit_report(_checks(contacts=False, jerk=False))
    timeouts = []

    def repair(payload, candidate, **kwargs):
        timeouts.append(kwargs.get('timeout_seconds'))
        time.sleep(0.05)
        return copy.deepcopy(candidate), {
            'applied': False,
            'validationOnly': False,
            'checks': _checks(contacts=True, jerk=False),
            'rangePreserved': True,
            'candidateRepair': {'initialMeasurement': {
                'checks': dict(rejected_report['checks'])}},
        }

    monkeypatch.setattr(motion, 'repair_controlled_motion_candidate', repair)

    deadline = time.perf_counter() + 0.4
    result, _, evidence = bake_and_rank.repair_rejected_fit_candidate(
        copy.deepcopy(child), child, rejected_report,
        deadline=deadline, source_payload_digest='a' * 64)

    assert result is None
    assert len(timeouts) == 2
    assert all(timeout is not None for timeout in timeouts)
    # The second pass receives only what remains of the single caller budget.
    assert timeouts[1] < timeouts[0]
    assert timeouts[0] <= 0.4
    assert evidence['reason'] == 'candidate_repair_not_accepted'


def test_repair_skips_when_caller_deadline_is_already_exhausted(monkeypatch):
    import time

    from exercise_motion_pkg import bake_and_rank

    child = _candidate()
    rejected_report = _rejected_fit_report(_checks(contacts=False))
    monkeypatch.setattr(
        'exercise_motion_pkg.controlled_motion.repair_controlled_motion_candidate',
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError('expired deadline must not start a repair pass')))

    result, receipt, evidence = bake_and_rank.repair_rejected_fit_candidate(
        copy.deepcopy(child), child, rejected_report,
        deadline=time.perf_counter() - 1.,
        source_payload_digest='a' * 64)

    assert result is None
    assert receipt is None
    assert evidence['reason'] == 'candidate_repair_deadline_exhausted'


def test_rejected_capture_binding_rejects_mismatched_child_report_and_source():
    from exercise_motion_pkg import bake_and_rank, controlled_motion as motion

    child = _candidate()
    other = copy.deepcopy(child)
    other['frames'][1]['joints']['pelvis'][1] = 1.5
    checks = _checks(contacts=False)
    report = _rejected_fit_report(checks)
    report['rejectedCandidateIdentity'] = {
        'poseDigest': motion.pose_digest(child),
        'withFixedRig': True,
        'publishedPayload': 'input_payload',
        'captureRetained': True,
    }

    bound = bake_and_rank.rejected_fit_capture_binding(child, report, report)
    assert bound['passed'] is True

    wrong_child = bake_and_rank.rejected_fit_capture_binding(
        other, report, report)
    assert wrong_child['passed'] is False
    assert wrong_child['reason'] == 'failed_fit_candidate_identity_mismatch'

    wrong_checks = bake_and_rank.rejected_fit_capture_binding(
        child, {**report, 'checks': _checks(contacts=False, jerk=False)}, report)
    assert wrong_checks['passed'] is False
    assert wrong_checks['reason'] == 'captured_report_check_mismatch'

    wrong_target = copy.deepcopy(report)
    wrong_target['rootTravelEvidence']['targetRangeMeters'] = .5
    target = bake_and_rank.rejected_fit_capture_binding(
        child, wrong_target, report)
    assert target['passed'] is False
    assert target['reason'] == 'captured_report_target_mismatch'

    unrecorded = bake_and_rank.rejected_fit_capture_binding(
        child, report, {**report, 'rejectedCandidateIdentity': None})
    assert unrecorded['passed'] is False
    assert unrecorded['reason'] == 'failed_fit_candidate_identity_missing'


def test_production_capture_to_repair_routing_uses_same_invocation_report(
        monkeypatch):
    """Simulated expensive-fit output; the production routing helpers are real."""
    from exercise_motion_pkg import bake_and_rank, controlled_motion as motion

    child = _candidate()
    working = copy.deepcopy(child)
    rejected_checks = _checks(rootTravel=False, contacts=False, loopSeam=False)
    failed_report = _rejected_fit_report(rejected_checks)
    failed_report['rejectedCandidateIdentity'] = {
        'poseDigest': motion.pose_digest(child),
        'withFixedRig': True,
        'publishedPayload': 'input_payload',
        'captureRetained': True,
    }
    repaired = copy.deepcopy(child)
    repaired['frames'][1]['joints']['pelvis'][1] = 1.02
    repair_report = {
        'applied': True,
        'validationOnly': False,
        'checks': _checks(loopSeam=True),
        'candidateRepair': {'initialMeasurement': {
            'checks': dict(rejected_checks)}},
    }
    seen = {}

    def repair(payload, candidate, **kwargs):
        seen.update({'payload': payload, 'candidate': candidate, **kwargs})
        return copy.deepcopy(repaired), copy.deepcopy(repair_report)

    monkeypatch.setattr(motion, 'repair_controlled_motion_candidate', repair)

    binding = bake_and_rank.rejected_fit_capture_binding(
        child, failed_report, failed_report)
    assert binding['passed'] is True
    result, receipt, evidence = bake_and_rank.repair_rejected_fit_candidate(
        working, child, failed_report,
        deadline=__import__('time').perf_counter() + 5.,
        source_payload_digest='a' * 64,
        authority_report=failed_report,
        authority_trust=motion.SAME_INVOCATION_GENERATION_FIT_REPORT,
        cyclic=True,
    )

    assert result is not None
    assert receipt['applied'] is True
    # The caller supplies the trust label; passing the same object explicitly
    # must not be mislabelled as independent evidence.
    assert evidence['targetTrust'] == (
        motion.SAME_INVOCATION_GENERATION_FIT_REPORT)
    assert seen['root_travel_target_meters'] == 0.10260174418868191
    assert evidence['nonRegression']['missingChecks'] == []
    assert result['frames'] == repaired['frames']


def test_repair_rejects_digest_that_does_not_match_actual_solver_input(
        monkeypatch):
    """A matching declared/caller string cannot bind a different solver input."""
    import time

    from exercise_motion_pkg import bake_and_rank, controlled_motion as motion

    child = _candidate()
    outer_payload = copy.deepcopy(child)
    sliced_payload = copy.deepcopy(child)
    sliced_payload['frames'] = sliced_payload['frames'][:1]
    outer_digest = motion.canonical_solver_input_digest(outer_payload)
    assert outer_digest != motion.canonical_solver_input_digest(sliced_payload)
    rejected_report = _rejected_fit_report(_checks(contacts=False, jerk=False))
    rejected_report['solverInputPayloadDigest'] = outer_digest
    monkeypatch.setattr(
        'exercise_motion_pkg.controlled_motion.repair_controlled_motion_candidate',
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError('a mismatched solver input must not reach the fitter')))

    result, receipt, evidence = bake_and_rank.repair_rejected_fit_candidate(
        sliced_payload, child, rejected_report,
        deadline=time.perf_counter() + 5.,
        source_payload_digest=outer_digest,
        solver_input_payload=sliced_payload,
    )

    assert result is None
    assert receipt is None
    assert evidence['reason'] == 'fitting_input_digest_mismatch'
    assert evidence['declaredDigest'] == outer_digest
    assert evidence['actualDigest'] == motion.canonical_solver_input_digest(
        sliced_payload)


def test_generation_authority_requires_actual_solver_input_digest():
    """The authority helper hashes the supplied payload instead of trusting text."""
    from exercise_motion_pkg import controlled_motion as motion

    actual_payload = {'fps': 30., 'frames': []}
    actual_digest = motion.canonical_solver_input_digest(actual_payload)
    report = {
        'solverInputPayloadDigest': actual_digest,
        'rootTravelEvidence': {
            'targetRangeMeters': .10260174418868191,
            'targetAuthority': 'fit_target',
            'targetAuthorityAvailable': True,
        },
    }

    assert motion.root_travel_authority_from_generation_fit_report(
        report,
        source_payload_digest=actual_digest,
        solver_input_payload=actual_payload,
    ) is not None
    # Both asserted strings match, but the actual input does not.
    assert motion.root_travel_authority_from_generation_fit_report(
        {**report, 'solverInputPayloadDigest': 'a' * 64},
        source_payload_digest='a' * 64,
        solver_input_payload=actual_payload,
    ) is None


def test_capture_boundary_records_sliced_solver_input_digest(
        tmp_path, monkeypatch):
    """The report binds the captured cycle slice, not the outer fit input."""
    from exercise_motion_pkg import bake_and_rank, controlled_motion as motion

    monkeypatch.setattr(
        bake_and_rank,
        'constrain_to_source_articulation_envelope',
        lambda source, proposed, **kwargs: (proposed, {'applied': False}),
    )
    outer_payload = {
        'fps': 30.0,
        'jointNames': ['pelvis'],
        'frames': [
            {'timeSec': 0., 'sourceJoints': {'pelvis': [0., 1., 0.]},
             'joints': {'pelvis': [0., 1., 0.]}},
            {'timeSec': 1. / 30., 'sourceJoints': {'pelvis': [0., 1.01, 0.]},
             'joints': {'pelvis': [0., 1.01, 0.]}},
        ],
    }
    sliced_payload = {**copy.deepcopy(outer_payload), 'frames': [
        copy.deepcopy(outer_payload['frames'][0])]}
    sliced_digest = motion.canonical_solver_input_digest(sliced_payload)
    outer_digest = motion.canonical_solver_input_digest(outer_payload)
    assert sliced_digest != outer_digest

    received = {}

    def fake_fit(payload, **kwargs):
        received['payload'] = copy.deepcopy(payload)
        candidate = copy.deepcopy(sliced_payload)
        candidate['fixedRig'] = {'coordinates': [[0., 1., 0.]],
                                 'jointNames': ['pelvis']}
        report = {'applied': False, 'reason': 'test_slice_rejected',
                  'checks': _checks(contacts=False)}
        motion.retain_rejected_fit_candidate(
            candidate, report, sliced_payload)
        motion.record_rejected_candidate_identity(
            candidate, sliced_payload, report)
        return payload, report

    monkeypatch.setattr(motion, 'fit_controlled_motion', fake_fit)
    monkeypatch.setenv('EXERCISE_MOTION_CAPTURE_FIT_RECEIPTS', '1')

    result, _ = bake_and_rank.constrain_baked_payload_to_source_articulation(
        outer_payload,
        timeout_seconds=12.5,
        fit_input_capture_directory=tmp_path,
        fit_input_variant_identity='sliced-digest-regression',
    )

    fit_report = result['controlledMotionFit']
    assert fit_report['solverInputPayloadDigest'] == sliced_digest
    receipt = fit_report['fitInputReceipt']
    assert receipt['solverInputPayloadDigest'] == (
        motion.canonical_solver_input_digest(received['payload']))
    assert fit_report['solverInputPayloadDigest'] != (
        receipt['solverInputPayloadDigest'])
    assert receipt['solverInputPayloadDigest'] != sliced_digest


def test_fit_budget_is_not_refunded_to_repair():
    """A fit that consumed the caller budget leaves repair no fresh window."""
    import time

    from exercise_motion_pkg import bake_and_rank

    now = time.perf_counter()
    started = now - 10.
    parent_deadline = started + 2.
    fit_deadline, repair_deadline = bake_and_rank.fit_and_repair_budget_deadlines(
        started=started,
        timeout_seconds=2.,
        deadline=parent_deadline,
    )

    assert fit_deadline == parent_deadline
    assert repair_deadline == parent_deadline
    assert repair_deadline < now
    # Without an absolute parent deadline the relative timeout is still
    # anchored once at fit start and shared with repair.
    fit_deadline, repair_deadline = bake_and_rank.fit_and_repair_budget_deadlines(
        started=started,
        timeout_seconds=2.,
        deadline=None,
    )
    assert fit_deadline == repair_deadline == started + 2.


def test_boundary_skips_repair_when_fit_consumed_the_caller_deadline(
        tmp_path, monkeypatch):
    """A fit that burned the absolute boundary leaves repair no fresh window."""
    import time

    from exercise_motion_pkg import bake_and_rank, controlled_motion as motion

    monkeypatch.setattr(
        bake_and_rank,
        'constrain_to_source_articulation_envelope',
        lambda source, proposed, **kwargs: (proposed, {'applied': False}),
    )
    payload = {
        'fps': 30.0,
        'jointNames': ['pelvis'],
        'frames': [
            {'timeSec': 0., 'sourceJoints': {'pelvis': [0., 1., 0.]},
             'joints': {'pelvis': [0., 1., 0.]}},
            {'timeSec': 1. / 30., 'sourceJoints': {'pelvis': [0., 1.01, 0.]},
             'joints': {'pelvis': [0., 1.01, 0.]}},
        ],
    }

    def consuming_fit(fit_payload, **kwargs):
        deadline = time.perf_counter() + kwargs['timeout_seconds']
        candidate = copy.deepcopy(fit_payload)
        candidate['fixedRig'] = {'coordinates': [[0., 1., 0.]],
                                 'jointNames': ['pelvis']}
        report = _rejected_fit_report(_checks(contacts=False))
        motion.retain_rejected_fit_candidate(candidate, report, fit_payload)
        motion.record_rejected_candidate_identity(
            candidate, fit_payload, report)
        # Simulate a fit that consumes its whole absolute window.
        while time.perf_counter() < deadline:
            time.sleep(0.001)
        return fit_payload, report

    monkeypatch.setattr(motion, 'fit_controlled_motion', consuming_fit)
    monkeypatch.setattr(
        motion, 'repair_controlled_motion_candidate',
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError('an exhausted fit must not start repair')))

    result, _ = bake_and_rank.constrain_baked_payload_to_source_articulation(
        payload,
        timeout_seconds=0.05,
        fit_input_capture_directory=tmp_path,
        fit_input_variant_identity='consumed-deadline',
    )

    evidence = result['controlledMotionFit']['candidateRepairOnFitFailure']
    assert evidence['applied'] is False
    assert evidence['reason'] == 'candidate_repair_deadline_exhausted'


def test_capture_boundary_repairs_the_actual_captured_solver_input(
        tmp_path, monkeypatch):
    """Repair receives the captured sliced payload, not the outer fit input."""
    import time

    from exercise_motion_pkg import bake_and_rank, controlled_motion as motion

    monkeypatch.setattr(
        bake_and_rank,
        'constrain_to_source_articulation_envelope',
        lambda source, proposed, **kwargs: (proposed, {'applied': False}),
    )
    outer_payload = {
        'fps': 30.0,
        'jointNames': ['pelvis'],
        'frames': [
            {'timeSec': 0., 'sourceJoints': {'pelvis': [0., 1., 0.]},
             'joints': {'pelvis': [0., 1., 0.]}},
            {'timeSec': 1. / 30., 'sourceJoints': {'pelvis': [0., 1.01, 0.]},
             'joints': {'pelvis': [0., 1.01, 0.]}},
        ],
    }
    sliced_payload = {**copy.deepcopy(outer_payload), 'frames': [
        copy.deepcopy(outer_payload['frames'][0])]}
    sliced_digest = motion.canonical_solver_input_digest(sliced_payload)

    def rejecting_fit(fit_payload, **kwargs):
        candidate = copy.deepcopy(sliced_payload)
        candidate['fixedRig'] = {'coordinates': [[0., 1., 0.]],
                                 'jointNames': ['pelvis']}
        report = _rejected_fit_report(_checks(contacts=False))
        motion.retain_rejected_fit_candidate(
            candidate, report, sliced_payload)
        motion.record_rejected_candidate_identity(
            candidate, sliced_payload, report)
        return fit_payload, report

    repaired = copy.deepcopy(sliced_payload)
    seen = {}

    def repair(actual_input, candidate, **kwargs):
        seen.update({'payload': actual_input, **kwargs})
        return repaired, {
            'applied': True,
            'validationOnly': False,
            'checks': _checks(loopSeam=True),
            'candidateRepair': {'initialMeasurement': {
                'checks': _checks(contacts=False)}},
        }

    monkeypatch.setattr(motion, 'fit_controlled_motion', rejecting_fit)
    monkeypatch.setattr(motion, 'repair_controlled_motion_candidate', repair)

    result, _ = bake_and_rank.constrain_baked_payload_to_source_articulation(
        outer_payload,
        timeout_seconds=12.5,
        fit_input_capture_directory=tmp_path,
        fit_input_variant_identity='actual-payload-authority',
    )

    assert seen['payload'] is sliced_payload
    assert seen['root_travel_target_authority']['provenance'][
        'solverInputPayloadDigest'] == sliced_digest
    assert seen['root_travel_target_meters'] == 0.10260174418868191
    # This synthetic repaired payload lacks the production validation binding.
    # The captured input must reach repair, but cannot be promoted as valid.
    assert result['controlledMotionFit']['applied'] is False
    assert result['controlledMotionFit']['reason'] == 'post_fit_pose_requires_validation'
