"""Calendar and review integration across automatic phases."""
from datetime import date, timedelta

import pytest

import workout_generator_mcp as server
from workout_generator_pkg import periodization as rolling
from test_workout_generator_adaptive_pipeline import spec, backup, generate


def test_six_month_calendar_preserves_cadence_taper_and_event(tmp_path, monkeypatch):
    monkeypatch.setattr(server, 'SESSIONS', tmp_path)
    event = date(2030, 1, 7) + timedelta(weeks=25)
    plan = server.create_training_plan(spec(weeks=26, block_weeks=4, recovery_every_weeks=4,
                                            taper_weeks=2, event_date=event))
    pid = plan['plan_id']
    weeks = server.get_training_calendar(pid)['weeks']
    assert [w['week'] for w in weeks if w['mode'] == 'recover'] == [4, 8, 12, 16, 20, 24]
    assert [w['week'] for w in weeks if w['mode'] == 'taper'] == [25, 26]
    assert weeks[-1]['sessions'][0]['date'] == event.isoformat()
    assert 'warning' in weeks[-1]['sessions'][0]
    assert server.get_training_calendar(pid, first_week=24, last_week=25)['weeks'] == weeks[23:25]
    with pytest.raises(ValueError, match='week range'):
        server.get_training_calendar(pid, last_week=27)
    assert server.get_training_plan(pid) == plan


@pytest.mark.parametrize('changes', [
    dict(recovery_every_weeks=1), dict(taper_weeks=2), dict(taper_weeks=7, event_date='2030-02-17'),
    dict(recovery_every_weeks=4, phases=[dict(weeks=6, focus='custom')])])
def test_invalid_automatic_phases(changes):
    with pytest.raises(ValueError):
        spec(**changes)


def test_review_calendar_and_measured_time_guard(tmp_path, monkeypatch):
    monkeypatch.setattr(server, 'SESSIONS', tmp_path)
    created = server.create_training_plan(spec())
    pid = created['plan_id']
    session, package = generate(monkeypatch, tmp_path, created['next_block'])
    active = server.use_existing_block(pid, 1, session)
    assert server.get_training_calendar(pid)['weeks'][0]['schedule_source'] == 'approved'
    history = backup(package)
    first, second = history['WorkoutHistories']
    first.update(durationKnown=True, duration=721)
    second.update(durationKnown=False, duration=1800)
    feedback = rolling.Feedback(through='2030-01-20', fatigue='normal', performance='improving')
    proposal = server.review_training_progress(pid, active['revision'], feedback, backup_json=history)
    evidence = proposal['block']['review']['evidence']
    assert evidence['time_budget']['Day A'] == dict(limit_seconds=720, measured=1, longest_seconds=721, over_limit=1)
    assert proposal['next_block']['adaptation'][0]['action'] == 'hold'
    assert server.get_training_calendar(pid, proposal['review_id'])['weeks'][0]['status'] == 'reviewed'
    assert server.get_training_calendar(pid)['weeks'][0]['status'] == 'active'
    first.update(duration=720)
    revised = server.review_training_progress(pid, 2, feedback, backup_json=history, next_spec=spec(recovery_every_weeks=4))
    assert revised['next_block']['adaptation'][0]['action'] == 'increase'
    with pytest.raises(ValueError, match='Stale'):
        server.get_training_calendar(pid, proposal['review_id'])
    preview = server.get_training_calendar(pid, revised['review_id'])['weeks']
    assert preview[3]['mode'] == 'recover'
    server.adapt_training_plan(pid, 2, revised['review_id'])
    assert server.get_training_calendar(pid)['weeks'] == preview


def test_return_to_verified_dose_after_scheduled_recovery():
    settings = spec(weeks=8, recovery_every_weeks=3)
    plan = dict(spec=settings.model_dump(mode='json'), roadmap=rolling.roadmap(settings), blocks=[])
    for sets, weeks in [(5, 2), (4, 1)]:
        block = plan['active'] = rolling.next_block(plan)
        assert block['adaptiveBase'][0]['numWorkSets'] == sets
        feedback = rolling.Feedback(through=block['end'], fatigue='normal', performance='stable', completed_sessions=weeks)
        plan['blocks'].append(rolling.review_block(plan, dict(frequency=1, weekly_strength_sets=sets), feedback))
    restored = rolling.next_block(plan)
    assert restored['adaptation'][0]['action'] == 'restore'
    assert restored['adaptiveBase'][0]['numWorkSets'] == 5


