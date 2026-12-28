import json

import pytest

from exercise_library_generator_pkg import catalogue_review as review


def row(key, **fields):
    facts = dict(setupCue='Stand upright', executionCue='Extend both elbows')
    facts.update(fields)
    return dict(id=key, name='Title ' + key, equipmentId='load', exerciseType='WEIGHT',
                planningProfile=dict(inferred=facts))


def prior(*rows):
    return [dict(id=r['id'], status='PASS', reasons=[]) for r in rows]


def model(messages):
    prompt = messages[0]['content']
    slots = json.loads(messages[1]['content'])['slots']
    if prompt == review.movement_trace._READ:
        assert all(set(slot) == {'setupCue', 'executionCue'} for slot in slots.values())
        answer = dict(actor='elbow', owner='unknown', position='standing', elbows='bent', contacts=[], phases=[
            dict(path='extends', owner='unknown', position='standing', elbows='straight', action='extend', drivers=['triceps'], braces=[])])
    elif prompt == review._MATCH:
        assert 'Title' not in str(slots)
        answer = dict(matches=['C0', 'C99'])
    elif prompt.startswith((review._DIFFERENCE, review._CONFIRM)):
        answer = dict(verdict='same', left='Stand upright', right='Stand upright', reason='Same stance and elbow path.')
    elif prompt.startswith(review._CHALLENGE):
        answer = dict(verdict='compatible', left='Title', right='Stand upright', reason='No contradiction.')
    else:
        answer = dict(issue='none', reason='')
    return json.dumps(dict.fromkeys(slots, answer))


def test_keep_retained_identity_and_do_not_mutate_baseline():
    new, old = row('new'), row('old')
    old['exerciseType'] = 'BODY_WEIGHT'
    baseline = prior(new)
    result, = review.audit([new], {}, baseline, model, existing=[old])
    assert result['status'] == 'REVIEW' and result['duplicateOf'] == 'old'
    assert baseline == prior(new)


def test_disputed_match_and_disputed_claim_do_not_flag():
    rows = [row('a'), row('b')]

    def disagree(messages):
        prompt = messages[0]['content']
        if prompt == review._CONSISTENCY:
            return json.dumps(dict.fromkeys(['M0', 'M1'], dict(issue='identity', reason='Different task')))
        if prompt.startswith(review._CONFIRM):
            return json.dumps(dict(M0=dict(verdict='different', left='Stand upright', right='Stand upright', reason='Different loads')))
        return model(messages)

    results = review.audit(rows, {}, prior(*rows), disagree)
    assert all(r['status'] == 'PASS' and 'duplicateOf' not in r for r in results)


def test_structured_evidence_preserves_rejection_and_checks_linked_support_only():
    r = row('a', preparation='rack', bench='flat', setupCue='Use an inclined bench')
    items = {'prop': dict(capabilities=['RACKED_BAR_SUPPORT'])}
    baseline = [dict(id='a', status='REJECT', reasons=['prior'])]
    result, = review.audit([r], items, baseline, model)
    assert result['status'] == 'REJECT' and len(result['reasons']) == 3
    r['requiredAccessoryEquipmentIds'] = ['prop']
    assert len(list(review._conflicts(r, items))) == 1
    with pytest.raises(ValueError):
        review.audit([r], {}, prior(row('b')), model)


def test_malformed_consistency_is_not_a_pass():
    r = row('a')
    result, = review.audit([r], {}, prior(r), lambda _: '{}')
    assert result['status'] == 'REVIEW' and result['consistency']['initial'] is None


def test_distinct_limb_modes_override_agreement_and_isolated_reviews_use_one_slot():
    rows = [row('a', laterality='alternating'), row('b', laterality='unilateral')]

    def isolated(messages):
        assert list(json.loads(messages[1]['content'])['slots']) == ['M0']
        return model(messages)

    results = review.audit(rows, {}, prior(*rows), isolated, isolated=True)
    for result in results:
        assert result.pop('movementTrace')['trace']['elbows'] == 'bent'
    assert results == prior(*rows)


