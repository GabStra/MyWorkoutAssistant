"""Calendar, authority and history invariants for rolling weekly prescriptions."""
import json

import pytest

from workout_generator_pkg import periodization as rolling
from workout_generator_pkg.requirement_accounting import structured_requirement_source


def week(label, sets=None, reference='press'):
    changes = [] if sets is None else [dict(session='A', exerciseReference=reference, numWorkSets=sets)]
    return dict(label=label, changes=changes)


def plan(rows, *, block_weeks=2, mode='develop'):
    spec = rolling.PlanSpec(goals=['strength'], start_date='2030-01-01', weeks=len(rows),
                            sessions_per_week=2, block_weeks=block_weeks, maximum_session_seconds=3600,
                            phases=[dict(weeks=len(rows), focus='skill', mode=mode, weekly_progression=rows)])
    return dict(spec=spec.model_dump(mode='json'), roadmap=rolling.roadmap(spec), blocks=[])


def close(current, through='2030-01-14', **changes):
    current['active'] = rolling.next_block(current)
    feedback = rolling.Feedback(**dict(dict(through=through, fatigue='normal', performance='improving',
                                             completed_sessions=4), **changes))
    current['blocks'].append(rolling.review_block(current, sample_prescription(), feedback))


def test_calendar_slices_and_grounds_only_the_active_prescriptions():
    current = plan([week('Base'), week('Build', 4), week('Reset'), week('Ease', 2)])
    for labels in (['Base', 'Build'], ['Reset', 'Ease']):
        block = rolling.next_block(current)
        assert [row['label'] for row in block['weeklyProgression']] == labels
        request = rolling.generation_request(current)
        source = structured_requirement_source([dict(role='user', content=request, messageIndex=0)], None)
        assert source['requirements'] == {key: block[key] for key in ('weeklyProgression', 'auditTargets')}
        assert block['auditTargets']['maximumSessionSeconds'] == 3600
        if not current['blocks']:
            assert 'Reset' not in request
            close(current)
    assert block['end'] == '2030-01-28'


def test_prescription_shape_and_library_identity_are_checked_before_saving():
    with pytest.raises(ValueError, match='one weekly_progression entry'):
        rolling.Phase(weeks=2, focus='skill', weekly_progression=[week('base')])
    with pytest.raises(ValueError, match='stable definition IDs'):
        plan([week('base'), week('build', 4, 'LIBRARY_1')])
    with pytest.raises(ValueError, match='starts a new block'):
        plan([week('base'), week('build', 4), week('unbased', 5)])
    with pytest.raises(ValueError, match='base unchanged'):
        plan([week('base', 3), week('build', 4)])


@pytest.mark.parametrize('feedback', [dict(fatigue='high'), dict(external_load='elevated')])
def test_review_does_not_force_preplanned_increases_when_recovery_is_limited(feedback):
    current = plan([week('Base'), week('Build', 4), week('Reset'), week('Second build', 5)])
    close(current, **feedback)
    proposed = rolling.next_block(current)
    assert proposed['weeklyProgressionPaused'] == proposed['reason']
    assert 'weeklyProgression' not in proposed
    assert proposed['auditTargets']['maximumSessionSeconds'] == 3600
    assert 'Second build' not in rolling.generation_request(current)


@pytest.mark.parametrize('through', ['2030-01-06', '2030-01-07'])
def test_early_review_preserves_changes_and_requests_a_rebased_schedule(through):
    current = plan([week('Base'), week('Build', 4), week('Reset')])
    close(current, through)
    assert 'weeklyProgressionConflict' in rolling.next_block(current)
    with pytest.raises(ValueError, match='next_spec'):
        rolling.generation_request(current)


def test_deliberate_recovery_phase_preserves_the_prescribed_decrease():
    current = plan([week('Base'), week('Ease', 2)], mode='recover')
    block = rolling.next_block(current)
    assert block['end'] == '2030-01-14'
    assert block['weeklyProgression'][1]['changes'][0]['numWorkSets'] == 2


