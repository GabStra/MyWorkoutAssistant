"""Recorded resistance does not authorize a new fixed-load prescription."""
import copy
import json

import pytest
from jsonschema import ValidationError, validate

from workout_generator_pkg import session_drafting as drafting
from workout_generator_pkg.prescription_choices import unique_recipe_request, expand_recipe_choices
from workout_generator_pkg.requirement_accounting import STRUCTURED_REQUIREMENTS_MARKER


def test_history_informs_the_recipe_without_copying_loads_into_each_session():
    policy = {'sessionsPerWeek': 3, 'workingSetRIR': {'minimum': 1, 'maximum': 2},
              'executionRules': [
                  {'kind': 'workSets', 'coverageKey': None, 'minimumSets': 2, 'maximumSets': 4},
                  {'kind': 'rest', 'coverageKey': None, 'context': 'straightSets',
                   'minimumSeconds': 90, 'maximumSeconds': 150}]}
    sources = [{'role': 'user', 'messageIndex': 0,
                'content': STRUCTURED_REQUIREMENTS_MARKER + '\n' + json.dumps(policy)}]
    source = {'definition_id': 'LIBRARY_0', 'numWorkSets': 2, 'superset': None}
    selections = [{'exercises': [source]} for _ in range(3)]
    schema = drafting._worker_response_schema(policy)['properties']['exercises']['items']
    recipes, full, bindings, reusable = unique_recipe_request(selections, {}, {}, schema)
    history = {'LIBRARY_0': {'sessions': [{'performances': [{'record': {'loadKg': 18}}]}]}}
    payload = {'requirements': policy, 'history': history, 'recipes': recipes,
               'candidates': {'LIBRARY_0': {'exerciseType': 'WEIGHT'}}}
    original = copy.deepcopy(payload)
    effort = drafting._prescription_effort(payload, sources)
    assert effort == 'low'
    wire = drafting._prescription_wire_schema(full, payload, sources, effort)
    row = dict(minReps=8, maxReps=12, durationSeconds=None, restBetweenSetsSeconds=120,
               restAfterExerciseSeconds=60, restAfterSupersetExerciseSeconds=0)
    for targets in ({'workSetTemplate': {'reps': 10, 'weight': 18}},
                    {'targetSetPrescriptions': [{'reps': 10, 'weight': 18}]}):
        choice = {'RECIPE_0': {**row, **targets}}
        validate(choice, full)
        with pytest.raises(ValidationError):
            validate(choice, wire)
    assert payload == original
    choices = {'RECIPE_0': row}
    validate(choices, wire)
    sessions = expand_recipe_choices(selections, bindings, reusable, choices, full)
    assert all(day['exercises'] == [{**row, **source}] for day in sessions.values())

    # Authored instructions and qualitative exceptions retain the full schema.
    explicit = [*sources, {'role': 'user', 'content': 'Use exactly 16 kg for every set.'}]
    assert drafting._prescription_wire_schema(full, payload, explicit, effort) == full
    policy['notes'] = 'Use a different starting weight for each set.'
    assert drafting._prescription_wire_schema(full, payload, sources, effort) == full


def test_prescription_history_shares_only_identical_session_facts_and_round_trips():
    common = {'accessoryContextSource': 'workout_occurrence_fallback',
              'equipmentContextRef': 'CONTEXT_1', 'intraSetRestInSeconds': None}
    rows = [{**common, 'order': i, 'record': {'actualReps': 10, 'loadKg': 14.0},
             'executionSequence': None, 'flag': flag} for i, flag in enumerate([False, 0, 0.0])]
    rows[0]['absentElsewhere'] = None
    history = {'A': {'sessions': [{'performances': rows}],
                     'otherSetupSessions': [{'performances': [copy.deepcopy(rows[0])]}]}}
    payload = {'history': history, 'candidates': {}, 'historyFormat': {'record': 'logged sets'}}
    original = copy.deepcopy(payload)
    wire = drafting._prescription_request_payload(payload)
    assert payload == original
    assert len(json.dumps(wire)) < len(json.dumps(original))
    session = wire['history']['A']['sessions'][0]
    shared = session.pop('fieldsSharedByAllPerformances')
    assert shared == common
    for row in session['performances']:
        assert 'record' in row and 'executionSequence' in row and 'flag' in row
        row.update(shared)
    assert json.dumps(wire, sort_keys=True) == json.dumps(original, sort_keys=True)
