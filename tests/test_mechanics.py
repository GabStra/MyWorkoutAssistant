import json

import pytest

from exercise_library_generator_pkg.mechanics import FIELDS, assess, classify, screen
from test_catalogue_discovery import generate, gear


def profile(**changes):
    values = dict(position='standing', moving='arms', torso='braced', effort='dynamic',
                  attachment='hands', quantity='one', grip='fixed', retention='gripped',
                  path='arc', contacts=['feet'], features=['none'])
    return {**values, **changes}


def verdict(kind, supports=(), **changes):
    row = dict(id='id', equipmentId='p', requiredAccessoryEquipmentIds=list(range(len(supports))))
    items = {'p': dict(type=kind), **{i: dict(capabilities=c) for i, c in enumerate(supports)}}
    return assess([row], items, [profile(**changes)])[0]['status']


def test_rules_have_no_label_or_audit_dependency():
    assert verdict('BARBELL', grip='spreading') == 'REJECT'
    assert verdict('DUMBBELLS', grip='spreading', quantity='two') == 'PASS'
    assert verdict('DUMBBELL', quantity='two') == 'REJECT'
    assert verdict('DUMBBELL', quantity='unknown') == 'REVIEW'
    assert verdict('WEIGHTVEST', torso='supported', moving='legs') == 'REVIEW'
    assert verdict('WEIGHTVEST', torso='rises', moving='whole') == 'PASS'
    assert verdict('WEIGHTVEST', torso='braced', moving='static', effort='isometric') == 'PASS'
    assert verdict('CARDIO_MACHINE', features=['backward']) == 'REVIEW'


def test_accessory_capabilities_are_not_pooled():
    assert verdict('WEIGHTVEST', [['CORE_ROLLER'], ['ROLLER_FOOT_STRAPS']],
                   features=['rolling_feet'], moving='whole') == 'REVIEW'
    assert verdict('WEIGHTVEST', [['CORE_ROLLER', 'ROLLER_FOOT_STRAPS']],
                   features=['rolling_feet'], moving='whole') == 'PASS'


def test_model_never_sees_verdict_or_supply_and_cannot_decide_result():
    rows = [dict(id='secret', name='Movement', status='Hold', equipmentId='hidden')]
    def call(messages):
        data = json.loads(messages[-1]['content'])
        if 'vocabulary' in data:
            assert data['slots']['M0'] == dict(name='Movement', supports=[], questions=['objects', 'security'])
            return json.dumps({'M0': {'objects': 'two', 'security': 'held'}})
        assert data['slots'] == {'M0': {'name': 'Movement', 'supports': []}}
        return json.dumps({'M0': profile(quantity='two')})
    assert screen(rows, {'hidden': dict(type='DUMBBELL')}, call)[0]['status'] == 'REJECT'
    assert screen(rows, {}, lambda _: '{}')[0]['status'] == 'REVIEW'
    with pytest.raises(ValueError):
        classify([{}], lambda _: json.dumps({'M0': profile(grip='invalid')}))


def test_discovery_shadow_checks_actual_definition_without_changing_publication():
    equipment = dict(equipments=[gear('db', 'DUMBBELL')], accessoryEquipments=[])
    def inventory(client, messages, *args, **kwargs):
        rows = [dict(name='Dumbbell Curl', equipmentId='db', exerciseType='WEIGHT',
                     requiredAccessoryEquipmentIds=[], bodyWeightPercentage=None)]
        return json.dumps({'exercises': rows if 'exact equipmentId db' in messages[-1]['content'] else []})
    def model(*args, **kwargs):
        return json.dumps({'M0': [profile(quantity='two')[k] for k in FIELDS]})
    report = {}
    result = generate(equipment, inventory, use_catalogue=False, audit_passes=0,
                      mechanics_call=model, coverage_report=report)
    assert report['mechanics'][0]['status'] == 'REJECT'
    assert report['mechanics'][0]['id'] == result['exerciseDefinitions'][0]['id']
    assert report['execution'][0]['id'] == result['exerciseDefinitions'][0]['id']
    assert report['execution'][0]['status'] != 'PASS'
    reviewed, = report['catalogueReview']
    assert reviewed['findings'] == ['Movement uses 2 implement(s), inventory tracks 1']
    assert reviewed['evidenceGaps'] == reviewed['reasons'][1:]
    assert {k: v for k, v in reviewed.items() if k not in ('findings', 'evidenceGaps')} == report['execution'][0]


def test_quantity_binding_preserves_evidence_and_unknown():
    rows = [dict(id=str(n), equipmentId=key) for n, key in enumerate(['pair', 'db', 'pair', 'pair'])]
    items = {'pair': {'type': 'DUMBBELLS'}, 'db': {'type': 'DUMBBELL'}}
    results = assess(rows, items, [profile(quantity=q) for q in ('either', 'either', 'unknown', 'one')])
    assert [r['status'] for r in results] == ['PASS', 'PASS', 'REVIEW', 'REJECT']
    assert [r['binding']['quantity'] for r in results[:2]] == ['two', 'one']
    assert all(r['profile']['quantity'] == 'either' for r in results[:2])
    assert all('binding' not in r for r in results[2:])


