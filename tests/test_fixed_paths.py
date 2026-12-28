import pytest

from exercise_library_generator_pkg.structured_discovery import (
    compile_cues, enumerate_plans, resources, validate_plan,
)


@pytest.fixture
def gear():
    return dict(equipments=[dict(id='v', type='WEIGHTVEST')],
                accessoryEquipments=[dict(id=k, name=k, capabilities=[cap]) for k, cap in (
                    ('flat', 'FLAT_BENCH'), ('station', 'PULL_UP_BAR'), ('sling', 'GYMNASTIC_RINGS'))])


@pytest.mark.parametrize('allowed', [set(), {'v'}])
def test_closed_chain_paths_move_the_body_and_keep_hands_separate(gear, allowed):
    primary, supports = resources(gear, allowed)
    plans = [p for p in enumerate_plans(primary, supports)
             if p['pattern'] in ('row', 'horizontal_press', 'vertical_press')]
    paths = set()
    for plan in plans:
        fields = validate_plan(plan, primary, supports)
        paths.add((plan['pattern'], tuple(fields['requiredAccessoryEquipmentIds'])))
        assert plan['gripHands'] == 0 and plan['travel'] == 'up'
        assert plan['supportHands'] == (2 if plan['supports'] else 0)
        cues = compile_cues(plan, primary, supports)
        assert ('weight vest' in cues['setupCue']) == bool(allowed)
        assert 'the load' not in cues['executionCue']
        if plan['pattern'] == 'row':
            assert 'heels on the floor' in cues['setupCue']
        with pytest.raises(ValueError):
            validate_plan(dict(plan, supportHands=1), primary, supports)
        with pytest.raises(ValueError):
            validate_plan(dict(plan, torso='resting'), primary, supports)
    expected = {('row', ('sling',)), ('horizontal_press', ('flat',)), ('vertical_press', ('sling',))}
    if allowed:
        expected.add(('horizontal_press', ()))
    assert paths == expected


def test_overhead_support_does_not_establish_a_low_pulling_interface(gear):
    primary, supports = resources(gear, set())
    plan = next(p for p in enumerate_plans(primary, supports) if p['pattern'] == 'row')
    bar = next(k for k, v in supports.items() if v['id'] == 'station')
    with pytest.raises(ValueError, match='low suspension'):
        validate_plan(dict(plan, supports={bar: 'hang'}), primary, supports)
    del supports[next(k for k, v in supports.items() if v['id'] == 'sling')]
    assert not {'row', 'vertical_press'} & {p['pattern'] for p in enumerate_plans(primary, supports)}


def test_walk_and_pedal_cycles_use_different_interfaces(gear):
    primary, supports = resources(gear, {'v'})
    gait = next(p for p in enumerate_plans(primary, supports) if p['mode'] == 'cyclic')
    assert validate_plan(gait, primary, supports)['exerciseType'] == 'COUNTUP'
    cues = compile_cues(gait, primary, supports)
    assert 'steps' in cues['executionCue'] and 'pedal' not in str(cues)
    with pytest.raises(ValueError, match='gait'):
        validate_plan(dict(gait, position='seated'), primary, supports)
