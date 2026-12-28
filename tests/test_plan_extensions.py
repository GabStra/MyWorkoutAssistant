import json

import pytest

from exercise_library_generator_pkg.mechanical_novelty import compiled_task, signature
from exercise_library_generator_pkg.physical_frame import review_facts
from exercise_library_generator_pkg.plan_extensions import extension_errors
from exercise_library_generator_pkg.structured_discovery import (
    _matches_actions, assess_transfer, compile_cues, enumerate_plans, reconstruction_errors, validate_plan,
)
from test_catalogue_discovery import gear
from test_structured_discovery import observation


def variants(primary, family, supports=None):
    return [p for p in enumerate_plans(primary, supports or {}) if p.get('extension', {}).get('kind') == family]


def test_join_requires_a_continuous_grip_and_two_ordered_efforts():
    primary = gear('weight', 'DUMBBELLS')
    plan = next(p for p in variants(primary, 'sequence') if p['joint'] == 'elbow')
    assert validate_plan(plan, primary, {})['jointDemand'] == 'MULTI_JOINT'
    assert 'followed by' in compile_cues(plan, primary, {})['jointAction']
    with pytest.raises(ValueError):
        validate_plan(dict(plan, extension=dict(plan['extension'], handoff='thigh')), primary, {})
    first = dict(mode='effort', travel='up', actions=[dict(joint='elbow', motion='flex', plane='sagittal')])
    second = dict(mode='effort', travel='up', actions=[
        dict(joint='shoulder', motion='flex', plane='sagittal'),
        dict(joint='elbow', motion='extend', plane='sagittal')])
    assert not extension_errors(plan, dict(phases=[first, second]), _matches_actions)
    reset = dict(first, mode='eccentric', travel='down')
    for phases in ([first], [second, first], [first, first], [first, reset, second], [first, dict(second, travel='down')]):
        assert extension_errors(plan, dict(phases=phases), _matches_actions)


def test_diagonal_requires_both_observed_components_in_the_working_phase():
    line = gear('line', 'PLATELOADEDCABLE', 'SINGLE_HANDLE_ATTACHMENT', 'ADJUSTABLE_PULLEY')
    assert not variants(line, 'diagonal')
    line['capabilities'].append('LOW_PULLEY')
    assert all('up' not in p['extension']['anchor'] for p in variants(line, 'diagonal'))
    plan = next(p for p in variants(line, 'diagonal') if p['pattern'] == 'horizontal_press'
                and p['position'] == 'standing' and 'down' in p['extension']['anchor'])
    extra = plan['extension']
    assert review_facts(plan)['externalForceOnMotion'] == 'opposes'
    with pytest.raises(ValueError):
        validate_plan(dict(plan, extension=dict(extra, travel=['forward', 'down'])), line, {})
    raw = dict(observation(), position='standing', contact='handle', anchor=extra['anchor'])
    raw['phases'][0]['travel'] = extra['travel']
    assert not reconstruction_errors(plan, raw)
    assert reconstruction_errors(plan, dict(raw, anchor='back'))
    raw['phases'][0]['travel'] = 'forward'
    assert reconstruction_errors(plan, raw)


def test_support_confirmation_is_blind_to_name_and_plan():
    primary = gear('load', 'DUMBBELL')
    plans = variants(primary, 'offset')
    plan = next(p for p in plans if p['extension']['loadSide'] == 'same')
    other = dict(plan, extension=dict(plan['extension'], loadSide='opposite'))
    assert signature(plan, {}) != signature(other, {})
    text = dict(name='Hidden', **compile_cues(plan, primary, {}))
    assert text['setupCue'] != compile_cues(other, primary, {})['setupCue']
    entry = dict(plan=plan, primaryType='DUMBBELL', rigid=False, description=text)
    raw = dict(observation(), position='standing')
    raw['phases'][0]['actions'] = [dict(joint=j, motion='extend', plane='sagittal') for j in ('hip', 'knee')]

    def read(messages):
        data = json.loads(messages[-1]['content'])
        assert data == {'setups': {'slot': text['setupCue']}}
        return json.dumps(dict(slot=dict(support='standing', loadSide='opposite')))

    result = assess_transfer(read, {'slot': entry}, {'slot': raw})['slot']
    assert result['status'] == 'REVIEW' and result['physicalConflicts']


def test_hand_and_knee_support_requires_the_correct_surface_and_free_hand():
    primary = gear('weight', 'DUMBBELL')
    supports = {'S0': dict(id='flat', roles={'bench_flat': 'FLAT_BENCH'})}
    plan = next(p for p in variants(primary, 'base', supports) if p['extension']['support'] == 'hand_knee')
    assert validate_plan(plan, primary, supports)['requiredAccessoryEquipmentIds'] == ['flat']
    for changed in (dict(plan, supportHands=0), dict(plan, gripHands=2), dict(plan, supports={})):
        with pytest.raises(ValueError):
            validate_plan(changed, primary, supports)


def test_equivalent_contact_and_ordered_actions_share_identity_despite_labels():
    primary = gear('load', 'DUMBBELLS')
    plans = variants(primary, 'sequence')
    groups = {}
    for plan in plans:
        cues = compile_cues(plan, primary, {})
        key = compiled_task(plan, cues)
        groups.setdefault(key, set()).add(plan['pattern'])
    assert any({'squat', 'lunge'} <= patterns for patterns in groups.values())
    assert len(groups) > 1
