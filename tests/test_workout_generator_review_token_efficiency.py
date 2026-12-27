"""Lossless projection for the independent review, with strict output validation."""
import copy
import json

import pytest
from jsonschema import validate, ValidationError

from workout_generator_pkg import plan_review as review
from workout_generator_pkg.api_client import StructuredResponseError
from test_workout_generator_single_review import setup_case, request_data


@pytest.mark.parametrize('judgment', ['recovery_uncertainty', 'setup_changeover_time_uncertainty'])
def test_compact_request_still_rejects_missing_advisory_basis(monkeypatch, judgment):
    _, messages, audit, context = setup_case()
    original = copy.deepcopy(context)
    calls = []

    def respond(client, request, **options):
        calls.append(request)
        data = request_data(request)
        assert not data['history'] and 'historyFormat' not in data
        assert data['historyLoadTransferPolicy'] == context['historyLoadTransferPolicy']
        assert 'ISSUE key' not in request[0]['content']
        finding = {'message': 'fatigue_recovery', 'reason': judgment,
                   'qualitativeRationale': 'The actual response to this exposure remains unknown.',
                   'subjectRefs': ['WORKOUT_0'], 'evidenceRefs': [data['finalArtifact']['_reviewRef']],
                   'concernGroup': 'NEW', 'decisionId': 'none', 'disposition': 'advisory'}
        if len(calls) == 2:
            finding['basis'] = 'uncertainty'
        payload = {'findings': [finding]}
        try:
            validate(payload, options['output_schema'])
        except ValidationError as error:
            raise StructuredResponseError(json.dumps(payload), error) from error
        return json.dumps(payload), None, None

    monkeypatch.setattr(review, 'chat_call', respond)
    def run():
        return review._review_complete_draft(None, context, audit, messages, len(messages) - 1, None)
    normalized = run()
    assert len(calls) == 2 and context == original
    assert 'validationError' in json.loads(calls[1][-1]['content'])
    assert normalized['findings'][0]['basis'] == 'uncertainty'
    assert normalized['findings'][0]['evidencePaths'] == ['/finalArtifact']
    assert normalized['reviewedArtifact'] == context['finalArtifact']


@pytest.mark.parametrize('reason,disposition', [
    ('capacity_uncertainty', 'advisory'),
    ('recovery_uncertainty', 'repair'),
    ('recovery_uncertainty', 'unresolved_capability'),
])
def test_ambiguous_or_blocking_findings_cannot_infer_missing_basis(reason, disposition):
    _, _, _, context = setup_case()
    finding = {'reason': reason, 'disposition': disposition}
    result = review._bind_code_owned_review_references({'findings': [finding]}, {}, context)
    assert 'basis' not in result['findings'][0]
    assert result['findings'][0]['disposition'] == disposition


def test_history_dictionary_remains_when_reviewing_recorded_evidence(monkeypatch):
    _, messages, audit, context = setup_case()
    reference = context['draft']['exercises'][0]['libraryDefinitionId']
    context['history'][reference] = {'status': 'comparable_records', 'sessions': []}

    def respond(client, request, **options):
        data = request_data(request)
        assert data['historyFormat'] == context['historyFormat']
        assert data['historyWindow'] == context['historyWindow']
        assert data['history'][reference]['_reviewRef'] == 'HISTORY_' + reference
        return '{"findings":[]}', None, None

    monkeypatch.setattr(review, 'chat_call', respond)
    review._review_complete_draft(None, context, audit, messages, len(messages) - 1, None)


def test_repeated_summary_rows_round_trip_with_exact_types_paths_order_and_citations():
    from test_workout_generator_review_projection import _expand_links

    common = {'equipmentId': 'DB', 'requiredConfiguration': {'known': False, 'quantity': 2},
              'evidence': 'Unknown configuration, no load transfer. ' * 6, 'value': False}
    transitions = [{**common, 'roundIndex': index, 'value': value} for index, value in enumerate(
        (False, 0, 0.0, None, False))]
    transitions[3]['requiredConfiguration'] = {'known': True, 'quantity': 1}
    transitions.append({'scope': 'between_blocks', 'fromBlockIndex': 0, 'toBlockIndex': 1})
    transitions.append({**transitions[0], '_reviewRef': 'ANCHOR'})
    session = {'setupEvidence': {'physicalConfigurationTransitions': transitions,
                                'transitions': copy.deepcopy(transitions)},
               'interferenceEvidence': {'blocks': [{**common, 'exerciseRefs': [f'EXERCISE_{i}']}
                                                   for i in range(3)]}}
    exposure = {'_reviewRef': 'SUMMARY_EXPOSURE_LIBRARY_0', 'occurrences': [
        {**common, 'exercise': f'EXERCISE_{i}', 'sets': 3 + i} for i in range(3)]}
    context = {'programmingSummary': {'exposures': {'LIBRARY_0': exposure},
        'sessions': [{**copy.deepcopy(session), '_reviewRef': label}
                     for label in ('SUMMARY_SESSION_A', 'SUMMARY_SESSION_B')]},
        'sourceMessages': {'SOURCE_0': {'content': 'Exact user instructions.'}},
        'finalArtifact': {'workouts': [{'name': 'Program', 'components': []}]}}
    original = copy.deepcopy(context)
    projected = review._compact_final_review_request(context)
    assert context == original
    assert projected['finalArtifact'] == original['finalArtifact']
    assert projected['sourceMessages'] == original['sourceMessages']
    assert len(json.dumps(projected)) < len(json.dumps(review.compact_review_request(context)))

    expanded = _expand_links(projected, projected)
    expanded.pop('factsRefMeaning')
    expanded.pop('sameAsFirstMeaning')
    summary = expanded['programmingSummary']
    groups = [summary['exposures']['LIBRARY_0']['occurrences']]
    for day in summary['sessions']:
        groups.extend([day['setupEvidence']['physicalConfigurationTransitions'],
                       day['setupEvidence']['transitions'], day['interferenceEvidence']['blocks']])
    for rows in groups:
        assert 'sameAsFirst' not in rows[0]
        for index, row in enumerate(rows):
            if row.pop('sameAsFirst', False):
                assert '_reviewRef' not in row
                rows[index] = {**rows[0], **row}
    assert json.dumps(expanded, sort_keys=True) == json.dumps(original, sort_keys=True)
