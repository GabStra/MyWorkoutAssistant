"""Approved calendar, real backup-shaped performance, reviewed changes and native export."""
from copy import deepcopy
from datetime import date, timedelta
import json
from pathlib import Path
from uuid import uuid4

import pytest

import workout_generator_mcp as server
from workout_generator_pkg import generation_pipeline, periodization as rolling, planning_tools
from workout_generator_pkg.block_policy import current
from test_workout_generator_compiler_export import confirmed_recipe
from test_workout_generator_weekly_pipeline import weekly_case
from test_workout_generator_planning_tools import capability_requirement_messages

REF = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'
RULE = dict(session='Day A', exerciseReference=REF, metric='numWorkSets', initial=5, minimum=4, maximum=6, step=1)


def spec(**changes):
    return rolling.PlanSpec.model_validate(dict(goals=['General strength'], start_date='2030-01-07', weeks=6,
        block_weeks=2, sessions_per_week=1, maximum_session_seconds=720, adaptive_progression=[RULE],
        concurrent_schedule=dict(sessions=[dict(session='Day A', intensity='moderate', weekdays=[1])]),
        training_rotation=[dict(session='Day A', movement='horizontal push', quality='hypertrophy',
            exerciseReferences=[REF], minimumSets=4, maximumSets=6, minimumReps=8, maximumReps=11)]) | changes)


def source():
    equipment, requirements, stored, draft = weekly_case(reference=REF)
    equipment['exerciseDefinitions'][0]['id'] = REF
    requirements.pop('weeklyProgression')
    requirements['auditTargets'].pop('trainingRotation')
    for field in ('weeklyEffectiveSets', 'perSessionEffectiveSets'):
        requirements['auditTargets'][field]['chest']['minimum'] = 4
    return equipment, requirements, stored, draft


def generate(monkeypatch, root, block):
    monkeypatch.setattr('test_workout_generator_planning_tools.planning_case', source)
    session = str(uuid4())
    folder = root / session
    folder.mkdir()
    server._write(folder / 'inputs.json', [])
    token = current.set(block)
    try:
        equipment, messages = confirmed_recipe(monkeypatch)
        assert 'Adaptive starting targets' in messages[-2]['content']
        result = generation_pipeline.execute_workout_generation(None, messages, provided_equipment=equipment,
                                                                script_dir=str(folder))
        assert result['success'], result.get('error')
    finally:
        current.reset(token)
    server._write(folder / 'status.json', dict(status='completed', filepath=result['filepath'],
                                              week_count=len(block['weeklyProgression'])))
    return session, json.loads(Path(result['filepath']).read_text())


def backup(bundle, start='2030-01-07'):
    data = dict(WorkoutStore=bundle, WorkoutHistories=[], SetHistories=[])
    for i, day in enumerate(bundle['workouts']):
        visit = str(uuid4())
        data['WorkoutHistories'].append(dict(id=visit, workoutId=day['id'], date=(date.fromisoformat(start) + timedelta(weeks=i)).isoformat(),
                                            endReason='COMPLETED', isDone=True))
        exercise, = day['workoutComponents']
        for order, work in enumerate(exercise['sets']):
            if work['type'] == 'BodyWeightSet':
                data['SetHistories'].append(dict(id=str(uuid4()), workoutHistoryId=visit,
                    exerciseId=exercise['id'], setId=work['id'], order=order,
                    setData=dict(type='BodyWeightSetData', actualReps=min(9 + i, 10), additionalWeight=0)))
    return data


