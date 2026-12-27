from copy import deepcopy

import pytest

from exercise_library_generator_pkg.evidence_gaps import reconcile
from exercise_library_generator_pkg.physical_evidence import HAND_PATH, PAD, hand_conflict, target_conflict


def case(reason, cue, **phase):
    row = dict(id='x', name='Unseen movement', planningProfile=dict(inferred=dict(executionCue=cue)))
    step = dict(position='supine', action='extend', braces=['abs'], drivers=['gluteal'])
    trace = dict(position='supine', contacts=['back_pad'], phases=[step])
    result = dict(status='REVIEW', reasons=[reason], movementTrace=dict(trace=trace),
                  physicalModel=dict(phase=dict(dict(torso='back_pad'), **phase)),
                  profile=dict(translation='vertical'))
    return row, result, trace


@pytest.mark.parametrize('change', ['full', 'unbraced', 'disputed', 'independent'])
def test_local_support_is_not_total_support(change):
    row, result, trace = case(PAD, 'Upper back on a pad. Lift the pelvis.')
    if change == 'full':
        row['planningProfile']['inferred']['setupCue'] = 'Entire back fully supported.'
    elif change == 'unbraced':
        trace['phases'].append(dict(trace['phases'][0], braces=[]))
    elif change == 'disputed':
        second = result['movementTrace']['verification'] = deepcopy(trace)
        second['phases'][0]['braces'] = []
    else:
        result['reasons'].append('Missing anchor')
    reconcile(result, row)
    assert result['status'] == 'REVIEW'
    if change == 'independent':
        assert result['reasons'] == ['Missing anchor']
        assert result['physicalClaims'][PAD]['role'] == 'brace'
    else:
        assert result['reasons'] == [PAD]


def test_driver_requires_dynamic_phase_and_matching_target():
    row, result, trace = case(target_conflict('hip'), 'Curl the pelvis with trunk flexion.')
    row['muscleGroups'] = ['FRONT_ABS']
    result['profile']['posture'] = 'articulating'
    result['contactConstraints'] = dict(driver='hip')
    trace['phases'].append(dict(trace['phases'][0], action='hold', drivers=['abs'], braces=[]))
    reconcile(result, row)
    assert result['status'] == 'REVIEW'
    trace['phases'][1]['action'] = 'flex'
    reconcile(result, row)
    assert result['physicalClaims'][target_conflict('hip')]['phases'] == [1]


def test_stabilized_load_cannot_override_explicit_hand_use():
    row, result, _ = case(hand_conflict(1, 2), 'Load across thighs.', coupling='free', handFixed=False, objectCount=1)
    result['profile'].update(location='thigh', retention='stabilized')
    result['contract'] = dict(requirements=dict(hand_loads='none'))
    result['contactConstraints'] = dict(workingArm='neither', supportHands='one', otherHands='both', timing='simultaneous')
    facts = row['planningProfile']['inferred']
    facts['setupCue'] = 'Grip with both hands.'
    reconcile(result, row)
    assert result['status'] == 'REVIEW'
    facts['setupCue'] = 'Rest the load across the thighs.'
    reconcile(result, row)
    assert result['status'] == 'PASS'


@pytest.mark.parametrize('change', ['none', 'explicit', 'confirmed', 'other', 'stale', 'straight'])
def test_shared_grip_requires_correlated_evidence(change):
    row, result, trace = case(HAND_PATH, 'Bend the elbows while pulling.', coupling='rigid',
                              objectCount=1, segment='upper_arm')
    trace.update(contacts=['free_bar'], elbows='straight')
    trace['phases'][0].update(action='pull', elbows='bent')
    result.update(status='REJECT', unresolved=[HAND_PATH], checks=dict(compatible=True),
                  contacts=dict(identity='matches', control='shared'), proposal=dict(grip='fixed'))
    result['profile']['sharedGrip'] = 'yes'
    source = dict(id='x', initialProfile=dict(grip='fixed'), observations=dict(spacing='narrower'))
    source['reassessment'] = dict(source, status='PASS', observations=dict(spacing='wider'))
    if change == 'explicit':
        row['planningProfile']['inferred']['executionCue'] = 'Spread the hands apart.'
    elif change == 'confirmed':
        source['reassessment']['observations']['spacing'] = 'narrower'
    elif change == 'other':
        result['reasons'].append('Missing attachment')
    elif change == 'stale':
        source['reassessment']['id'] = 'y'
    elif change == 'straight':
        trace['phases'][0]['elbows'] = 'straight'
    reconcile(result, row, source)
    assert result['status'] == ('PASS' if change == 'none' else 'REJECT')


def test_explicit_foot_placement_survives_pad_contact():
    from exercise_library_generator_pkg.physical_evidence import STANCE

    row, result, trace = case(STANCE, 'Keep the feet staggered.')
    trace['contacts'] = ['bench']
    result.update(checks=dict(compatible=True), contacts=dict(identity='matches'),
                  contactConstraints=dict(torso='supported'), profile=dict(support='surface'))
    reconcile(result, row)
    assert result['status'] == 'REVIEW'
    row['planningProfile']['inferred']['executionCue'] = 'Move both arms.'
    reconcile(result, row)
    assert result['status'] == 'PASS'


def test_bracing_can_refute_only_the_cited_trunk_demand():
    row, result, _ = case('Disputed demand', 'Lift hips with upper back on pad.')
    proof = dict(verdict='conflict', left='overhead_stability', reason=result['reasons'][0])
    result['consistency'] = dict(verification=proof)
    reconcile(result, row)
    assert result['status'] == 'REVIEW'
    proof['left'] = 'unsupported_trunk'
    reconcile(result, row)
    assert result['status'] == 'PASS'


def test_corroborated_grip_retires_only_inferred_hand_support():
    from exercise_library_generator_pkg.physical_evidence import resolve

    reason = hand_conflict(2, 2)
    row, result, trace = case(reason, 'Hold the weights.', handFixed=False, objectCount=2)
    trace['contacts'] = ['free_load']
    result.update(contactConstraints=dict(supportHands='both', otherHands='both', timing='simultaneous'),
                  reconciliation=dict(evidence=dict(contacts=dict(supportHands='zero', connection='grip'))))
    result['profile']['location'] = 'hands'
    source = dict(id='x', profile=dict(attachment='hands'), observations=dict(objects='two', security='held'))
    assert reason in resolve(row, result, source)
    assert not resolve(row, result, dict(source, id='other'))
    trace['contacts'].append('hand_floor')
    assert not resolve(row, result, source)
