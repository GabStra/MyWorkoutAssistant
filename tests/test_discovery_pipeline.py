from threading import Event

import pytest

from exercise_library_generator_pkg import generator as g, structured_discovery as discovery
from exercise_library_generator_pkg.inventory_cache import InventoryCache
from test_catalogue_discovery import gear
from test_exercise_library_generator_e2e import _definition_response, _generator_review_response


def test_fast_discovery_overlap_and_interrupted_resume(tmp_path, monkeypatch):
    equipment = dict(equipments=[gear('bar', 'BARBELL')], accessoryEquipments=[])
    cache = InventoryCache(tmp_path, 'offline')
    emitted = Event()
    resumed = Event()
    calls = []

    def scope(equipment, allowed, request, description, existing, invoke, receipt, **kwargs):
        if not allowed:
            if not emitted.wait(4):
                raise AssertionError('Slow scope prevented independent draft emission')
            if not resumed.is_set():
                raise RuntimeError('interrupted')
            return []
        answer = discovery._ask(invoke, 'choose', {}, ['selected'])
        assert answer == {'selected': ['candidate']}
        return [g._validate_candidate(dict(name='Barbell Curl', exerciseType='WEIGHT', equipmentId='bar',
                     requiredAccessoryEquipmentIds=[], bodyWeightPercentage=None), equipment)]

    def fast(client, messages, *args, **kwargs):
        if messages[0]['content']=='choose':
            calls.append('fast')
            return '{"selected":["candidate"]}'
        calls.append('draft')
        result = _definition_response(messages, lambda row: dict(row, muscleGroups=['FRONT_CHEST'],
                                                                  secondaryMuscleGroups=[]))
        emitted.set()
        return result

    monkeypatch.setattr(discovery, 'discover_scope', scope)
    options = dict(audit_passes=0, structured_discovery=True, use_catalogue=False, inventory_cache=cache,
                   max_workers=2, chat_call=fast, reasoner_call=_generator_review_response)
    with pytest.raises(ValueError, match='interrupted'):
        g.generate_exercise_library(None, equipment, **options)
    assert calls == ['fast','draft']
    assert list(tmp_path.glob('drafts/*.pending.json'))
    resumed.set()
    result = g.generate_exercise_library(None, equipment, **options)
    assert calls == ['fast','draft']
    assert [r['name'] for r in result['exerciseDefinitions']] == ['Barbell Curl']


def test_discovery_routes_only_disputes_and_retries_to_reasoning(monkeypatch):
    equipment = dict(equipments=[], accessoryEquipments=[])
    routes = []

    def scope(equipment, allowed, request, description, existing, invoke, receipt, **kwargs):
        assert discovery._ask(invoke, 'choose', {}, ['selected']) == {'selected': []}
        assert discovery._ask(invoke, 'verify', {}, ['selected'], disputed=True) == {'selected': []}
        assert invoke([]) == '{"selected":[]}'
        return []

    def fast(*args, **kwargs):
        routes.append('fast')
        return '{}'

    def reason(*args, **kwargs):
        routes.append('reason')
        return '{"selected":[]}'

    monkeypatch.setattr(discovery, 'discover_scope', scope)
    with pytest.raises(ValueError, match='did not identify'):
        g.generate_exercise_library(None, equipment, use_catalogue=False, structured_discovery=True,
                                    audit_passes=0, chat_call=fast, reasoner_call=reason)
    assert routes == ['fast','reason','reason','reason']


def test_only_unambiguous_singleton_verdict_can_omit_its_wrapper():
    from exercise_library_generator_pkg.planning_profiles import _response

    def reply(content):
        return lambda *args, **kwargs: content

    data = dict(requiredCues=['setupCue', 'executionCue'])
    raw = '{"setupCue":"ok","executionCue":"missing reset"}'
    assert _response(reply(raw), None, '', data, {'M0': {}}) == {
        'M0': {'setupCue': 'ok', 'executionCue': 'missing reset'}}
    assert _response(reply('["support"]'), None, '', {'proposals': {'M0': {'support': 'floor'}}},
                     {'M0': {}}) == {'M0': ['support']}
    for bad, slots in [(raw, {'M0': {}, 'M1': {}}), ('{"M1":' + raw + '}', {'M0': {}}),
                       ('{"setupCue":"ok"}', {'M0': {}})]:
        with pytest.raises(ValueError, match='current exercise slots'):
            _response(reply(bad), None, '', data, slots)


def test_single_cue_review_requests_only_decisions_even_on_retry():
    from exercise_library_generator_pkg.planning_profiles import _response

    prompts = []

    def review(client, messages, *args, **kwargs):
        prompts.append(messages[0]['content'])
        return '{}' if len(prompts) == 1 else '{"setupCue":"ok","executionCue":"ok"}'

    result = _response(review, None, '', dict(requiredCues=['setupCue', 'executionCue']), {'M7': {}})
    assert list(result) == ['M7']
    assert all('without a slot wrapper' in prompt for prompt in prompts)
    assert prompts[-1].endswith('setupCue, executionCue')
