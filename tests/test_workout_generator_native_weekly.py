"""The combined import preserves compiled prescriptions and isolates session slots."""
from copy import deepcopy
from uuid import UUID

import pytest

from workout_generator_pkg.native_weekly import combine_weeks, split_weeks
from test_workout_generator_weekly_export import inputs


def test_native_session_and_slot_identity_round_trip(tmp_path):
    _, packages, labels, _ = inputs(tmp_path)
    for i, package in enumerate(packages):
        package.update(name='Plan — ' + labels[i], exerciseDefinitions=[dict(id='press'), dict(id='warm')])
        day, = package['workouts']
        press, = day['workoutComponents']
        prescribed = dict(press, id=f'p{i}', loadHistoryPolicy='PRESCRIBED_WEIGHT',
                          sets=[dict(id=f'ps{i}', type='WeightSet', reps=5)])
        warm = dict(type='Exercise', id=f'warm{i}', exerciseDefinitionId='warm', exerciseType='COUNTDOWN',
                    sets=[dict(id=f't{i}', type='TimedDurationSet', timeInMillis=60000)])
        day['workoutComponents'] = [warm, dict(type='Superset', exercises=[press, prescribed])]
        package['workouts'].append(dict(name='B', id=f'wb{i}', globalId=f'gb{i}', timesCompletedInAWeek=1,
            workoutComponents=[dict(press, id=f'b{i}', sets=[dict(id=f'bs{i}', type='WeightSet', reps=3)])]))
    before = deepcopy(packages)
    bundle = combine_weeks(packages, labels)
    assert packages == before
    assert bundle['name'] == 'Plan' and bundle['exerciseDefinitions'] == packages[0]['exerciseDefinitions']
    assert [day['order'] for day in bundle['workouts']] == list(range(4))
    a, b, a2, b2 = bundle['workouts']
    assert a['recurringSessionId'] == a2['recurringSessionId'] != b['recurringSessionId'] == b2['recurringSessionId']
    assert [day['prescriptionOrdinal'] for day in bundle['workouts']] == [1, 1, 2, 2]
    assert all(day['nativeWeeklyProgression'] and day['timesCompletedInAWeek'] is None for day in bundle['workouts'])
    tracks = []
    for i, day in enumerate((a, a2)):
        warm, superset = day['workoutComponents']
        assert warm == packages[i]['workouts'][0]['workoutComponents'][0]
        press, prescribed = superset['exercises']
        assert press['progressionMode'] == 'DOUBLE_PROGRESSION' and press['requiresLoadCalibration']
        assert press['loadHistoryPolicy'] == 'LAST_WORKING_LOAD'
        assert prescribed['loadHistoryPolicy'] == 'PRESCRIBED_WEIGHT'
        assert press['sets'] == [dict(id=f's{i}', type='WeightSet', reps=8 + i)]
        tracks.append([UUID(ex['recurringExerciseId']) for ex in superset['exercises']])
    assert tracks[0] == tracks[1]
    assert len(set(tracks[0] + [UUID(b['workoutComponents'][0]['recurringExerciseId'])])) == 3
    bundle['workouts'].reverse()
    views, names = split_weeks(bundle)
    assert names == labels and [v['name'] for v in views] == [p['name'] for p in packages]
    assert [[w['id'] for w in v['workouts']] for v in views] == [['w0', 'wb0'], ['w1', 'wb1']]
    assert all(day['timesCompletedInAWeek'] == 1 for v in views for day in v['workouts'])
    assert a['timesCompletedInAWeek'] is None
    assert split_weeks(packages[0]) == ([], [])


@pytest.mark.parametrize('kind,sets', [('COUNTDOWN', ['TimedDurationSet']), ('BODY_WEIGHT', []),
                                      ('BODY_WEIGHT', ['RestSet', 'BodyWeightSet'])])
def test_load_history_eligibility(tmp_path, kind, sets):
    _, packages, labels, _ = inputs(tmp_path)
    for package in packages:
        package['workouts'][0]['workoutComponents'][0].update(exerciseType=kind, sets=[dict(type=t) for t in sets])
    bundle = combine_weeks(packages, labels)
    assert split_weeks(bundle)[1] == labels
    ex = bundle['workouts'][0]['workoutComponents'][0]
    assert ('recurringExerciseId' in ex) == (kind == 'BODY_WEIGHT')
    assert (ex['loadHistoryPolicy'] == 'LAST_WORKING_LOAD') == ('BodyWeightSet' in sets)


def test_invalid_sequences_fail_closed(tmp_path):
    _, packages, labels, _ = inputs(tmp_path)
    bundle = combine_weeks(packages, labels)
    bundle['workouts'][1]['prescriptionOrdinal'] = 3
    with pytest.raises(ValueError, match='matching sessions'):
        split_weeks(bundle)
    packages[1]['workouts'][0]['timesCompletedInAWeek'] = 2
    with pytest.raises(ValueError, match='one occurrence'):
        combine_weeks(packages, labels)
    packages[1]['workouts'][0]['timesCompletedInAWeek'] = 1
    packages[1]['exerciseDefinitions'] = [dict(id='another')]
    with pytest.raises(ValueError, match='library'):
        combine_weeks(packages, labels)
