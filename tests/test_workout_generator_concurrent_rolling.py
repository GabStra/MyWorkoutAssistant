"""Calendar feasibility and authority at rolling-plan boundaries."""
import pytest

from workout_generator_pkg import periodization as rolling
from workout_generator_pkg.requirement_accounting import structured_requirement_source


def schedule(first=1, second=4, **options):
    return dict(sessions=[
        dict(session='A', intensity='hard', weekdays=[first], demands=['quads']),
        dict(session='B', intensity='easy', weekdays=[second]),
    ], **options)


def plan(**options):
    spec = rolling.PlanSpec(goals=['mixed'], start_date='2030-01-07', weeks=4,
                            sessions_per_week=2, block_weeks=2, **options)
    return dict(spec=spec.model_dump(mode='json'), roadmap=rolling.roadmap(spec), blocks=[])


def test_inherited_calendar_uses_plan_external_activities_and_phase_availability():
    current = plan(concurrent_schedule=schedule(avoidExternalDays=True),
                   external_sessions=[dict(activity='Practice', weekday=6, intensity='hard')],
                   phases=[dict(weeks=2, focus='Base'), dict(weeks=2, focus='Build',
                           concurrent_schedule=schedule(2, 5, avoidExternalDays=True))])
    for days in ({'A': 1, 'B': 4}, {'A': 2, 'B': 5}):
        block = rolling.next_block(current)
        assert block['schedulePreview']['isoWeekdays'] == days
        assert block['concurrentSchedule']['externalSessions'] == block['external_sessions']
        assert len(block['external_sessions']) == 1
        source = structured_requirement_source([dict(role='user', content=rolling.generation_request(current),
                                                      messageIndex=0)], None)
        assert source['requirements'] == {'concurrentSchedule': block['concurrentSchedule']}
        current['active'] = block
        feedback = rolling.Feedback(through=block['end'], completed_sessions=4, fatigue='normal', performance='improving')
        current['blocks'].append(rolling.review_block(current, dict(sessions=[], frequency=2,
            weekly_strength_sets=8, weekly_timed_seconds=600), feedback))
    assert current['spec']['concurrent_schedule']['externalSessions'] == []


@pytest.mark.parametrize('options', [
    dict(concurrent_schedule=schedule(avoidExternalDays=True), external_sessions=[dict(activity='Run', weekday=1)]),
    dict(concurrent_schedule=schedule(minimumRecoveryDays=1),
         external_sessions=[dict(activity='Ride', weekday=7, intensity='hard', demands=['quads'])]),
    dict(concurrent_schedule=schedule(externalSessions=[dict(activity='Run', weekday=1)]),
         external_sessions=[dict(activity='Practice', weekday=4)]),
    dict(concurrent_schedule=dict(sessions=[dict(session='A', intensity='easy')])),
    dict(concurrent_schedule=schedule(), training_rotation=[dict(session='C', quality='speed',
         movement='run', exerciseReferences=['run'], minimumSets=1, minimumSeconds=20)]),
    dict(concurrent_schedule=schedule(), phases=[dict(weeks=4, focus='speed', weekly_progression=[
        dict(label='Base'), dict(label='Build', changes=[dict(session='C', exerciseReference='run',
             durationSeconds=120)]), dict(label='Reset'), dict(label='Assess')])]),
    dict(phases=[dict(weeks=2, focus='Base'), dict(weeks=2, focus='Build', concurrent_schedule=schedule(1, 1))]),
])
def test_conflicting_calendars_fail_before_a_block_is_started(options):
    with pytest.raises(ValueError):
        plan(**options)


def test_no_schedule_keeps_legacy_external_load_only():
    current = plan(external_sessions=[dict(activity='Variable practice')])
    block = rolling.next_block(current)
    assert 'concurrentSchedule' not in block and 'schedulePreview' not in block
    assert block['external_sessions'][0]['weekday'] is None


def test_one_time_assessment_does_not_repeat_or_count_against_future_adherence():
    assessment = schedule()
    assessment['sessions'].append(dict(session='Baseline', weekdays=[6], intensity='hard'))
    phases = [dict(weeks=1, focus='Test', sessions_per_week=3, concurrent_schedule=assessment),
              dict(weeks=3, focus='Base')]
    current = plan(concurrent_schedule=schedule(), phases=phases)
    first = current['active'] = rolling.next_block(current)
    assert first['sessions_per_week'] == 3 and first['schedulePreview']['isoWeekdays']['Baseline'] == 6
    feedback = rolling.Feedback(through=first['end'], completed_sessions=3, fatigue='normal', performance='stable')
    current['blocks'].append(rolling.review_block(current, dict(sessions=[], frequency=3,
        weekly_strength_sets=8, weekly_timed_seconds=600), feedback))
    second = rolling.next_block(current)
    assert second['sessions_per_week'] == 2 and 'Baseline' not in second['schedulePreview']['isoWeekdays']
    with pytest.raises(ValueError, match='one named'):
        plan(concurrent_schedule=schedule(), phases=[dict(weeks=4, focus='Mismatch', sessions_per_week=3)])
