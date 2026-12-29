"""Backup evidence for bounded weekly adaptations, independent of load generation."""

from copy import deepcopy

import pytest

from workout_generator_pkg import periodization as rolling
from workout_generator_pkg.adaptive_evidence import expected_sessions


def sample(kind='WEIGHT', count=2):
    exercise = dict(type='Exercise', id='slot', name='Movement', exerciseDefinitionId='move',
                    exerciseType=kind, equipmentId='bar' if kind == 'WEIGHT' else None,
                    sets=[dict(type='WeightSet', reps=8) for _ in range(count)], minReps=8, maxReps=12)
    workout = dict(id='original', globalId='same', name='Day A', workoutComponents=[exercise])
    backup = dict(WorkoutStore=dict(workouts=[workout], exerciseDefinitions=[dict(id='move')]),
                  WorkoutHistories=[], SetHistories=[])
    return workout, exercise, backup


def record(backup, visit, date, work, workout='original', reason='COMPLETED'):
    backup['WorkoutHistories'].append(dict(id=visit, date=date, workoutId=workout, isDone=True, endReason=reason))
    for index, item in enumerate(work):
        data = dict(type='WeightSetData', actualWeight=40, actualReps=item) if isinstance(item, int) else item
        backup['SetHistories'].append(dict(id=f'{visit}-{index}', workoutHistoryId=visit,
                                          order=index, exerciseId='slot', setData=data))


def observe(backup, prescription=None, through='2030-01-13'):
    if prescription is None:
        prescription = rolling.summarize_export(backup['WorkoutStore'])
    return rolling.observations(backup, prescription, '2030-01-07', through)


def test_native_versions_are_credited_by_prescription_once_even_when_completed_late():
    first, _, backup = sample()
    second = dict(first, id='week2', globalId='later')
    rx = rolling.summarize_weeks([dict(workouts=[first]), dict(workouts=[second])], ['Start', 'Build'])
    backup['WorkoutStore']['workouts'].append(dict(second, id='updated'))
    record(backup, 'out', '2030-01-06', [12, 12])
    record(backup, 'early', '2030-01-07', [8, 8], reason='FINISHED_EARLY')
    record(backup, 'later', '2030-01-14', [8, 9])
    record(backup, 'repeat', '2030-01-15', [11, 12])
    record(backup, 'v2', '2030-01-16', [9, 10], workout='updated')
    evidence = observe(backup, rx, '2030-01-20')
    assert evidence['completed_sessions'] == 3 and evidence['credited_sessions'] == 2
    assert [w['credited_sessions'] for w in evidence['weekly_adherence']] == [1, 1]
    assert [m['status'] for m in evidence['movement_evidence']] == ['met', 'met']
    assert observe(backup, rx)['credited_sessions'] == 0
    record(backup, 'future', '2030-01-08', [12, 12], workout='week2')
    assert observe(backup, rx)['credited_sessions'] == 0


def test_repeated_workout_cannot_fill_missing_days_or_future_calendar_slots():
    workout, _, backup = sample()
    other = dict(workout, id='other', name='Day B', globalId='other')
    rx = rolling.summarize_export(dict(workouts=[workout, other]))
    rx['approvedSchedule'] = dict(isoWeekdays={'Day A': 3, 'Day B': 5})
    record(backup, 'first', '2030-01-09', [7, 9])
    record(backup, 'repeat', '2030-01-10', [12, 12])
    record(backup, 'next', '2030-01-14', [12, 12])
    assert expected_sessions(rx, '2030-01-07', '2030-01-08') == 0
    assert expected_sessions(rx, '2030-01-07', '2030-01-10') == 1
    assert expected_sessions(rx, '2030-01-07', '2030-01-14') == 2
    evidence = observe(backup, rx, '2030-01-14')
    assert evidence['credited_sessions'] == 1
    assert [row['status'] for row in evidence['movement_evidence']] == ['missed', 'unknown']


def test_repeated_frequency_uses_each_occurrence_and_ignores_warmups():
    workout, _, backup = sample()
    workout['timesCompletedInAWeek'] = 2
    record(backup, 'once', '2030-01-07', [dict(type='WeightSetData', subCategory='WarmupSet',
                                               actualWeight=10, actualReps=4), 8, 8])
    assert observe(backup)['movement_evidence'][0]['status'] == 'unknown'
    record(backup, 'twice', '2030-01-09', [9, 8])
    evidence = observe(backup)
    assert evidence['credited_sessions'] == 2
    assert evidence['movement_evidence'] == [dict(session='Day A', exerciseReference='move', week=1, status='met', same_load_trend='up')]


