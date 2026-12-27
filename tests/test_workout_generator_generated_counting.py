"""Generated strength prescriptions preserve exact comparable rep units."""
from copy import deepcopy

import pytest
from jsonschema import ValidationError

from workout_generator_pkg.plan_contract import generated_counting
from workout_generator_pkg.prescription_choices import unique_recipe_request, expand_recipe_choices
from workout_generator_pkg.session_drafting import _bind_generated_counting, _worker_response_schema


LIFT = {'id': 'a', 'name': 'Single Dumbbell Hammer Curl', 'exerciseType': 'WEIGHT'}


def history(*units):
    return {'status': 'comparable_records', 'sessions': [{'performances': [
        {'repCountingMode': unit, 'intraSetRestInSeconds': None} for unit in units]}]}


def test_rank_and_prescription_bind_same_unit_across_occurrences():
    evidence = history('TOTAL', 'TOTAL')
    candidate = {**LIFT, 'trainingEvidence': {'status': evidence['status'],
        'latestComparableSession': evidence['sessions'][0]}}
    assert generated_counting(candidate) == {'repCountingMode': 'TOTAL'}
    day = {'exercises': [{'definition_id': 'LIBRARY_0', 'numWorkSets': 2}]}
    days = [day, deepcopy(day)]
    _bind_generated_counting(days, {'exerciseDefinitions': [LIFT]}, {}, {'LIBRARY_0': evidence})
    schema = _worker_response_schema({})['properties']['exercises']['items']
    inputs, wire, bindings, reusable = unique_recipe_request(days, {}, {}, schema)
    assert inputs['RECIPE_0']['repCountingMode'] == 'TOTAL'
    assert bindings == {'0': ['RECIPE_0'], '1': ['RECIPE_0']}
    assert 'repCountingMode' not in wire['properties']['RECIPE_0']['properties']
    choice = dict(minReps=10, maxReps=12, durationSeconds=None, restBetweenSetsSeconds=90,
                  restAfterExerciseSeconds=90, superset=None, restAfterSupersetExerciseSeconds=0)
    with pytest.raises(ValidationError):
        expand_recipe_choices(days, bindings, reusable,
                              {'RECIPE_0': {**choice, 'repCountingMode': 'PER_SIDE'}}, wire)
    result = expand_recipe_choices(days, bindings, reusable, {'RECIPE_0': choice}, wire)
    assert all(x['exercises'][0]['repCountingMode'] == 'TOTAL' for x in result.values())


def test_paired_execution_outranks_history_and_alternating_can_still_count_per_side():
    paired = {**LIFT, 'reviewedExecution': {'setMode': 'paired_sides'}}
    assert generated_counting({**paired, 'trainingEvidence': history('TOTAL')}) == {'repCountingMode': 'PER_SIDE'}
    alternating = {**LIFT, 'name': 'Alternating Curl', 'trainingEvidence': history('PER_SIDE')}
    assert generated_counting(alternating) == {'repCountingMode': 'PER_SIDE'}
    alternating['trainingEvidence']['sessions'][0]['performances'][0]['intraSetRestInSeconds'] = 0
    assert generated_counting(alternating) == {}


@pytest.mark.parametrize('evidence', [history('TOTAL', 'PER_SIDE'), {**history('TOTAL'), 'sessionOffset': 1},
    {'status': 'no_comparable_records', 'otherSetupSessions': history('TOTAL')['sessions']}, {}])
def test_ambiguous_stale_or_related_evidence_cannot_bind_reps(evidence):
    assert generated_counting({**LIFT, 'trainingEvidence': evidence}) == {}


def test_explicit_prescription_kept_and_resolved_decision_beats_history():
    day = {'exercises': [{'definition_id': 'LIBRARY_0', 'repCountingMode': 'PER_SIDE'},
                         {'definition_id': 'LIBRARY_0'}]}
    decisions = {'a': {**LIFT, 'reviewedExecution': {'setMode': 'single_sequence'}}}
    _bind_generated_counting([day], {'exerciseDefinitions': [LIFT]}, decisions,
                             {'LIBRARY_0': history('PER_SIDE')})
    assert [item['repCountingMode'] for item in day['exercises']] == ['PER_SIDE', 'TOTAL']
