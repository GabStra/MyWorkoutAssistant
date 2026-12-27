import pytest

from exercise_library_generator_pkg import reconciliation as model
from exercise_library_generator_pkg.execution import INDEPENDENT_PATH, INDIRECT_LOAD, LOST_SUPPORT


def check(facts, kind='DUMBBELL', prior=None, evidence=None, caps=(), name='Unspecified task'):
    row = dict(id='test', equipmentId='load', name=name, planningProfile=dict(inferred=facts))
    gear = {'load': dict(type=kind, capabilities=list(caps))}
    original = dict(id='test', status='PASS', reasons=[])
    original.update(prior or {})
    result, = model.apply([row], gear, [original], {'test': evidence or {}})
    return result


def test_independent_fields_can_disagree_even_if_reviewers_disagree():
    assert check(dict(setupCue='Lie back on pad'), name='Prone hold')['status'] == 'REVIEW'
    assert check(dict(executionCue='Return without rotating'), name='Trunk rotation')['status'] == 'REVIEW'
    assert check(dict(executionCue='Return without rotating'), name='Anti rotation hold')['status'] == 'PASS'


def test_connection_must_reach_correct_segment():
    facts = dict(setupCue='Place strap around the thigh')
    assert check(facts, 'PLATELOADEDCABLE', caps=['ANKLE_STRAP_ATTACHMENT'])['status'] == 'REVIEW'
    assert check(facts, 'PLATELOADEDCABLE', caps=['THIGH_STRAP_ATTACHMENT'])['status'] == 'PASS'
    assert check({}, prior=dict(proposal={'technique': 'Hang load by a strap'}))['status'] == 'REVIEW'


def test_compare_only_matching_sides_and_explicit_joint_angles():
    phase = dict.fromkeys(model.PHASES, 'unknown')
    claim = dict(phase, hip_first='flex', legSide='front')
    motion = dict(phase, hip_first='extend', legSide='rear')
    evidence = dict(claim=claim, motion=motion)
    assert check({}, evidence=evidence)['status'] == 'PASS'
    motion['legSide'] = 'front'
    assert check({}, evidence=evidence)['status'] == 'REVIEW'
    motion['hip_first'] = 'unknown'
    assert check({}, evidence=evidence)['status'] == 'PASS'


def test_unilateral_control_does_not_clear_unrelated_warnings_or_rejects():
    prior = dict(status='REVIEW', reasons=[INDEPENDENT_PATH], checks=dict(compatible=True),
                 contacts=dict(control='one_hand'), proposal=dict(hands='one', quantity='one'))
    contact = dict(dict.fromkeys(model.OPTIONS, 'unknown'), workingHands='one', connection='grip')
    evidence = dict(contacts=contact)
    assert check({}, prior=prior, evidence=evidence)['status'] == 'PASS'
    assert check(dict(laterality='bilateral'), prior=prior, evidence=evidence)['status'] == 'REVIEW'
    assert check({}, prior=dict(prior, status='REJECT'), evidence=evidence)['status'] == 'REJECT'
    prior['reasons'].append('Other')
    assert check({}, prior=prior, evidence=evidence)['reasons'] == ['Other']
    assert check({}, prior=prior, evidence={'contacts': {}})['reasons'] == prior['reasons']


@pytest.mark.parametrize('torso,status', [('free', 'PASS'), ('supported', 'REVIEW')])
def test_load_on_braced_body_needs_active_support(torso, status):
    prior = dict(status='REVIEW', reasons=[INDIRECT_LOAD, LOST_SUPPORT], checks=dict(compatible=True),
                 proposal=dict(retention='mounted'), profile=dict(purpose='conditioning'),
                 contactConstraints=dict(torso=torso, supportHands='both'))
    contact = dict(dict.fromkeys(model.OPTIONS, 'unknown'), trunkTask='bracing', supportSite='hands')
    result = check(dict(demands=['unsupported_trunk']), 'WEIGHTVEST', prior, dict(contacts=contact))
    assert result['status'] == status


def test_evidence_collection_keeps_claim_separate_and_checks_disputed_joint():
    import json
    row = dict(id='x', name='A', planningProfile=dict(inferred=dict(
        setupCue='Stagger the feet', executionCue='Lower then rise',
        jointAction='Hip flexion then extension')))
    requests = []

    def call(messages):
        request = json.loads(messages[-1]['content'])
        slot = request['slots']['M0']
        requests.append(slot)
        response = dict.fromkeys(request['fields'], 'unknown')
        if 'legSide' in response:
            response['legSide'] = 'front'
        response['hip_first'] = 'extend' if len(requests) == 1 else 'flex'
        return json.dumps({'M0': response})

    prior = dict(id='x', status='PASS', reasons=[])
    observed = model.collect([row], {}, [prior], call, 1)
    assert len(requests) == 3
    assert set(requests[1]) == {'jointAction'}
    assert all('jointAction' not in requests[i] for i in [0, 2])
    assert model.apply([row], {}, [prior], observed)[0]['status'] == 'PASS'


def test_occupied_grips_and_supported_feet_are_distinct():
    row = dict(id='x', name='A', equipmentId='pair', requiredAccessoryEquipmentIds=['support'])
    items = {'pair': dict(type='DUMBBELLS'), 'support': dict(capabilities=['GYMNASTIC_RINGS'])}
    prior = dict(id='x', status='PASS', reasons=[])
    contact = dict(dict.fromkeys(model.OPTIONS, 'unknown'), connection='grip',
                   supportSite='hands', supportHands='one')
    obs = {'x': dict(contacts=contact)}
    assert model.apply([row], items, [prior], obs)[0]['status'] == 'REVIEW'
    contact.update(supportHands='zero', supportSite='feet')
    assert model.apply([row], items, [prior], obs)[0]['status'] == 'PASS'
    with pytest.raises(ValueError):
        model.apply([row], items, [dict(prior, id='other')], obs)


def test_hand_budget_requires_explicit_distinct_contacts_and_independent_evidence():
    from exercise_library_generator_pkg.contact_constraints import hand_conflict
    disputed = hand_conflict(2, 1)
    prior = dict(id='test', status='REVIEW', reasons=[disputed], contactConflicts=[disputed],
                 constraints=dict(availableHands=1))
    gear = {'load': dict(type='DUMBBELL'), 'surface': dict(capabilities=['BENCH'])}
    contact = dict(workingHands='one', supportHands='one', supportSite='hands',
                   trunkTask='bracing', connection='grip')
    def assess(side='left', reading=contact, original=prior, execution='Pull upward.'):
        facts = dict(laterality='unilateral', executionCue=execution,
                     setupCue=f'Brace the {side} hand and knee on a bench with the load in your right hand.')
        row = dict(id='test', equipmentId='load', name='Test', requiredAccessoryEquipmentIds=['surface'],
                   planningProfile=dict(inferred=facts))
        return model.apply([row], gear, [original], {'test': dict(contacts=reading)})[0]
    assert assess()['status'] == 'PASS'
    assert assess(side='right')['status'] == 'REVIEW'
    assert assess(reading=dict(contact, supportHands='both'))['status'] == 'REVIEW'
    assert assess(execution='Switch hands.')['status'] == 'REVIEW'
    assert assess(original=dict(prior, reasons=[disputed, 'other']))['reasons'] == ['other']
    assert assess(original=dict(prior, status='REJECT'))['status'] == 'REJECT'
