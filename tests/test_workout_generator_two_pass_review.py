import copy
import json
from dataclasses import FrozenInstanceError

import pytest
from jsonschema import ValidationError, validate

from workout_generator_pkg import api_client, plan_review as review
from workout_generator_pkg.planning_tools import audit_workout_plan
from test_workout_generator_planning_tools import planning_case, capability_requirement_messages


def setup_case():
    equipment, _, requirements, draft = planning_case()
    messages = capability_requirement_messages(requirements, equipment)
    audited = audit_workout_plan(draft, equipment, messages)
    assert audited['passed']
    return equipment, messages, audited


def finding(data, disposition, **changes):
    basis, reason = {
        'repair': ('established_violation', 'role_mismatch'),
        'advisory': ('uncertainty', 'recovery_uncertainty'),
        'unresolved_capability': ('material_uncertainty', 'capacity_uncertainty'),
    }[disposition]
    row = {'message': 'fatigue_recovery', 'reason': reason, 'qualitativeRationale': 'The effort needs attention.',
        'subjectRefs': ['EXERCISE_0'], 'concernGroup': 'NEW', 'decisionId': 'none',
        'basis': basis, 'disposition': disposition,
        'evidenceRefs': [data['draft']['exercises'][0]['_reviewRef'],
            data['sourceMessages']['SOURCE_0']['_reviewRef']]}
    if disposition == 'repair':
        row.update(repairDimensions=['ordering'], repairObjectiveChoiceIds=[])
    return {**row, **changes}


def install_reviewer(monkeypatch, make_response):
    """Fake the model; a correction request gets the same judgments again."""
    calls, rejections = [], []
    def respond(client, request, **options):
        calls.append(request)
        data = json.loads(request[-1]['content'] if len(calls) == 1 else calls[0][-1]['content'])
        return json.dumps(make_response(data)), None, None
    monkeypatch.setattr(review, '_review_call', respond)
    monkeypatch.setattr(review, 'record_submission_rejection',
        lambda error, **kwargs: rejections.append(str(error)))
    return calls, rejections


def carried_context(equipment, messages, audited):
    context = review._context(audited, messages, equipment, None, len(messages) - 1)
    context['reviewChecklist'] = {'findings': {'OBLIGATION_test': {
        'finding': {'severity': 'blocking', 'basis': 'established_violation', 'action': 'repair',
            'path': '/finalArtifact/workouts/0/components/999', 'draftPath': '/workouts/0/exercises/999',
            'evidencePaths': ['/finalArtifact/workouts/0/components/999'],
            'message': 'Retained execution concern.', 'repair': 'Correct it.', 'muscleTargets': []},
        'changedDraftPaths': [], 'sourceCount': 100}}}
    return context


def resolution(data):
    return {'ISSUE_0': {'reason': 'role_mismatch',
        'evidenceRefs': [data['draft']['exercises'][0]['_reviewRef']]}}


def test_review_failure_logs_the_exception_chain_for_masked_errors():
    class Logger:
        def __init__(self):
            self.entries = []
        def log(self, message):
            self.entries.append(message)

    cause = ValueError('unresolved reference')
    cause.ref = '#/$def/reference'
    error = FrozenInstanceError()
    error.__context__ = cause
    logger = Logger()
    assert review._review_failure(error, logger, 'independent_plan_review') == 'FrozenInstanceError: '
    assert logger.entries == [
        'independent_plan_review exception chain: FrozenInstanceError <- ValueError (ref=#/$def/reference)']


@pytest.mark.parametrize('disposition', ['repair', 'advisory', 'unresolved_capability'])
def test_single_call_disposition_decides_acceptance_and_ownership(monkeypatch, disposition):
    equipment, messages, audited = setup_case()
    calls, _ = install_reviewer(monkeypatch, lambda data: {'findings': [finding(data, disposition)]})
    result = review.review_draft(None, audited, messages, equipment)
    assert len(calls) == 1
    assert 'assessment' in result['review'], result['review'].get('failure')
    assert result['passed'] is (disposition == 'advisory')
    assert result['review']['assessment']['groups'][0]['disposition'] == disposition
    if disposition == 'repair':
        assert result['errors'][0]['repair'] == result['review']['assessment']['repairPlan']
        assert result['errors'][0]['draftPath'].endswith('/exercises/0')
    if disposition == 'unresolved_capability':
        from workout_generator_pkg.interactive_shell import _preparation_repair_tools
        names = [tool['function']['name'] for tool in _preparation_repair_tools({'errors': result['errors']})]
        assert 'ask_user' in names


