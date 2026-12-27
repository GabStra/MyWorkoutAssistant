import json

import pytest

from exercise_library_generator_pkg.evidence_gaps import Gap, reconcile
from exercise_library_generator_pkg.mechanics import MISSING_IMPACT_RATING
from exercise_library_generator_pkg.contact_constraints import hand_conflict


def review(*reasons, **data):
    record = dict(status='REVIEW', reasons=list(reasons), **data)
    reconcile(record)
    return record


def test_gaps_round_trip_and_keep_independent_conflicts():
    gap = json.loads(json.dumps(Gap.PROFILE))
    conflict = 'The moving attachment conflicts with the fixed support.'
    result = review(gap, conflict, 'Check clearance', equipmentQuestions=['Check clearance'])
    assert result['status'] == 'REVIEW'
    assert result['findings'] == [conflict]
    assert result['evidenceGaps'] == [gap, 'Check clearance']
    assert review(gap)['status'] == 'REVIEW'
    # Free text is not classified by its first word.
    assert review('Missing required interface')['evidenceGaps'] == []


def bench(action='lower'):
    return dict(movementTrace=dict(trace=dict(position='supine', contacts=['bench'],
                                               phases=[dict(position='supine', action=action)])),
                physicalModel=dict(phase=dict(torso='back_pad')), profile=dict(clearance='open'),
                contactConstraints=dict(torso='supported'), checks=dict(compatible=True),
                contacts=dict(identity='matches', impact='absent', clearance='normal'))


def test_only_positive_counterevidence_can_resolve_a_question():
    assert review(Gap.SEAT.value, **bench())['status'] == 'PASS'
    assert review(MISSING_IMPACT_RATING, **bench())['status'] == 'PASS'
    assert review(MISSING_IMPACT_RATING, **bench('jump'))['status'] == 'REVIEW'
    data = bench()
    data['profile']['clearance'] = 'obstructed'
    assert review(Gap.SEAT.value, **data)['status'] == 'REVIEW'
    data = bench()
    data['contacts']['identity'] = 'contradicts'
    assert review(Gap.SEAT.value, **data)['status'] == 'REVIEW'


@pytest.mark.parametrize('status', ['REJECT', 'REVIEW'])
def test_unrelated_findings_and_rejections_are_never_removed(status):
    result = dict(status=status, reasons=[Gap.SEAT.value, 'Independent conflict'], **bench())
    reconcile(result)
    assert result['status'] == status
    assert 'Independent conflict' in result['reasons']
    assert (Gap.SEAT in result.get('resolvedEvidence', {})) == (status == 'REVIEW')


def test_conflicting_hand_counts_require_independent_support_and_no_fixed_hand():
    data = dict(movementTrace=dict(trace=dict(position='standing', contacts=['free_load'],
                                               phases=[dict(position='standing', action='step')])),
                physicalModel=dict(phase=dict(handFixed=False, objectCount=2)),
                reconciliation=dict(evidence=dict(contacts=dict(
                    workingHands='both', supportHands='zero', supportSite='feet', connection='grip'))))
    assert review(hand_conflict(1, 2), **data)['status'] == 'PASS'
    data['physicalModel']['phase']['handFixed'] = True
    assert review(hand_conflict(1, 2), **data)['status'] == 'REVIEW'


def test_hand_roll_does_not_clear_unverified_foot_use():
    data = bench()
    data['profile']['pivot'] = 'knees'
    data['contacts']['roller'] = 'hands'
    data['contactConstraints']['supportHands'] = 'both'
    data['physicalModel']['phase'] = dict(objectMotion='roll', handSupport='implement')
    trace = data['movementTrace']['trace']
    trace.update(position='kneeling', contacts=['roller'])
    assert review(Gap.ROLLER.value, **data)['status'] == 'PASS'
    data['contacts']['roller'] = 'feet'
    assert review(Gap.ROLLER.value, **data)['status'] == 'REVIEW'
