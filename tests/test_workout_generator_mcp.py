"""Exercise the approval boundary and real export without an external provider."""
import json
import time
from uuid import uuid4

import pytest

import test_workout_generator_planning_tools as fixtures
import workout_generator_mcp as server
from test_workout_generator_compiler_export import confirmed_recipe
from workout_generator_pkg.conversation_store import save_conversation
from workout_generator_pkg.recipe_contracts import apply_reviewed_exercise_annotations


def test_moved_session_resolves_only_its_own_exports(tmp_path, monkeypatch):
    monkeypatch.setattr(server, 'SESSIONS', tmp_path)
    session_id = str(uuid4())
    folder = tmp_path / session_id
    (folder / 'workouts').mkdir(parents=True)
    server._write(folder / 'inputs.json', [])
    export = folder / 'workouts' / 'plan.json'
    server._write(export, {'workouts': []})
    old = rf'C:\old\workouts\mcp\{session_id}\workouts\plan.json'
    status = {'status': 'completed', 'filepath': old}
    server._write(folder / 'status.json', status)
    assert server.get_generation_status(session_id)['filepath'] == str(export)
    assert json.loads(server.get_generated_workout(session_id)['json']) == {'workouts': []}
    assert server._read(folder / 'status.json') == status

    outside = tmp_path / 'plan.json'
    server._write(outside, {})
    for invalid in [str(outside), old.replace(session_id, str(uuid4())),
                    rf'C:\old\workouts\mcp\{session_id}\..\plan.json']:
        server._write(folder / 'status.json', {**status, 'filepath': invalid})
        with pytest.raises((ValueError, FileNotFoundError)):
            server.get_generated_workout(session_id)


def test_resume_reviewed_workout_exports_once(tmp_path, monkeypatch):
    monkeypatch.setattr(server, 'SESSIONS', tmp_path)
    monkeypatch.setenv('LLM_BASE_URL', 'http://127.0.0.1:1/v1')
    monkeypatch.setenv('LLM_API_KEY', 'offline')
    planning_case = fixtures.planning_case

    def annotated_case():
        # Review the same library the CLI will load, including its muscle annotations.
        equipment, *rest = planning_case()
        return apply_reviewed_exercise_annotations(equipment), *rest

    monkeypatch.setattr(fixtures, 'planning_case', annotated_case)
    equipment, messages = confirmed_recipe(monkeypatch)
    assert messages.pop()['content'] == 'CONFIRM GENERATE'
    audit = json.loads(messages[-2]['content'])
    messages[-3]['tool_calls'][0]['function']['arguments'] = json.dumps(audit['submittedDraft'])

    from workout_generator_pkg import periodization as rolling
    plan = server.create_training_plan(rolling.PlanSpec(
        goals=['strength'], start_date='2031-02-01', weeks=8, sessions_per_week=1))
    comparison = rolling.preview_comparison(plan['next_block'], messages, 'generation')
    session_id = str(uuid4())
    folder = tmp_path / session_id
    folder.mkdir()
    conversation_id = str(uuid4())
    save_conversation(messages, conversation_id, str(folder))
    (folder / 'conversation.txt').write_text(conversation_id, encoding='ascii')
    server._write(folder / 'library.json', equipment)
    server._write(folder / 'inputs.json', ['--exercise-library-file', str(folder / 'library.json')])
    server._write(folder / 'status.json', {'turn_id': 'preview', 'status': 'awaiting_confirmation'})

    server._write(folder / 'block.json', plan['next_block'])
    server.resume_generation(session_id, 'preview', '1')
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        status = server.get_generation_status(session_id)
        if status['status'] != 'running':
            break
        time.sleep(0.1)
    assert status['status'] == 'completed', status
    assert status['conversation_id'] == conversation_id
    assert json.loads(server.get_generated_workout(session_id)['json'])['workouts']
    linked = server.use_existing_block(plan['plan_id'], plan['revision'], session_id)
    for field, value in comparison['preview'].items():
        assert value == linked['prescription'][field]
    review = server.review_training_progress(plan['plan_id'], linked['revision'],
        rolling.Feedback(through='2031-02-28', completed_sessions=4, fatigue='high'))
    assert review['next_block']['mode'] == 'recover'
    with pytest.raises(ValueError, match='Stale or completed'):
        server.resume_generation(session_id, 'preview', '1')