def test_no_concerns_needs_one_call_and_receipt_is_reusable(monkeypatch):
    equipment, messages, audited = setup_case()
    calls = []
    def respond(*args, **kwargs):
        calls.append(args)
        return json.dumps({'findings': []}), None, None
    monkeypatch.setattr(review, '_review_call', respond)
    result = review.review_draft(None, audited, messages, equipment, two_pass=True)
    assert result['passed'] and len(calls) == 1
    messages.extend([{'role': 'assistant', 'tool_calls': [{'id': 'audit', 'type': 'function',
        'function': {'name': 'audit_workout_plan', 'arguments': json.dumps(result['submittedDraft'])}}]},
        {'role': 'tool', 'tool_call_id': 'audit', 'content': json.dumps(result)}])
    review._require_review_receipt(result, messages, equipment)
    assert review.review_draft(None, audited, messages, equipment, two_pass=True)['passed']
    assert len(calls) == 1


def test_finding_message_is_code_rendered_and_citations_become_paths(monkeypatch):
    equipment, messages, audited = setup_case()
    def response(data):
        row = finding(data, 'repair', qualitativeRationale='FACT_999999 is unsupported.')
        row['evidenceRefs'] *= 2
        return {'findings': [row]}
    install_reviewer(monkeypatch, response)
    result = review.review_draft(None, audited, messages, equipment)
    found = result['review']['findings'][0]
    assert 'FACT_' not in found['message']
    assert found['severity'] == 'blocking'
    assert found['path'] == '/draft/exercises/0'
    assert found['evidencePaths'] == ['/draft/exercises/0', '/sourceMessages/SOURCE_0']


@pytest.mark.parametrize('defect', ['extra_field', 'unknown_reference'])
def test_invalid_output_fails_closed_after_one_bounded_correction(monkeypatch, defect):
    equipment, messages, audited = setup_case()
    def response(data):
        row = finding(data, 'advisory')
        if defect == 'unknown_reference':
            row['evidenceRefs'].append('FACT_unknown')
            return {'findings': [row]}
        return {'findings': [row], 'assessment': {'disposition': 'advisory'}}
    calls, _ = install_reviewer(monkeypatch, response)
    result = review.review_draft(None, audited, messages, equipment)
    assert not result['passed'] and len(calls) == 2
    assert result['review']['failure']
    assert not result['review'].get('findings')


def test_projection_omits_obsolete_previews_and_unrelated_loads_without_mutating_evidence(monkeypatch):
    equipment, messages, audited = setup_case()
    messages.extend([{'role': 'assistant', 'canonicalAlternativePreview': 'ALT_old', 'content': 'Obsolete draft'},
        {'role': 'assistant', 'content': 'Which interpretation?'},
        {'role': 'user', 'content': 'The first one.'}])
    boundary = len(messages) - 1
    context = review._context(audited, messages, equipment, None, boundary)
    context['history']['LIBRARY_0'] = {'relatedMovementHistory': [{'name': 'Related', 'load': 100}]}
    context['history']['LIBRARY_99'] = {'name': 'Other lift', 'sessions': [{'load': 100}]}
    context['history']['LIBRARY_98'] = {'name': 'Unrelated lift', 'sessions': [{'load': 200}]}
    original = copy.deepcopy(context)
    def response(data):
        assert 'LIBRARY_99' not in data['history'] and 'LIBRARY_98' not in data['history']
        assert 'load' not in data['history']['LIBRARY_0']['relatedMovementHistory'][0]
        sources = str(data['sourceMessages'])
        assert 'Obsolete draft' not in sources and 'Which interpretation?' in sources and 'The first one.' in sources
        return {'findings': []}
    calls, _ = install_reviewer(monkeypatch, response)
    review._review_complete_draft(None, context, audited, messages, boundary, None)
    assert len(calls) == 1
    assert context == original


@pytest.mark.parametrize('attempt,rejection', [
    ('dropped', 'resolved only by evidence of a relevant current change'),
    ('demoted', 'cannot become advisory'),
])
def test_carried_blocker_cannot_be_dropped_or_demoted(monkeypatch, attempt, rejection):
    equipment, messages, audited = setup_case()
    context = carried_context(equipment, messages, audited)
    def response(data):
        rows = [] if attempt == 'dropped' else [finding(data, 'advisory', concernGroup='ISSUE_0')]
        return {'findings': rows, 'blockerResolutions': resolution(data)}
    calls, rejections = install_reviewer(monkeypatch, response)
    with pytest.raises((ValueError, ValidationError)):
        review._review_complete_draft(None, context, audited, messages, len(messages) - 1, None)
    assert rejection in rejections[0]
    assert len(calls) == 2