def test_partial_retry_keeps_valid_siblings_and_restores_input_order():
    rows = [dict(id=str(i), name=f'Motion {i}') for i in range(7)]
    calls = []

    def model(messages):
        slots = json.loads(messages[-1]['content'])['slots']
        calls.append([v['name'] for v in slots.values()])
        return json.dumps({k: profile(position=('bad' if len(calls) == 1 and k == 'M3'
                                                else 'seated' if len(calls) == 2 else 'standing'))
                           for k in reversed(slots)})

    results = screen(rows, {}, model)
    assert [r['id'] for r in results] == [r['id'] for r in rows]
    assert len(calls) == 2 and calls[1] == [calls[0][3]]
    assert [r['name'] for r, v in zip(rows, results) if v['profile']['position'] == 'seated'] == calls[1]


def test_distinct_recheck_context_and_bounded_group_size():
    rows = [dict(id=str(i), name=f'Motion {i}', equipmentId='p') for i in range(17)]
    calls = {}

    def model(messages):
        slots = json.loads(messages[-1]['content'])['slots']
        if 'questions' in slots['M0']:
            return json.dumps({k: dict(objects='two', security='held') for k in slots})
        calls.setdefault(messages[0]['content'], []).append(list(slots.values()))
        return json.dumps({k: profile(quantity='two') for k in slots})

    results = screen(rows, {'p': {'type': 'DUMBBELL'}}, model)
    first, second = calls.values()
    assert max(map(len, first)) == 7 and max(map(len, second)) == 3
    assert [v for g in first for v in g] != [v for g in second for v in g]
    assert all(r['repeatedReasons'] == r['reasons'] for r in results)


def test_targeted_observations_require_compatible_geometry():
    from exercise_library_generator_pkg.mechanics import refine_results
    items = {'p': dict(type='BARBELL')}
    rows = [dict(id=str(n), equipmentId='p') for n in range(2)]
    initial = assess(rows, items, [profile(), profile(moving='whole', path='vertical')])
    answers = {r['id']: dict(spacing='wider', clearance='clear') for r in rows}
    final = refine_results(rows, items, initial, answers)
    assert [r['status'] for r in final] == ['REJECT', 'PASS']
    assert final[0]['initialProfile']['grip'] == 'fixed'
    assert final[0]['profile']['grip'] == 'spreading'
    assert initial[0]['profile']['grip'] == 'fixed'


def test_followup_count_does_not_override_bare_title():
    from exercise_library_generator_pkg.mechanics import refine_results
    items = {'p': dict(type='DUMBBELLS')}
    rows = [dict(id='x', equipmentId='p'), dict(id='y', equipmentId='p',
            planningProfile=dict(inferred=dict(executionCue='Carry one object in the right hand.')))]
    initial = assess(rows, items, [profile(quantity='either') for _ in rows])
    answers = {r['id']: dict(objects='one', security='held') for r in rows}
    final = refine_results(rows, items, initial, answers)
    assert [r['status'] for r in final] == ['PASS', 'REJECT']


def test_isolated_mechanics_preserves_each_request_through_focused_rechecks():
    rows = [dict(id=str(i), name=f'Motion {i}', equipmentId='p') for i in range(3)]
    requests = []

    def model(messages):
        data = json.loads(messages[-1]['content'])
        assert list(data['slots']) == ['M0']
        requests.append(json.dumps(messages))
        if 'vocabulary' in data:
            return json.dumps({'M0': dict(objects='two', security='held')})
        return json.dumps({'M0': profile(quantity='two')})

    def run(group):
        return screen(group, {'p': {'type': 'DUMBBELL'}}, model, 2, isolated_reviews=True)

    expected = [run([r])[0] for r in rows]
    assert len(requests) == 4 * len(rows)
    baseline = sorted(requests)
    requests.clear()
    assert run(rows[::-1]) == expected[::-1]
    assert sorted(requests) == baseline


def test_isolated_malformed_profile_does_not_repeat_cached_failure():
    from exercise_library_generator_pkg.mechanics import _run_batches, PROMPT
    row = dict(id='r', name='Test movement', equipmentId='p')
    calls = []

    def model(messages):
        calls.append(messages[0]['content'])
        return '{}' if calls[-1] == PROMPT else json.dumps(dict(M0=profile()))

    result, = _run_batches([row], {'p': dict(type='DUMBBELL')}, model, 1, PROMPT, 1)
    assert len(calls) == 2 and calls[0] != calls[1]
    assert result['profile'] == profile()


def test_slot_envelopes_never_guess_a_batch_or_accept_mixed_answers():
    from exercise_library_generator_pkg.mechanics import slot_answers
    one = {'M0': {}}
    response = dict(issue='none', reason='')
    for value in (response, {'M0': response}, {'slots': {'M0': response}},
                  {'type': 'json_object', 'slots': {'M0': response}}):
        assert slot_answers(json.dumps(value), one) == {'M0': response}
    for answer in ('{"M0":{},"M0":{}}', '{"M1":{}}', '{"slots":{"M0":{}},"issue":"none"}',
                   '{"M0":{},"issue":"none"}', '[]'):
        with pytest.raises(ValueError):
            slot_answers(answer, one)
    with pytest.raises(ValueError):
        slot_answers(json.dumps(response), {'M0': {}, 'M1': {}})
