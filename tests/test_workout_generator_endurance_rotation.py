"""Endurance exposures use the same executable dose during placement and export."""

import pytest

from workout_generator_pkg import joint_planning
from workout_generator_pkg.domain_ops import _materialize_exercise_definition
from workout_generator_pkg.generation_audit import plan_audit_package
from workout_generator_pkg.plan_contract import ContractValidationError
from workout_generator_pkg.training_rotation import endurance_targets, rotation_dose, validate_training_rotation


def row(**bounds):
    return dict(session='A', movement='locomotion', quality='endurance', exerciseReferences=['move'],
                minimumSets=2, maximumSets=2, **bounds)


@pytest.mark.parametrize('bad', [
    dict(minimumCalories=0), dict(minimumCalories=True), dict(maximumCalories=float('nan')),
    dict(minimumDistanceMeters=float('inf')), dict(minimumDistanceMeters='100'),
    dict(minimumDistanceMeters=20, maximumDistanceMeters=19.99),
    dict(minimumSeconds=20, maximumCalories=10), dict(minimumDistanceMeters=100, maximumReps=4),
    dict(minimumDistanceMeters=100, maximumCalories=20),
])
def test_exposure_requires_one_positive_finite_unit(bad):
    with pytest.raises(ContractValidationError, match='trainingRotation'):
        validate_training_rotation([row(**bad)])


@pytest.mark.parametrize('kind,goal,bounds', [
    ('RUNNING', dict(targetDistanceMeters=400.5), dict(minimumDistanceMeters=400.5)),
    ('RUNNING', dict(runningPrescription=dict(targetValue=90, targetType='TIME', environment='OUTDOOR')),
     dict(maximumSeconds=90)),
    ('WEIGHT', dict(targetDistanceMeters=30.25, targetWeight=25), dict(maximumDistanceMeters=30.25)),
    ('COUNTUP', dict(timedSetPrescriptions=[dict(timeInMillis=0, autoStart=False, autoStop=False,
                                                targetCalories=c) for c in (5, 6.5)]),
     dict(minimumCalories=5, maximumCalories=6.5)),
])
def test_preview_and_export_count_real_endurance_targets(kind, goal, bounds):
    entry = dict(id='EXERCISE_0', name='Movement', libraryDefinitionId='move', exerciseType=kind,
                 bodyWeightPercentage=None, equipmentId=None, requiredAccessoryEquipmentIds=[],
                 muscleGroups=['BACK_CALVES'], secondaryMuscleGroups=[], generateWarmUpSets=False,
                 intraSetRestInSeconds=None, exerciseCategory=None, numWorkSets=2,
                 restBetweenSetsSeconds=45, **goal)
    plan = dict(exercises=[entry], workouts=[dict(id='WORKOUT_0', name='A', exerciseIds=[entry['id']],
                                                 restToNextSeconds=[0], supersetGroups=[])])
    preview = plan_audit_package(plan)['workouts'][0]
    emitted = dict(_materialize_exercise_definition(entry), exerciseDefinitionId='move')
    assert rotation_dose(preview, row(**bounds)) == (2, 0, False)
    assert rotation_dose(dict(workoutComponents=[emitted]), row(**bounds)) == (2, 0, False)
    assert rotation_dose(dict(workoutComponents=[emitted]), row(minimumReps=1)) == (0, 2, False)


def test_timed_goal_retains_both_dimensions_and_never_uses_an_unrelated_field():
    exercise = dict(type='Exercise', exerciseDefinitionId='move', sets=[
        dict(type='TimedDurationSet', timeInMillis=90000, targetCalories=9.5),
        dict(type='EnduranceSet', timeInMillis=90000, targetCalories=9.49),
    ])
    assert endurance_targets(exercise, exercise['sets'][0]) == (90, None, 9.5)
    day = dict(workoutComponents=[exercise])
    assert rotation_dose(day, row(minimumCalories=9.5)) == (1, 1, False)
    assert rotation_dose(day, row(minimumSeconds=90)) == (2, 0, False)
    assert rotation_dose(day, row(minimumDistanceMeters=1)) == (0, 2, False)


def test_solver_places_repeated_runs_by_distance():
    from test_workout_generator_joint_prescriptions import prescription_case

    equipment, requirements, days = prescription_case()
    equipment['exerciseDefinitions'][0].update(id='move', exerciseType='RUNNING', name='Run',
                                               bodyWeightPercentage=None)
    rows = []
    for day, meters in zip(days, [400, 600, 800], strict=True):
        rows.append(dict(row(minimumDistanceMeters=meters, maximumDistanceMeters=meters), session=day['name']))
        day['exercises'][0].update(numWorkSets=2, targetDistanceMeters=meters, minReps=None, maxReps=None)
    requirements['auditTargets'] = dict(trainingRotation=rows)
    days[1]['exercises'], days[2]['exercises'] = days[2]['exercises'], days[1]['exercises']
    result = joint_planning._solve_prescribed_week(days, requirements, equipment, _selection_only=True)
    assert result['feasible'], result
    assert [day['exercises'][0]['targetDistanceMeters'] for day in result['sessions']] == [400, 600, 800]
    assert [report['qualifyingSets'] for report in result['audit']['trainingRotation']] == [2, 2, 2]
