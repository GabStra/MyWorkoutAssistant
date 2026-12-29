import pytest

from test_workout_generator_deterministic_materialization import _plan_entry
from workout_generator_pkg.domain_ops import _materialize_exercise_definition
from workout_generator_pkg.generation_audit import plan_audit_package
from workout_generator_pkg.session_duration import estimate_session


def _session(*components, **kwargs):
    return estimate_session({'workoutComponents': components}, **kwargs)


def test_preview_matches_emitted_with_ramp_calibration_paired_sets_and_transitions():
    entries = [
        _plan_entry('WEIGHT', generateWarmUpSets=True, intraSetRestInSeconds=8, repDurationSeconds=4),
        _plan_entry('COUNTDOWN', id='EXERCISE_1', timedSetPrescriptions=[
            dict(timeInMillis=n, autoStart=False, autoStop=True) for n in (15000, 20500)]),
    ]
    plan = dict(exercises=entries, workouts=[dict(id='WORKOUT_0', name='Session',
        exerciseIds=[item['id'] for item in entries], restToNextSeconds=[30, 0])])
    preview = estimate_session(plan_audit_package(plan)['workouts'][0])
    a, b = map(_materialize_exercise_definition, entries)
    emitted = _session(a, dict(type='Rest', timeInSeconds=30), b, rep_durations={'EXERCISE_0': 4})
    assert preview == emitted
    work = 2 * 12 * 4 + 20
    assert emitted['breakdown'] == dict(workSeconds=2 * work + 36, recoverySeconds=136,
        setupSeconds=20, calibrationSeconds=work + 8, warmupSeconds=120,
        timedBlockSeconds=0, transitionSeconds=30)
    assert emitted['seconds'] == emitted['minimumSeconds'] + 50


def test_history_and_explicit_reps_per_side_use_distinct_timing_bases():
    exercise = _materialize_exercise_definition(_plan_entry('WEIGHT', generateWarmUpSets=True,
        requiresLoadCalibration=False, numWorkSets=1))
    exercise['requiresLoadCalibration'] = False
    evidence = {exercise['id']: dict(secondsPerSet=75, reps=12, rampSeconds=85)}
    assert _session(exercise, timing_evidence=evidence)['seconds'] == 75 + 85
    exercise['repCountingMode'] = 'PER_SIDE'
    assert _session(exercise, timing_evidence=evidence)['seconds'] == 2 * 3 * 12 + 10 + 85


def test_rest_rounds_replace_straight_rests_and_skip_final_recovery():
    a, b = [_materialize_exercise_definition(_plan_entry('COUNTDOWN', id=f'EXERCISE_{i}',
            durationSeconds=15, intraSetRestInSeconds=5)) for i in range(2)]
    group = dict(type='Superset', exercises=[a, b], restSecondsByExercise={a['id']: 10, b['id']: 20})
    result = _session(group)
    assert result['breakdown']['workSeconds'] == 4 * (2 * 15)
    assert result['breakdown']['recoverySeconds'] == 4 * 5 + 2 * 10 + 20
    assert _session(dict(group, roundDurationSeconds=120))['seconds'] == 240
    assert _session(dict(group, roundDurationSeconds=60, cadenceMode='MEMBER'))['seconds'] == 240


@pytest.mark.parametrize('entry', [
    _plan_entry('RUNNING', targetDistanceMeters=800),
    _plan_entry('WEIGHT', targetDistanceMeters=100, targetWeight=25),
    _plan_entry('COUNTUP', durationSeconds=0),
])
def test_unbounded_work_requires_a_time_limit(entry):
    exercise = _materialize_exercise_definition(entry)
    result = _session(exercise)
    assert result['seconds'] is None and result['reasons']
    timed = _materialize_exercise_definition(_plan_entry('COUNTDOWN', id='EXERCISE_1', durationSeconds=30))
    bounded = _session(dict(type='Superset', exercises=[exercise, timed], timeCapSeconds=600))
    assert bounded['breakdown']['timedBlockSeconds'] == 600
    assert not bounded['reasons']


def test_time_running_target_is_seconds_and_general_warmup_counted_once():
    run = _materialize_exercise_definition(_plan_entry('RUNNING', runningPrescription={
        'environment': 'OUTDOOR', 'targetType': 'TIME', 'targetValue': 300}))
    warmup = _materialize_exercise_definition(_plan_entry('COUNTDOWN', id='EXERCISE_1',
        nameOverride='Warm-up', numWorkSets=1, durationSeconds=60))
    result = _session(warmup, run, dict(type='Rest', timeInSeconds=90, enabled=False))
    assert result['seconds'] == 60 + 2 * 300 + 60
    assert result['breakdown']['warmupSeconds'] == 60
