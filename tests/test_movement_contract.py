import json

import pytest

from exercise_library_generator_pkg.movement_contract import (
    CAPABILITIES, REQUIREMENTS, apply_contracts, audit, missing_requirements,
)


def request(**changes):
    return {**dict(supports=[], connections=[], hand_loads='flexible'), **changes}


def example():
    row = dict(id='sample', name='Standing resisted movement', exerciseType='WEIGHT',
               muscleGroups=['BACK_GLUTEAL'], equipmentId='line', requiredAccessoryEquipmentIds=[])
    items = {'line': dict(id='line', type='PLATELOADEDCABLE', name='Private machine',
                          capabilities=['SINGLE_HANDLE_ATTACHMENT']),
             'other': dict(id='other', type='PLATELOADEDCABLE', capabilities=['ANKLE_STRAP_ATTACHMENT'])}
    return row, items


def test_vocabulary_and_same_device_capabilities():
    row, items = example()
    assert set(CAPABILITIES) == set((REQUIREMENTS['supports'] + ' ' + REQUIREMENTS['connections']).split())
    row['requiredAccessoryEquipmentIds'] = ['other']
    items['line']['capabilities'].append('SECOND_CABLE_STATION')
    items['other']['capabilities'].append('DUAL_HANDLE_SUPPLY')
    req = request(connections=['ankle_cuff', 'two_lines'])
    assert missing_requirements(row, items, req) == ['ankle_cuff', 'two_lines']
    items['line']['capabilities'] += ['ANKLE_STRAP_ATTACHMENT', 'DUAL_HANDLE_SUPPLY']
    assert not missing_requirements(row, items, req)


def test_requirements_blind_to_supply_and_verdict():
    row, items = example()
    row['planningProfile'] = dict(inferred=dict(setupCue='Fasten the ankle cuff.'))
    original = dict(id='sample', status='PASS', reasons=[])
    def call(messages):
        request_data = json.loads(messages[-1]['content'])
        assert all(t not in messages[-1]['content'] for t in ('Private machine', 'PASS', 'SINGLE_HANDLE_ATTACHMENT', 'sample'))
        fields = request_data['fields']
        if 'supports' in fields:
            answer = request(connections=['ankle_cuff'])
        elif 'necessary' in fields:
            answer = dict(necessary=['ankle_cuff'])
        elif 'arm' in fields:
            answer = dict(overhead='no', arm='neutral', load='body')
        else:
            answer = dict(issue='none', reason='')
        return json.dumps({'slots': {'M0': answer}})
    flagged, = audit([row], items, [original], call, 1)
    assert flagged['status'] == 'REVIEW'
    assert 'ANKLE_STRAP_ATTACHMENT' in flagged['reasons'][0]
    items['line']['capabilities'].append('ANKLE_STRAP_ATTACHMENT')
    passed, = audit([row], items, [original], call, 1)
    assert passed['status'] == original['status'] == 'PASS'
    assert passed['contract']['requirements'] == flagged['contract']['requirements']


def test_malformed_contract_cannot_clear_a_conflict():
    row, items = example()
    original = dict(id='sample', status='REJECT', reasons=['Existing collision'])
    result, = audit([row], items, [original], lambda messages: '{"M0":{},"M0":{}}', 1)
    assert result['status'] == 'REJECT'
    assert result['reasons'][0] == 'Existing collision'
    assert 'Missing physical requirements assessment.' in result['reasons']
    with pytest.raises(ValueError):
        apply_contracts([row], items, [dict(original, id='unrelated')], {})


@pytest.mark.parametrize('position,expected', [('forward', 'REVIEW'), ('behind', 'PASS')])
def test_orientation_vs_joint_action(position, expected):
    row, items = example()
    row['planningProfile'] = dict(inferred=dict(setupCue='Lie prone on the pad.',
                                               jointAction='Shoulder held in extension.'))
    readings = dict(requirements={'sample': request()}, initial={'sample': dict(issue='none', reason='')},
                    geometry={'sample': dict(overhead='no', arm=position, load='hand')})
    result, = apply_contracts([row], items, [dict(id='sample', status='PASS', reasons=[])], readings)
    assert result['status'] == expected
