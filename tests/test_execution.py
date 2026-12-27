import json

import pytest

from exercise_library_generator_pkg.evidence_gaps import Gap
from exercise_library_generator_pkg.execution import (
    audit, constraints, problems, resolve, validate_execution,
)
from exercise_library_generator_pkg.mechanics import assess, equipment_facts
from test_mechanics import profile


def facts(**changes):
    return dict(dict(posture='rigid', translation='stationary', pivot='feet', support='limbs',
                     purpose='strength', location='thigh', availableHands='both',
                     retention='stabilized', quantities='either', independentLoads='one',
                     sharedGrip='yes', clearance='open'), **changes)


def example(**changes):
    return dict(dict(technique='Hold one weight against the thigh with both hands.',
                     quantity='one', hands='both', retention='stabilized', height='stationary',
                     support='limbs', grip='fixed', pivot='feet', purpose='strength',
                     clearance='open', contact='ground'), **changes)


def setup(kind='DUMBBELL', **changes):
    row = dict(id='r', name='Test movement', equipmentId='p', exerciseType='WEIGHT',
               muscleGroups=['FRONT_ABS'], requiredAccessoryEquipmentIds=[])
    items = {'p': dict(type=kind)}
    prior = assess([row], items, [profile(**changes)])[0]
    return row, items, prior


def test_independent_paths_and_available_hands():
    assert constraints(facts(independentLoads='two'))['compatibleQuantities'] == [2]
    assert not problems(dict(coupling='free', count=2, supports=[]), facts(), {})
    assert problems(dict(coupling='free', count=2, supports=[]), facts(availableHands='one'), {})
    assert problems(dict(coupling='free', count=1, supports=[]), facts(retention='pinch'), {})


def test_torso_translation_is_independent_of_posture():
    gear = dict(coupling='torso_mount')
    assert problems(gear, facts(), {})
    assert not problems(gear, facts(translation='vertical'), {})
    assert not problems(gear, facts(purpose='conditioning'), {})
    assert not problems(gear, facts(purpose='stabilization'), {})


@pytest.mark.parametrize('bad', [
    dict(quantity='two'), dict(clearance='uncertain'), dict(hands='neither'),
    dict(retention='pinch'), dict(retention='loose'), dict(contact='elevated_impact'),
    dict(grip='independent', retention='grip'),
])
def test_review_cannot_overrule_physical_conflict(bad):
    row, items, prior = setup(retention='loose')
    assert validate_execution(row, equipment_facts(row, items), prior, facts(),
                              example(**bad), {'compatible': True, 'assessment': 'Hand control confirmed.'})


def test_unchanged_source_and_independent_check_are_required():
    row, items, prior = setup(retention='loose')
    def decide(check):
        return resolve([row], items, [prior], {'r': facts()}, {'r': example()}, {'r': check})[0]
    assert decide({'compatible': True, 'assessment': 'Hand control confirmed.'})['status'] == 'PASS'
    assert decide({'compatible': False, 'assessment': 'The instructions conflict.'})['status'] == 'REVIEW'
    assert decide({})['status'] == 'REVIEW'
    assert prior['status'] == 'REVIEW'
    items['p']['type'] = 'DUMBBELLS'
    with pytest.raises(ValueError, match='Stale'):
        decide({'compatible': True, 'assessment': 'Hand control confirmed.'})


def test_single_candidate_review_has_no_audit_labels_or_prior_verdict():
    row, items, prior = setup(retention='loose')
    def call(messages):
        request = json.loads(messages[-1]['content'])
        if 'hand_loads' in request['fields']:
            return json.dumps({'M0': dict(hand_loads='single', supports=[], connections=[])})
        if 'issue' in request['fields']:
            return json.dumps({'M0': dict(issue='none', reason='')})
        return json.dumps({'M0': example() if 'technique' in request['fields'] else facts()})
    def review(messages):
        data = json.loads(messages[-1]['content'])['slots']['M0']
        assert set(data) == {'original', 'proposed'}
        assert data['original']['count'] == 1
        assert data['original']['targets'] == row['muscleGroups']
        return '{"M0":{"compatible":true,"assessment":"Hand control confirmed."}}'
    result = audit([row], items, [prior], call, review_call=review)
    assert result[0]['status'] == 'PASS'


