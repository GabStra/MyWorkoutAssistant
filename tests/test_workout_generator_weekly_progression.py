from copy import deepcopy

import pytest

from test_workout_generator_planning_tools import planning_case
from workout_generator_pkg.api_client import _strict_schema_compatible, _strict_wire_schema
from workout_generator_pkg.domain_ops import _materialize_exercise_definition
from workout_generator_pkg.plan_contract import ContractValidationError
from workout_generator_pkg.planning_tools import build_draft_plan
from workout_generator_pkg.weekly_progression import (
    WEEKLY_PROGRESSION_SCHEMA, WeekPrescription, apply_week, validate_weeks,
)


def change(**fields):
    return {'session': 'Day A', 'exerciseReference': 'press', **fields}


def week(*changes):
    return dict(label='Build', changes=list(changes))


def test_wire_schema_and_independent_base_weeks_preserve_native_progression():
    assert _strict_schema_compatible(_strict_wire_schema(WEEKLY_PROGRESSION_SCHEMA))
    equipment, requirements, _, draft = planning_case()
    equipment['equipments'] = [{'id': 'EQUIPMENT_0', 'type': 'BARBELL', 'name': 'Barbell',
        'barWeight': 10, 'sleeveLength': 100, 'availablePlates': [{'weight': 5, 'thickness': 1}] * 2}]
    equipment['exerciseDefinitions'][0].update(name='Press', exerciseType='WEIGHT',
        equipmentId='EQUIPMENT_0', bodyWeightPercentage=None)
    original = deepcopy(draft)
    weeks = validate_weeks([WeekPrescription(label='Base'), week(change(numWorkSets=6, minReps=9, maxReps=11)),
                            dict(label='Return')])
    for prescription, count, reps in zip(weeks, (5, 6, 5), (8, 9, 8), strict=True):
        candidate = apply_week(draft, prescription, equipment)
        assert candidate is not draft
        assert candidate['workouts'][0]['exercises'][0]['effortAcceptance'] == (
            draft['workouts'][0]['exercises'][0]['effortAcceptance'])
        plan = build_draft_plan(candidate, equipment, requirements)
        emitted = _materialize_exercise_definition(plan['exercises'][0])
        assert emitted['progressionMode'] == 'DOUBLE_PROGRESSION'
        assert emitted['requiresLoadCalibration']
        assert [(s['reps'], s['weight']) for s in emitted['sets'] if s['type'] == 'WeightSet'] == [(reps, 0)] * count
        assert [s['timeInSeconds'] for s in emitted['sets'] if s['type'] == 'RestSet'] == [90] * (count - 1)
    assert draft == original


@pytest.mark.parametrize('bad', [
    {}, [week(change(numWorkSets=5))], [week(), week()],
    [week(), dict(label='Extra', changes=[change(numWorkSets=2)] * 2)],
    [dict(label=' ')], [dict(label='Base'), week(change())],
    [dict(label='Base'), week(change(numWorkSets=True))],
    [dict(label='Base'), week(change(numWorkSets=21))],
    [dict(label='Base'), week(change(minReps=4))],
    [dict(label='Base'), week(change(minReps=7, maxReps=5))],
    [dict(label='Base'), week(change(minReps=4, maxReps=6, durationSeconds=30))],
    [dict(label='Base'), week(change(numWorkSets=3, weight=40))],
    [dict(label='Base'), week(change(numWorkSets=3, progressionMode='OFF'))],
])
def test_invalid_or_ambiguous_weekly_instructions(bad):
    with pytest.raises(ContractValidationError):
        validate_weeks(bad)


def test_reference_resolution_uses_library_identity_and_rejects_alias_collisions():
    equipment, _, _, draft = planning_case()
    row = change(numWorkSets=4)
    alias = change(exerciseReference='LIBRARY_0', numWorkSets=4)
    assert apply_week(draft, week(row), equipment) == apply_week(draft, week(alias), equipment)
    with pytest.raises(ContractValidationError, match='duplicate'):
        apply_week(draft, week(row, alias), equipment)
    with pytest.raises(ContractValidationError, match='matching exercise'):
        apply_week(draft, week(dict(row, exerciseReference='Push-Up')), equipment)
    draft['workouts'][0]['exercises'] *= 2
    with pytest.raises(ContractValidationError, match='found 2'):
        apply_week(draft, week(row), equipment)
    draft['workouts'] *= 2
    with pytest.raises(ContractValidationError, match='matching session'):
        apply_week(draft, week(row), equipment)


@pytest.mark.parametrize('item, changes, reason', [
    ({'targetSetPrescriptions': [{'workSetIndex': i, 'reps': 8} for i in range(5)]}, {'numWorkSets': 4}, 'indexed'),
    ({'workSetTemplate': {'reps': 8, 'weight': 15}}, {'minReps': 9, 'maxReps': 12}, 'exact rep'),
    ({'setTextOverrides': [{'workSetIndex': 4, 'shortCue': 'Finish'}]}, {'numWorkSets': 3}, 'cue'),
    ({'allocationBounds': {'minimum': 3, 'maximum': 5}}, {'numWorkSets': 6}, 'allocation'),
    ({}, {'minReps': 6, 'maxReps': 6}, 'progression'),
    ({}, {'durationSeconds': 20}, 'timer'),
    ({'targetDistanceMeters': 25}, {'minReps': 8, 'maxReps': 10}, 'rep-based'),
])
def test_rejects_changes_that_would_rewrite_other_authority(item, changes, reason):
    equipment, _, _, draft = planning_case()
    draft['workouts'][0]['exercises'][0].update(item)
    with pytest.raises(ContractValidationError, match=reason):
        apply_week(draft, week(change(**changes)), equipment)


def test_superset_changes_must_agree_and_preserve_timer_and_load():
    equipment, _, _, draft = planning_case()
    equipment['exerciseDefinitions'].append(dict(id='timer', exerciseType='COUNTDOWN'))
    day = draft['workouts'][0]
    day['exercises'][0].update(superset='pair', restBetweenSetsSeconds=0, workSetTemplate={'reps': 9, 'weight': 8})
    day['exercises'].append(dict(definition_id='LIBRARY_1', superset='pair', numWorkSets=5, durationSeconds=30))
    first = change(numWorkSets=3)
    second = change(exerciseReference='timer', numWorkSets=3, durationSeconds=45)
    with pytest.raises(ContractValidationError, match='equal round'):
        apply_week(draft, week(first), equipment)
    candidate = apply_week(draft, week(first, second), equipment)
    press, timer = candidate['workouts'][0]['exercises']
    assert press['workSetTemplate'] == {'reps': 9, 'weight': 8}
    assert press['numWorkSets'] == timer['numWorkSets'] == 3
    assert timer['durationSeconds'] == 45
    day['supersetModes'] = [dict(superset='pair', amrap=True, timeCapSeconds=600)]
    with pytest.raises(ContractValidationError, match='unbounded'):
        apply_week(draft, week(first, second), equipment)