@pytest.mark.parametrize('change,expected', [
    (dict(expectedSets=[dict(reps=9), dict(reps=8)]), 'missed'),
    (dict(vsExpected='BELOW'), 'missed'),
    (dict(progressionState='DELOAD'), 'unknown'),
    (dict(progressionState='RETRY'), 'unknown'),
    (dict(progressionState='FAILED'), 'unknown'),
    (dict(expectedSets=[dict(reps=8), dict(reps=8)]), 'met'),
])
def test_native_progression_targets_take_precedence_over_the_range_floor(change, expected):
    _, _, backup = sample()
    record(backup, 'done', '2030-01-07', [8, 8])
    backup['ExerciseSessionProgressions'] = [dict(exerciseId='slot', workoutHistoryId='done', **change)]
    assert observe(backup)['movement_evidence'][0]['status'] == expected


def test_no_success_from_substituted_equipment_skipped_sets_or_duplicate_history():
    _, _, backup = sample()
    record(backup, 'done', '2030-01-07', [8, 8])
    for change in (dict(equipmentIdSnapshot='other'), dict(skipped=True), dict(id='done-0'),
                   dict(exerciseDefinitionIdSnapshot='different'), dict(exerciseTypeSnapshot='BODY_WEIGHT')):
        altered = deepcopy(backup)
        altered['SetHistories'][1].update(change)
        assert observe(altered)['movement_evidence'][0]['status'] == 'unknown'


def test_timer_duration_cannot_substitute_for_machine_goals():
    _, exercise, backup = sample('COUNTDOWN')
    exercise['sets'] = [dict(type='TimedDurationSet', timeInMillis=60000) for _ in range(2)]
    record(backup, 'done', '2030-01-07', [dict(type='TimedDurationSetData', startTimer=60000, endTimer=0)] * 2)
    assert observe(backup)['movement_evidence'][0]['status'] == 'met'
    backup['SetHistories'][0]['setData']['endTimer'] = 10000
    assert observe(backup)['movement_evidence'][0]['status'] == 'missed'
    exercise['sets'][0]['targetCalories'] = 10
    assert observe(backup)['movement_evidence'][0]['status'] == 'unknown'


def test_run_uses_recorded_distance_once_and_never_credits_an_unmeasured_repeat():
    _, exercise, backup = sample('RUNNING')
    exercise.update(sets=[dict(type='RunningSet')], runningPrescription=dict(targetType='DISTANCE', targetValue=400))
    record(backup, 'done', '2030-01-07', [dict(type='RunningSetData', hasBeenExecuted=True)])
    backup['WorkoutHistories'][0]['runningResults'] = [dict(exerciseId='slot', elapsedTimeMillis=90000, distanceMeters=405)]
    assert observe(backup)['movement_evidence'][0]['status'] == 'met'
    exercise['runningPrescription']['targetValue'] = 450
    assert observe(backup)['movement_evidence'][0]['status'] == 'missed'
    exercise['sets'].append(dict(type='RunningSet'))
    assert observe(backup)['movement_evidence'][0]['status'] == 'unknown'


def test_repeated_out_of_scope_visits_cannot_create_an_improving_trend():
    _, _, backup = sample()
    record(backup, 'first', '2030-01-08', [8, 8])
    record(backup, 'next-week', '2030-01-14', [8, 8])
    record(backup, 'extra', '2030-01-15', [12, 12])
    evidence = observe(backup, through='2030-01-20')
    assert evidence['completed_sessions'] == 3 and evidence['credited_sessions'] == 2
    assert evidence['same_load_by_definition'] == {'move': 'flat'}
    assert evidence['recorded_work_sets'] == 4


def test_rotation_does_not_mistake_higher_hypertrophy_reps_for_strength_progress():
    workout, _, backup = sample()
    other = dict(workout, id='hypertrophy', name='Day B', globalId='other')
    backup['WorkoutStore']['workouts'].append(other)
    record(backup, 'strength', '2030-01-07', [8, 8])
    record(backup, 'volume', '2030-01-09', [12, 12], workout='hypertrophy')
    evidence = observe(backup)
    assert not evidence['same_load_rep_trends'] and not evidence['benchmarks']
    record(backup, 'next-strength', '2030-01-14', [9, 9])
    record(backup, 'next-volume', '2030-01-16', [12, 12], workout='hypertrophy')
    evidence = observe(backup, through='2030-01-20')
    assert {(row['session'], row['same_load_trend']) for row in evidence['movement_evidence']} == {
        ('Day A', 'up'), ('Day B', 'flat')}


def test_same_day_sessions_receive_independent_adherence_credit():
    workout, _, backup = sample()
    other = dict(workout, id='other', name='Day B', globalId='other')
    backup['WorkoutStore']['workouts'].append(other)
    rx = rolling.summarize_export(backup['WorkoutStore'])
    rx['approvedSchedule'] = dict(isoWeekdays={'Day A': 3, 'Day B': 3})
    assert expected_sessions(rx, '2030-01-07', '2030-01-09') == 2
    record(backup, 'first', '2030-01-09', [8, 8])
    record(backup, 'repeat', '2030-01-09', [8, 8])
    assert observe(backup, rx)['credited_sessions'] == 1
    record(backup, 'second', '2030-01-09', [8, 8], workout='other')
    assert observe(backup, rx)['credited_sessions'] == 2