@pytest.mark.parametrize('source', ['PRESS', 'RING PUSH-UP'])
def test_pdf_mcp_compiles_recurring_table_without_planning(tmp_path, monkeypatch, source):
    from pypdf import PdfWriter
    from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject

    monkeypatch.setattr(server, 'INPUTS', tmp_path)
    monkeypatch.setattr(server, 'SESSIONS', tmp_path / 'sessions')
    monkeypatch.setenv('LLM_BASE_URL', 'http://127.0.0.1:1/v1')
    equipment, *_ = fixtures.planning_case()
    equipment['exerciseDefinitions'][0]['id'] = str(uuid4())
    if source == 'RING PUSH-UP':
        for gear in ('Bench', 'Stability Ball', 'Suspension Trainer'):
            accessory = str(uuid4())
            equipment['accessoryEquipments'].append(dict(id=accessory, name=gear, type='ACCESSORY'))
            equipment['exerciseDefinitions'].append(dict(equipment['exerciseDefinitions'][0],
                id=str(uuid4()), name=gear + ' Push-Up', requiredAccessoryEquipmentIds=[accessory]))
    server._write(tmp_path / 'library.json', equipment)
    lines = ['SETTIMANA 1 - ALLENAMENTO A', f'A) {source} 3 x 8 @RPE 7', 'REST 90s',
             'SETT 2 SETT 3', '3 x 9 @RPE 7 3 x 8-10 @RPE 8']
    writer = PdfWriter()
    page = writer.add_blank_page(600, 800)
    font = DictionaryObject({NameObject(k): NameObject(v) for k, v in
                             [('/Type', '/Font'), ('/Subtype', '/Type1'), ('/BaseFont', '/Helvetica')]})
    page[NameObject('/Resources')] = DictionaryObject({
        NameObject('/Font'): DictionaryObject({NameObject('/F1'): font})})
    stream = DecodedStreamObject()
    commands = 'BT /F1 12 Tf 24 750 Td 16 TL ' + ' '.join(f'<{line.encode().hex()}> Tj T*' for line in lines)
    stream.set_data((commands + ' ET').encode())
    page.replace_contents(stream)
    writer.write(tmp_path / 'plan.pdf')

    with pytest.raises(ValueError):
        server.prepare_workout(pdf_file='../plan.pdf', exercise_library='library.json')
    def poll(result):
        deadline = time.monotonic() + 45
        while result['status'] == 'running' and time.monotonic() < deadline:
            time.sleep(0.1)
            result = server.get_generation_status(result['session_id'])
        return result

    result = poll(server.prepare_workout(pdf_file='plan.pdf', exercise_library='library.json',
                                         exercise_mappings={'PRESS': 'Push-Up'} if source == 'PRESS' else {}))
    if source != 'PRESS':
        assert result['status'] == 'needs_clarification', result
        choices = result['equipment_review']['candidates']
        assert len(choices) == 4 and len(result['question']['options']) == 5
        assert all(row['name'] in result['preview'] for row in choices)
        session, turn = result['session_id'], result['turn_id']
        assert not (server._folder(session) / 'workout.json').exists()
        with pytest.raises(ValueError):
            server.resume_generation(session, turn, 'CONFIRM GENERATE')
        with pytest.raises(ValueError):
            server.resume_generation(session, turn, 'yes')
        result = poll(server.resume_generation(session, turn, '2'))
        with pytest.raises(ValueError, match='Stale'):
            server.resume_generation(session, turn, '1')
        assert result['equipment_changes'] == {source: choices[1]['name']}
    assert result['status'] == 'completed', result
    assert 'conversation_id' not in result
    workouts = json.loads(server.get_generated_workout(result['session_id'], limit=32000)['json'])['workouts']
    assert [w['prescriptionOrdinal'] for w in workouts] == [1, 2, 3]
    entries = [w['workoutComponents'][0] for w in workouts]
    if source == 'RING PUSH-UP':
        assert all(entry['exerciseDefinitionId'] == choices[1]['definition_id'] for entry in entries)
    assert len({x['recurringExerciseId'] for x in entries}) == 1
    assert [(x['minReps'], x['maxReps']) for x in entries] == [(8, 8), (9, 9), (8, 10)]
    assert 'RPE 8' in entries[-1]['notes']


