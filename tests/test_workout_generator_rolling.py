from datetime import date
from uuid import uuid4

import pytest

import workout_generator_mcp as server
from workout_generator_pkg import periodization as p


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(server, 'SESSIONS', tmp_path)
    return tmp_path


def spec(**changes):
    return p.PlanSpec(**dict(dict(goals=['power', 'mobility'], start_date='2030-01-01',
                                  weeks=9, block_weeks=3, sessions_per_week=2), **changes))


def completed_session(root):
    folder = root / str(uuid4())
    folder.mkdir()
    path = folder / 'export.json'
    server._write(folder / 'inputs.json', [])
    server._write(folder / 'status.json', dict(status='completed', filepath=str(path)))
    work = dict(type='Exercise', name='Example', sets=[dict(type='WeightSet')]*5)
    server._write(path, dict(workouts=[dict(id='w', globalId='g', name='A', timesCompletedInAWeek=2,
                                            workoutComponents=[dict(type='Superset', exercises=[work])])]))
    return folder.name


def test_roadmap_custom_focus_boundaries_and_event():
    plan = spec(weeks=5, phases=[dict(weeks=2, focus='skill'), dict(weeks=3, focus='speed', mode='taper')],
                event_date='2030-02-04', external_sessions=[dict(activity='practice', weekday=7)])
    assert p.roadmap(plan)[1]['start'] == '2030-01-15'
    assert p.roadmap(spec(event_date='2030-03-05'))[-1]['mode'] == 'taper'
    with pytest.raises(ValueError):
        spec(phases=[dict(weeks=1, focus='strength')])
    with pytest.raises(ValueError):
        spec(external_sessions=[dict(activity='practice', weekday=8)])


def test_roll_preview_is_not_an_approval_and_never_chains_generation(isolated, monkeypatch):
    created = server.create_training_plan(spec(constraints='no jumps', external_sessions=[dict(activity='sport')]))
    pid = created['plan_id']
    session = completed_session(isolated)
    server.use_existing_block(pid, 1, session)
    feedback = p.Feedback(through='2030-01-14', fatigue='high', completed_sessions=4)
    review = server.review_training_progress(pid, 2, feedback)
    assert review['next_block']['mode'] == 'recover'
    assert review['next_block']['suggested_weekly_strength_sets'] == 7
    assert review['next_block']['end'] == '2030-01-21'
    assert not server.get_training_plan(pid)['blocks']
    revised = server.review_training_progress(pid, 2, feedback)
    with pytest.raises(ValueError, match='Stale'):
        server.adapt_training_plan(pid, 2, review['review_id'])
    result = server.adapt_training_plan(pid, 2, revised['review_id'])
    assert not result['active'] and len(result['blocks']) == 1
    with pytest.raises(ValueError, match='Stale'):
        server.adapt_training_plan(pid, 2, revised['review_id'])

    captured = []
    def submit(folder, message):
        captured.append(message)
        server._write(folder/'status.json', dict(status='failed'))
        return dict(session_id=folder.name, status='running')
    monkeypatch.setattr(server, '_submit', submit)
    turn = server.generate_next_block(pid, 3, exercise_definitions=[dict(id='sample')])
    assert 'no jumps' in captured[0] and 'sport' in captured[0] and 'Example' in captured[0]
    assert server._read(isolated/turn['session_id']/'block.json')['mode'] == 'recover'
    with pytest.raises(ValueError, match='already started'):
        server.generate_next_block(pid, 4)
    detached = server.detach_training_block(pid, 4, turn['session_id'])
    assert detached['next_block'] == review['next_block']
    assert (isolated/turn['session_id']).exists()


def test_version_and_date_scoped_evidence_and_no_unmatched_inference(isolated):
    pid = server.create_training_plan(spec(weeks=4, block_weeks=2))['plan_id']
    session = completed_session(isolated)
    server.use_existing_block(pid, 1, session)
    exercise = dict(type='Exercise', id='x', exerciseDefinitionId='d', exerciseType='WEIGHT', equipmentId='bar')
    backup = dict(WorkoutStore=dict(workouts=[dict(id='v2', globalId='g', workoutComponents=[exercise])],
                                    exerciseDefinitions=[dict(id='d')]),
                  WorkoutHistories=[], SetHistories=[])
    for i, day in enumerate(['2029-12-29', '2030-01-01', '2030-01-04', '2030-01-08', '2030-01-11',
                             '2030-01-15', '2030-01-13']):
        backup['WorkoutHistories'].append(dict(id=str(i), date=day, workoutId='v2' if i != 6 else 'other',
                                               isDone=True, endReason='COMPLETED'))
        backup['SetHistories'].append(dict(id=str(i), exerciseId='x', workoutHistoryId=str(i),
            setData=dict(type='WeightSetData', actualWeight=20, actualReps=i+1)))
    feedback = p.Feedback(through='2030-01-14')
    with pytest.raises(ValueError, match='No matching'):
        server.review_training_progress(pid, 2, feedback, backup_json=dict(backup, WorkoutHistories=[]))
    preview = server.review_training_progress(pid, 2, feedback, backup_json=backup)
    review = preview['block']['review']
    assert review['evidence']['completed_sessions'] == 4
    assert review['evidence']['same_load_rep_trends'] == {'up': 1}
    assert review['action'] == 'develop'
    server.adapt_training_plan(pid, 2, preview['review_id'])
    server.use_existing_block(pid, 3, session)
    preview = server.review_training_progress(pid, 4, p.Feedback(through='2030-01-28', completed_sessions=3))
    assert server.adapt_training_plan(pid, 4, preview['review_id'])['status'] == 'finished'
    assert server.compare_training_blocks(pid, 1, 2)['second']['completed_sessions'] == 3
    with pytest.raises(ValueError, match='horizon'):
        server.generate_next_block(pid, 5)