def test_backup_review_approval_and_following_native_block(tmp_path, monkeypatch):
    monkeypatch.setattr(server, 'SESSIONS', tmp_path)
    created = server.create_training_plan(spec())
    pid = created['plan_id']
    session, package = generate(monkeypatch, tmp_path, created['next_block'])
    active = server.use_existing_block(pid, 1, session)
    assert active['prescription']['weekly_strength_sets'] == 5
    history = backup(package)
    feedback = rolling.Feedback(through='2030-01-20', fatigue='normal', performance='improving')
    proposal = server.review_training_progress(pid, 2, feedback, backup_json=history)
    evidence = proposal['block']['review']['evidence']
    assert evidence['adherence'] == 1
    assert [row['status'] for row in evidence['movement_evidence']] == ['met', 'met']
    assert not server.get_training_plan(pid)['blocks']
    assert proposal['next_block']['adaptation'][0]['action'] == 'increase'
    new = server.adapt_training_plan(pid, 2, proposal['review_id'])['next_block']
    assert new == proposal['next_block']
    next_session, bundle = generate(monkeypatch, tmp_path, new)
    for count, day in zip([5, 6], bundle['workouts'], strict=True):
        exercise, = day['workoutComponents']
        assert exercise['progressionMode'] == 'DOUBLE_PROGRESSION'
        assert (exercise['minReps'], exercise['maxReps']) == (8, 10)
        assert len([s for s in exercise['sets'] if s['type'] == 'BodyWeightSet']) == count
        assert day['description'].endswith(' Schedule: Monday.')
    wrong = deepcopy(new)
    wrong['adaptiveBase'][0]['numWorkSets'] = 4
    with pytest.raises(ValueError, match='adaptive target'):
        server._completed_prescription(next_session, reuse_block=wrong)


def test_recovery_reduces_the_base_and_missing_evidence_holds(tmp_path, monkeypatch):
    monkeypatch.setattr(server, 'SESSIONS', tmp_path)
    created = server.create_training_plan(spec())
    session, bundle = generate(monkeypatch, tmp_path, created['next_block'])
    pid = created['plan_id']
    server.use_existing_block(pid, 1, session)
    history = backup(bundle)
    history['SetHistories'][-1]['setData']['actualReps'] = 3
    feedback = rolling.Feedback(through='2030-01-20', fatigue='normal', performance='improving')
    review = server.review_training_progress(pid, 2, feedback, backup_json=history)
    assert review['next_block']['adaptation'][0]['action'] == 'hold'
    feedback.fatigue = 'high'
    recovery = server.review_training_progress(pid, 2, feedback, backup_json=history)['next_block']
    assert recovery['mode'] == 'recover' and recovery['adaptiveBase'][0]['numWorkSets'] == 4
    _, reduced = generate(monkeypatch, tmp_path, recovery)
    day, = reduced['workouts']
    assert sum(s['type'] == 'BodyWeightSet' for s in day['workoutComponents'][0]['sets']) == 4


def test_adaptation_cannot_override_a_later_time_budget_or_replace_fixed_weeks():
    with pytest.raises(ValueError, match='Choose adaptive'):
        spec(phases=[dict(weeks=6, focus='skill', weekly_progression=[dict(label=str(i)) for i in range(6)])])
    equipment, requirements, _, draft = source()
    requirements['auditTargets']['maximumSessionSeconds'] = 600
    requirements.update(adaptiveBase=[dict(session='Day A', exerciseReference=REF, numWorkSets=5)],
        weeklyProgression=[dict(label='Base'), dict(label='Build', changes=[
            dict(session='Day A', exerciseReference=REF, numWorkSets=6)])])
    from workout_generator_pkg.requirement_accounting import STRUCTURED_REQUIREMENTS_MARKER
    messages = [dict(role='user', content=STRUCTURED_REQUIREMENTS_MARKER + '\n' + json.dumps(requirements))]
    stored = planning_tools.set_workout_requirements({}, messages, equipment)
    draft['requirementsId'] = stored['requirementsId']
    audit = planning_tools.audit_workout_plan(draft, equipment, capability_requirement_messages(stored, equipment))
    assert [(e.get('week'), e['code']) for e in audit['errors']] == [(2, 'session_time_exceeded')]


def test_matched_performance_can_drive_an_increase_without_a_performance_rating():
    from test_workout_generator_adaptive_evidence import sample, record

    first, _, history = sample()
    second = dict(first, id='later', globalId='other')
    history['WorkoutStore']['workouts'].append(second)
    record(history, 'first', '2030-01-07', [8, 8])
    record(history, 'second', '2030-01-14', [9, 9], workout='later')
    rx = rolling.summarize_weeks([dict(workouts=[first]), dict(workouts=[second])], ['Week 1', 'Week 2'])
    settings = spec(training_rotation=None, adaptive_progression=[
        dict(RULE, exerciseReference='move', initial=2, minimum=2, maximum=3)])
    plan = dict(spec=settings.model_dump(mode='json'), roadmap=rolling.roadmap(settings), blocks=[])
    plan['active'] = rolling.next_block(plan)
    feedback = rolling.Feedback(through='2030-01-20', fatigue='normal')
    plan['blocks'].append(rolling.review_block(plan, rx, feedback, history))
    decision, = rolling.next_block(plan)['adaptation']
    assert (decision['action'], decision['after'], decision['effectiveWeek']) == ('increase', 3, 2)


