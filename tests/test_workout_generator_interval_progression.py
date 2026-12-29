"""Approved interval prescriptions must survive the same audit and app export as strength."""
import json
from pathlib import Path

import pytest

from test_workout_generator_compiler_export import confirmed_recipe
from test_workout_generator_planning_tools import planning_case, capability_requirement_messages
from workout_generator_pkg import generation_pipeline, planning_tools
from workout_generator_pkg.weekly_progression import apply_week
from workout_generator_pkg.plan_contract import ContractValidationError


def interval_case(kind, base, changes, limit=1200):
    equipment, requirements, stored, draft = planning_case()
    equipment['exerciseDefinitions'][0]['id'] = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'
    equipment['exerciseDefinitions'].append(dict(
        equipment['exerciseDefinitions'][0], id='bbbbbbbb-bbbb-4ccc-8ddd-eeeeeeeeeeee',
        name='Intervals', exerciseType=kind, bodyWeightPercentage=None, exerciseCategory=None,
        muscleGroups=['FRONT_QUADRICEPS'], secondaryMuscleGroups=[]))
    items = draft['workouts'][0]['exercises']
    items.append(dict(items[0], definition_id='LIBRARY_1', numWorkSets=2, minReps=None, maxReps=None,
                      restBetweenSetsSeconds=60))
    items[-1].update(base)
    if limit:
        requirements['auditTargets']['maximumSessionSeconds'] = limit
    unit = 'DistanceMeters' if 'targetDistanceMeters' in base else 'Calories' if 'targetCalories' in base else 'Seconds'
    requirements['auditTargets']['trainingRotation'] = [dict(session='Day A', movement='intervals',
        quality='endurance', exerciseReferences=['LIBRARY_1'], minimumSets=2, **{'minimum' + unit: 1})]
    requirements['weeklyProgression'] = [dict(label='Base'), dict(label='Build', changes=[
        dict(session='Day A', exerciseReference='LIBRARY_1', restBetweenSetsSeconds=30) | changes])]
    return equipment, requirements, stored, draft


