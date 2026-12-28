import json
import sys

import pytest

from exercise_library_generator_pkg import generator as g
from exercise_library_generator_pkg.discovery import check_publication, discover
from exercise_library_generator_pkg.inventory_cache import InventoryCache
from test_exercise_library_generator_e2e import _definition_response, _generator_review_response


def gear(item_id, kind, *capabilities):
    return dict(id=item_id, type=kind, name=item_id.title(), capabilities=list(capabilities))


def closed_trace(data):
    from test_movement_trace import phase, trace
    return json.dumps({k: trace(phase(), phase(action='lower', elbows='bent')) for k in data['slots']})


def proposal_plan(contact):
    return dict(position='standing', bearing='none', pattern='isolation', laterality='bilateral',
                target='chest', contact=contact, actions=[['elbow', 'flexion']], prescription='repetitions')


def test_requirements_bind_to_distinct_supports_and_one_cable():
    equipment = dict(equipments=[
        gear('bar', 'BARBELL'), gear('cable', 'PLATELOADEDCABLE', 'ADJUSTABLE_PULLEY'),
        gear('other', 'PLATELOADEDCABLE', 'ROPE_ATTACHMENT')],
        accessoryEquipments=[gear('bench', 'ACCESSORY', 'ADJUSTABLE_BENCH')])
    matches, excluded = discover(equipment)
    assert {'Incline Barbell Bench Press', 'Cable Rope Pushdown'}.isdisjoint(x['name'] for x in matches)
    assert any(x['missing'] == ['RACKED_BAR_SUPPORT'] for x in excluded)
    equipment['accessoryEquipments'].append(gear('rack', 'ACCESSORY', 'RACKED_BAR_SUPPORT'))
    station = equipment['equipments'][1]['capabilities']
    station.append('ROPE_ATTACHMENT')
    matches, _ = discover(equipment)
    assert {'Cable Rope Pushdown', 'Cable Hammer Curl'}.isdisjoint(x['name'] for x in matches)
    station.extend(['HIGH_PULLEY', 'LOW_PULLEY'])
    matches, _ = discover(equipment)
    by_name = {row['name']: row for row in matches}
    assert by_name['Incline Barbell Bench Press']['requiredAccessoryEquipmentIds'] == ['bench', 'rack']
    assert by_name['Cable Rope Pushdown']['equipmentId'] == 'cable'
    assert by_name['Cable Hammer Curl']['equipmentId'] == 'cable'


def test_offline_preview_requires_no_credentials(monkeypatch, tmp_path, capsys):
    path = tmp_path / 'gear.json'
    path.write_text(json.dumps(dict(equipments=[gear('vest', 'WEIGHTVEST')],
                                    accessoryEquipments=[gear('rings', 'ACCESSORY', 'GYMNASTIC_RINGS')])))
    monkeypatch.setattr(sys, 'argv', ['generate', '--equipment-file', str(path), '--preview-catalogue'])
    monkeypatch.setattr(g, '_resolve_api_key', lambda: pytest.fail('must be offline'))
    g.main()
    preview = json.loads(capsys.readouterr().out)
    rows = {row['name']: row for row in preview['matches']}
    assert rows['Ring Dip']['equipmentId'] is None
    assert rows['Weighted Vest Ring Dip']['equipmentId'] == 'vest'
    assert rows['Weighted Vest Ring Dip']['requiredAccessoryEquipmentIds'] == ['rings']
    assert 'Pull-Up' not in rows


def generate(equipment, inventory, **kwargs):
    def emit(client, messages, *args, **kw):
        return _definition_response(messages, lambda row: dict(row, muscleGroups=['FRONT_CHEST'],
                                                                secondaryMuscleGroups=[]))
    return g.generate_exercise_library(None, equipment, inventory_call=inventory, chat_call=emit,
                                       reasoner_call=_generator_review_response, max_workers=2, **kwargs)


def test_combined_discovery_cache_and_report(tmp_path):
    equipment = dict(equipments=[gear('vest', 'WEIGHTVEST')], accessoryEquipments=[])
    cache = InventoryCache(tmp_path, 'test')
    calls = []

    def inventory(client, messages, *args, **kwargs):
        prompt = messages[-1]['content']
        calls.append(prompt)
        if 'exact equipmentId vest' not in prompt:
            return '{"exercises":[]}'
        assert 'Weighted Vest Squat' in prompt
        return json.dumps({'exercises': [
            dict(name=name, exerciseType='BODY_WEIGHT', equipmentId='vest',
                 requiredAccessoryEquipmentIds=[], bodyWeightPercentage=75)
            for name in ['Weighted Vest Squat', 'Weighted Vest Step-Back Lunge', 'Weighted Vest Push Up']
        ]})

    report = {}
    first = generate(equipment, inventory, coverage_report=report, inventory_cache=cache)
    assert len(calls) == 4
    assert sum('Existing inventory to audit' in call for call in calls) == 2
    assert report['filtered'] and report['unresolved'] == []
    assert 'Weighted Vest Step-Back Lunge' in report['published']
    assert len(report['published']) == 4
    assert next(row for row in first['exerciseDefinitions'] if row['name'] == 'Weighted Vest Squat')['bodyWeightPercentage'] == 100
    second = generate(equipment, inventory, coverage_report=report, inventory_cache=cache)
    assert first == second and len(calls) == 4
    assert all(scope['cacheHit'] for scope in report['inventoryScopes'])