def test_target_check_requires_active_leg_drive_and_considers_secondary_muscles():
    r = row('a', patterns=['squat'], jointAction='Hip and knee extension')
    r['muscleGroups'] = ['FRONT_ABS']
    assert len(list(review._conflicts(r, {}))) == 1
    r['secondaryMuscleGroups'] = ['FRONT_QUADRICEPS']
    assert not list(review._conflicts(r, {}))


def test_claim_decision_checks_two_original_sources_instead_of_issue_labels():
    r = row('a', jointAction='Elbows flex')
    baseline = prior(r)
    baseline[0]['contract'] = dict(initial=dict(issue='joint', reason='Wrong direction'))

    def call(messages):
        prompt = messages[0]['content']
        if prompt == review._CONSISTENCY:
            return json.dumps(dict(issue='identity', reason='Different arm task'))
        if prompt.startswith(review._CHALLENGE):
            data = json.loads(messages[1]['content'])['slots']['M0']
            assert data['objections'] == ['Different arm task', 'Wrong direction']
            return json.dumps(dict(verdict='conflict', left='Elbows flex', right=quote, reason='Opposite directions'))
        return model(messages)

    quote = 'Extend both elbows'
    result, = review.audit([r], {}, baseline, call)
    assert result['reasons'] == ['Opposite directions']
    quote = 'Lift the load'
    result, = review.audit([r], {}, baseline, call)
    assert result['reasons'] == [review.Gap.FIELDS.value]


@pytest.mark.parametrize('bad', ['unquoted', 'uncertain', 'different'])
def test_unproven_equivalence_cannot_merge_movements(bad):
    rows = [row('a'), row('b', setupCue='Sit down')]

    def call(messages):
        prompt = messages[0]['content']
        if prompt.startswith(review._CONFIRM):
            return json.dumps(dict(verdict='same', left='Stand upright', right='Sit down', reason='Same action'))
        if prompt.startswith(review._DIFFERENCE):
            return json.dumps(dict(verdict='same' if bad == 'unquoted' else bad,
                                   left='No backrest' if bad == 'unquoted' else 'Sit down',
                                   right='Stand upright', reason='Check posture'))
        return model(messages)

    assert not review.duplicates(rows, {}, call, 1)


def test_contested_claim_requires_a_grounded_rebuttal():
    r = row('a', jointAction='Elbow extension')
    baseline = prior(r)
    baseline[0]['contract'] = dict(initial=dict(issue='joint', reason='Different direction'))

    def call(messages):
        if messages[0]['content'].startswith(review._CHALLENGE):
            data = json.loads(messages[1]['content'])['slots']['M0']
            contested = 'objections' in data
            return json.dumps(dict(verdict='conflict' if contested else 'compatible',
                                   left='Elbow extension', right='Extend both elbows' if contested else citation,
                                   reason='Check joint direction.' if contested else 'The same elbows extend.'))
        return model(messages)

    citation = 'Invented text'
    result, = review.audit([r], {}, baseline, call)
    assert result['status'] == 'REVIEW'
    citation = 'Extend both elbows'
    result, = review.audit([r], {}, baseline, call)
    assert result['status'] == 'PASS'
    assert result['consistency']['independent']['right'] == citation


def test_contract_adjudication_includes_disputed_metadata():
    r = row('x', patterns=['vertical_pull'], executionCue='Press forward')
    baseline = prior(r)
    baseline[0]['contract'] = dict(initial=dict(issue='identity', reason='Pattern mismatch'))

    def call(messages):
        if messages[0]['content'].startswith(review._CHALLENGE):
            data = json.loads(messages[1]['content'])['slots']['M0']
            assert "patterns: ['vertical_pull']" in data['left']
            return json.dumps(dict(verdict='conflict', left='vertical_pull', right='Press forward',
                                   reason='Pull pattern contradicts forward press.'))
        return model(messages)

    result, = review.audit([r], {}, baseline, call)
    assert result['reasons'] == ['Pull pattern contradicts forward press.']