def reviewed_blocks(feedbacks):
    """Run reviews over a 3-session, 60-set plan, following each proposed volume."""
    s = spec(weeks=24, block_weeks=4, sessions_per_week=3)
    plan = dict(spec=s.model_dump(mode='json'), roadmap=p.roadmap(s), blocks=[])
    proposed = []
    for feedback in feedbacks:
        block = p.next_block(plan)
        sets = block['suggested_weekly_strength_sets'] or 60
        proposed.append((block['mode'], sets))
        plan['active'] = block
        rx = dict(sessions=[], frequency=3, weekly_strength_sets=sets, weekly_timed_seconds=0)
        days = (date.fromisoformat(block['end']) - date.fromisoformat(block['start'])).days + 1
        feedback = dict(feedback)
        done = days * 3 // 7 - feedback.pop('missed', 0)
        plan['blocks'].append(p.review_block(
            plan, rx, p.Feedback(through=block['end'], completed_sessions=done, **feedback)))
    return proposed + [(p.next_block(plan)['mode'], p.next_block(plan)['suggested_weekly_strength_sets'])]


def test_volume_returns_after_recovery_unless_there_is_a_reason_to_hold():
    tired = dict(fatigue='high')
    assert reviewed_blocks([{}, tired, {}, {}])[2:] == [('recover', 42), ('maintain', 60), ('maintain', 60)]
    for reason in (dict(performance='declining'), dict(external_load='elevated'), dict(missed=1)):
        # Held while the reason lasts, across several blocks, then restored.
        result = reviewed_blocks([{}, tired, reason, dict(external_load='elevated'), {}])
        assert [sets for _, sets in result[2:]] == [42, 42, 42, 60], reason


def test_eighty_percent_attendance_counts_as_complete():
    improving = dict(fatigue='normal', performance='improving')
    assert reviewed_blocks([improving, dict(improving, missed=2)])[-1][0] == 'develop'  # 10 of 12
    assert reviewed_blocks([improving, dict(improving, missed=3)])[-1][0] == 'maintain'  # 9 of 12


def test_missing_or_conflicting_feedback_does_not_increase_demand():
    for feedback, count in [(dict(external_load='elevated'), 6), (dict(performance='declining'), 6),
                            (dict(performance='improving'), 2)]:
        action, _ = p.recommend(p.Feedback(through=date.today(), **feedback),
                                dict(completed_sessions=count, same_load_rep_trends=dict(up=2)), 6)
        assert action == 'maintain'


def test_timed_work_and_recovery_resume_without_geometric_dose_decay(isolated):
    folder_id = completed_session(isolated)
    path = isolated / folder_id / 'export.json'
    payload = server._read(path)
    components = payload['workouts'][0]['workoutComponents']
    components.append(dict(type='Exercise', name='Interval', sets=[dict(type='TimedDurationSet', timeInMillis=90000)]))
    server._write(path, payload)
    plan = server.create_training_plan(spec(weeks=8, recovery_volume_percent=60, block_weeks=2))
    pid = plan['plan_id']
    server.use_existing_block(pid, 1, folder_id)
    first = server.review_training_progress(pid, 2, p.Feedback(through='2030-01-14', fatigue='high'))
    assert first['next_block']['suggested_weekly_timed_seconds'] == 108
    assert first['next_block']['suggested_weekly_strength_sets'] == 6
    server.adapt_training_plan(pid, 2, first['review_id'])
    components[0]['exercises'][0]['sets'] = components[0]['exercises'][0]['sets'][:3]
    components[1]['sets'][0]['timeInMillis'] = 54000
    new_id = completed_session(isolated)
    server._write(isolated / new_id / 'export.json', payload)
    server.use_existing_block(pid, 3, new_id)
    repeat = server.review_training_progress(pid, 4, p.Feedback(through='2030-01-21', fatigue='high'))
    assert repeat['next_block']['suggested_weekly_strength_sets'] == 6
    recovered = server.review_training_progress(pid, 4, p.Feedback(
        through='2030-01-21', fatigue='normal', performance='stable', completed_sessions=2))
    assert recovered['next_block']['suggested_weekly_strength_sets'] == 10
    assert recovered['next_block']['suggested_weekly_timed_seconds'] == 180
    assert recovered['next_block']['end'] == '2030-01-28'


def test_custom_targets_and_revised_schedule_leave_reviewed_block_intact(isolated):
    plan = server.create_training_plan(spec(weeks=6))
    pid = plan['plan_id']
    server.use_existing_block(pid, 1, completed_session(isolated))
    revised = spec(weeks=6, sessions_per_week=4, external_sessions=[dict(activity='running')],
                   phases=[dict(weeks=3, focus='foundation'), dict(weeks=3, focus='power', weekly_strength_sets=12)])
    preview = server.review_training_progress(pid, 2, p.Feedback(
        through='2030-01-21', completed_sessions=6, performance='improving'), next_spec=revised)
    assert preview['next_block']['suggested_weekly_strength_sets'] == 12
    assert preview['next_block']['sessions_per_week'] == 4
    assert preview['block']['sessions_per_week'] == 2
    assert server.get_training_plan(pid)['spec']['external_sessions'] == []