def test_user_scope_is_respected_and_rejections_are_reported():
    equipment = dict(equipments=[gear('bar', 'BARBELL')], accessoryEquipments=[])
    report = {}

    def inventory(client, messages, *args, **kw):
        if 'exact equipmentId bar' not in messages[-1]['content']:
            return '{"exercises":[]}'
        return json.dumps({'exercises': [
            dict(name='Barbell Curl', exerciseType='WEIGHT', equipmentId=key,
                 requiredAccessoryEquipmentIds=[], bodyWeightPercentage=None)
            for key in ('bar', 'unknown')
        ]})

    generate(equipment, inventory, request='Only curls', audit_passes=0, coverage_report=report)
    assert report['published'] == ['Barbell Curl']
    assert not report['catalogueEnabled']
    assert report['inventoryScopes'][1]['rejected']


def test_review_cannot_substitute_or_duplicate_configuration():
    equipment = dict(equipments=[gear('db', 'DUMBBELL')])
    row = dict(name='Dumbbell Curl', exerciseType='WEIGHT', equipmentId='db', requiredAccessoryEquipmentIds=[])
    alias = dict(row, name='Single-Dumbbell Curl')
    with pytest.raises(ValueError, match='Conflicting exercise'):
        check_publication([row, alias], [row, alias], equipment)
    with pytest.raises(ValueError, match='differs from validated inventory'):
        check_publication([row], [dict(row, equipmentId=None)], equipment)


def test_repeated_stations_have_stable_distinct_labels():
    equipment = dict(equipments=[dict(gear(key, 'DUMBBELLS'), name='Home Pair') for key in ['b', 'a']])
    rows, _ = discover(equipment)
    retained, filtered = g._normalize_and_filter_candidates(rows, equipment)
    assert not filtered
    g._validate_final_definition_semantics(retained, equipment)
    assert {row['name'] for row in retained if row['name'].startswith('Dumbbell Floor Press')} == {
        'Dumbbell Floor Press (Home Pair 1)', 'Dumbbell Floor Press (Home Pair 2)'}


def test_only_changed_station_is_regenerated_and_drafts_are_revalidated(tmp_path):
    equipment = dict(equipments=[gear(key, 'PLATELOADEDCABLE', 'HIGH_PULLEY', 'ROPE_ATTACHMENT')
                                 for key in ['first', 'second']], accessoryEquipments=[])
    cache = InventoryCache(tmp_path, 'model')
    report = {}

    def inventory(*args, **kw):
        return '{"exercises":[]}'

    def run():
        return generate(equipment, inventory, audit_passes=0, coverage_report=report, inventory_cache=cache)

    initial = run()
    assert report['draftCacheHits'] == 0
    equipment['equipments'][1]['capabilities'].append('LOW_PULLEY')
    changed = run()
    assert [s['cacheHit'] for s in report['inventoryScopes']] == [True, True, False]
    assert report['draftCacheHits'] == len(initial['exerciseDefinitions']) // 2
    assert len(changed['exerciseDefinitions']) > len(initial['exerciseDefinitions'])
    assert run() == changed
    assert report['draftCacheHits'] == len(changed['exerciseDefinitions'])
    for path in (tmp_path / 'drafts').glob('*.json'):
        cache.put_draft(path, dict(name='Unrelated movement'))
    assert run() == changed
    assert report['draftCacheHits'] == 0