def test_single_implement_alias_requires_physical_evidence_and_respects_pair(tmp_path):
    from exercise_library_generator_pkg.planning_profiles import _check_catalog
    from workout_generator_pkg.exercise_naming import alias_matches
    from workout_generator_pkg.session_library import SessionLibrary

    gear = [{'id': 'one', 'name': 'DB', 'type': 'DUMBBELL'},
            {'id': 'two', 'name': 'Pair', 'type': 'DUMBBELLS'}]
    single = dict(id='a', name='Single Dumbbell Carry', exerciseType='WEIGHT', equipmentId='one')
    pair = dict(single, id='b', name='Dumbbell Carry', equipmentId='two')
    session = SessionLibrary(tmp_path)
    session.bind(dict(equipments=gear, exerciseDefinitions=[single]))
    assert not session.complete([{'name': 'Dumbbell Carry'}], object())
    assert not alias_matches('Dumbbell Carry', [single], gear, source='Dual DB Carry')
    assert not alias_matches('Single-Arm Dumbbell Carry', [single], gear)
    assert alias_matches('DB Carry', [single, pair], gear) == [pair]
    assert alias_matches('Dumbbell Carry', [single], []) == []
    with pytest.raises(ValueError, match='Duplicate exercise configuration'):
        _check_catalog([single, dict(pair, equipmentId='one')], {g['id']: g for g in gear}, {'b'})


def test_required_name_completion_reviews_only_missing_and_reuses_on_resume(tmp_path, monkeypatch):
    from functools import partial
    from exercise_library_generator_pkg import generator
    from test_exercise_library_generator_e2e import _definition_response, _generator_review_response
    from workout_generator_pkg.session_library import SessionLibrary

    def catalog():
        return {'exerciseDefinitions': [{'id': 'existing', 'name': 'Push-Up', 'exerciseType': 'BODY_WEIGHT'}],
                'equipments': [], 'accessoryEquipments': []}

    calls = []

    def classify(client, messages, *args, **kwargs):
        payload = json.loads(messages[-1]['content'])
        if 'vocabulary' in payload:
            return json.dumps({'M0': {'movementPlan': dict(pattern='isometric', laterality='unilateral',
                                      position='side_lying', bearing='floor', target='obliques', contact='body',
                                      actions=[['trunk', 'stabilization']], prescription='hold'),
                                      'setupCue': 'Lie on your side with your elbow under your shoulder.',
                                      'executionCue': 'Keep hips level.'}})
        slots = payload['movements']
        calls.append([row['name'] for row in slots.values()])
        return json.dumps({'M0': {'exerciseType': 'COUNTDOWN', 'primary': None,
                                   'accessories': [], 'exerciseCategory': None}})

    def emit(client, messages, *args, **kwargs):
        return _definition_response(messages, lambda candidate: {
            **candidate, 'muscleGroups': ['FRONT_OBLIQUES'], 'secondaryMuscleGroups': ['FRONT_ABS']})

    def profile_review(client, messages, *args, **kwargs):
        payload = json.loads(messages[-1]['content'])
        if 'requiredCues' in payload:
            return json.dumps({'M0': dict.fromkeys(payload['requiredCues'], 'ok')})
        if 'Reconstruct literal movements' in messages[0]['content']:
            return json.dumps({'M0': dict(actor='body', owner='none', position='plank', elbows='bent',
                contacts=['foot_floor'], phases=[dict(position='plank', elbows='bent', action='hold',
                    drivers=[], braces=['obliques'], path='stays_fixed', owner='none', travel='stationary',
                    supportHands='1', handoff='no', role='hold')])})
        assert payload['proposals']['M0']['patterns'] == ['isometric']
        return json.dumps({'M0': ['patterns', 'setupCue', 'executionCue']})

    monkeypatch.setattr(generator, 'json_call_reasoner_only_with_loading', profile_review)
    monkeypatch.setattr(generator, 'json_call_chat_max_with_loading', classify)
    monkeypatch.setattr(generator, 'generate_exercise_library',
        partial(generator.generate_exercise_library, reasoner_call=_generator_review_response, chat_call=emit))
    session = SessionLibrary(tmp_path)
    equipment = catalog()
    session.bind(equipment)
    request = {'exerciseSelection': {'requiredNames': ['Push-Up', 'SIDE PLANK', 'Unrequested Variant']}}
    messages = [{'role': 'user', 'content': 'Push-Up and Side Plank for 25s per side.'}]
    assert session.complete_required(request, messages, object())
    assert json.loads((tmp_path / 'library-review.json').read_text())['reviewStatus'] == 'COMPLETE'
    assert session.receipt()['generated_exercises'] == ['Side Plank']
    restored = SessionLibrary(tmp_path)
    reloaded = catalog()
    restored.bind(reloaded)
    assert not restored.complete_required(request, messages, object())
    assert reloaded == equipment
    assert reloaded['exerciseDefinitions'][-1]['planningProfile']['inferred']['patterns'] == ['isometric']
    assert calls == [['SIDE PLANK']]


