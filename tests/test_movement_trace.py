import json

import pytest

from exercise_library_generator_pkg import movement_trace as mt


def phase(**changes):
    return dict(dict(path='unknown', owner='unknown', position='standing', elbows='straight', action='push',
                     drivers=['triceps'], braces=['abs']), **changes)


def trace(*phases, **changes):
    return dict(dict(actor='unknown', owner='unknown', position='standing', elbows='bent', contacts=[], phases=list(phases) or [phase()]), **changes)


def row(**changes):
    return dict(dict(id='r', equipmentId='x', muscleGroups=['FRONT_TRICEPS'], name='Hidden label',
                     planningProfile=dict(inferred=dict(setupCue='Get ready.', executionCue='Move.',
                                                        jointAction='Hidden claim.'))), **changes)


@pytest.mark.parametrize('bad', [
    trace(phases=[]), trace(contacts=['invented']), trace(phase(drivers=['abs'])),
    trace(phase(position='impossible')), trace(phase(action='diagnosis')), trace(extra=True),
    trace(phase(braces=[{}])), trace(phase(elbows=None)),
])
def test_bad_observations_rejected(bad):
    assert not mt._valid_trace(bad)


def test_same_contact_words_do_not_imply_same_hardware():
    items = {'x': dict(type='PLATELOADEDCABLE', capabilities=['SINGLE_HANDLE_ATTACHMENT']),
             'other': dict(capabilities=['DUAL_HANDLE_SUPPLY'])}
    r = row(requiredAccessoryEquipmentIds=['other'])
    assert not list(mt.conflicts(r, items, trace(contacts=['cable_grip'])))
    assert 'DUAL_HANDLE_SUPPLY' in next(mt.conflicts(r, items, trace(contacts=['two_handles'])))
    items['x']['capabilities'].append('DUAL_HANDLE_SUPPLY')
    assert not list(mt.conflicts(r, items, trace(contacts=['two_handles'])))
    assert not list(mt.conflicts(r, {}, trace(contacts=['free_bar'])))
    assert 'PULL_UP_BAR' in next(mt.conflicts(r, {}, trace(contacts=['fixed_hang_bar'])))


def test_order_and_roles_are_evaluated_across_the_whole_rep():
    r = row(muscleGroups=['FRONT_ABS'])
    lower = phase(action='lower', elbows='bent', drivers=['abs'], braces=[])
    bad = trace(phase(), lower, elbows='straight')
    assert len(list(mt.conflicts(r, {}, bad))) == 1
    assert not list(mt.conflicts(r, {}, trace(lower, phase(), elbows='straight')))
    assert not list(mt.conflicts(r, {}, trace()))
    supported = trace(phase(position='supported'), position='supported')
    assert 'stabilizes' in next(mt.conflicts(r, {}, supported))
    assert not list(mt.conflicts(r, {}, trace(phase(action='hold'))))


def test_blind_agreement_and_incomplete_verification():
    replies = iter([trace(elbows='straight'), trace(), trace(elbows='straight'),
                    trace(elbows='straight'), trace(elbows='straight')])

    def call(messages):
        slots = json.loads(messages[-1]['content'])['slots']
        assert slots == {'M0': {'setupCue': 'Get ready.', 'executionCue': 'Move.'}}
        return json.dumps({'M0': next(replies, {})})

    assert not mt.assess([row()], {}, call, 1)['r']['findings']
    assert 'straight elbows' in mt.assess([row()], {}, call, 1)['r']['findings'][0]
    assert 'Incomplete' in mt.assess([row()], {}, call, 1)['r']['findings'][0]


def test_supine_push_requires_resistance_and_a_cable_is_not_always_a_bar():
    push = phase(position='supine', drivers=['chest', 'triceps'])
    movement = trace(push, position='supine', contacts=['back_pad'])
    assert 'resisting hand contact' in next(mt.conflicts(row(equipmentId=None), {}, movement))
    assert not list(mt.conflicts(row(), {'x': dict(type='DUMBBELL')}, movement))
    band = row(equipmentId=None, requiredAccessoryEquipmentIds=['band'])
    assert not list(mt.conflicts(band, {'band': dict(capabilities=['RESISTANCE_BAND'])}, movement))
    # A model-inferred handheld implement cannot supply missing inventory.
    movement['contacts'].append('free_bar')
    assert list(mt.conflicts(row(equipmentId=None), {}, movement))
    equipment = {'x': dict(type='PLATELOADEDCABLE')}
    line = trace(contacts=['cable_bar'])
    assert not list(mt.conflicts(row(), equipment, line))
    r = row()
    r['planningProfile']['inferred']['setupCue'] = 'Grip the straight bar.'
    assert 'STRAIGHT_BAR_ATTACHMENT' in next(mt.conflicts(r, equipment, line))