def test_cli_publishes_separate_coverage_report_and_reuses_drafts(monkeypatch, tmp_path):
    source, output = tmp_path / 'gear.json', tmp_path / 'library.json'
    source.write_text(json.dumps(dict(equipments=[], accessoryEquipments=[
        gear('rings', 'ACCESSORY', 'GYMNASTIC_RINGS')])))
    monkeypatch.setattr(sys, 'argv', [
        'generate', '--equipment-file', str(source), '--output-file', str(output),
        '--structured-discovery', '--inventory-cache-dir', str(tmp_path / 'cache'), '--max-definitions', '2',
        '--review-checkpoint-file', str(tmp_path / 'checkpoint.json')])
    monkeypatch.setattr(g, '_resolve_api_key', lambda: 'offline')
    monkeypatch.setattr(g, 'OpenAI', lambda **kw: object())
    monkeypatch.setattr(g, 'test_connection', lambda *args, **kw: (True, None))
    generate_library = g.generate_exercise_library
    calls = []

    def offline(client, messages, *args, **kwargs):
        prompt = messages[-1]['content']
        if '"library":' in prompt and '"options":' in prompt:
            calls.append('coverage')
            return json.dumps(dict.fromkeys(json.loads(prompt)['options']))
        if '"options":' in prompt and '"scope":' in prompt:
            calls.append('inventory')
            return '{"selected":[]}'
        if 'User scope request:' in prompt:
            calls.append('inventory')
            return '{"exercises":[]}'
        if 'Candidates:\n' in prompt or 'Candidate:\n' in prompt:
            calls.append('emission')
            return _definition_response(messages, lambda row: dict(row, muscleGroups=['FRONT_CHEST'],
                                                                   secondaryMuscleGroups=[]))
        data = json.loads(prompt)
        if 'verdict' in data.get('fields', {}):
            calls.append('planning')
            return json.dumps({'M0': dict(verdict='uncertain', left='', right='', reason='Unclear comparison')})
        if 'slots' in data:
            calls.append('planning')
            return closed_trace(data)
        if 'movements' in data:
            calls.append('planning')
            cues = dict(setupCue='Grip the rings.', executionCue='Move under control.')
            if 'requiredCues' in data:
                return json.dumps({'M0': dict.fromkeys(data['requiredCues'], 'ok')})
            if 'proposals' in data:
                return json.dumps({key: list(cues) for key in data['movements']})
            return json.dumps({key: dict(cues, executionCue=slot['name'] + ' and return.', movementPlan=dict(
                position='hanging', bearing='hang', contact='body', pattern='vertical_pull',
                laterality='bilateral', target='chest', actions=[['elbow', 'flexion']],
                prescription=slot['planChoices']['prescription'][-1])) for key, slot in data['movements'].items()})
        calls.append('review')
        return _generator_review_response(client, messages, '', show_loading=False)

    def run(*args, **kwargs):
        return generate_library(*args, **kwargs, inventory_call=offline, reasoner_call=offline, chat_call=offline)

    def strict(client, messages, *, output_schema, **kwargs):
        if set(output_schema['properties']) <= {'grip', 'placement'}:
            assert set(json.loads(messages[-1]['content'])) == {'name'}
            return json.dumps(dict.fromkeys(output_schema['properties'], 'unknown')), None, None
        assert set(json.loads(messages[-1]['content'])) == {'setupCue', 'executionCue'}
        calls.append('planning')
        if 'events' in output_schema['properties']:
            return json.dumps({k: [] if k == 'events' else field['enum'][0]
                               for k, field in output_schema['properties'].items()}), None, None
        if 'actions' in output_schema['properties']:
            result = dict(actions=['shoulder.extension'], fixed=[], drivers=['chest'], braces=[],
                          pattern='vertical_pull', position='hanging', laterality='bilateral',
                          support='suspended', bench='unknown', grip='unknown', stance='unknown', loadSite='body')
            return json.dumps(result), None, None
        result = json.loads(closed_trace({'slots': {'M0': {}}}))['M0']
        for phase, role in zip(result['phases'], ('effort', 'return')):
            phase.update(role=role, travel='unknown', supportHands='2', handoff='no')
        from jsonschema import validate
        validate(result, output_schema)
        return json.dumps(result), None, None

    monkeypatch.setattr('workout_generator_pkg.api_client.call_model', strict)
    monkeypatch.setattr(g, 'generate_exercise_library', run)
    monkeypatch.setattr(g, 'json_call_chat_max_with_loading', offline)
    monkeypatch.setattr(g, 'json_call_reasoner_only_with_loading', offline)
    g.main()
    library = json.loads(output.read_text())
    assert len(library['exerciseDefinitions']) == 2
    assert 'generationFailures' not in library and 'catalogueMatches' not in library
    assert all('planningProfile' in row for row in library['exerciseDefinitions'])
    assert set(calls) == {'inventory', 'emission', 'review', 'planning', 'coverage'}
    calls.clear()
    g.main()
    assert json.loads(output.read_text()) == library
    report = json.loads((tmp_path / 'library.coverage.json').read_text())
    assert report['draftCacheHits'] == 2 and report['capped']
    assert report['published'] == [row['name'] for row in library['exerciseDefinitions']]
    assert calls == []  # Validated drafts, decisions and profiles all match.


