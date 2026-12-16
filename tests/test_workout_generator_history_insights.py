from datetime import date, timedelta
import json

import pytest

import workout_generator_mcp as server
from workout_generator_pkg import periodization
from workout_generator_pkg.interactive_shell import _messages_for_api
from workout_generator_pkg.planner_context import compact_planner_request
from workout_generator_pkg.training_history import TrainingHistory
from test_workout_generator_training_history import history_case


def test_phone_export_supplies_library_and_history_for_bound_plan(tmp_path, monkeypatch):
    from workout_generator_pkg.interactive_shell import _load_exercise_library_payload
    monkeypatch.setattr(server, 'INPUTS', tmp_path)
    monkeypatch.setattr(server, 'SESSIONS', tmp_path / 'sessions')
    _, _, _, backup = history_case()
    store = backup['WorkoutStore']
    store.setdefault('equipments', [])
    store.setdefault('accessoryEquipments', [])
    data = dict(format='workout-planning-v1', profileId='a', profileName='One', trainingData=backup)
    path = tmp_path / 'workout_mcp_example.json'
    server._write(path, data)
    assert path.name in server.list_workout_inputs()['files']
    assert server.list_backup_profiles(path.name)['profiles'][0]['profileId'] == 'a'
    assert _load_exercise_library_payload(str(path))['exerciseDefinitions']
    inspected = server.inspect_training_history(history_backup=path.name)
    assert inspected['historyFingerprint'] == TrainingHistory.from_file(path).fingerprint
    plan = dict(blocks=[], history_source=dict(profile_id='a'))
    assert server._selected_history(plan, path.name, None, None)['SetHistories'] == backup['SetHistories']
    server._write(path, dict(data, profileId='b'))
    with pytest.raises(ValueError, match='profile'):
        server._selected_history(plan, path.name, None, None)


def test_intake_distinguishes_long_term_practice_and_recent_timed_activity():
    equipment, _, _, backup = history_case()
    strength = backup['WorkoutHistories'][0]
    strength.update(endReason='COMPLETED', date=(date.today() - timedelta(days=120)).isoformat())
    backup['WorkoutHistories'].append(dict(strength, id='now', date=date.today().isoformat()))
    actual = backup['SetHistories'][0]
    backup['SetHistories'].extend([
        dict(actual, id='ramp', setData=dict(actual['setData'], subCategory='WarmupSet')),
        dict(actual, id='miss', skipped=True),
        dict(actual, id='timed', workoutHistoryId='now',
             setData=dict(type='TimedDurationSetData', startTimer=60000, endTimer=0)),
        dict(actual, id='not-executed', workoutHistoryId='now', setData=dict(actual['setData'], hasBeenExecuted=False)),
    ])
    history = TrainingHistory(backup)
    wire = compact_planner_request(_messages_for_api(
        [dict(role='user', content='Plan my week')], True, history, equipment))
    snapshot = next(m['content'] for m in wire if 'Current history snapshot: ' in m['content'])
    exposure = json.loads(snapshot.split('Current history snapshot: ')[1])['recordedExposure']
    assert exposure['strength']['workSets'] == 1
    assert exposure['strength']['last90Days']['days'] == 0
    assert exposure['timed']['last28Days']['sessions'] == 1


def test_full_backup_reuses_only_selected_profile_even_if_active_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(server, 'INPUTS', tmp_path)
    monkeypatch.setattr(server, 'SESSIONS', tmp_path / 'sessions')
    _, _, _, backup = history_case()
    backup['WorkoutHistories'][0].update(endReason='COMPLETED', date=date.today().isoformat())
    shared = backup.pop('WorkoutStore')
    backup['WorkoutStore'] = {}
    root = dict(activeProfileId='b', sharedStore=shared, profiles=[
        dict(profileId='a', profileName='One', backup=backup),
        dict(profileId='b', profileName='Two', backup=dict(backup, WorkoutHistories=[], SetHistories=[]))])
    name = 'backup.json'
    server._write(tmp_path/name, root)
    with pytest.raises(ValueError, match='profile'):
        server.inspect_training_history(name)
    plan = server.create_training_plan(periodization.PlanSpec(
        goals=['strength'], start_date=date.today(), weeks=6, sessions_per_week=2))
    def submit(folder, request):
        server._write(folder/'status.json', dict(status='failed'))
        return dict(session_id=folder.name)
    monkeypatch.setattr(server, '_submit', submit)
    pid = plan['plan_id']
    turn = server.generate_next_block(pid, 1, history_backup=name, profile='One')
    root['profiles'].reverse()
    server._write(tmp_path/name, root)
    assert server.inspect_training_history(plan_id=pid)['recordedExposure']['strength']['sessions'] == 1
    with pytest.raises(ValueError, match='profile'):
        server.inspect_training_history(plan_id=pid, profile='Two')
    server.detach_training_block(pid, 2, turn['session_id'])
    other = server.generate_next_block(pid, 3)
    assert server._read(server._folder(other['session_id'])/'backup.json')['WorkoutHistories'] == backup['WorkoutHistories']
