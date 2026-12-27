import pytest

from exercise_library_generator_pkg.movement_contract import prerequisites
from exercise_library_generator_pkg.phase_review import phase_conflicts


@pytest.mark.parametrize('cue,cap', [
    ('Secure one end of the barbell on the floor.', 'LANDMINE_ATTACHMENT'),
    ('Jump onto the raised box.', 'IMPACT_RATED_PLATFORM'),
    ('Place feet on the platform.', 'STANDING_RATED_PLATFORM'),
    ('Brace against an upper-arm pad.', 'UPPER_ARM_PAD'),
    ('Grasp both uprights, push down and raise your feet.', 'DIP_HANDLES'),
])
def test_prerequisites_require_linked_capability(cue, cap):
    facts = dict(setupCue=cue)
    items = {'a': dict(id='a', capabilities=[cap]), 'b': dict(id='b', capabilities=['BENCH'])}
    row = dict(equipmentId='b')
    reason, = prerequisites(row, items, facts)
    assert cap in reason
    row['requiredAccessoryEquipmentIds'] = ['a']
    assert not list(prerequisites(row, items, facts))


@pytest.mark.parametrize('cue', [
    'Step on the floor, then step forward.', 'Stand beside a box.',
    'Rest the forearms on a pad.', 'Do not step onto a box.',
    'Anchor the cable at waist height.', 'Hold the uprights for balance.',
])
def test_no_implied_hardware(cue):
    assert not list(prerequisites({}, {}, dict(executionCue=cue)))


@pytest.mark.parametrize('claim,effort,valid', [
    ('Hip extension with simultaneous ankle dorsiflexion', 'Rise from the bottom',
     'Lower the heels without rising'),
    ('Receive the load in full extension', 'Drive up then dip under the load',
     'Extend to press the load overhead'),
    ('Reach standing and return', 'Move to kneeling then retrace the sequence',
     'Move to kneeling, stand tall then retrace the sequence'),
    ('Extend the legs', 'Finish in a staggered stance', 'Finish in a staggered stance and switch sides'),
])
def test_order_and_endpoints(claim, effort, valid):
    facts = dict(jointAction=claim, laterality='alternating')
    assert list(phase_conflicts(dict(facts, executionCue=effort), {}))
    assert not list(phase_conflicts(dict(facts, executionCue=valid), {}))


def test_drive_before_receive_and_separate_descent_are_compatible():
    facts = dict(jointAction='Triple extension then receive the load. Ankle dorsiflexion on descent.',
                 executionCue='Rise then drop under the load.')
    assert not list(phase_conflicts(facts, {}))


def test_fixed_contact_requires_effort_and_separate_moving_region():
    facts = dict(setupCue='Lie supine and grip handles by the head.', executionCue='Raise your knees.')
    path = dict(source='anchor', mode='effort', travel=None)
    assert list(phase_conflicts(facts, dict(resistance=path)))
    for change in [dict(mode='assistance'), dict(travel='up'), dict(source='gravity')]:
        assert not list(phase_conflicts(facts, dict(resistance=dict(path, **change))))
    facts['executionCue'] = 'Raise your knees and lift your shoulders.'
    assert not list(phase_conflicts(facts, dict(resistance=path)))


def test_standing_rating_does_not_establish_impact_rating():
    items = {'p': dict(id='p', capabilities=['STANDING_RATED_PLATFORM'])}
    reasons = list(prerequisites(dict(equipmentId='p'), items, dict(executionCue='Land on the box.')))
    assert reasons == ['Linked equipment does not establish IMPACT_RATED_PLATFORM.']