def test_path_is_typed_and_legacy_evidence_is_replay_only():
    assert mt._valid_trace(trace(phase(path='flexes'), actor='knee'), legacy=False)
    assert not mt._valid_trace(trace(phase(path='flexes'), actor='load'))
    assert not mt._valid_trace(trace(phase(path=[]), actor='load'))
    assert not mt._valid_trace(trace(phase(owner='three')))
    old = trace()
    del old['actor'], old['owner'], old['phases'][0]['path'], old['phases'][0]['owner']
    assert mt._valid_trace(old) and not mt._valid_trace(old, legacy=False)


def test_strict_retry_assigns_exclusive_roles_without_leaking_the_plan(monkeypatch):
    from jsonschema import validate
    calls = []
    def submit(client, messages, *, output_schema, **options):
        data = json.loads(messages[-1]['content'])
        assert 'Hidden' not in messages[-1]['content']
        calls.append(output_schema)
        p = phase(role='effort', travel='up', supportHands='0', handoff='no', braces=['triceps', 'abs'])
        if len(calls) == 2:
            assert data.pop('proposed') == trace(p)
            assert output_schema['properties']['roles']['required'] == ['triceps']
            value = dict(roles=dict(triceps='driver'))
        else:
            value = trace(p)
        assert set(data) == {'setupCue', 'executionCue'}
        validate(value, output_schema)
        return json.dumps(value), None, None
    monkeypatch.setattr('workout_generator_pkg.api_client.call_model', submit)
    result = mt.collect([row()], mt.TraceReader(None), 1)
    assert len(calls) == 2
    assert result['r']['phases'][0]['drivers'] == ['triceps']
    assert result['r']['phases'][0]['braces'] == ['abs']


@pytest.mark.parametrize('bad', ['flexes', 'bogus', None])
def test_local_path_repair_freezes_actor_and_other_phases(monkeypatch, bad):
    from jsonschema import validate, ValidationError
    from workout_generator_pkg.api_client import StructuredResponseError

    up = phase(role='effort', travel='up', supportHands='0', handoff='no', path='rises')
    down = dict(up, role='return', travel='down', path=bad)
    if bad is None:
        del down['path']
    proposed = trace(up, down, actor='load')
    requests = []

    def submit(client, messages, *, output_schema, **options):
        requests.append(output_schema)
        if len(requests) == 1:
            try:
                validate(proposed, output_schema)
            except ValidationError as error:
                exc = StructuredResponseError(json.dumps(proposed), error)
                exc.diagnostics = {}
                raise exc
            return json.dumps(proposed), None, None
        assert output_schema['required'] == ['path']
        assert 'flexes' not in output_schema['properties']['path']['enum']
        assert 'phase 2' in messages[0]['content']
        return '{"path":"descends"}', None, None

    monkeypatch.setattr('workout_generator_pkg.api_client.call_model', submit)
    result = mt.collect([row()], mt.TraceReader(None), 1)
    assert len(requests) == 2
    assert result['r'] == trace(up, dict(down, path='descends'), actor='load')


def test_failed_local_repair_never_falls_through_to_third_call(monkeypatch):
    calls = []

    def submit(client, messages, **options):
        calls.append(options)
        if len(calls) == 1:
            return json.dumps(trace(phase(path='flexes', role='effort', travel='up',
                                          supportHands='0', handoff='no'), actor='load')), None, None
        return '{"path":"flexes"}', None, None

    monkeypatch.setattr('workout_generator_pkg.api_client.call_model', submit)
    assert not mt.collect([row()], mt.TraceReader(None), 1)
    assert len(calls) == 2
