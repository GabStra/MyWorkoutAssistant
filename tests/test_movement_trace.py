import json

import pytest

from exercise_library_generator_pkg import movement_trace as mt


def phase(**changes):
    return dict(dict(position='standing', elbows='straight', action='push',
                     drivers=['triceps'], braces=['abs']), **changes)


def trace(*phases, **changes):
    return dict(dict(position='standing', elbows='bent', contacts=[], phases=list(phases) or [phase()]), **changes)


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
