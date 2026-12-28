"""Controlled changes in cue evidence with identical plans and traces."""
import pytest

from exercise_library_generator_pkg.instruction_evidence import concerns


def check(setup, action='', *, identity=None, gear=None, motion=None, elbows=('straight', 'straight'),
          owner='pair', implement='DUMBBELLS'):
    row = dict(id='x', equipmentId='load', planningProfile={
        'inferred': dict(setupCue=setup, executionCue=action)})
    step = dict(start=dict(elbows=elbows[0], owner=owner), end=dict(elbows=elbows[1]))
    report = dict(physicalIdentities={'x': identity or {}},
                  movementCycles={'x': dict(transitions=[step])})
    return concerns(row, dict(equipment=gear or {}, movement=motion or {}),
                    {'load': dict(type=implement)}, report)


def test_destination_or_knee_bend_cannot_establish_elbow_start():
    action = 'Push upward until straight, then lower to chest level.'
    assert check('Knees bent.', action, elbows=('bent', 'straight'))
    assert not check('Elbows bent.', action, elbows=('bent', 'straight'))


def test_straight_start_is_different_from_straight_throughout_work():
    args = dict(identity={'fixed': ['elbow']}, elbows=('straight', 'bent'))
    assert not check('Arms straight.', 'Draw the load in.', **args)
    assert check('Arms straight.', 'Keep your elbows straight as you lift.', **args)


def test_shared_and_independent_load_clearance():
    identity = dict(position='prone', support='bench', bench='flat')
    cue = 'Let both weights hang clear of the floor.'
    assert check('Let the weights hang.', identity=identity)
    assert not check(cue, identity=identity)
    assert check(cue, identity=identity, owner='shared')
    assert not check(cue + ' Reach beyond the pad.', identity=identity, owner='shared')


def test_shared_line_must_clear_both_obstacles():
    args = dict(identity=dict(support='bench'), gear=dict(anchor='back', gripHands=2),
                motion=dict(travel='forward'))
    assert len(check('Hold both ends.', **args)) == 2
    assert len(check('Pass around the torso.', **args)) == 1
    assert not check('Pass around the torso and above the backrest.', **args)


@pytest.mark.parametrize('identity,proof', [
    (dict(actions=[['hip', 'flexion']], fixed=['knee']), 'Keep legs straight.'),
    (dict(actions=[['elbow', 'flexion']], contacts=['rings']), 'Use a neutral grip.'),
])
def test_suspended_lever_and_grip_need_grounding(identity, proof):
    identity['position'] = 'hanging'
    assert check('Hang.', identity=identity)
    assert not check(proof, identity=identity)


def test_load_acquisition_and_arm_start():
    args = dict(identity=dict(position='supine', support='floor'), implement='BARBELL')
    assert check('Grip the bar.', **args)
    assert not check('Unrack from low supports.', **args)
    motion = dict(joint='shoulder', motion='adduct')
    assert check('Hold the load.', 'Bring it inward.', motion=motion)
    assert not check('Start with arms apart.', 'Bring it inward.', motion=motion)
