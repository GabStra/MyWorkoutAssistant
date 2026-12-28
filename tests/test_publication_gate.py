from copy import deepcopy

import pytest

from exercise_library_generator_pkg import catalogue_review, discovery, execution, semantic_neighbors
from exercise_library_generator_pkg.movement_keys import physical_setup
from exercise_library_generator_pkg.publication import decisions


def movement(key, cue='Return to the starting position.', **changes):
    return dict(dict(id=key, name=key, exerciseType='BODY_WEIGHT', equipmentId=None,
                     requiredAccessoryEquipmentIds=[], requiredCapabilities=[],
                     planningProfile=dict(inferred=dict(setupCue='Stand upright.', executionCue=cue,
                                                        support='unsupported', laterality='bilateral',
                                                        jointAction='Hip extension', patterns=['hinge']))), **changes)


@pytest.mark.parametrize('tracking', ['COUNTUP', 'COUNTDOWN', 'BODY_WEIGHT'])
def test_worn_load_identity_and_tracking_are_distinct(tracking):
    items = {'w': dict(type='WEIGHTVEST', availableWeights=[1])}
    prior = movement('old', exerciseType=tracking, equipmentId='w')
    alt = movement('new', exerciseType=tracking, requiredAccessoryEquipmentIds=['w'])
    assert physical_setup(alt, items) == physical_setup(prior, items)
    before = deepcopy(prior)
    assert set(decisions([alt], [prior], items, {})) == {'new'}
    assert prior == before
    if tracking != 'BODY_WEIGHT':
        assert discovery.bind_resistance(alt, items, {}, {}) is alt
    changed = dict(alt, exerciseType='COUNTDOWN' if tracking == 'COUNTUP' else 'COUNTUP')
    assert not decisions([changed], [prior], items, {})


def test_disagreement_and_non_duplicate_reviews_do_not_trigger_auto_removal():
    peer = movement('old')
    row = movement('new', 'Reverse the hip hinge.')
    review = dict(id='new', status='REVIEW', duplicateOf='old',
                  contactConstraints=dict(supportHands='one'))
    report = dict(catalogueReview=[review], retainedCatalogueReview=[
        dict(id='old', contactConstraints=dict(supportHands='none'))])
    assert not decisions([row], [peer], {}, report)
    assert report['publicationReview'] == {'new': ['old']}
    review['contactConstraints']['supportHands'] = 'none'
    assert set(decisions([row], [peer], {}, report)) == {'new'}
    review.pop('duplicateOf')
    assert not decisions([row], [peer], {}, report)


def test_rejected_representative_cannot_suppress_a_good_version():
    rows = [movement('a'), movement('b'), movement('c')]
    report = dict(catalogueReview=[dict(id='a', status='REJECT', reasons=['Contradiction']),
                                   dict(id='b', status='REVIEW', duplicateOf='a')])
    blocked = decisions(rows, [], {}, report)
    assert blocked['a'] == ['Contradiction']
    assert len(blocked) == 2
    assert 'c' not in blocked


@pytest.mark.parametrize('reverse', ['same', 'uncertain', 'different'])
def test_inventory_compares_new_candidates_to_retained_cues(monkeypatch, reverse):
    new = movement('proposal', movementKey='proposal')
    retained = movement('prior')
    monkeypatch.setattr(semantic_neighbors, 'similarities', lambda texts: [[1, .95], [.95, 1]])
    monkeypatch.setattr(execution, '_ask', lambda *args: {})
    replies = iter(['same', reverse])

    def compare(requests, *args):
        (key, evidence), = requests
        assert 'Stand upright.' in evidence['left'] + evidence['right']
        return {key: dict(verdict=next(replies))}
    monkeypatch.setattr(catalogue_review, '_compare', compare)
    report = dict(filtered=[])
    kept = discovery.canonical_inventory([new], {}, None, 1, report, existing=[retained])
    assert kept == ([] if reverse == 'same' else [new])
    if not kept:
        assert report['canonicalMatches'][0]['kept'] == 'prior'


def test_publication_separates_missing_disputed_and_confirmed_evidence():
    from exercise_library_generator_pkg.publication import screen
    from test_movement_trace import phase, trace
    rows = [movement(k, 'cue ' + k, equipmentId='x') for k in ('a', 'b', 'c', 'd')]
    plan = dict(movement=dict(pattern='isolation'), equipment={}, prescription=dict(intent='repetitions'))
    report = dict(movementPlans={r['id']: plan for r in rows})
    good = trace(phase(), phase(action='lower', elbows='bent'), owner='single')
    bad = dict(good, owner='pair')
    def verify(disputed):
        assert [r['id'] for r in disputed] == ['b', 'c']
        return {'b': good, 'c': bad}
    held = screen(rows, [], {'x': dict(type='DUMBBELL')}, report,
                  {'b': bad, 'c': bad, 'd': good}, verify=verify)
    assert report['publicationDecisions'] == {'a':'REVIEW', 'b':'REVIEW', 'c':'REJECT', 'd':'PASS'}
    assert [r['definition']['id'] for r in report['reviewQueue']] == ['a', 'b']
    assert set(held) == {'a', 'b', 'c'}


def test_direct_agreement_wins_regardless_of_arrival_order():
    from exercise_library_generator_pkg import publication
    rows = [movement('a', 'Raise the load.'), movement('z', 'Rise by extending the hips.')]
    evidence = dict(actions=[['hip', 'extension']], pattern='hinge', position='standing',
                    support='unsupported', laterality='bilateral', contacts=[], strokes=[])
    plan = dict(movement=dict(pattern='hinge', actions=evidence['actions']), equipment={}, prescription={})
    disputed = dict(plan, movement=dict(plan['movement'], actions=[['knee', 'extension']]))
    vote = dict(verdict='same')
    report = dict(physicalIdentities={'a': evidence, 'z': evidence}, movementPlans={'a': disputed, 'z': plan},
                  identityChecks=[dict(id='a', peer='z', first=vote, second=vote)])
    for order in (rows, rows[::-1]):
        pending = {}
        publication.decisions(order, [], {}, report, pending=pending)
        assert pending == {'a': ['Unresolved movement identity']}
    report['movementPlans']['z'] = dict(plan, prescription=dict(intent='repetitions'))
    report['movementPlans'].pop('a')
    publication.decisions([rows[1]], [rows[0]], {}, report, pending={})
    assert report['publicationReview'] == {'z': ['a']}


def test_one_hand_alias_is_only_a_review_and_preserves_two_hand_variants():
    old = movement('old', name='Single-Arm Dumbbell Raise', equipmentId='x')
    new = movement('new', 'Lift upward.', name='Single-Dumbbell Raise', equipmentId='x')
    items = {'x': dict(type='DUMBBELL')}
    report = dict(retainedMovementPlans={'old': dict(equipment=dict(gripHands=1))},
                  spatialReadings={'new': dict(spacing='single')})
    pending = {}
    assert not decisions([new], [old], items, report, pending=pending)
    assert 'new' in pending
    report['movementPlans'] = {'new': dict(equipment=dict(gripHands=2))}
    decisions([new], [old], items, report, pending={})
    assert not report['publicationReview']