def test_geometry_overrules_a_fixed_grip_proposal_for_wide_sweep():
    row, items, prior = setup('BARBELL', grip='spreading')
    proposal = example(retention='grip')
    approval = dict(compatible=True, assessment='Can hold the bar.')
    args = (row, equipment_facts(row, items), prior, facts(), proposal, approval)
    assert validate_execution(*args, {'path': 'lateral_sweep'}) == ['The original action requires separate hand paths']
    assert validate_execution(*args, None) == [Gap.HAND_PATH.value]
    assert validate_execution(*args, {'path': 'unknown'}) == [Gap.HAND_PATH.value]
    assert not validate_execution(*args, {'path': 'rotation'})


def test_machine_feature_and_missing_support_survive_accepted_proposal():
    row, items, prior = setup('CARDIO_MACHINE', features=['backward'])
    errors = validate_execution(row, equipment_facts(row, items), prior, facts(),
                                example(), dict(compatible=True, assessment='Plausible.'))
    assert any('backward' in e for e in errors)


def test_stationary_body_load_cannot_be_made_effective_by_renaming_purpose():
    row, items, prior = setup('WEIGHTVEST', position='supine', moving='legs', torso='supported')
    errors = validate_execution(row, equipment_facts(row, items), prior, facts(),
                                example(purpose='conditioning', retention='mounted'),
                                dict(compatible=True, assessment='Possible.'))
    assert any('limb motion' in e for e in errors)
    assert any('stimulus' in e for e in errors)


def reading(**changes):
    return dict(dict(identity='matches', impact='floor', roller='absent', control='shared',
                     torso='stationary', resistance='direct', clearance='normal'), **changes)


APPROVED = dict(compatible=True, assessment='Compatible technique.')


def test_ground_contacts_do_not_invent_equipment_or_erase_explicit_requirements():
    row, items, prior = setup(features=['impact_on_support'])
    args = row, equipment_facts(row, items), prior, facts(), example(contact='rolling_feet'), APPROVED
    assert not validate_execution(*args, contacts=reading())
    assert prior['profile']['features'] == ['impact_on_support']
    assert validate_execution(*args, contacts=reading(impact='elevated'))
    row['planningProfile'] = dict(inferred=dict(setupCue='Place feet on the roller.'))
    assert validate_execution(*args, contacts=reading())
    assert validate_execution(*args)


def test_supported_limb_action_and_braced_hold_have_different_load_paths():
    row, items, prior = setup('WEIGHTVEST', position='side', moving='static', effort='isometric',
                              contacts=['forearms', 'feet'])
    args = row, equipment_facts(row, items), prior, facts(support='surface'), example(retention='mounted'), APPROVED
    assert not validate_execution(*args, contacts=reading(resistance='bracing', control='mounted'))
    prior['profile'].update(moving='legs', effort='dynamic', torso='supported')
    assert validate_execution(*args, contacts=reading(resistance='bracing', control='mounted'))


def test_stance_and_geometry_survive_corroborated_shared_grip():
    row, items, prior = setup('BARBELL', path='vertical')
    args = row, equipment_facts(row, items), prior, facts(), example(grip='independent'), APPROVED
    assert not validate_execution(*args, contacts=reading())
    assert validate_execution(*args, contacts=reading(), stance=dict(required='straddle', described='symmetric'))
    prior['profile']['grip'] = 'spreading'
    assert validate_execution(*args, geometry={'path': 'lateral_sweep'}, contacts=reading())


