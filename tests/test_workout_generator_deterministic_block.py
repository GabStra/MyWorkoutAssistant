import copy
import json
from pathlib import Path

import pytest

from test_workout_generator_concurrent_pipeline import calendar_case
from test_workout_generator_planning_tools import capability_requirement_messages
from test_workout_generator_single_review import request_data, response_for
from workout_generator_pkg import generation_pipeline, plan_review, planning_tools
from workout_generator_pkg.block_policy import current
from workout_generator_pkg.deterministic_block import generate_block, review_block_template
from workout_generator_pkg.generation_audit import selected_definition_ids_by_workout
from workout_generator_pkg.schedule_binding import session_dates


def setup_block():
    equipment, requirements, _, _ = calendar_case()
    stored = planning_tools.set_workout_requirements(requirements, [dict(role='user', content='Schedule')], equipment)
    messages = capability_requirement_messages(stored, equipment)
    template = dict(name='Training', roles={'press': dict(kind='strength', candidates=[
        dict(definitionId=equipment['exerciseDefinitions'][0]['id'], cue='Keep torso steady')])},
        sessions=[dict(name='Day A', description='Push', slots=[
            dict(role='press', kind='strength', sets=5, quality='hypertrophy', reps=[8, 10])])])
    return template, messages, equipment, requirements


def test_native_dated_block_to_package(tmp_path, monkeypatch):
    template, messages, equipment, requirements = setup_block()
    token = current.set(dict(start='2030-01-03', end='2030-01-23',
        concurrentSchedule=requirements['concurrentSchedule'], weeklyProgression=requirements['weeklyProgression']))
    try:
        original = copy.deepcopy((template, messages, equipment))
        result, _ = generate_block(template, messages, equipment)
        again, _ = generate_block(template, messages, equipment)
        assert original == (template, messages, equipment)
        assert result == again
        assert '2030-01-23' in result['preview']
        def respond(client, request, **options):
            return json.dumps(response_for(request_data(request), options['output_schema'])), None, None
        monkeypatch.setattr(plan_review, '_review_call', respond)
        context = review_block_template(template, messages, equipment, None, None)
        assert not generation_pipeline.execute_workout_generation(None, context, provided_equipment=equipment,
            script_dir=str(tmp_path))['success']
        context.append(dict(role='user', content='CONFIRM GENERATE'))
        exported = generation_pipeline.execute_workout_generation(None, context, provided_equipment=equipment,
            script_dir=str(tmp_path))
        assert exported['success'], exported
        days = json.loads(Path(exported['filepath']).read_text())['workouts']
        assert [d['scheduledDates'] for d in days] == [['2030-01-09'], ['2030-01-16'], ['2030-01-23']]
        assert len({d['recurringSessionId'] for d in days}) == 1
        assert all(d['nativeWeeklyProgression'] for d in days)
        exercises = [d['workoutComponents'][0] for d in days]
        assert all(e['progressionMode'] == 'DOUBLE_PROGRESSION' for e in exercises)
        assert [len([s for s in e['sets'] if s['type'] == 'BodyWeightSet']) for e in exercises] == [5, 6, 5]
    finally:
        current.reset(token)


def test_wrong_role_unknown_definition_and_unapproved_inputs_fail_closed():
    spec, messages, equipment, _ = setup_block()
    with pytest.raises(ValueError, match='approval'):
        generate_block(spec, [], equipment)
    spec['roles']['press']['kind'] = 'timer'
    with pytest.raises(ValueError, match='incompatible role'):
        generate_block(spec, messages, equipment)
    spec['roles']['press']['kind'] = 'strength'
    spec['roles']['press']['candidates'][0]['definitionId'] = 'absent'
    with pytest.raises(ValueError, match='No eligible'):
        generate_block(spec, messages, equipment)


def test_one_session_can_shrink_only_within_declared_bounds():
    spec, messages, equipment, _ = setup_block()
    slot = spec['sessions'][0]['slots'][0]
    slot['sets'] = 7
    with pytest.raises(ValueError, match='No valid block'):
        generate_block(spec, messages, equipment)
    slot['minimumSets'] = 5
    result, _ = generate_block(spec, messages, equipment)
    assert result['planIndex']['exercises'][0]['numWorkSets'] == 6


