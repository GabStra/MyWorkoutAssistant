"""One authoritative calendar from intake through review, native weeks and reuse."""
import json
from pathlib import Path
from uuid import uuid4

import pytest

import workout_generator_mcp as server
from test_workout_generator_compiler_export import confirmed_recipe
from test_workout_generator_planning_tools import capability_requirement_messages
from test_workout_generator_weekly_pipeline import weekly_case
from workout_generator_pkg import planning_tools, generation_pipeline, periodization
from workout_generator_pkg.block_policy import current
from workout_generator_pkg.programming_guidelines import complete_training_schedule, audit_training_schedule


def calendar_case():
    reference = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'
    equipment, requirements, stored, draft = weekly_case(reference=reference)
    equipment['exerciseDefinitions'][0]['id'] = reference
    requirements['concurrentSchedule'] = dict(
        sessions=[dict(session='Day A', intensity='hard', demands=['chest'], weekdays=[1, 3])],
        externalSessions=[dict(activity='Climbing', intensity='hard', demands=['chest'], weekday=7)],
        minimumRecoveryDays=1)
    return equipment, requirements, stored, draft


def test_native_weeks_export_one_consistent_calendar(monkeypatch, tmp_path):
    monkeypatch.setattr('test_workout_generator_planning_tools.planning_case', calendar_case)
    equipment, messages = confirmed_recipe(monkeypatch)
    assert 'Wednesday' in messages[-2]['content'] and 'Climbing (external)' in messages[-2]['content']
    session = str(uuid4())
    folder = tmp_path / session
    folder.mkdir()
    monkeypatch.setattr(server, 'SESSIONS', tmp_path)
    server._write(folder / 'inputs.json', [])
    result = generation_pipeline.execute_workout_generation(None, messages, provided_equipment=equipment,
                                                            script_dir=str(folder))
    assert result['success'], result.get('error')
    path = Path(result['filepath'])
    days = json.loads(path.read_text())['workouts']
    assert len(days) == 3 and all(day['description'].endswith(' Schedule: Wednesday.') for day in days)
    receipts = json.loads(path.with_suffix('.audit.json').read_text())['weeklyAudits']
    for receipt in receipts:
        assert receipt['concurrentSchedule']['isoWeekdays'] == {'Day A': 3}
        assert receipt['workouts'][0]['durationEstimate']['seconds'] <= 720
    server._write(folder / 'status.json', dict(status='completed', filepath=str(path)))
    policy = calendar_case()[1]
    rx = server._completed_prescription(session, reuse_block=policy)
    assert rx['frequency'] == 1 and rx['approvedSchedule']['isoWeekdays'] == {'Day A': 3}
    # Reuse a verified Wednesday on a more flexible calendar whose default would be Monday.
    flexible = dict(policy['concurrentSchedule'], externalSessions=[])
    spec = periodization.PlanSpec(goals=['strength'], start_date='2030-01-07', weeks=3, sessions_per_week=1,
        concurrent_schedule=flexible, phases=[dict(weeks=3, focus='Strength',
            weekly_progression=policy['weeklyProgression'])])
    created = server.create_training_plan(spec)
    assert created['next_block']['schedulePreview']['isoWeekdays'] == {'Day A': 1}
    view = server.use_existing_block(created['plan_id'], created['revision'], session)
    assert view['prescription']['approvedSchedule']['isoWeekdays'] == {'Day A': 3}
    policy['concurrentSchedule']['externalSessions'][0]['weekday'] = 3
    with pytest.raises(ValueError, match='weekday'):
        server._completed_prescription(session, reuse_block=policy)


def test_fixed_day_conflict_preserves_draft_and_blocks_approval():
    equipment, requirements, _, draft = calendar_case()
    draft['workouts'][0]['trainingDays'] = [0]
    stored = planning_tools.set_workout_requirements(requirements, [dict(role='user', content='Schedule')], equipment)
    draft['requirementsId'] = stored['requirementsId']
    audit = planning_tools.audit_workout_plan(draft, equipment, capability_requirement_messages(stored, equipment))
    assert not audit['passed'] and 'preview' not in audit
    assert 'concurrent_schedule_conflict' in {e['code'] for e in audit['errors']}
    assert audit['submittedDraft']['workouts'][0]['trainingDays'] == [0]


def test_approved_schedule_and_fixed_workouts_constrain_placement():
    fixed = [dict(name='Press', timesCompletedInAWeek=1, trainingDays=[0])]
    sessions = [dict(name='Run', timesCompletedInAWeek=1), dict(name='Lift', timesCompletedInAWeek=1)]
    policy = dict(sessionsPerWeek=3, trainingDays=[0, 2, 4], minimumRestDaysBetweenSessions=1,
                  concurrentSchedule=dict(sessions=[
                      dict(session='Press', intensity='hard', demands=['chest']),
                      dict(session='Run', intensity='hard', demands=['legs']),
                      dict(session='Lift', intensity='moderate', demands=['legs'])],
                      externalSessions=[dict(activity='Race', weekday=2, intensity='hard', demands=['legs'])],
                      minimumRecoveryDays=1))
    solved = complete_training_schedule(sessions, policy, fixed)
    assert [s['trainingDays'] for s in solved] == [[4], [2]]
    assert 'trainingDays' not in sessions[0]
    report = dict(issues=[], errors=[])
    audit_training_schedule(fixed + solved, policy, report)
    assert not report['errors'] and report['concurrentSchedule']['isoWeekdays']['Run'] == 5


def test_rolling_schedule_is_seeded_and_cannot_be_replaced():
    equipment, requirements, _, _ = calendar_case()
    policy = requirements.pop('concurrentSchedule')
    external = policy.pop('externalSessions')
    spec = periodization.PlanSpec(goals=['Concurrent training'], start_date='2030-01-07', weeks=3,
        sessions_per_week=1, concurrent_schedule=policy, external_sessions=external)
    plan = dict(spec=spec.model_dump(mode='json'), roadmap=periodization.roadmap(spec), blocks=[])
    block = periodization.next_block(plan)
    messages = [dict(role='user', content=periodization.generation_request(plan))]
    requirements.pop('sessionsPerWeek')
    stored = planning_tools.set_workout_requirements(requirements, messages, equipment)
    assert stored['requirements']['sessionsPerWeek'] == 1
    assert stored['requirements']['concurrentSchedule'] == block['concurrentSchedule']
    token = current.set(block)
    try:
        requirements['concurrentSchedule'] = dict(policy, minimumRecoveryDays=0)
        with pytest.raises(planning_tools.PlanningInputError, match='Calendar differs'):
            planning_tools.set_workout_requirements(requirements, [dict(role='user', content='Schedule')], equipment)
    finally:
        current.reset(token)


def test_joint_solver_checks_calendar_on_week_not_individual_recipe():
    from test_workout_generator_joint_prescriptions import prescription_case
    from workout_generator_pkg.joint_planning import solve_prescribed_week

    equipment, requirements, sessions = prescription_case()
    requirements['concurrentSchedule'] = dict(sessions=[
        dict(session=day['name'], intensity='moderate', weekdays=[day['trainingDays'][0] + 1])
        for day in sessions])
    result = solve_prescribed_week(sessions, requirements, equipment)
    assert result['feasible'], result.get('rejectedOptions')
    sessions[0]['trainingDays'] = [1]
    result = solve_prescribed_week(sessions, requirements, equipment)
    assert not result['feasible'] and result['status'] == 'invalid_schedule'
