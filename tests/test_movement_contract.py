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


def test_object_motion_distinguishes_a_load_from_a_separate_fixed_support():
    from exercise_library_generator_pkg.movement_contract import equipment_checks

    row, items = example()
    items['line']['type'] = 'BARBELL'
    facts = dict(preparation='rack', setupCue='Grip the bar.', executionCue='Lower the bar to your chest.')
    row['planningProfile'] = dict(inferred=facts)
    reading = request(supports=['bar'])
    confirm = dict(necessary=['bar'])
    assert not equipment_checks(row, items, reading, confirm)
    facts['setupCue'] = 'Unrack the bar.'
    assert 'RACKED_BAR_SUPPORT' in equipment_checks(row, items)[0]
    facts['setupCue'] = 'Hang from a fixed bar.'
    assert 'PULL_UP_BAR' in equipment_checks(row, items, reading, confirm)[0]
    facts.update(setupCue='Grip the bar.', executionCue='Hold still.')
    assert 'PULL_UP_BAR' in equipment_checks(row, items, reading, confirm)[0]


@pytest.mark.parametrize('cue, missing', [
    ('Grip the bar and pull it toward your torso.', 'STRAIGHT_BAR_ATTACHMENT'),
    ('Stand between cable columns and take both handles.', 'SECOND_CABLE_STATION'),
    ('Secure the ankle cuff to the pulley.', 'ANKLE_STRAP_ATTACHMENT'),
    ('Hold one end of the rope in each hand.', None),
    ('Use the straight bar or handle.', None),
])
def test_explicit_cable_interfaces_require_linked_supply_even_without_audit(cue, missing):
    from exercise_library_generator_pkg.movement_contract import equipment_checks

    row, items = example()
    items['line']['capabilities'].append('ROPE_ATTACHMENT')
    items['other']['capabilities'].extend(['STRAIGHT_BAR_ATTACHMENT', 'SECOND_CABLE_STATION', 'DUAL_HANDLE_SUPPLY'])
    row.update(requiredAccessoryEquipmentIds=['other'], planningProfile=dict(inferred=dict(setupCue=cue)))
    checks = equipment_checks(row, items)
    if missing:
        assert missing in checks[0]
    else:
        assert not checks
    items['line']['capabilities'].extend(items['other']['capabilities'])
    assert not equipment_checks(row, items)


def test_handle_count_and_independent_paths_are_distinct():
    from exercise_library_generator_pkg.movement_contract import equipment_checks

    row, items = example()
    facts = dict(setupCue='Hold both handles without using a straight bar.')
    row['planningProfile'] = dict(inferred=facts)
    assert equipment_checks(row, items) == ['Linked equipment does not establish DUAL_HANDLE_SUPPLY.']
    items['line']['capabilities'].append('DUAL_HANDLE_SUPPLY')
    assert not equipment_checks(row, items)
    facts['setupCue'] = 'Hold both handles attached to separate cables.'
    assert 'SECOND_CABLE_STATION' in equipment_checks(row, items)[0]


@pytest.mark.parametrize('cue, missing', [
    ('Take the handle at a low pulley.', 'LOW_PULLEY'),
    ('Use the cable high.', 'HIGH_PULLEY'),
    ('Grip the rope attached low.', 'LOW_PULLEY'),
    ('Hold the handle high and keep your shoulders low.', None),
    ('Use a rope in both hands.', None),
    ('Grip the handle with both hands.', 'two-hand grip'),
    ('Face the cable handle, brace and grasp with both hands.', 'two-hand grip'),
    ('Hold the handle in one hand at chest height.', None),
    ('Avoid the low pulley. Hold the handle.', None),
])
def test_cable_evidence_is_local_to_the_pulley_and_grip(cue, missing):
    from exercise_library_generator_pkg.movement_contract import equipment_checks

    row, items = example()
    items['line']['capabilities'].extend(['ADJUSTABLE_PULLEY', 'ROPE_ATTACHMENT'])
    items['other']['capabilities'].extend(['HIGH_PULLEY', 'LOW_PULLEY'])
    row.update(requiredAccessoryEquipmentIds=['other'], planningProfile=dict(inferred=dict(setupCue=cue)))
    checks = equipment_checks(row, items)
    if missing:
        assert missing in checks[0]
    else:
        assert not checks
    if missing and missing.endswith('_PULLEY'):
        items['line']['capabilities'].append(missing)
        assert not equipment_checks(row, items)
