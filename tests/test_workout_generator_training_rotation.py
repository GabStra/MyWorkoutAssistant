"""Approved movement IDs and prescribed doses are independent of exercise names."""

import pytest

from workout_generator_pkg.generation_audit import audit_workout_package, plan_audit_package
from workout_generator_pkg.plan_contract import ContractValidationError
from workout_generator_pkg.training_rotation import (
    audit_training_rotation, qualifying_sets, rotation_dose, validate_training_rotation,
)


def strength(**overrides):
    return {'session': 'A', 'movement': 'push', 'quality': 'strength',
            'exerciseReferences': ['LIBRARY_0'], 'minimumSets': 2, 'maximumSets': 3,
            'minimumReps': 4, 'maximumReps': 6, **overrides}


def lift(*reps):
    return dict(type='Exercise', id='EXERCISE_0', exerciseDefinitionId='press', name='Any label',
                sets=[dict(type='WeightSet', reps=count) for count in reps])


def day(*components, name='A'):
    return dict(name=name, workoutComponents=list(components))


ALIASES = {'LIBRARY_0': 'press', 'press': 'press'}


def audit(days, rows):
    report = dict(issues=[], errors=[])
    audit_training_rotation(report, {'workouts': days}, rows, ALIASES)
    return report


@pytest.mark.parametrize('bad', [
    {'minimumSets': 0}, {'minimumSets': True}, {'maximumSets': 1}, {'minimumReps': 7},
    {'session': '  '}, {'exerciseReferences': []}, {'exerciseReferences': ['a', 'a']},
    {'maximumSeconds': 20}, {'minimumReps': None, 'maximumReps': None}, {'unknown': 1},
])
def test_training_rotation_validation(bad):
    with pytest.raises(ContractValidationError, match='trainingRotation'):
        validate_training_rotation([strength(**bad)])


def test_same_prescription_cannot_satisfy_two_exposures_via_aliases():
    with pytest.raises(ContractValidationError, match='Duplicate'):
        validate_training_rotation([strength(), strength(exerciseReferences=['press'])], ALIASES)


def test_session_specific_sets_reject_swapped_days_at_equal_weekly_volume():
    rows = [strength(), strength(session='B', quality='hypertrophy', minimumReps=8, maximumReps=12)]
    heavy, moderate = lift(4, 5, 6), lift(8, 10, 12)
    report = audit([day(heavy), day(moderate, name='B')], rows)
    assert not report['errors']
    assert [row['qualifyingSets'] for row in report['trainingRotation']] == [3, 3]
    swapped = audit([day(moderate), day(heavy, name='B')], rows)
    assert len(swapped['errors']) == 2
    assert all(error['actual'] == 0 for error in swapped['errors'])
    assert audit([day(lift(5, 5, 12))], [strength()])['errors']
    assert audit([day(lift(5, 5, 5, 5))], [strength()])['errors']


def test_only_active_mapped_sets_count_and_ambiguous_names_fail_closed():
    exercise = lift(5, 6)
    exercise['sets'].extend([dict(type='RestSet'), dict(type='WeightSet', reps=12, subCategory='WarmupSet'),
                             dict(type='WeightSet', reps=1, subCategory='CalibrationSet')])
    group = dict(type='Superset', exercises=[exercise, dict(lift(8, 8), exerciseDefinitionId='other')])
    current = day(group, dict(lift(5), enabled=False), dict(lift(5), nameOverride='Warm-up'))
    assert rotation_dose(current, strength(), ALIASES) == (2, 0, False)
    assert not audit([current], [strength()])['errors']
    assert audit([current, current], [strength()])['errors'][0]['code'] == 'training_rotation_session'
    assert audit([dict(current, isActive=False)], [strength()])['errors']
    assert audit([day(dict(group, amrap=True))], [strength()])['errors']
    assert qualifying_sets(day(dict(exercise, exerciseDefinitionId='other')), strength(), ALIASES) == 0


def test_timed_work_needs_measurable_seconds_per_set():
    row = dict(session='A', movement='cycle', quality='endurance', exerciseReferences=['bike'],
               minimumSets=2, minimumSeconds=60, maximumSeconds=90)
    timer = dict(type='Exercise', libraryDefinitionId='bike',
                 sets=[dict(type='TimedDurationSet', timeInMillis=60000),
                       dict(type='EnduranceSet', timeInMillis=90000)])
    assert not audit([day(timer)], [row])['errors']
    timer['sets'][1]['timeInMillis'] += 1
    assert audit([day(timer)], [row])['errors']
    timer['sets'][1] = dict(type='EnduranceSet', targetDistanceMeters=200)
    assert rotation_dose(day(timer), row) == (1, 1, False)


def test_plan_preview_checks_range_without_exact_targets_and_export_checks_actual_sets():
    entry = dict(id='EXERCISE_0', exerciseType='WEIGHT', libraryDefinitionId='press',
                 name='Press', numWorkSets=2, minReps=3, maxReps=6,
                 muscleGroups=['FRONT_CHEST'], secondaryMuscleGroups=[], restBetweenSetsSeconds=90)
    plan = dict(exercises=[entry], workouts=[dict(id='WORKOUT_0', name='A', exerciseIds=['EXERCISE_0'],
                                                   restToNextSeconds=[0], supersetGroups=[])])
    def check():
        return audit_workout_package(plan_audit_package(plan), {'trainingRotation': [strength()]},
                                     exercise_definition_by_reference=ALIASES)
    assert check()['errors'][0]['code'] == 'training_rotation_mismatch'
    entry['minReps'] = 4
    assert not check()['errors']
    entry.update(minReps=3, targetSetPrescriptions=[dict(reps=4), dict(reps=5)])
    assert not check()['errors']
    emitted = lift(4, 5)
    assert not audit([day(emitted)], [strength()])['errors']
    emitted['sets'][1]['reps'] = 3
    assert audit([day(emitted)], [strength()])['errors']
