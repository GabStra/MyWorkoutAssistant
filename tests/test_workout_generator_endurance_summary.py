"""Prescribed endurance dose stays distinct from observed performance and strength volume."""
import json

import pytest

from workout_generator_pkg import periodization as rolling
from workout_generator_pkg.generation_audit import plan_audit_package


def package(distance=400, calories=12.5):
    rest = dict(type='RestSet', timeInSeconds=60)
    run = dict(type='Exercise', name='Run', runningPrescription=dict(targetType='DISTANCE', targetValue=distance),
               sets=[dict(type='RunningSet'), rest, dict(type='RunningSet')])
    timed_run = dict(run, name='Timed', runningPrescription=dict(targetType='TIME', targetValue=90))
    machine = dict(type='Exercise', name='Machine', sets=[dict(type='EnduranceSet', timeInMillis=0, targetCalories=calories)])
    carry = dict(type='Exercise', name='Carry', sets=[dict(type='WeightedEffortSet', targetDistanceMeters=25.5)])
    warmup = dict(machine, nameOverride='Warm-up', progressionMode='OFF')
    return dict(workouts=[dict(id='day', name='Day', timesCompletedInAWeek=2, workoutComponents=[
        warmup, run, timed_run, dict(type='Superset', exercises=[machine, carry, dict(run, enabled=False)]),
        dict(type='Exercise', name='Press', sets=[dict(type='WeightSet')])])])


def test_summary_counts_each_interval_once_and_never_converts_goals_to_elapsed_time():
    summary = rolling.summarize_export(package())
    assert summary['weekly_distance_meters'] == 1651
    assert summary['weekly_target_calories'] == 25
    assert summary['weekly_intervals'] == 12
    assert summary['weekly_timed_seconds'] == 360
    assert summary['weekly_strength_sets'] == 2
    run, timed, machine, carry, press = summary['sessions'][0]['exercises']
    assert run['distance_meters'] == 800 and run['timed_seconds'] == 0
    assert timed['timed_seconds'] == 180 and 'distance_meters' not in timed
    assert machine['target_calories'] == 12.5 and machine['intervals'] == 1
    assert carry['sets'] == 0 and 'intervals' not in press


def test_weekly_summary_matches_audited_executable_goals():
    exercises = [
        dict(id='EXERCISE_0', name='Run', exerciseType='RUNNING', numWorkSets=2, targetDistanceMeters=500),
        dict(id='EXERCISE_1', name='Row', exerciseType='COUNTUP', numWorkSets=3, targetCalories=10),
        dict(id='EXERCISE_2', name='Carry', exerciseType='WEIGHT', numWorkSets=2, targetDistanceMeters=20),
    ]
    day = dict(id='WORKOUT_0', name='Day', exerciseIds=[item['id'] for item in exercises])
    rx = rolling.summarize_export(plan_audit_package(dict(exercises=exercises, workouts=[day])))
    assert rx['weekly_distance_meters'] == 1040
    assert rx['weekly_target_calories'] == 30
    assert rx['weekly_intervals'] == 7
    assert rx['weekly_strength_sets'] == rx['weekly_timed_seconds'] == 0


def test_per_week_goals_flow_through_review_and_recovery_without_using_totals_as_performance():
    spec = rolling.PlanSpec(goals=['endurance'], start_date='2030-01-01', weeks=4, sessions_per_week=2,
                            block_weeks=2, recovery_volume_percent=60, phases=[
                                dict(weeks=4, focus='base', weekly_distance_meters=1651, weekly_target_calories=26)])
    plan = dict(spec=spec.model_dump(mode='json'), roadmap=rolling.roadmap(spec), blocks=[])
    plan['active'] = rolling.next_block(plan)
    rx = rolling.summarize_weeks([package(), package(500, 15)], ['Base', 'Build'])
    assert rx['weekly_distance_meters'] == 1651
    assert rx['weekly_target_calories'] == 25
    assert [(row['weekly_distance_meters'], row['weekly_target_calories'])
            for row in rx['weekly_prescriptions']] == [(1651, 25), (2051, 30)]
    assert rolling.differences(plan['active'], rx) == {
        'suggested_weekly_target_calories': dict(proposed=26, exported=25)}
    assert not rolling.differences(plan['active'], dict(frequency=2), 'preview')
    feedback = rolling.Feedback(through='2030-01-14', fatigue='high', completed_sessions=4)
    first = rolling.review_block(plan, rx, feedback)
    plan['blocks'].append(first)
    block = rolling.next_block(plan)
    assert block['mode'] == 'recover'
    assert block['suggested_weekly_distance_meters'] == pytest.approx(990.6)
    assert block['suggested_weekly_target_calories'] == 15
    context = json.loads(rolling.generation_request(plan).split('Planning data: ')[1])
    assert context['previous_weekly_prescriptions'] == rx['weekly_prescriptions']
    assert 'weekly_target_calories' not in first['review']['evidence']
    second = dict(first, prescription=rolling.summarize_export(package(500, 15)))
    comparison = rolling.compare_blocks(first, second)
    assert comparison['weekly_distance_meters_change'] == 400
    assert comparison['weekly_target_calories_change'] == 5
    assert comparison['first']['weekly_prescriptions'] == rx['weekly_prescriptions']


@pytest.mark.parametrize('bad', [-1, True, float('inf'), float('nan')])
def test_phase_targets_must_be_finite_nonnegative_numbers(bad):
    with pytest.raises(ValueError, match='weekly_distance_meters'):
        rolling.Phase(weeks=1, focus='test', weekly_distance_meters=bad)