def test_prescribed_review_failure_cannot_publish_partial_library_or_compile(tmp_path, monkeypatch):
    from exercise_library_generator_pkg import targeted
    from workout_generator_pkg import llm_config, prescribed_plan
    from workout_generator_pkg.session_library import SessionLibrary
    from test_workout_generator_prescribed_source import _facts, _library

    equipment = _library()
    equipment['accessoryEquipments'].append({'id': 'bench', 'name': 'Bench'})
    equipment['exerciseDefinitions'].clear()
    session = SessionLibrary(tmp_path)
    session.bind(equipment)
    source = tmp_path / 'source.txt'
    source.write_text('Bench Press 3 x 8, 40 kg\nREST 90s')
    monkeypatch.setattr(llm_config, 'build_llm_client', lambda **kwargs: object())
    monkeypatch.setattr(targeted, 'generate_missing_definitions', lambda *args, **kwargs: [])
    result = prescribed_plan.run_prescribed_plan(source, equipment, equipment, output_dir=tmp_path,
        session_library=session, extract=lambda text, spans: _facts(text),
        compiler=lambda *a, **k: pytest.fail('must not prescribe without a reviewed definition'))
    assert not result['success'] and 'exact missing exercise list' in result['error']
    assert not session.path.exists() and not equipment['exerciseDefinitions']


def test_required_exercise_with_unavailable_accessory_is_not_regenerated(tmp_path):
    from workout_generator_pkg.session_library import SessionLibrary
    from workout_generator_pkg.equipment_choices import EquipmentReview
    from workout_generator_pkg.user_interaction import pending_question, answer_question

    equipment, *_ = fixtures.planning_case()
    base = equipment['exerciseDefinitions'][0]
    equipment['accessoryEquipments'] = [{'id': 'rings', 'name': 'Rings'}]
    equipment['exerciseDefinitions'].append(dict(base, id='ring', name='Ring Push-Up',
                                                  requiredAccessoryEquipmentIds=['rings']))
    server._write(tmp_path / 'unavailable.json', ['Rings'])
    session = SessionLibrary(tmp_path)
    session.bind(equipment)
    with pytest.raises(EquipmentReview) as error:
        session.complete_required({'exerciseSelection': {'requiredNames': ['Ring Push-Up']}},
                                  [{'role': 'user', 'content': 'Require Ring Push-Up'}], object())
    issue = error.value.issue
    assert not session.path.exists()
    assert [x['name'] for x in issue['candidates']] == ['Push-Up']
    question = pending_question([dict(role='tool', content=json.dumps({'userQuestion': issue}))])
    assert 'Use Push-Up' in answer_question(question, '1')


