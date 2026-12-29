"""Plan slot attendance requires same-day, profile-specific completion evidence."""
from copy import deepcopy
from datetime import date

import pytest

import workout_generator_mcp as server
from workout_generator_pkg import periodization as rolling
from workout_generator_pkg.calendar_adherence import CalendarHistory
from workout_generator_pkg.roadmap_calendar import preview
from test_workout_generator_adaptive_pipeline import backup, generate, spec


def visit(visit_id, workout, day, reason='COMPLETED'):
    return dict(id=visit_id, date=day, workoutId=workout, endReason=reason, isDone=True)


def test_same_day_slots_use_actual_dates_and_only_unambiguous_versions():
    policy = dict(allowSameDay=True, sessions=[
        dict(session=name, weekdays=[3], intensity='easy') for name in ['Run', 'Strength']])
    source = rolling.PlanSpec(start_date='2030-01-09', goals=['Fitness'], weeks=4, block_weeks=4,
                              sessions_per_week=2, concurrent_schedule=policy,
                              external_sessions=[dict(activity='Class', weekday=4)])
    plan = dict(spec=source.model_dump(mode='json'), roadmap=rolling.roadmap(source), blocks=[])
    plan['active'] = rolling.next_block(plan)
    plan['prescription'] = dict(approvedSchedule=plan['active']['schedulePreview'], sessions=[
        dict(name='Run', id='run', global_id='family'), dict(name='Strength', id='gym', global_id='other')])
    store = dict(workouts=[dict(id='new-run', globalId='family'), dict(id='gym', globalId='other'),
                           dict(id='unrelated', name='Strength')])
    history = dict(WorkoutStore=store, WorkoutHistories=[
        visit('1', 'new-run', '2030-01-09'), visit('2', 'run', '2030-01-09'),
        visit('3', 'gym', '2030-01-10'), visit('4', 'unrelated', '2030-01-09'),
        visit('5', 'gym', '2030-01-16', 'FINISHED_EARLY'), visit('6', 'new-run', '2030-01-23'),
        visit('7', 'gym', '2030-01-23'), visit('8', 'gym', '2030-01-30')])
    before = deepcopy(plan)
    weeks = preview(plan, history=CalendarHistory(history, date(2030, 1, 23)))
    assert plan == before
    assert [[s['status'] for s in w['sessions']] for w in weeks] == [
        ['complete', 'missed'], ['missed', 'partial'], ['complete', 'complete'], ['upcoming', 'upcoming']]
    assert [w['daily_goals'][0]['status'] for w in weeks] == ['partial', 'partial', 'complete', 'upcoming']
    assert weeks[0]['daily_goals'][0]['completed'] == 1
    assert weeks[0]['daily_goals'][1] == dict(date='2030-01-10', status='external', scheduled=0, completed=0)
    assert weeks[0]['daily_goals'][2]['status'] == 'unscheduled'
    assert preview(plan, history=CalendarHistory(history, date(2030, 1, 9)))[0]['sessions'][1]['status'] == 'due'
    plan['prescription']['sessions'][1]['global_id'] = 'family'
    history['WorkoutHistories'] = [visit('9', 'new-run', '2030-01-09')]
    week = preview(plan, history=CalendarHistory(history, date(2030, 1, 10)))[0]
    assert [s['status'] for s in week['sessions']] == ['unknown', 'missed']


def test_mcp_export_to_calendar_reads_one_profile_and_native_week_without_mutation(tmp_path, monkeypatch):
    monkeypatch.setattr(server, 'SESSIONS', tmp_path)
    monkeypatch.setattr(server, 'INPUTS', tmp_path)
    plan = server.create_training_plan(spec())
    pid = plan['plan_id']
    session, package = generate(monkeypatch, tmp_path, plan['next_block'])
    active = server.use_existing_block(pid, plan['revision'], session)
    good = backup(package)
    wrong = deepcopy(good)
    # Right date, wrong ordinal. A repeat of the first weekly workout is not week two.
    wrong['WorkoutHistories'][1]['workoutId'] = wrong['WorkoutHistories'][0]['workoutId']
    filename = 'calendar-backup.json'
    server._write(tmp_path / filename, dict(profiles=[
        dict(profileId='one', profileName='First', backup=good),
        dict(profileId='two', profileName='Second', backup=wrong)]))
    opts = dict(history_backup=filename, as_of='2030-01-15', first_week=2, last_week=2)
    with pytest.raises(ValueError, match='profile'):
        server.get_training_calendar(pid, **opts)
    result = server.get_training_calendar(pid, **opts, profile='Second')
    assert result['weeks'][0]['sessions'][0]['status'] == 'missed'
    assert result['as_of'] == '2030-01-15'
    correct = server.get_training_calendar(pid, **opts, profile='one')
    assert correct['weeks'][0]['daily_goals'][0] == dict(date='2030-01-14', status='complete', scheduled=1, completed=1)
    assert server.get_training_plan(pid) == active
    assert 'daily_goals' not in server.get_training_calendar(pid)['weeks'][0]
    review = server.review_training_progress(pid, active['revision'], rolling.Feedback(through='2030-01-20'),
                                               history_backup=filename, profile='one')
    pending = server.get_training_calendar(pid, review_id=review['review_id'], as_of='2030-01-20')
    assert pending['weeks'][0]['sessions'][0]['status'] == 'complete'
    server.adapt_training_plan(pid, active['revision'], review['review_id'])
    with pytest.raises(ValueError, match='another profile'):
        server.get_training_calendar(pid, **opts, profile='two')
    assert server.get_training_calendar(pid, as_of='2030-01-20')['weeks'] == pending['weeks']


def test_ordinal_is_relative_to_actual_block_start_after_midweek_review():
    settings = spec(weeks=4, block_weeks=2)
    plan = dict(spec=settings.model_dump(mode='json'), roadmap=rolling.roadmap(settings), blocks=[])
    first = rolling.next_block(plan)
    plan['blocks'].append(dict(first, review=dict(through='2030-01-09'),
                               prescription=dict(approvedSchedule=first['schedulePreview'], sessions=[])))
    plan['active'] = dict(first, number=2, start='2030-01-10', end='2030-01-23')
    plan['prescription'] = dict(approvedSchedule=first['schedulePreview'], sessions=[
        dict(name='Day A', id='one', week_ordinal=1), dict(name='Day A', id='two', week_ordinal=2)])
    history = dict(WorkoutStore=dict(workouts=[dict(id='one'), dict(id='two')]),
                   WorkoutHistories=[visit('1', 'one', '2030-01-14'), visit('2', 'two', '2030-01-21')])
    weeks = preview(plan, history=CalendarHistory(history, date(2030, 1, 21)))
    assert [w['daily_goals'][0]['status'] for w in weeks] == ['unknown', 'complete', 'complete', 'upcoming']