def test_full_horizon_from_export_through_review_and_taper(tmp_path, monkeypatch):
    monkeypatch.setattr(server, 'SESSIONS', tmp_path)
    plan = server.create_training_plan(spec(weeks=26, block_weeks=4, recovery_every_weeks=4,
                                            taper_weeks=2, event_date='2030-07-07'))
    pid = plan['plan_id']
    doses = []
    for _ in range(14):
        block = plan['next_block']
        session, package = generate(monkeypatch, tmp_path, block)
        active = server.use_existing_block(pid, plan['revision'], session)
        history = backup(package, block['start'])
        for day in package['workouts']:
            exercise, = day['workoutComponents']
            assert exercise['progressionMode'] == 'DOUBLE_PROGRESSION'
            doses.append(sum(s['type'] == 'BodyWeightSet' for s in exercise['sets']))
        feedback = rolling.Feedback(through=block['end'], fatigue='normal', performance='improving')
        review = server.review_training_progress(pid, active['revision'], feedback, backup_json=history)
        evidence = review['block']['review']['evidence']
        assert evidence['adherence'] == 1
        assert all(m['status'] == 'met' for m in evidence['movement_evidence'])
        plan = server.adapt_training_plan(pid, active['revision'], review['review_id'])
        assert plan['next_block'] == review['next_block']
    assert doses == [5, 5, 5, 4, 5, 5, 6, 5] + [6, 6, 6, 5] * 4 + [5, 5]
    assert plan['status'] == 'finished'
    assert all(w['status'] == 'reviewed' for w in server.get_training_calendar(pid)['weeks'])


def test_three_day_calendar_credits_78_visits_and_isolates_overruns():
    from test_workout_generator_adaptive_evidence import sample, record
    from test_workout_generator_adaptive_pipeline import RULE

    days = {'Strength': 1, 'Volume': 3, 'Mixed': 5}
    settings = spec(weeks=26, block_weeks=4, sessions_per_week=3, maximum_session_seconds=3600,
                    recovery_every_weeks=4, taper_weeks=2, event_date='2030-07-07', training_rotation=None,
                    concurrent_schedule=dict(sessions=[dict(session=name, weekdays=[weekday], intensity='moderate')
                                                       for name, weekday in days.items()]),
                    adaptive_progression=[dict(RULE, session=name, exerciseReference='move') for name in days])
    plan = dict(spec=settings.model_dump(mode='json'), roadmap=rolling.roadmap(settings), blocks=[])
    _, _, history = sample()
    history['WorkoutStore']['workouts'] = []
    credited = 0
    while block := rolling.next_block(plan):
        plan['active'] = block
        weeks = []
        for index, week in enumerate(block['weeklyProgression']):
            doses = {row['session']: row['numWorkSets'] for row in block['adaptiveBase'] + week['changes']}
            workouts = []
            for name, weekday in days.items():
                visit = date.fromisoformat(block['start']) + timedelta(weeks=index, days=weekday - 1)
                identifier = visit.isoformat()
                day, exercise, _ = sample(count=doses[name])
                day.update(id=identifier, globalId=identifier, name=name)
                exercise['id'] = 'slot-' + identifier
                workouts.append(day)
                history['WorkoutStore']['workouts'].append(day)
                record(history, identifier, identifier, [9] * doses[name], workout=identifier)
                for item in history['SetHistories'][-doses[name]:]:
                    item['exerciseId'] = exercise['id']
                history['WorkoutHistories'][-1].update(durationKnown=True, duration=3601 if name == 'Mixed' else 3600)
            weeks.append(dict(workouts=workouts))
        rx = rolling.summarize_weeks(weeks, [week['label'] for week in block['weeklyProgression']])
        rx['approvedSchedule'] = block['schedulePreview']
        feedback = rolling.Feedback(through=block['end'], fatigue='normal', performance='improving')
        reviewed = rolling.review_block(plan, rx, feedback, history)
        evidence = reviewed['review']['evidence']
        assert evidence['credited_sessions'] == 3 * len(weeks)
        assert all(m['status'] == 'met' for m in evidence['movement_evidence'])
        credited += evidence['credited_sessions']
        plan['blocks'].append(reviewed)
    assert credited == 78
    assert {row['session']: row['after'] for row in plan['blocks'][3]['adaptation']} == {
        'Strength': 6, 'Volume': 6, 'Mixed': 4}