def test_clarification_updates_cannot_rewrite_approved_block_fields():
    from test_workout_generator_planning_tools import requirement_messages

    equipment, _, stored, _ = source()
    settings = spec()
    block = rolling.next_block(dict(spec=settings.model_dump(mode='json'), roadmap=rolling.roadmap(settings), blocks=[]))
    messages = requirement_messages(stored)
    messages.append(dict(role='user', content='Keep the approved schedule and change only the rest duration.'))
    token = current.set(block)
    try:
        tool = planning_tools.workout_requirements_tool(equipment, messages)
        fields = tool['function']['parameters']['properties']['updates']['properties']
        assert {'weeklyProgression', 'concurrentSchedule', 'adaptiveBase'}.isdisjoint(fields)
        targets = fields['auditTargets']['properties']
        assert {'trainingRotation', 'maximumSessionSeconds'}.isdisjoint(targets)
        assert 'weeklyEffectiveSets' in targets and 'executionRules' in fields
    finally:
        current.reset(token)


def test_clarification_can_clear_an_optional_enum_without_changing_the_full_schema():
    from jsonschema import validate, ValidationError
    original = planning_tools._REQUIREMENTS['properties']['goalAggregation']
    patch = planning_tools._partial_requirement_schema(original)
    validate(None, patch)
    with pytest.raises(ValidationError):
        validate(None, original)
    with pytest.raises(ValidationError):
        validate('invented', patch)


def test_sparse_update_does_not_create_new_muscle_bounds_from_null_placeholders():
    bounds = planning_tools._REQUIREMENTS['properties']['auditTargets']['properties']['weeklyEffectiveSets']
    updates = {'triceps': dict(minimum=None, maximum=None, preferredMinimum=None, preferredMaximum=None)}
    existing = {'chest': dict(minimum=5, maximum=5)}
    assert planning_tools._merge_requirement_updates(existing, updates, bounds) == existing
    updates['triceps']['minimum'] = 0
    assert planning_tools._merge_requirement_updates(existing, updates, bounds)['triceps']['minimum'] == 0
    patch = dict(preferredMinimum=None, preferredMaximum=None)
    chest = bounds['properties']['chest']
    assert planning_tools._merge_requirement_updates(existing['chest'], patch, chest) == existing['chest']
    patch['preferredMinimum'] = 5
    assert planning_tools._merge_requirement_updates({}, patch, chest) == patch


def test_preference_update_uses_dynamic_coverage_schema_and_preserves_other_roles():
    from workout_generator_pkg import planning_tools
    base = dict(exerciseSelection=dict(preferredByCoverage={'push': ['Press'], 'pull': ['Row']}))
    patch = dict(exerciseSelection=dict(preferredByCoverage={'push': None, 'lateral_delt': ['Raise']}))
    merged = planning_tools._merge_requirement_updates(base, patch, planning_tools._REQUIREMENTS)
    assert merged['exerciseSelection']['preferredByCoverage'] == {'pull': ['Row'], 'lateral_delt': ['Raise']}
    assert base['exerciseSelection']['preferredByCoverage']['push'] == ['Press']


def test_scoped_update_can_clear_global_warmup_timer_and_definition_together():
    from jsonschema import validate
    from workout_generator_pkg import planning_tools
    existing = dict(generalWarmupSeconds=300, generalWarmupDefinitionId='timer')
    equipment = dict(equipments=[dict(type='CARDIO_MACHINE', id='bike')],
                     exerciseDefinitions=[dict(id='timer', name='Spin', exerciseType='COUNTDOWN', equipmentId='bike')])
    schema = planning_tools._requirement_update_tool(equipment, dict(requirements=existing))['function']['parameters']
    patch = dict(generalWarmupSeconds=None, generalWarmupDefinitionId=None)
    validate(dict(updates=patch), schema)
    assert planning_tools._merge_requirement_updates(existing, patch, planning_tools._REQUIREMENTS) == {}
