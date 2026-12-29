"""Approval, compilation, retrieval and review of the same weekly prescriptions."""
import json
from pathlib import Path
from uuid import uuid4

import pytest

import workout_generator_mcp as server
from workout_generator_pkg import generation_pipeline as pipeline, planning_tools
from test_workout_generator_compiler_export import confirmed_recipe
from test_workout_generator_planning_tools import planning_case, capability_requirement_messages


def weekly_case(limit=720, max_sets=6, reference='LIBRARY_0'):
    equipment, requirements, stored, draft = planning_case()
    requirements['auditTargets'].update(maximumSessionSeconds=limit, trainingRotation=[dict(
        session='Day A', movement='horizontal push', quality='hypertrophy', exerciseReferences=[reference],
        minimumSets=5, maximumSets=max_sets, minimumReps=8, maximumReps=11)])
    requirements['weeklyProgression'] = [
        dict(label='Base'), dict(label='Build', changes=[dict(session='Day A', exerciseReference=reference,
            numWorkSets=6, minReps=9, maxReps=11)]), dict(label='Reset')]
    return equipment, requirements, stored, draft


@pytest.mark.parametrize('limit,sets,code', [(707, 6, 'session_time_exceeded'), (720, 5, 'training_rotation_mismatch')])
def test_later_week_can_veto_an_otherwise_valid_base(limit, sets, code):
    equipment, requirements, _, draft = weekly_case(limit, sets)
    stored = planning_tools.set_workout_requirements(requirements, [dict(role='user', content='Build then reset')], equipment)
    draft['requirementsId'] = stored['requirementsId']
    result = planning_tools.audit_workout_plan(draft, equipment, capability_requirement_messages(stored, equipment))
    assert not result['passed'] and 'preview' not in result
    assert [(error['week'], error['code']) for error in result['errors']] == [(2, code)]


def test_three_week_approval_to_native_export_and_mcp(tmp_path, monkeypatch):
    monkeypatch.setattr('test_workout_generator_planning_tools.planning_case', weekly_case)
    equipment, messages = confirmed_recipe(monkeypatch)
    assert 'Verified weekly prescriptions' in messages[-2]['content']
    session = str(uuid4())
    folder = tmp_path / session
    folder.mkdir()
    server._write(folder / 'inputs.json', [])
    monkeypatch.setattr(server, 'SESSIONS', tmp_path)
    result = pipeline.execute_workout_generation(None, messages, provided_equipment=equipment, script_dir=str(folder))
    assert result['success'], result.get('error')
    server._write(folder / 'status.json', dict(status='completed', filepath=result['filepath']))
    status = server.get_generation_status(session)
    assert status['weekly_labels'] == ['Base', 'Build', 'Reset']
    assert 'weekly_files' not in status
    path = Path(status['filepath'])
    assert not list(path.parent.glob('*.week-*.json'))
    bundle = json.loads(server.get_generated_workout(session, limit=32000)['json'])
    assert bundle == json.loads(path.read_text())
    days = bundle['workouts']
    assert [day['prescriptionOrdinal'] for day in days] == [1, 2, 3]
    assert len({day['recurringSessionId'] for day in days}) == 1
    assert len({day['workoutComponents'][0]['recurringExerciseId'] for day in days}) == 1
    receipt = json.loads(path.with_suffix('.audit.json').read_text())
    for i, (count, reps) in enumerate([(5, 8), (6, 9), (5, 8)], 1):
        data = json.loads(server.get_generated_workout(session, week=i)['json'])
        assert data['name'].endswith(status['weekly_labels'][i - 1])
        day, = data['workouts']
        assert day['nativeWeeklyProgression'] and day['recurringSessionId']
        exercise = day['workoutComponents'][0]
        assert exercise['progressionMode'] == 'DOUBLE_PROGRESSION'
        assert [s['reps'] for s in exercise['sets'] if s['type'] == 'BodyWeightSet'] == [reps] * count
        assert exercise['loadHistoryPolicy'] == 'LAST_WORKING_LOAD'
        audit = receipt['weeklyAudits'][i - 1]
        assert not audit['errors'] and audit['trainingRotation'][0]['qualifyingSets'] == count
        assert audit['workouts'][0]['durationEstimate']['seconds'] <= 720
    requirements = weekly_case()[1]
    rx = server._completed_prescription(session, requirements['auditTargets'], reuse_block=requirements)
    with pytest.raises(ValueError, match='conflicts'):
        server._completed_prescription(session, weekly_case(limit=707)[1]['auditTargets'])
    assert rx['frequency'] == 1
    assert [week['weekly_strength_sets'] for week in rx['weekly_prescriptions']] == [5, 6, 5]
    with pytest.raises(ValueError, match='weekly progression'):
        server._completed_prescription(session, reuse_block={})
    with pytest.raises(ValueError, match='Choose a week'):
        server.get_generated_workout(session, week=4)
    path.write_text(path.read_text() + ' ')
    with pytest.raises(ValueError, match='changed after export'):
        server.get_generation_status(session)


def test_changed_later_prescription_invalidates_review_before_export(tmp_path, monkeypatch):
    monkeypatch.setattr('test_workout_generator_planning_tools.planning_case', weekly_case)
    equipment, messages = confirmed_recipe(monkeypatch)
    candidate = json.loads(messages[-3]['content'])
    candidate['weeklyPlans'][1]['planIndex']['exercises'][0]['numWorkSets'] = 5
    messages[-3]['content'] = json.dumps(candidate)
    outcome = pipeline.execute_workout_generation(None, messages, provided_equipment=equipment, script_dir=str(tmp_path))
    assert not outcome['success'] and 'review' in outcome['error'].lower()
    assert not list(tmp_path.rglob('*.weeks.json'))


def test_recovery_pause_cannot_be_overridden_by_draft_intake():
    from workout_generator_pkg.block_policy import current

    equipment, requirements, _, _ = weekly_case()
    token = current.set(dict(weeklyProgressionPaused='Recovery'))
    try:
        with pytest.raises(planning_tools.PlanningInputError, match='paused'):
            planning_tools.set_workout_requirements(requirements, [dict(role='user', content='Recover')], equipment)
    finally:
        current.reset(token)


def test_repeated_session_is_rejected_before_review():
    equipment, requirements, _, draft = weekly_case()
    draft['workouts'][0]['timesCompletedInAWeek'] = 2
    stored = planning_tools.set_workout_requirements(requirements, [dict(role='user', content='Repeat')], equipment)
    draft['requirementsId'] = stored['requirementsId']
    result = planning_tools.audit_workout_plan(draft, equipment, capability_requirement_messages(stored, equipment))
    assert not result['passed']
    assert 'weekly_session_frequency' in {error['code'] for error in result['errors']}


def test_exact_reps_inside_a_range_are_not_history_targets(tmp_path, monkeypatch):
    def exact_case():
        equipment, requirements, stored, draft = weekly_case()
        draft['workouts'][0]['exercises'][0]['workSetTemplate'] = dict(reps=9)
        return equipment, requirements, stored, draft

    monkeypatch.setattr('test_workout_generator_planning_tools.planning_case', exact_case)
    equipment, messages = confirmed_recipe(monkeypatch)
    result = pipeline.execute_workout_generation(None, messages, provided_equipment=equipment, script_dir=str(tmp_path))
    assert result['success'], result.get('error')
    for day in json.loads(Path(result['filepath']).read_text())['workouts']:
        exercise, = day['workoutComponents']
        for item in exercise['sets']:
            if item['type'] == 'BodyWeightSet':
                assert item['reps'] == 9 and item['shouldReapplyHistoryToSet'] is False
