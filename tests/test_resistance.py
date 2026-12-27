import pytest

from exercise_library_generator_pkg.mechanics import SECOND_LINE
from exercise_library_generator_pkg.resistance import LoadPath, apply


def audit(setup, action, kind='PLATELOADEDCABLE', caps=(), prior=None, joint=''):
    row = dict(id='x', name='Untitled', equipmentId='a', requiredAccessoryEquipmentIds=['b'],
               planningProfile=dict(inferred=dict(setupCue=setup, executionCue=action, jointAction=joint)))
    original = dict(id='x', status='PASS', reasons=[])
    original.update(prior or {})
    result, = apply([row], {'a': dict(type=kind, capabilities=list(caps)),
                            'b': dict(capabilities=['BENCH'])}, [original])
    return result


@pytest.mark.parametrize('force,travel,expected', [
    ('down', 'up', 'opposes'), ('up', 'up', 'assists'),
    ('back', 'forward', 'opposes'), ('left', 'left', 'assists'),
    ('right', 'up', 'unresolved'), (None, 'up', 'unknown')])
def test_direction_uses_signed_projection(force, travel, expected):
    path = LoadPath('anchor', 'hand', 'effort', force, travel, 'elbow', 'horizontal')
    assert path.work() == expected
    assert path.moment() == 'unknown'


@pytest.mark.parametrize('force,axis,answer', [
    ('down', 'horizontal', 'opposes'), ('up', 'horizontal', 'assists'),
    ('down', 'vertical', 'zero_about_axis'), ('back', 'horizontal', 'zero_at_posture')])
def test_moment_from_moving_radius(force, axis, answer):
    assert LoadPath('anchor', 'hand', 'effort', force, 'up', 'elbow', axis, 'forward').moment() == answer


def test_direction_is_relative_to_effort_and_ignores_return():
    action = 'Push the grip upward against tension, then return downward.'
    assert audit('Pulley below the hand.', action)['status'] == 'PASS'
    assert audit('Pulley above the hand.', action)['status'] == 'REVIEW'
    assert audit('Pulley above and behind the hand.', action)['resistance']['force'] is None
    assert audit('Pulley above the hand.', 'Eccentric phase: ' + action)['status'] == 'PASS'
    assert audit('Pulley above the hand.', 'Isometric hold. ' + action)['status'] == 'PASS'


def test_unsupported_vest_and_supported_vest_differ():
    prior = dict(contactConstraints=dict(torso='supported'),
                 physicalModel=dict(phase=dict(segment='thigh', mode='dynamic')))
    assert audit('Lie face down on a pad.', 'Lift the leg.', 'WEIGHTVEST', prior=prior)['status'] == 'REVIEW'
    assert audit('Lie face down on a pad.', 'Lift the torso.', 'WEIGHTVEST', prior=prior)['status'] == 'PASS'


def test_single_line_exception_requires_corroboration_and_never_waives_rejection():
    prior = dict(status='REVIEW', reasons=[SECOND_LINE], proposal=dict(hands='one', quantity='one'),
                 profile=dict(independentLoads='one'), checks=dict(compatible=True),
                 contactConstraints=dict(workingArm='one', assistance='hand'))
    def check(p):
        return audit('Hold one handle. Steady the body on a bench.', 'Pull.',
                     caps=['SINGLE_HANDLE_ATTACHMENT'], prior=p)
    assert check(prior)['status'] == 'PASS'
    assert check(dict(prior, reasons=[SECOND_LINE, 'Other']))['reasons'] == ['Other']
    assert check(dict(prior, status='REJECT'))['status'] == 'REJECT'
    assert check(dict(prior, contract=dict(requirements=dict(connections=['two_lines']))))['status'] == 'REVIEW'
    assert check(dict(prior, checks=None))['status'] == 'REVIEW'
    assert prior['reasons'] == [SECOND_LINE]


def test_identity_and_missing_interface():
    assert audit('Use the rigid handle.', 'Pull.')['status'] == 'REVIEW'
    assert audit('Use the rigid handle.', 'Pull.', caps=['SINGLE_HANDLE_ATTACHMENT'])['status'] == 'PASS'
    with pytest.raises(ValueError):
        apply([dict(id='x')], {}, [dict(id='y')])