def test_default_path_uses_bounded_review_without_a_harness_override(monkeypatch):
    equipment, messages, audited = setup_case()
    calls = []
    def respond(*args, **kwargs):
        calls.append(args)
        return json.dumps({'findings': []}), None, None
    monkeypatch.setattr(review, '_review_call', respond)
    result = review.review_draft(None, audited, messages, equipment)
    assert result['passed'] and len(calls) == 1


def test_retry_false_prevents_connection_retry_and_reasoning_fallback(monkeypatch):
    error = api_client.TruncatedResponseError.__new__(api_client.TruncatedResponseError)
    error.diagnostics = {'cause': 'reasoning_budget_exhausted'}
    attempts = []
    def call(*args, **kwargs):
        attempts.append(kwargs)
        raise error
    monkeypatch.setattr(api_client, '_chat_call_once', call)
    with pytest.raises(api_client.TruncatedResponseError):
        api_client.chat_call(None, [], retry=False)
    assert len(attempts) == 1


def test_carried_finding_rebinds_current_citations_after_artifact_reordering(monkeypatch):
    equipment, messages, audited = setup_case()
    context = carried_context(equipment, messages, audited)
    prior = context['reviewChecklist']['findings']['OBLIGATION_test']['finding']
    install_reviewer(monkeypatch, lambda data: {
        'findings': [finding(data, 'repair', concernGroup='ISSUE_0')],
        'blockerResolutions': resolution(data)})
    result = review._review_complete_draft(None, context, audited, messages, len(messages) - 1, None)
    assert result['findings'][0]['path'] == '/draft/exercises/0'
    assert result['findings'][0]['draftPath'] == '/workouts/0/exercises/0'
    assert result['scopeResults']['execution']['blockerResolutions']['OBLIGATION_test']['status'] == 'open'
    assert result['assessment']['groups'][0]['disposition'] == 'repair'
    assert prior['path'].endswith('/999') and prior['draftPath'].endswith('/999')


def test_source_assessment_cannot_be_omitted_but_legacy_ledger_receipts_still_validate():
    from workout_generator_pkg.review_assessment import VERSION, assessment_hash, validate_assessment

    def receipt(checks):
        review_receipt = {'findings': [], 'requirementAssessments': checks,
            'inputHash': 'input', 'assessment': {'version': VERSION, 'groups': [], 'repairPlan': ''}}
        review_receipt['assessment']['inputHash'] = assessment_hash(review_receipt)
        return review_receipt

    source_context = {'sourceMessages': {'SOURCE_0': {'role': 'user', 'content': 'Keep recovery manageable.'}},
        'requirements': {}}
    with pytest.raises(ValueError, match='source block'):
        validate_assessment(receipt({}), source_context)

    legacy_context = {'sourceMessages': source_context['sourceMessages'], 'requirements': {
        'requirementAccounting': [{'enforcement': 'semantic_check'}]}}
    validate_assessment(receipt({'0': {'status': 'supported', 'reason': 'Reviewed.', 'findingIndexes': []}}),
        legacy_context)


def test_discovery_reads_rendered_guidance_once_in_exact_final_artifact(monkeypatch):
    equipment, messages, audited = setup_case()
    original = copy.deepcopy(audited)
    def respond(client, request, **options):
        data = json.loads(request[-1]['content'])
        occurrence = data['draft']['exercises'][0]
        final = data['finalArtifact']['workouts'][0]['components'][0]
        assert final['id'] == occurrence['id']
        assert final['notes'] == original['planIndex']['exercises'][0]['notes']
        assert 'notes' not in occurrence
        assert 'programGuidance' not in data['draft']
        assert data['finalArtifact']['programGuidance']
        assert occurrence['coachingAuthority']['effortAcceptance']
        for key in ('generatedProgression', 'generatedEffortAcceptance'):
            assert not occurrence['coachingAuthority'].get(key)
        payload = {'findings': []}
        blocker_schema = options['output_schema']['properties'].get('blockerResolutions', {})
        if blocker_schema.get('properties'):
            payload['blockerResolutions'] = {}
        return json.dumps(payload), None, None
    monkeypatch.setattr(review, '_review_call', respond)
    result = review.review_draft(None, audited, messages, equipment, two_pass=True)
    assert result['passed'], result.get('review', {}).get('failure')
    assert audited == original