@pytest.mark.parametrize('kind,base,changes,limit', [
    ('RUNNING', dict(durationSeconds=60), dict(durationSeconds=90), 1200),
    *[(kind, dict(durationSeconds=60, lowerBoundMaxHRPercent=55, upperBoundMaxHRPercent=65),
       dict(lowerBoundMaxHRPercent=50, upperBoundMaxHRPercent=60), 1200)
      for kind in ('RUNNING', 'COUNTUP', 'COUNTDOWN')],
    ('RUNNING', dict(targetDistanceMeters=400), dict(targetDistanceMeters=600), None),
    ('RUNNING', dict(targetDistanceMeters=1000, targetPaceSecondsPerKilometer=330,
                     lowerBoundMaxHRPercent=55, upperBoundMaxHRPercent=65),
     dict(targetPaceSecondsPerKilometer=315, lowerBoundMaxHRPercent=50, upperBoundMaxHRPercent=60), None),
    ('RUNNING', dict(targetDistanceMeters=400, targetPaceSecondsPerKilometer=330),
     dict(targetDistanceMeters=500, targetPaceSecondsPerKilometer=315), None),
    ('RUNNING', dict(durationSeconds=90, targetPaceSecondsPerKilometer=330),
     dict(targetPaceSecondsPerKilometer=315), 1200),
    ('COUNTUP', dict(durationSeconds=60, targetCalories=10), dict(targetCalories=12.5), 1200),
    ('COUNTUP', dict(targetCalories=10), dict(targetCalories=12), None),
    ('COUNTDOWN', dict(durationSeconds=90, targetDistanceMeters=300), dict(targetDistanceMeters=350.5), 1200),
])
def test_review_to_native_interval_block(tmp_path, monkeypatch, kind, base, changes, limit):
    cues = [dict(elapsedSeconds=15, text='Settle in'), dict(elapsedSeconds=45, text='Stay steady')]
    base = dict(base, timedCues=cues)
    monkeypatch.setattr('test_workout_generator_planning_tools.planning_case',
                        lambda: interval_case(kind, base, changes, limit))
    equipment, messages = confirmed_recipe(monkeypatch)
    assert '0:15 Settle in' in messages[-2]['content']
    if 'lowerBoundMaxHRPercent' in base:
        assert '55–65% HRR' in messages[-2]['content'] and '50–60% HRR' in messages[-2]['content']
    if 'targetPaceSecondsPerKilometer' in base:
        assert '5:30/km' in messages[-2]['content'] and '5:15/km' in messages[-2]['content']
    result = generation_pipeline.execute_workout_generation(None, messages, provided_equipment=equipment,
                                                            script_dir=str(tmp_path))
    assert result['success'], result.get('error')
    path = Path(result['filepath'])
    days = json.loads(path.read_text())['workouts']
    audits = json.loads(path.with_suffix('.audit.json').read_text())['weeklyAudits']
    assert len(days) == len(audits) == 2
    for i, (day, audit) in enumerate(zip(days, audits)):
        assert audit['trainingRotation'][0]['qualifyingSets'] == 2
        if limit:
            assert audit['workouts'][0]['durationEstimate']['seconds'] <= limit
        exercise = next(x for x in day['workoutComponents'] if x.get('exerciseType') == kind)
        assert exercise['timedCues'] == cues
        first, rest, second = exercise['sets']
        assert rest['timeInSeconds'] == (30 if i else 60)
        expected = (base | changes) if i else base
        for field in ('lowerBoundMaxHRPercent', 'upperBoundMaxHRPercent'):
            assert exercise.get(field) == expected.get(field)
            assert all(field not in row for row in (first, rest, second))
        if kind == 'RUNNING':
            rx = exercise['runningPrescription']
            assert rx['targetType'] == ('TIME' if 'durationSeconds' in base else 'DISTANCE')
            assert rx['targetValue'] == next(iter(expected.values()))
            assert rx.get('targetPaceSecondsPerKilometer') == expected.get('targetPaceSecondsPerKilometer')
            assert all('targetPaceSecondsPerKilometer' not in row for row in (exercise, first, second))
        else:
            for work in (first, second):
                assert work['timeInMillis'] == expected.get('durationSeconds', 0) * 1000
                for field in ('targetCalories', 'targetDistanceMeters'):
                    assert work.get(field) == expected.get(field)


@pytest.mark.parametrize('kind,base,changes,code', [
    ('RUNNING', dict(targetDistanceMeters=400), dict(targetDistanceMeters=800), 'session_time_unknown'),
    ('RUNNING', dict(targetDistanceMeters=400, targetPaceSecondsPerKilometer=300),
     dict(targetDistanceMeters=800), 'session_time_unknown'),
    ('RUNNING', dict(durationSeconds=90, timedCues=[dict(elapsedSeconds=60, text='Hold steady')]),
     dict(durationSeconds=60), 'invalid_weekly_prescription'),
    ('COUNTUP', dict(durationSeconds=60), dict(durationSeconds=600), 'session_time_exceeded'),
])
def test_interval_time_ceiling(kind, base, changes, code):
    equipment, requirements, _, draft = interval_case(kind, base, changes)
    stored = planning_tools.set_workout_requirements(requirements, [dict(role='user', content='Intervals')], equipment)
    draft['requirementsId'] = stored['requirementsId']
    result = planning_tools.audit_workout_plan(draft, equipment, capability_requirement_messages(stored, equipment))
    assert not result['passed'] and code in {e['code'] for e in result['errors']}, result['errors']


@pytest.mark.parametrize('changes', [dict(targetCalories=5), dict(durationSeconds=45), dict(targetPaceSecondsPerKilometer=310),
                                     dict(targetDistanceMeters=-1), dict(restBetweenSetsSeconds=-1)])
