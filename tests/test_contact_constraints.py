import json

import pytest

from exercise_library_generator_pkg.contact_constraints import apply, collect, conflicts


def row(**facts):
    return dict(id='sample', name='Untitled', equipmentId='weight', muscleGroups=['FRONT_CHEST'],
                planningProfile=dict(inferred=facts))


def reading(**changes):
    return dict(dict(supportHands='both', otherHands='one', timing='simultaneous', torso='free',
                     workingArm='both', assistance='absent', driver='multiple'), **changes)


ITEMS = {'weight': dict(type='DUMBBELL')}


@pytest.mark.parametrize('timing,other,expected', [
    ('same_contact', 'both', False), ('sequential', 'one', False),
    ('simultaneous', 'one', True), ('simultaneous', 'none', False),
])
def test_hand_budget_is_per_phase(timing, other, expected):
    observation = reading(timing=timing, otherHands=other)
    assert bool(conflicts(row(), ITEMS, observation)) == expected


def test_free_hand_can_use_a_second_support():
    movement = dict(row(progression=['assistance']), requiredAccessoryEquipmentIds=['bar', 'strap'])
    items = {'bar': {}, 'strap': {}}
    observation = reading(assistance='unspecified', timing='same_contact')
    assert conflicts(movement, items, observation)
    assert not conflicts(movement, items, dict(observation, supportHands='one', assistance='hand'))
    assert not conflicts(movement, items, dict(observation, assistance='foot'))


def test_resting_torso_is_distinct_from_moving_off_support():
    movement = row(setupCue='Lie supine.', demands=['unsupported_trunk'])
    observation = reading(torso='supported', otherHands='none')
    assert conflicts(movement, ITEMS, observation)
    assert not conflicts(movement, ITEMS, dict(observation, torso='changing'))
    movement['planningProfile']['inferred']['jointAction'] = 'Trunk flexion'
    assert not conflicts(movement, ITEMS, observation)


def test_one_working_arm_and_isolated_joint_drive():
    movement = row(laterality='bilateral', setupCue='Grip with the far hand.', jointAction='Shoulder flexion')
    observation = reading(supportHands='none', workingArm='one', driver='shoulder')
    assert len(conflicts(movement, ITEMS, observation)) == 1
    movement['muscleGroups'] = ['BACK_LOWER_BACK']
    assert len(conflicts(movement, ITEMS, observation)) == 2
    movement['planningProfile']['inferred'].update(laterality='unilateral', jointAction='Resist shoulder flexion')
    assert not conflicts(movement, ITEMS, observation)


def test_missing_cues_skip_inference_and_bad_reading_never_downgrades():
    rows = [row(), dict(row(setupCue='Hold a handle.'), id='new')]
    def call(messages):
        request = json.loads(messages[-1]['content'])
        assert request['slots'] == {'M0': {'name': 'Untitled', 'setupCue': 'Hold a handle.'}}
        return '{"M0":{}}'
    observations = collect(rows, call, 1)
    results = [dict(id='sample', status='PASS', reasons=[]), dict(id='new', status='REJECT', reasons=['Existing'])]
    first, second = apply(rows, ITEMS, results, observations)
    assert first == results[0]
    assert second['status'] == 'REJECT'
    assert second['reasons'] == ['Existing', 'Contact assessment incomplete.']
    assert results[1]['reasons'] == ['Existing']
    with pytest.raises(ValueError):
        apply(rows, ITEMS, results[::-1], observations)
