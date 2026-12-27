import json

import pytest

from exercise_library_generator_pkg import physical_model as model


def evaluate(kind='BARBELL', facts=None, profile=None, **changes):
    row = dict(id='x', name='Untitled movement', equipmentId='a',
               planningProfile=dict(inferred=facts or {}))
    prior = dict(id='x', status='PASS', reasons=[], profile=profile or {})
    observation = dict.fromkeys(model.FIELDS, 'unknown')
    observation.update(changes)
    result, = model.apply([row], {'a': dict(type=kind)}, [prior], {'x': observation})
    assert prior['status'] == 'PASS' and not prior['reasons']
    return result


@pytest.mark.parametrize('kind,axis,status', [
    ('DUMBBELL', 'vertical', 'REVIEW'), ('BARBELL', 'horizontal', 'PASS'),
    ('PLATELOADEDCABLE', 'vertical', 'PASS'), ('DUMBBELL', 'unknown', 'PASS'),
])
def test_moment_depends_on_actual_source_and_axis(kind, axis, status):
    result = evaluate(kind, dict(jointAction='Resist trunk rotation'), segment='trunk',
                      joint='trunk', axis=axis, mode='brace', anchor='lateral')
    assert result['status'] == status
    expected = 'lateral' if kind == 'PLATELOADEDCABLE' else 'down'
    assert result['physicalModel']['phase']['force'] == expected


@pytest.mark.parametrize('kind,timing,motion,status', [
    ('BARBELL', 'same_phase', 'lift', 'REVIEW'),
    ('BARBELL', 'separate', 'lift', 'PASS'),
    ('DUMBBELLS', 'same_phase', 'lift', 'PASS'),
    ('BARBELL', 'same_phase', 'pivot', 'PASS'),
])
def test_fixed_contact_requires_same_object_and_phase(kind, timing, motion, status):
    result = evaluate(kind, contact='fixed', timing=timing, working=motion, support='implement')
    assert result['status'] == status


def test_linked_requirements_are_checked_even_without_motion_observations():
    row = dict(id='x', name='Elevated hold', equipmentId=None,
               planningProfile=dict(inferred=dict(support='bench', bench='decline')))
    prior = dict(id='x', status='PASS', reasons=[])
    inventory = {'b': dict(capabilities=['FLAT_BENCH'])}
    assert model.apply([row], inventory, [prior], {})[0]['status'] == 'REVIEW'
    row['requiredAccessoryEquipmentIds'] = ['b']
    assert model.apply([row], inventory, [prior], {})[0]['status'] == 'PASS'
    row['planningProfile']['inferred']['setupCue'] = 'Lie on a decline bench.'
    result, = model.apply([row], inventory, [prior], {})
    assert result['physicalModel']['requirements'] == {'DECLINE_BENCH': False}


def test_malformed_observation_and_identity_guard():
    row = dict(id='x', name='A', planningProfile=dict(inferred=dict(setupCue='Stand')))
    prior = dict(id='x', status='REJECT', reasons=['Earlier conflict'])
    result, = model.apply([row], {}, [prior], {'x': {'joint': 'invented'}})
    assert result['status'] == 'REJECT'
    assert result['reasons'] == ['Earlier conflict', 'Physical phase extraction incomplete.']
    with pytest.raises(ValueError):
        model.apply([row], {}, [dict(prior, id='y')], {})
    observation = dict.fromkeys(model.FIELDS, 'unknown')
    assert model.collect([row], lambda _: json.dumps(observation), 1) == {'x': observation}