def test_session_dates_clip_partial_weeks_and_keep_iso_weekdays():
    assert session_dates(('2027-01-07', '2027-01-27'), 1) == ['2027-01-11', '2027-01-18', '2027-01-25']
    assert session_dates(('2027-01-07', '2027-01-14'), 5, 1) == []


def test_aerobic_membership_excludes_only_injected_warmup_and_rest():
    types = ['RunningSet', 'TimedDurationSet', 'EnduranceSet', 'TimedDurationSet', 'RestSet']
    day = dict(id='w', workoutComponents=[dict(type='Exercise', id=str(i), exerciseDefinitionId='d'+str(i),
        sets=[dict(type=kind)]) for i, kind in enumerate(types)])
    assert selected_definition_ids_by_workout({'workouts': [day]}, {}, {'w': {'exerciseId': '3'}}) == [
        {'d0', 'd1', 'd2'}]


def test_same_day_run_and_gym_keep_different_timers_and_reject_wrong_weekday():
    from test_workout_generator_interval_progression import interval_case
    from workout_generator_pkg.schedule_binding import bind_session_dates
    equipment, _, _, _ = interval_case('RUNNING', dict(durationSeconds=600), {})
    press, run = equipment['exerciseDefinitions']
    bike = dict(run, name='Bike', exerciseType='COUNTDOWN', id='cccccccc-bbbb-4ccc-8ddd-eeeeeeeeeeee')
    equipment['exerciseDefinitions'].append(bike)
    schedule = dict(allowSameDay=True, sessions=[
        dict(session=name, weekdays=[1], intensity='easy') for name in ['Early', 'Late']])
    requirements = dict(sessionsPerWeek=2, concurrentSchedule=schedule, auditTargets=dict(maximumSessionSeconds=1200))
    stored = planning_tools.set_workout_requirements(requirements, [dict(role='user', content='Schedule')], equipment)
    context = capability_requirement_messages(stored, equipment)
    roles = {label: dict(kind=label, candidates=[dict(definitionId=item['id'], cue='Control the effort')])
             for label, item in [('strength', press), ('run', run), ('timer', bike)]}
    def timed(kind, seconds):
        return dict(role=kind, kind=kind, durationSeconds=seconds, acceptance='Keep talking easily.',
                    termination='Slow if breathing hard.',
                    timedCues=[dict(elapsedSeconds=seconds // 2, text='Check effort')])
    template = dict(name='Mixed', roles=roles, sessions=[
        dict(name='Early', description='Endurance', slots=[dict(timed('run', 900), hrr=[50, 60])]),
        dict(name='Late', description='Gym', slots=[timed('timer', 300),
            dict(role='strength', kind='strength', quality='mixed', sets=2)])])
    token = current.set(dict(start='2027-01-07', end='2027-01-27'))
    try:
        result, _ = generate_block(template, context, equipment)
        days = result['planIndex']['workouts']
        assert days[0]['scheduledDates'] == days[1]['scheduledDates'] == ['2027-01-11', '2027-01-18', '2027-01-25']
        run, bike, press = result['planIndex']['exercises']
        assert [x['timedCues'][0]['elapsedSeconds'] for x in (run, bike)] == [450, 150]
        assert '7:30 Check effort' in result['preview'] and '2:30 Check effort' in result['preview']
        assert run['runningPrescription']['targetValue'] == 900
        assert run['upperBoundMaxHRPercent'] == 60 and run['numWorkSets'] == bike['numWorkSets'] == 1
        assert bike['timeInMillis'] == 300000 and 'RIR' not in bike['notes']
        assert press['minReps'] == 6 and press['maxReps'] == 10
        with pytest.raises(ValueError, match='Scheduled dates changed'):
            bind_session_dates(days, result['audit']['concurrentSchedule'], ('2027-01-14', '2027-02-03'), verify=True)
    finally:
        current.reset(token)