def test_cannot_invent_a_goal_or_convert_units(changes):
    equipment, requirements, _, draft = interval_case('RUNNING', dict(targetDistanceMeters=400), changes)
    with pytest.raises(ContractValidationError):
        apply_week(draft, requirements['weeklyProgression'][1], equipment)


@pytest.mark.parametrize('fields', [dict(numWorkSets=1), dict(superset='pair')])
def test_interval_recovery_requires_straight_repeats(fields):
    equipment, requirements, _, draft = interval_case('COUNTUP', dict(durationSeconds=45), {})
    draft['workouts'][0]['exercises'][1].update(fields)
    with pytest.raises(ContractValidationError, match='straight intervals'):
        apply_week(draft, requirements['weeklyProgression'][1], equipment)


@pytest.mark.parametrize('kind,base,code', [
    ('RUNNING', dict(targetPaceSecondsPerKilometer=330), 'running_requires_target'),
    ('RUNNING', dict(durationSeconds=60, targetDistanceMeters=200, targetPaceSecondsPerKilometer=330),
     'running_requires_target'),
    ('COUNTUP', dict(durationSeconds=60, targetPaceSecondsPerKilometer=330), 'invalid_running_pace'),
])
def test_pace_is_run_only_guidance_and_not_a_stop_target(kind, base, code):
    equipment, requirements, _, draft = interval_case(kind, base, {})
    stored = planning_tools.set_workout_requirements(requirements, [dict(role='user', content='Intervals')], equipment)
    draft['requirementsId'] = stored['requirementsId']
    with pytest.raises(planning_tools.PlanningInputError) as error:
        planning_tools.audit_workout_plan(draft, equipment, capability_requirement_messages(stored, equipment))
    assert error.value.code == code


@pytest.mark.parametrize('pace', [0, -100, float('nan'), float('inf'), True, '5:30'])
def test_invalid_pace_cannot_materialize_or_progress(pace):
    from workout_generator_pkg.interval_targets import running_target
    with pytest.raises(ValueError, match='pace'):
        running_target(dict(durationSeconds=300, targetPaceSecondsPerKilometer=pace))
    equipment, requirements, _, draft = interval_case(
        'RUNNING', dict(durationSeconds=60, targetPaceSecondsPerKilometer=330),
        dict(targetPaceSecondsPerKilometer=pace))
    with pytest.raises(ContractValidationError):
        apply_week(draft, requirements['weeklyProgression'][1], equipment)


def test_native_paced_running_target_cannot_change_during_export():
    from test_workout_generator_deterministic_materialization import _plan_entry
    from workout_generator_pkg.domain_ops import _materialize_exercise_definition
    from workout_generator_pkg.plan_contract import validate_single_exercise_definition_contract
    from workout_generator_pkg.periodization import _exercise_summary

    entry = _plan_entry('RUNNING', targetDistanceMeters=800, targetPaceSecondsPerKilometer=327.5)
    native = _materialize_exercise_definition(entry)
    assert _exercise_summary(native)['target_pace_seconds_per_kilometer'] == 327.5
    validate_single_exercise_definition_contract(entry, native)
    native['runningPrescription'].pop('targetPaceSecondsPerKilometer')
    with pytest.raises(ContractValidationError, match='approved running goal and pace'):
        validate_single_exercise_definition_contract(entry, native)


@pytest.mark.parametrize('lo,hi', [(None, 60), (60, None), (70, 60), (60, 60), (-1, 60), (60, 101),
                                    (True, 60), (50, float('nan')), (50, float('inf'))])
def test_invalid_heart_rate_ranges_fail_on_direct_and_weekly_paths(lo, hi):
    from workout_generator_pkg.interval_targets import heart_rate_target
    bounds = dict(lowerBoundMaxHRPercent=lo, upperBoundMaxHRPercent=hi)
    with pytest.raises(ValueError):
        heart_rate_target(dict(exerciseType='RUNNING', **bounds))
    equipment, requirements, _, draft = interval_case('RUNNING',
        dict(durationSeconds=60, lowerBoundMaxHRPercent=55, upperBoundMaxHRPercent=65), bounds)
    with pytest.raises(ContractValidationError):
        apply_week(draft, requirements['weeklyProgression'][1], equipment)