def test_discovery_checks_actual_planning_output_before_publication(monkeypatch):
    equipment = dict(equipments=[gear('db', 'DUMBBELL')], accessoryEquipments=[])
    def inventory(client, messages, *args, **kwargs):
        names = ['Dumbbell Curl', 'Dumbbell Push Press'] if 'exact equipmentId db' in messages[-1]['content'] else []
        return json.dumps({'exercises': [dict(name=name, equipmentId='db', exerciseType='WEIGHT',
            requiredAccessoryEquipmentIds=[], bodyWeightPercentage=None) for name in names]})

    def propose(_, messages, *args, **kwargs):
        return json.dumps({'M0': {'movementPlan': proposal_plan('grip'), 'setupCue': 'Hold one dumbbell.', 'executionCue': 'Bend your elbow.'},
                           'M1': {'movementPlan': proposal_plan('grip'), 'setupCue': 'Hold dumbbells at both shoulders.', 'executionCue': 'Press overhead.'}})

    def review(_, messages, *args, **kwargs):
        data = json.loads(messages[-1]['content'])
        if 'slots' in data:
            return closed_trace(data)
        if 'requiredCues' in data:
            return json.dumps({'M0': dict.fromkeys(data['requiredCues'], 'ok')})
        return json.dumps(dict.fromkeys(data['proposals'], ['setupCue', 'executionCue']))

    report = {}
    snapshots = []
    result = generate(equipment, inventory, use_catalogue=False, audit_passes=0,
                      planning_calls=(propose, review), coverage_report=report,
                      review_checkpoint_callback=snapshots.append)
    assert report['published'] == ['Dumbbell Curl']
    assert report['unresolved'] == ['Dumbbell Push Press']
    assert report['equipmentFlags'][0]['stage'] == 'planning'
    assert snapshots[-1]['reviewStatus'] == 'COMPLETE'
    assert snapshots[-1]['exerciseDefinitions'] == result['exerciseDefinitions']
    assert len(result['exerciseDefinitions']) == 1

    monkeypatch.setattr('exercise_library_generator_pkg.discovery.discover', lambda _: ([], []))
    replay = {}

    def reword(_, messages, *args, **kwargs):
        slot = json.loads(messages[-1]['content'])['movements']['M0']
        assert slot['fixedPlan'] == proposal_plan('grip')
        return json.dumps({'M0': dict(movementPlan=proposal_plan('pedals'),
                                     setupCue='Grip the dumbbell.', executionCue='Bend and straighten the elbow.')})

    regenerated = generate(equipment, lambda *a, **kw: '{"exercises":[]}', audit_passes=0,
                           movement_inventory=result, inventory_archives=[('checked', report)],
                           planning_calls=(reword, review), coverage_report=replay)
    row, = regenerated['exerciseDefinitions']
    assert replay['movementPlans'][row['id']]['equipment']['contact'] == 'grip'
    assert row['planningProfile']['inferred']['setupCue'] == 'Grip the dumbbell.'



def test_publication_requires_explicit_cable_attachment_without_optional_audit():
    line = gear('line', 'PLATELOADEDCABLE', 'SINGLE_HANDLE_ATTACHMENT', 'ADJUSTABLE_PULLEY')
    equipment = dict(equipments=[line], accessoryEquipments=[])

    def inventory(_, messages, *args, **kwargs):
        names = ['Cable Curl', 'Cable Row'] if 'exact equipmentId line' in messages[-1]['content'] else []
        return json.dumps(dict(exercises=[dict(name=name, equipmentId='line', exerciseType='WEIGHT',
            requiredCapabilities=['ADJUSTABLE_PULLEY', 'SINGLE_HANDLE_ATTACHMENT'],
            requiredAccessoryEquipmentIds=[], bodyWeightPercentage=None) for name in names]))

    def planning(_, messages, *args, **kwargs):
        data = json.loads(messages[-1]['content'])
        if 'slots' in data:
            return closed_trace(data)
        if 'requiredCues' in data:
            return json.dumps({'M0': dict.fromkeys(data['requiredCues'], 'ok')})
        if 'proposals' in data:
            return json.dumps({key: list(v) for key, v in data['proposals'].items()})
        setups = {'Cable Curl': 'Grip the straight bar.', 'Cable Row': 'Grip the handle.'}
        return json.dumps({key: dict(movementPlan=proposal_plan('handle'), setupCue=setups[row['name']], executionCue='Pull under control.')
                           for key, row in data['movements'].items()})

    report = {}
    generate(equipment, inventory, use_catalogue=False, audit_passes=0,
             planning_calls=(planning, planning), coverage_report=report)
    assert report['published'] == ['Cable Row']
    assert 'STRAIGHT_BAR_ATTACHMENT' in report['semanticDiscards'][0]