def test_infeasible_load_needs_fresh_approval_and_never_transfers(tmp_path):
    from workout_generator_pkg.equipment_choices import EquipmentReview
    from workout_generator_pkg.session_library import SessionLibrary
    from workout_generator_pkg.prescribed_source import map_prescribed_facts, _spans
    from test_workout_generator_prescribed_source import _facts, _library

    equipment = _library()
    equipment['accessoryEquipments'].append({'id': 'bench', 'name': 'Bench'})
    session = SessionLibrary(tmp_path)
    session.bind(equipment)
    text = 'Bench Press 3 x 8, 41 kg RPE 8\nREST 90s'
    extracted = {'facts': _facts(text), 'source': {'spans': _spans(text)}}
    with pytest.raises(EquipmentReview, match='nearest 40'):
        session.check_prescribed(extracted, {}, 'pdf')
    options = dict(approved={'Bench Press': 'def-1'}, approvalScope=session.pending['scope'])
    session.check_prescribed(extracted, options, 'pdf')
    mapped = map_prescribed_facts(extracted, equipment, options=options)
    row = mapped['planIndex']['exercises'][0]
    assert row['requiresLoadCalibration'] and not row.get('targetSetPrescriptions')
    assert '41 kg' not in row['placementNotes'] and 'RPE 8' in row['placementNotes']
    assert (row['numWorkSets'], row['minReps'], row['restBetweenSetsSeconds']) == (3, 8, 90)
    equipment['equipments'][0]['barWeight'] = 30
    with pytest.raises(ValueError, match='fresh equipment review'):
        session.check_prescribed(extracted, options, 'pdf')