def test_hrr_guidance_preserved_alongside_pace_and_distance():
    from test_workout_generator_deterministic_materialization import _plan_entry
    from workout_generator_pkg.domain_ops import _materialize_exercise_definition
    from workout_generator_pkg.plan_contract import validate_single_exercise_definition_contract
    from workout_generator_pkg.periodization import _exercise_summary
    bounds = dict(lowerBoundMaxHRPercent=55, upperBoundMaxHRPercent=65)
    entry = _plan_entry('RUNNING', targetDistanceMeters=800, targetPaceSecondsPerKilometer=327, **bounds)
    native = _materialize_exercise_definition(entry)
    assert _exercise_summary(native)['heart_rate_reserve_percent'] == [55, 65]
    validate_single_exercise_definition_contract(entry, native)
    native['upperBoundMaxHRPercent'] = 70
    with pytest.raises(ContractValidationError, match='heart-rate reserve'):
        validate_single_exercise_definition_contract(entry, native)
    with pytest.raises(ValueError, match='running or timed'):
        _materialize_exercise_definition(_plan_entry('WEIGHT', **bounds))


@pytest.mark.parametrize('kind', ['RUNNING', 'COUNTUP', 'COUNTDOWN'])
def test_single_timer_survives_review_and_weekly_export(tmp_path, monkeypatch, kind):
    def continuous_case():
        equipment, requirements, stored, draft = interval_case(
            kind, dict(durationSeconds=300), dict(durationSeconds=330), 1800)
        timer = draft['workouts'][0]['exercises'][-1]
        timer.update(numWorkSets=1, restBetweenSetsSeconds=0)
        requirements['auditTargets']['trainingRotation'][0]['minimumSets'] = 1
        del requirements['weeklyProgression'][1]['changes'][0]['restBetweenSetsSeconds']
        return equipment, requirements, stored, draft

    monkeypatch.setattr('test_workout_generator_planning_tools.planning_case', continuous_case)
    equipment, messages = confirmed_recipe(monkeypatch)
    result = generation_pipeline.execute_workout_generation(
        None, messages, provided_equipment=equipment, script_dir=str(tmp_path))
    assert result['success'], result.get('error')
    days = json.loads(Path(result['filepath']).read_text())['workouts']
    assert len(days) == 2
    for day, seconds in zip(days, (300, 330)):
        timer = next(e for e in day['workoutComponents'] if e.get('exerciseType') == kind)
        assert len(timer['sets']) == 1
        if kind == 'RUNNING':
            assert timer['runningPrescription']['targetValue'] == seconds
        else:
            assert timer['sets'][0]['timeInMillis'] == seconds * 1000


@pytest.mark.parametrize('kind,times,text', [
    ('RUNNING', [60], 'Too late'), ('COUNTDOWN', [-1], 'Negative'),
    ('COUNTUP', [5, 5], 'Duplicate'), ('RUNNING', [20, 10], 'Reversed'),
    ('COUNTUP', [False], 'Boolean'), ('COUNTDOWN', [10], '   '), ('WEIGHT', [1], 'Rep'),
])
def test_invalid_elapsed_cues_rejected(kind, times, text):
    from workout_generator_pkg.interval_targets import timed_cues
    with pytest.raises(ValueError):
        timed_cues(dict(exerciseType=kind, durationSeconds=60,
                        timedCues=[dict(elapsedSeconds=t, text=text) for t in times]))


def test_repeated_cues_respect_shortest_indexed_timer():
    from workout_generator_pkg.interval_targets import timed_cues
    with pytest.raises(ValueError, match='before the end'):
        timed_cues(dict(exerciseType='COUNTDOWN', timedCues=[dict(elapsedSeconds=45, text='Hold steady')],
                        timedSetPrescriptions=[dict(timeInMillis=60000), dict(timeInMillis=30000)]))