def package(ordinal, count, seconds):
    return {'workouts': [
        dict(id=f'press{ordinal}', globalId=f'g{ordinal}', name='A', timesCompletedInAWeek=1, workoutComponents=[
            dict(type='Exercise', name='Press', sets=[dict(type='WeightSet')] * count)]),
        dict(id=f'timer{ordinal}', name='B', timesCompletedInAWeek=1, workoutComponents=[
            dict(type='Exercise', name='Timer', sets=[dict(type='TimedDurationSet', timeInMillis=seconds * 1000)])])
    ]}


def sample_prescription():
    return rolling.summarize_weeks([package(1, 3, 60), package(2, 4, 90)], ['Base', 'Build'])


def test_summaries_do_not_turn_multiple_weeks_into_one_high_volume_week():
    rx = sample_prescription()
    assert rx['frequency'] == 2 and rx['weekly_strength_sets'] == 3 and rx['weekly_timed_seconds'] == 60
    assert rx['weekly_summary_basis'] == 'base_week'
    assert [(row['week_label'], row['weekly_strength_sets'], row['weekly_timed_seconds'])
            for row in rx['weekly_prescriptions']] == [('Base', 3, 60), ('Build', 4, 90)]
    assert {s['id'] for s in rx['sessions']} == {'press1', 'press2', 'timer1', 'timer2'}
    current = plan([week('Base'), week('Build', 4), week('Reset')])
    close(current)
    assert current['blocks'][0]['review']['expected_sessions'] == 4
    next_request = json.loads(rolling.generation_request(current).split('Planning data: ')[1])
    assert len(next_request['previous_week']) == 2
    assert next_request['previous_weekly_prescriptions'] == rx['weekly_prescriptions']
    assert rolling.next_block(current)['suggested_weekly_strength_sets'] == 3


def test_summary_rejects_mismatched_labels_or_frequency():
    with pytest.raises(ValueError, match='frequency'):
        rolling.summarize_weeks([package(1, 3, 60), dict(workouts=package(2, 2, 40)['workouts'][:1])],
                                ['A', 'B'])
    with pytest.raises(ValueError, match='zip'):
        rolling.summarize_weeks([package(1, 3, 60)], ['A', 'B'])


def test_mixed_prescription_preview_matches_export():
    current = plan([week('Base'), week('Build', 4)])
    days = [dict(id='WORKOUT_0', name='A', timesCompletedInAWeek=1, exerciseIds=['EXERCISE_0']),
            dict(id='WORKOUT_1', name='B', timesCompletedInAWeek=1, exerciseIds=['EXERCISE_1'])]
    weeks = [dict(label=label, planIndex=dict(workouts=days, exercises=[
        dict(id='EXERCISE_0', name='Press', exerciseType='WEIGHT', numWorkSets=sets, maxReps=8),
        dict(id='EXERCISE_1', name='Timer', exerciseType='COUNTDOWN', numWorkSets=1, durationSeconds=timer)]))
             for label, sets, timer in [('Base', 3, 60), ('Build', 4, 90)]]
    messages = [dict(role='assistant', tool_calls=[dict(id='draft', function=dict(name='audit_workout_plan'))]),
                dict(role='tool', tool_call_id='draft', content=json.dumps(dict(weeklyPlans=weeks)))]
    comparison = rolling.preview_comparison(rolling.next_block(current), messages, 'generation')
    expected = sample_prescription()
    expected.pop('sessions')
    assert comparison['preview'] == expected
    assert not comparison['differences']


def test_backup_review_matches_versions_from_later_weeks():
    current = plan([week('Base'), week('Build', 4)])
    current['active'] = rolling.next_block(current)
    backup = dict(WorkoutStore=dict(workouts=[dict(id='later-version', globalId='g2', workoutComponents=[])],
                                   exerciseDefinitions=[]), SetHistories=[],
                  WorkoutHistories=[dict(id=str(n), date=day, workoutId=workout, isDone=True, endReason='COMPLETED')
                                    for n, (day, workout) in enumerate([
                                        ('2030-01-02', 'press1'), ('2030-01-10', 'later-version'),
                                        ('2030-01-11', 'timer2'), ('2030-01-12', 'unrelated')])])
    reviewed = rolling.review_block(current, sample_prescription(), rolling.Feedback(through='2030-01-14'), backup)
    assert reviewed['review']['evidence']['completed_sessions'] == 3
    assert reviewed['review']['expected_sessions'] == 4