def test_retry_is_reviewed_on_its_own_technique_and_cannot_bypass_equipment():
    row, items, prior = setup(retention='loose')
    seen = []
    def call(messages):
        request = json.loads(messages[-1]['content'])
        fields = request['fields']
        if 'identity' in fields:
            value = reading()
        elif 'technique' in fields:
            retry = 'previous' in request['slots']['M0']
            value = example(technique='Alternate grip.' if retry else 'First grip.', quantity='two' if retry else 'one')
        else:
            value = facts()
        return json.dumps({'M0': value})

    def review(messages):
        seen.append(json.loads(messages[-1]['content'])['slots']['M0']['proposed'])
        return json.dumps({'M0': dict(compatible=len(seen) == 2, assessment='Checked.')})

    result = audit([row], items, [prior], call, review_call=review)[0]
    assert seen == ['First grip.', 'Alternate grip.']
    assert result['status'] == 'REVIEW'
    assert any('quantity' in error for error in result['alternativeReasons'])


def test_paired_load_clearance_depends_on_placement_and_count_evidence():
    row, items, prior = setup('DUMBBELLS', quantity='one')
    gear = equipment_facts(row, items)
    proposal = example(quantity='two', grip='none')
    for count, clearance, conflict in [('one', 'uncertain', True), ('two', 'open', False)]:
        data = facts(location='pelvis', quantities=count, clearance=clearance)
        errors = validate_execution(row, gear, prior, data, proposal, APPROVED, contacts=reading(control='two_hands'))
        assert bool(errors) == conflict


def test_vertical_orientation_does_not_override_a_stationary_wearable():
    from exercise_library_generator_pkg.contact_evidence import reconcile

    row, items, prior = setup('WEIGHTVEST', position='suspended', effort='isometric',
                              contacts=['hands'], moving='static', torso='fixed')
    item = equipment_facts(row, items)
    candidate = example(height='vertical', retention='mounted', support='suspended')
    obs = dict(impact='absent', roller='absent', control='mounted', torso='suspended_hold',
               identity='matches', resistance='bracing', clearance='normal')
    for posture in ('suspended_hold', 'stationary'):
        _, _, normalized, _ = reconcile(row, item, prior, facts(), candidate, dict(obs, torso=posture))
        assert normalized['height'] == 'stationary'
    assert candidate['height'] == 'vertical'
    _, _, moving, _ = reconcile(row, item, prior, facts(translation='vertical'), candidate,
                                 dict(obs, torso='rises'))
    assert moving['height'] == 'vertical'


def test_isolated_audit_preserves_nested_requests_and_validates_alignment():
    row, items, prior = setup(retention='loose')
    rows = [dict(row, id=str(i), name=f'Motion {i}',
                 planningProfile=dict(inferred=dict(executionCue=f'Move {i}'))) for i in range(3)]
    before = [dict(prior, id=r['id']) for r in rows]
    requests = []

    def call(messages):
        data = json.loads(messages[-1]['content'])
        assert list(data['slots']) == ['M0']
        requests.append(json.dumps(messages))
        return json.dumps({'M0': example() if 'technique' in data['fields'] else facts()})

    def review(messages):
        assert list(json.loads(messages[-1]['content'])['slots']) == ['M0']
        requests.append(json.dumps(messages))
        return '{"M0":{"compatible":true,"assessment":"Hand control confirmed."}}'

    def run(group, profiles):
        return audit(group, items, profiles, call, 2, review_call=review, isolated_reviews=True)

    expected = [run([r], [p])[0] for r, p in zip(rows, before, strict=True)]
    assert len(requests) > 3 * len(rows)
    baseline = sorted(requests)
    requests.clear()
    assert run(rows[::-1], before[::-1]) == expected[::-1]
    assert sorted(requests) == baseline
    requests.clear()
    with pytest.raises(ValueError, match='different movement'):
        run(rows, before[::-1])
    with pytest.raises(ValueError, match='Duplicate'):
        run(rows * 2, before * 2)
    assert not requests


def test_isolated_invalid_profile_has_one_distinct_retry():
    from exercise_library_generator_pkg.execution import EXTRACT
    row, items, prior = setup()
    calls = []

    def model(messages):
        prompt = messages[0]['content']
        if prompt.startswith(EXTRACT):
            calls.append(prompt)
            return '{}' if len(calls) == 1 else json.dumps({'M0': facts()})
        return '{}'

    result, = audit([row], items, [prior], model, isolated_reviews=True)
    assert len(calls) == 2 and calls[0] != calls[1]
    assert result['profile'] == facts()
