from copy import deepcopy
import json

import pytest

from exercise_library_generator_pkg.kinematics import (
    CableGeometry, cable_geometry, contact_checks, coordination_checks, reach_checks,
)
from exercise_library_generator_pkg.structured_discovery import (
    _expand, _vocabulary, assess_kinematics, enumerate_plans, validate_plan,
)
from test_catalogue_discovery import gear
from test_structured_discovery import observation, proposal


def test_height_projection_keeps_offset_and_never_overwrites_opposite_evidence():
    low = CableGeometry(0, 1)
    assert low.project('left') == ['left', 'down']
    assert low.project('up') == 'up'
    assert low.project('unknown') == 'unknown'
    assert CableGeometry(1, 0).project('back') == ['back', 'up']
    assert CableGeometry(1, 1).project('back') == 'back'
    assert cable_geometry('stand with hand on cable between high and low pulleys') is None
    assert cable_geometry('lie prone holding a low cable with one hand') is None


def test_recheck_projects_only_explicit_height_and_preserves_contact_mismatch():
    item = gear('x', 'PLATELOADEDCABLE', 'SINGLE_HANDLE_ATTACHMENT', 'ADJUSTABLE_PULLEY')
    plan = _expand(proposal(position='standing', interface='handle_1', anchor='down'), _vocabulary(item))
    text = dict(setupCue='Stand facing a low pulley with one handle in one hand.', executionCue='Lift upward.')
    entry = dict(plan=plan, description=text)
    first = dict(observation(), contact='handle', position='standing', anchor='forward')
    before = deepcopy(first)

    def evaluate(reading):
        return assess_kinematics(lambda _: json.dumps(dict(k=reading)), {'k': entry}, {'k': reading})['k']

    assert evaluate(first)['status'] == 'PASS'
    assert first == before
    for changes in (dict(anchor='up'), dict(supportHands=1), dict(anchor='unknown'), dict(contact='rope')):
        assert evaluate(dict(first, **changes))['status'] != 'PASS'
    text['setupCue'] = 'Stand holding the handle.'
    assert evaluate(first)['status'] != 'PASS'


def test_rack_load_bearing_role_is_separate_from_free_grips():
    item = gear('arbitrary', 'BARBELL')
    supports = {'slot': dict(id='station', roles={'rack_start': 'RACKED_BAR_SUPPORT'})}
    plans = enumerate_plans(item, supports)
    mounted = [p for p in plans if p['supports']]
    assert mounted and all(p['contact'] == 'shoulders' and p['gripHands'] == 0 for p in mounted)
    assert any(p['contact'] == 'grip' and not p['supports'] for p in plans)
    for plan in mounted:
        assert validate_plan(plan, item, supports)['requiredAccessoryEquipmentIds'] == ['station']
        with pytest.raises(ValueError):
            validate_plan(plan, item, {})


def test_fixed_grip_and_two_link_reach_constraints():
    plan = dict(proposal(joint='shoulder', motion='abduct'), gripHands=2, contact='grip')
    assert contact_checks(plan, 'arms straight', 'move the hands apart', True)
    assert not contact_checks(plan, 'arms straight', 'move the hands apart', False)
    assert reach_checks('hands fixed and shoulders stationary', 'bend the elbows')
    assert not reach_checks('hands fixed and shoulders free', 'bend the elbows')
    assert reach_checks('stand upright, forearms resting on thighs', 'lift')
    assert not reach_checks('sit, forearms resting on thighs', 'lift')


def test_simultaneous_and_sequential_joint_actions_are_different():
    plan = dict(mode='effort', travel='up')
    assert coordination_checks(plan, 'feet flat', 'rise', 'knee extension with ankle dorsiflexion')
    assert not coordination_checks(plan, 'feet flat', 'rise', 'knee extension then ankle dorsiflexion')
    assert coordination_checks(plan, '', 'step backward and return to standing', 'trailing hip extension')
    assert not coordination_checks(plan, '', 'keep both feet planted', 'trailing hip extension')
