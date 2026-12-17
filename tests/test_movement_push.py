def test_push_replays_pending_receipt_without_resending_ambiguous_submission(tmp_path, monkeypatch):
    import workout_movement_jobs as jobs
    import pytest
    from movement_push import Outbox
    from uuid import uuid4
    sent = []
    def send(thread, event, message):
        sent.append(message)
        return {'wake': 'unknown'}

    digest = dict(job_id=str(uuid4()), attempt=str(uuid4()), events=[dict(kind='error', detail='private diagnostic')])
    monkeypatch.setattr(jobs, 'JOBS', tmp_path)
    folder = tmp_path / digest['job_id']
    folder.mkdir()
    jobs.write(folder / 'job.json', {})
    jobs.write(folder / 'status.json', dict(attempt=digest['attempt'], status='starting'))
    box = Outbox(folder / 'push' / digest['attempt'], str(uuid4()), send)
    box.publish(digest)
    box.publish(digest)
    with pytest.raises(RuntimeError, match='receipt'):
        box.flush()
    box.flush()
    assert len(sent) == 1 and 'private diagnostic' not in sent[0]


def test_requested_stop_and_supersession_expire_pending_and_queued_events(tmp_path, monkeypatch):
    from uuid import uuid4
    import workout_movement_jobs as jobs
    from movement_push import Outbox, resolve_event

    job, attempt = str(uuid4()), str(uuid4())
    monkeypatch.setattr(jobs, 'JOBS', tmp_path)
    folder = tmp_path / job
    folder.mkdir()
    jobs.write(folder / 'job.json', dict(exercises=[]))
    state = folder / 'status.json'
    jobs.write(state, dict(attempt=attempt, status='starting'))
    sent = []
    def send(thread, event, message):
        sent.append(event.removeprefix('motion-'))
        return dict(wake='queued_active')

    box = Outbox(folder / 'push' / attempt, str(uuid4()), send)
    box.publish(dict(job_id=job, attempt=attempt, events=[dict(kind='packaged')]))
    box.flush()
    assert resolve_event(job, attempt, sent[0])
    box.publish(dict(job_id=job, attempt=attempt, events=[dict(kind='possible_stall')]))
    jobs.write(state, dict(attempt=attempt, status='interrupted', stage='generation', exit_code=130))
    assert not jobs.poll_updates(job, attempt, publish=box.publish)['events']
    assert resolve_event(job, attempt, sent[0]) is None
    box.flush()
    assert len(sent) == 1
    jobs.write(state, dict(attempt=attempt, status='interrupted', stage='worker', error='lost'))
    jobs.poll_updates(job, attempt, publish=box.publish)
    box.flush()
    assert len(sent) == 2 and resolve_event(job, attempt, sent[1])['events'][0]['error'] == 'lost'
    box.publish(dict(job_id=job, attempt=attempt, events=[dict(kind='attention')]))
    jobs.write(state, dict(attempt=str(uuid4()), status='starting'))
    box.flush()
    assert len(sent) == 2 and resolve_event(job, attempt, sent[1]) is None


def test_push_cursor_does_not_advance_if_outbox_write_fails(tmp_path, monkeypatch):
    from uuid import uuid4
    import workout_movement_jobs as jobs
    import pytest
    job, attempt = str(uuid4()), str(uuid4())
    monkeypatch.setattr(jobs, 'JOBS', tmp_path)
    folder = tmp_path / job
    folder.mkdir()
    jobs.write(folder / 'job.json', dict(job_id=job, exercises=[]))
    jobs.write(folder / 'status.json', dict(attempt=attempt, status='failed', error='worker lost'))
    def fail(_):
        raise OSError('disk full')
    with pytest.raises(OSError):
        jobs.poll_updates(job, attempt, publish=fail)
    assert jobs.poll_updates(job, attempt)['events'][0]['error'] == 'worker lost'
    assert not jobs.poll_updates(job, attempt)['events']


def test_no_selection_and_attempt_scoped_search_errors(tmp_path, monkeypatch):
    import workout_movement_jobs as jobs
    from uuid import uuid4
    job = str(uuid4())
    folder = tmp_path / job
    folder.mkdir()
    monkeypatch.setattr(jobs, 'JOBS', tmp_path)
    jobs.write(folder / 'job.json', {})
    log = folder / 'bake.log'
    rows = [dict(exerciseId='squat', exerciseName='Squat', status='no_selection',
                 stage='bake', error='Production fit: support_initialization_timed_out'),
            dict(exerciseId='row', exerciseName='Row', status='failed',
                 stage='discovery', error='exit 1', logPath=str(log))]
    state = dict(status='running', attempt='one', results=rows, exercises=rows)
    monkeypatch.setattr(jobs, 'status', lambda _: state)
    for attempt in ('old', 'one'):
        log.write_text(f'run id {attempt}\nexercise_motion_pkg.youtube.YouTubeSearchError: timeout\n')
        issues = jobs.poll_updates(job, 'one')['events'][0]['exercises']
        if attempt == 'old':
            assert [item['error'] for item in issues] == [rows[0]['error'], 'exit 1']
        else:
            assert len(issues) == 1 and issues[0]['error'].endswith('timeout')
        assert not jobs.poll_updates(job, 'one')['events']
