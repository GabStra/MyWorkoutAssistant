from copy import deepcopy

from workout_generator_pkg import periodization as rolling
from workout_generator_pkg.roadmap_calendar import preview


def schedule(first=1, second=4):
    return dict(sessions=[dict(session='A', weekdays=[first], intensity='easy'),
                          dict(session='B', weekdays=[second], intensity='hard')])


def plan(**options):
    spec = rolling.PlanSpec(goals=['mixed'], start_date='2030-01-09', weeks=4,
                            sessions_per_week=2, block_weeks=2, **options)
    return dict(spec=spec.model_dump(mode='json'), roadmap=rolling.roadmap(spec), blocks=[])


def test_relative_weeks_solve_real_iso_weekdays_with_phase_override_and_event_warning():
    current = plan(concurrent_schedule=schedule(), event_date='2030-02-01',
                   external_sessions=[dict(activity='Practice', weekday=6), dict(activity='Variable')],
                   phases=[dict(weeks=3, focus='Build'), dict(weeks=1, focus='Peak', mode='taper',
                                                               concurrent_schedule=schedule(5, 6))])
    original = deepcopy(current)
    first, second, third, final = preview(current)
    assert current == original
    assert first['sessions'] == [dict(session='B', date='2030-01-10'), dict(session='A', date='2030-01-14')]
    assert first['external_sessions'] == [dict(activity='Practice', date='2030-01-12')]
    assert first['status'] == second['status'] == 'proposed'
    assert third['status'] == 'planned' and third['sessions'][0]['date'] == '2030-01-24'
    assert final['focus'] == 'Peak' and final['mode'] == 'taper'
    assert final['event_date'] == '2030-02-01'
    assert [s['date'] for s in final['sessions']] == ['2030-02-01', '2030-02-02']
    assert all(s['warning'] for s in final['sessions']) and final['warnings']
    assert all('warning' not in s for s in third['sessions'])


def test_early_review_preserves_approved_days_and_active_schedule_in_same_week():
    current = plan(concurrent_schedule=schedule())
    block = rolling.next_block(current)
    current['blocks'].append(dict(block, review=dict(through='2030-01-11'),
        prescription=dict(approvedSchedule=dict(isoWeekdays={'Reviewed': 5}))))
    current['active'] = dict(block, number=2, start='2030-01-12', end='2030-01-22', mode='recover')
    current['prescription'] = dict(approvedSchedule=dict(isoWeekdays={'Active': 6}))
    first, second, *_ = preview(current)
    assert [(s['status'], s['start'], s['end'], s['schedule_source']) for s in first['segments']] == [
        ('reviewed', '2030-01-09', '2030-01-11', 'approved'), ('active', '2030-01-12', '2030-01-15', 'approved')]
    assert first['sessions'] == [dict(session='Reviewed', date='2030-01-11'), dict(session='Active', date='2030-01-12')]
    assert second['mode'] == 'recover' and second['status'] == 'active'
    assert second['sessions'] == [dict(session='Active', date='2030-01-19')]


def test_legacy_plan_has_no_invented_sessions_and_keeps_event_immediately_after_horizon():
    current = plan(event_date='2030-02-06')
    current['spec'].pop('concurrent_schedule')
    for phase in current['roadmap']:
        phase.pop('concurrent_schedule')
    weeks = preview(current)
    assert all(w['schedule_source'] == 'unscheduled' and not w['sessions'] for w in weeks)
    assert weeks[-1]['event_date'] == '2030-02-06' and weeks[-1]['end'] == '2030-02-05'


def test_shared_day_survives_placement_export_and_roadmap():
    from workout_generator_pkg.programming_guidelines import complete_training_schedule, audit_training_schedule
    from workout_generator_pkg.schedule_binding import verify_export_schedule
    from workout_generator_pkg.programming_policy import programming_policy_errors

    policy = dict(schedule(3, 3), allowSameDay=True)
    current = plan(concurrent_schedule=policy)
    requirements = dict(concurrentSchedule=policy, sessionsPerWeek=2, trainingDays=[2])
    assert not any(e['path'] == '/trainingDays' for e in programming_policy_errors(requirements))
    rows = complete_training_schedule([dict(name=n, timesCompletedInAWeek=1) for n in 'BA'], requirements)
    assert [row['trainingDays'] for row in rows] == [[2], [2]]
    report = dict(issues=[], errors=[])
    audit_training_schedule(rows, requirements, report)
    assert not report['errors']
    package = dict(workouts=[dict(row, description='Training Schedule: Wednesday.') for row in rows])
    receipt = verify_export_schedule(requirements, package, report['concurrentSchedule'])
    current['active'] = rolling.next_block(current)
    current['prescription'] = dict(approvedSchedule=receipt)
    weeks = preview(current)
    assert all([s['session'] for s in w['sessions']] == ['A', 'B'] for w in weeks)
    assert [s['date'] for s in weeks[0]['sessions']] == ['2030-01-09'] * 2
