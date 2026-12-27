"""A nonstandard neighbor must not change an eligible exercise's history binding."""

import copy

import pytest
from jsonschema import ValidationError, validate

from test_workout_generator_numeric_prescriptions import example
from workout_generator_pkg import session_drafting as drafting
from workout_generator_pkg.prescription_choices import bind_mixed_ranges, restore_straight_choices


def test_mixed_prescription_preserves_history_and_full_nonstandard_contract():
    payload, sources, _, full, _, _, _ = example()
    payload['history']['A']['loadHeadroom'] = dict(progression=dict(
        topReps=11, repCountingMode='TOTAL', context='straightSets', latestEndReason='COMPLETED'))
    payload['recipes']['RECIPE_1'] = dict(definition_id='B', superset=None)
    payload['candidates']['B'] = dict(payload['candidates']['A'], exerciseType='BODY_WEIGHT')
    full['properties']['RECIPE_1'] = copy.deepcopy(full['properties']['RECIPE_0'])
    full['required'].append('RECIPE_1')
    original = copy.deepcopy(full)
    assert drafting._structured_weight_rules(payload, sources) is None
    wire, ranges = bind_mixed_ranges(full, payload, drafting._structured_weight_rules(payload, sources, mixed=True))
    assert full == original
    assert ranges == {'RECIPE_0': dict(minReps=8, maxReps=12, restBetweenSetsSeconds=150)}
    assert wire['properties']['RECIPE_1'] == original['properties']['RECIPE_1']
    choice = dict(RECIPE_0=dict(restAfterExerciseSeconds=90), RECIPE_1=dict(minReps=6, maxReps=12,
        restBetweenSetsSeconds=120, restAfterExerciseSeconds=90, durationSeconds=None,
        restAfterSupersetExerciseSeconds=0))
    validate(choice, wire)
    restored = restore_straight_choices(choice, full, payload=payload, ranges=ranges)
    assert restored['RECIPE_1'] == choice['RECIPE_1']
    assert restored['RECIPE_0']['maxReps'] == 12
    with pytest.raises(ValidationError):
        validate(dict(choice, RECIPE_0=dict(minReps=10, restAfterExerciseSeconds=90)), wire)
    with pytest.raises(ValidationError):
        restore_straight_choices(dict(choice, RECIPE_1={}), full, payload=payload, ranges=ranges)
    sources.append(dict(role='user', content='Use 12 kg.'))
    assert bind_mixed_ranges(full, payload, drafting._structured_weight_rules(payload, sources, mixed=True)) == (full, {})
