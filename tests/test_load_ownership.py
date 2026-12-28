from exercise_library_generator_pkg.catalogue_review import _conflicts
from exercise_library_generator_pkg.movement_keys import neighbors, resistance_owner
from exercise_library_generator_pkg.movement_signature import signature
from exercise_library_generator_pkg.physical_evidence import SUPPORT, resolve, hand_conflict


def test_wearable_search_preserves_binding_and_other_loads():
    items = {'w': dict(type='WEIGHTVEST', availableWeights=[1]), 'bar': dict(type='BARBELL')}
    base = dict(id='base', name='Movement', exerciseType='BODY_WEIGHT', equipmentId='w',
                planningProfile=dict(inferred=dict(executionCue='Rise.')), requiredAccessoryEquipmentIds=[])
    alt = dict(base, id='alt', equipmentId=None, requiredAccessoryEquipmentIds=['w'])
    assert neighbors([base, alt], items)['base'] == ['alt']
    assert signature(base, items, {}) == signature(alt, items, {})
    assert any('unselectable' in reason for reason in _conflicts(alt, items))
    assert alt['equipmentId'] is None
    assert resistance_owner(dict(alt, equipmentId='bar'), items) == 'bar'
    assert resistance_owner(dict(alt, exerciseType='COUNTDOWN'), items) == 'w'
    assert resistance_owner(dict(alt, requiredAccessoryEquipmentIds=['bar']), items) is None


def resolve_contact(reason, cue, phase, contacts, surfaces, **hands):
    row = dict(planningProfile=dict(inferred=dict(executionCue=cue)))
    trace = dict(position='supine', contacts=surfaces,
                 phases=[dict(position='supine', action='extend', braces=['abs'])])
    result = dict(status='REVIEW', reasons=[reason], movementTrace=dict(trace=trace),
                  physicalModel=dict(phase=phase), contactConstraints=hands,
                  reconciliation=dict(evidence=dict(contacts=contacts)))
    return resolve(row, result, {})


def test_resting_torso_and_moving_pelvis_require_different_support():
    assert not resolve_contact(SUPPORT, 'Press up', dict(torso='free'), dict(trunkTask='resting'), ['foot_floor'])
    args = dict(phase=dict(torso='floor', joint='hip'), contacts=dict(trunkTask='bracing'), surfaces=['foot_floor'])
    assert resolve_contact(SUPPORT, 'Lift the pelvis', **args)
    assert not resolve_contact(SUPPORT, 'Keep hips still', **args)


def test_foot_contact_does_not_consume_a_gripping_hand():
    def check(cue, surfaces):
        return resolve_contact(hand_conflict(1, 2), cue, dict(coupling='free', handFixed=False),
                               dict(supportSite='feet', supportHands='zero', connection='grip'),
                               surfaces, timing='simultaneous', supportHands='one', otherHands='both')
    assert check('Hold the load', ['foot_floor'])
    assert not check('Hand on bench', ['foot_floor'])
    assert not check('Hold the load', ['foot_floor', 'hand_floor'])


def test_unknown_rating_keeps_missing_support_and_unrelated_attachments_actionable():
    from exercise_library_generator_pkg.movement_contract import _missing_capability
    from exercise_library_generator_pkg.support_checks import unverified_interfaces

    items = {'seat': dict(capabilities=['FLAT_BENCH']), 'rack': dict(capabilities=['RACKED_BAR_SUPPORT']),
             'bike': dict(capabilities=['CARDIO_STATIONARY'])}
    platform, impact, strap = map(_missing_capability, ['platform', 'impact_platform', 'foot_fixture'])
    reasons = [platform, impact, strap]
    assert not list(unverified_interfaces(dict(requiredAccessoryEquipmentIds=['rack']), items, reasons))
    assert list(unverified_interfaces(dict(requiredAccessoryEquipmentIds=['seat']), items, reasons)) == [platform]
    assert list(unverified_interfaces(dict(equipmentId='bike'), items, reasons)) == [strap]
