import json

import pytest

from workout_generator_pkg import plan_review as review
from test_workout_generator_single_review import setup_case, request_data, response_for


@pytest.mark.parametrize('case', ['proven', 'outside', 'qualitative', 'source'])
@pytest.mark.parametrize('reason,rule', [
    ('straight_rest_outside_bounds', 'rest'), ('work_sets_outside_bounds', 'workSets')])
def test_review_checks_numeric_claim_against_exact_emitted_sets(monkeypatch, reason, rule, case):
    _, messages, audited, context = setup_case()
    rules = context['requirements']['executionRules']
    rules[-1] = dict(kind='rest', context='straightSets', coverageKey=None,
                     minimumSeconds=90, maximumSeconds=150)

    if case == 'outside':
        if rule == 'rest':
            rules[-1]['minimumSeconds'] = 91
        else:
            rules[0]['maximumSets'] = 4
    if case == 'qualitative':
        reason = 'execution_conflict'

    def respond(client, request, **options):
        data = request_data(request)
        cited = next(r for r in data['requirements']['executionRules'] if r['kind'] == rule)
        finding = dict(message='load_suitability', reason=reason, subjectRefs=['EXERCISE_0'],
                       evidenceRefs=[cited['_reviewRef'], data['finalArtifact']['_reviewRef']],
                       basis='established_violation', disposition='repair', concernGroup='NEW',
                       decisionId='none', repairDimensions=['prescription'])
        if case == 'source':
            finding['evidenceRefs'].append(data['sourceMessages']['SOURCE_0']['_reviewRef'])
        return json.dumps(response_for(data, options['output_schema'], [finding])), None, None

    monkeypatch.setattr(review, '_review_call', respond)
    result = review._review_complete_draft(None, context, audited, messages, len(messages) - 1, None)
    finding = result['findings'][0]
    if case != 'proven':
        assert finding['reviewJudgment'] == 'execution_conflict'
        assert finding['severity'] == 'blocking'
        assert result['assessment']['groups'][0]['disposition'] != 'withdrawn_review_error'
        return
    assert finding['reviewJudgment'] == 'contradicted_by_current_data'
    assert finding['severity'] == 'warning'
    group = result['assessment']['groups'][0]
    assert group['disposition'] == 'withdrawn_review_error'
    assert not group['repairObjectives'] and not group['repairDimensions']


@pytest.mark.parametrize('change', ['below', 'above', 'mismatch', 'missing', 'scoped', 'uncited', 'wrong_count'])
def test_numeric_proof_requires_complete_unambiguous_evidence(change):
    _, _, _, context = setup_case()
    rule = dict(kind='rest', context='straightSets', minimumSeconds=90, maximumSeconds=150)
    context['requirements']['executionRules'] = [rule]
    paths = ['/requirements/executionRules/0']
    exercise = context['draft']['exercises'][0]
    sets = context['finalArtifact']['workouts'][0]['components'][0]['sets']
    if change in ('below', 'above'):
        exercise['restBetweenSetsSeconds'] = 89 if change == 'below' else 151
        for rest in sets[1::2]:
            rest['timeInSeconds'] = exercise['restBetweenSetsSeconds']
    elif change == 'mismatch':
        sets[1]['timeInSeconds'] = 100
    elif change == 'missing':
        sets.pop()
    elif change == 'scoped':
        rule['coverageKey'] = 'push'
    elif change == 'uncited':
        paths.clear()
    else:
        exercise['numWorkSets'] += 1
    assert review._disprove_numeric_objection('rest', ['EXERCISE_0'], paths, context) is None