def test_movement_review_is_bound_to_preview_and_runner_result(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import workout_movement_jobs as jobs

    monkeypatch.setattr(jobs, 'JOBS', tmp_path / 'jobs')
    source = tmp_path / 'plan.json'
    target = str(uuid4())
    plan = {'exerciseDefinitions': [{'id': target, 'name': 'Squat'}],
            'workouts': [{'workoutComponents': [{'type': 'Exercise', 'name': 'Squat',
                                                  'id': str(uuid4()), 'exerciseDefinitionId': target}]}]}
    jobs.write(source, plan)
    job = jobs.prepare(source)['job_id']
    definition = {'definingAction': 'Squat and stand.', 'bilateralExecution': {'legs': 'mirrored'}, 'completionMode': 'return_to_start'}
    first = jobs.draft(job, {'e1': definition})
    definition['definingAction'] = 'Bend the knees and hips into a squat, then stand again.'
    current = jobs.draft(job, {'e1': definition})
    with pytest.raises(ValueError, match='approval'):
        jobs.start(job, first['review_id'])

    def runner(args, **kwargs):
        from pathlib import Path
        workspace = Path(args[args.index('-WorkspaceRoot') + 1])
        workspace.mkdir(exist_ok=True)
        jobs.write(workspace / 'workout_motion_generation_summary.json', {
            'runId': args[args.index('-InvocationRunId') + 1], 'outcome': 'completed',
            'successfulExerciseCount': 1, 'terminalExerciseCount': 1})
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(jobs, 'launch_worker', jobs.run)
    monkeypatch.setattr(jobs.subprocess, 'run', runner)
    result = jobs.start(job, current['review_id'])
    assert result['status'] == 'incomplete' and 'filepath' not in result
    assert result['progress']['successfulExerciseCount'] == 1
    assert jobs.read(source) == plan


def test_movement_preflight_error_is_scoped_to_attempt(tmp_path, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    import workout_movement_jobs as jobs

    monkeypatch.setattr(jobs, 'JOBS', tmp_path)
    job = str(uuid4())
    folder = tmp_path / job
    folder.mkdir()
    jobs.write(folder / 'job.json', dict(job_id=job, exercises=[], only_exercise_id=None))

    def fail(args, **kwargs):
        path = Path(kwargs['env']['EXERCISE_MOTION_PREFLIGHT_ERROR'])
        if path.name.startswith('first-'):
            path.write_text('scenedetect unavailable', encoding='utf-8')
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(jobs.subprocess, 'run', fail)
    for attempt in ('first', 'second'):
        jobs.write(folder / 'status.json', dict(status='starting', attempt=attempt))
        jobs.run(job)
        result = jobs.status(job)
        assert result['status'] == 'failed'
        if attempt == 'first':
            assert result['stage'] == 'runtime_preflight'
            assert 'scenedetect' in result['error']
        else:
            assert 'scenedetect' not in result['error']
            assert 'code 1' in result['error']


def test_movement_lost_worker_preserves_current_checkpoint(tmp_path, monkeypatch):
    import workout_movement_jobs as jobs
    monkeypatch.setattr(jobs, 'JOBS', tmp_path)
    job = str(uuid4())
    folder = tmp_path / job
    workspace = folder / 'run'
    workspace.mkdir(parents=True)
    jobs.write(folder / 'job.json', dict(job_id=job))
    jobs.write(folder / 'status.json', dict(status='running', attempt='current', log_offset=4))
    (folder / 'run.log').write_bytes(b'old\nworker crashed')
    jobs.write(workspace / 'workout_motion_generation_summary.json', dict(runId='old'))
    jobs.write(workspace / 'workout_motion_generation_checkpoint.json',
               dict(runId='current', successfulExerciseCount=2))
    state = jobs.status(job)
    assert state['status'] == 'interrupted' and state['stage'] == 'worker'
    assert 'worker crashed' in state['error'] and 'old' not in state['error']
    assert state['progress']['successfulExerciseCount'] == 2


def test_movement_updates_only_report_new_packaged_work_and_actionable_changes(tmp_path, monkeypatch):
    import base64
    import gzip
    import hashlib
    import workout_movement_jobs as jobs

    job = str(uuid4())
    folder = tmp_path / job
    folder.mkdir()
    monkeypatch.setattr(jobs, 'JOBS', tmp_path)
    jobs.write(folder / 'job.json', {})
    package = folder / 'partial.json'
    rows = [dict(exerciseId=k, exerciseName=k, status='completed', reusedExistingSelected=k == 'press',
                 stage=None, error=None) for k in ('press', 'curl', 'row')]
    rows[-1].update(status='no_selection', error='Candidate deferred to the next library round.')
    state = dict(status='running', attempt='one', results=rows,
                 exercises=[dict(id=r['exerciseId'], name=r['exerciseName']) for r in rows])
    monkeypatch.setattr(jobs, 'status', lambda _: state)
    def poll(**kwargs):
        return jobs.poll_updates(job, 'one', **kwargs)['events']

    assert poll()[0]['kind'] == 'attention'
    state['partial_filepath'] = str(package)
    jobs.write(package, {'exerciseMovements': [
        dict(movementRef=dict(movementId='exercise-motion:' + name, contentHash=hashlib.sha256(name.encode()).hexdigest()),
             compressedJsonBase64=base64.b64encode(gzip.compress(name.encode())).decode())
        for name in ('press', 'curl')]})
    assert poll(consume=False)[0]['exercises'] == ['curl']
    assert poll()[0]['exercises'] == ['curl']
    assert not poll()
    rows[-1].update(status='needs_manual_review', error='review required')
    state.update(error='engine lost', stage='reconstruction')
    assert [event['kind'] for event in poll()] == ['attention', 'error']
    assert not poll()
    state['status'] = 'interrupted'
    assert poll()[0]['missing'] == ['row']
    assert not poll()
