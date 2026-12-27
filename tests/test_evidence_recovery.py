import json

import pytest

from exercise_library_generator_pkg.evidence_recovery import Gap, PREFIX, recover
from test_execution import APPROVED, example, facts, reading, setup


def pending(gap=Gap.SOURCE, **changes):
    return dict(dict(status='REVIEW', reasons=[gap.value], evidenceGaps=[gap.value],
                     contacts=reading(), checks=APPROVED, proposal=example()), **changes)


@pytest.mark.parametrize('reply,dispute,status', [(facts(), False, 'PASS'), (None, False, 'REVIEW'),
                                                  (facts(), True, 'REVIEW')])
def test_recheck_missing_profile(reply, dispute, status):
    row, items, prior = setup()
    result = pending(consistency=dispute)
    calls = []

    def call(messages):
        calls.append(messages[0]['content'])
        return json.dumps({'M0': reply})

    recover([row], items, [prior], {'r': result}, call, 1)
    assert len(calls) == 1 and calls[0].startswith(PREFIX)
    assert result['status'] == status
    assert result['reasons'] == ([] if status == 'PASS' else [Gap.SOURCE.value])


def test_clearance_requires_agreement():
    row, items, prior = setup('BARBELL')
    result = pending(Gap.SEAT, profile=facts())
    answers = iter(['clear', 'unknown'])
    recover([row], items, [prior], {'r': result},
            lambda _: json.dumps({'M0': {'clearance': next(answers)}}), 1)
    assert result['recovery']['blocked']
    assert result['status'] == 'REVIEW'


def test_skip_unrelated_reviews_and_reject_stale_input():
    row, items, prior = setup()
    for result in (pending(status='REJECT'), pending(Gap.HARDWARE), pending(findings=['conflict']),
                   pending(reasons=[Gap.SOURCE.value, 'other'])):
        recover([row], items, [prior], {'r': result}, pytest.fail, 1)
        assert 'recovery' not in result
    for stale in (dict(prior, id='other'), dict(prior, equipment={})):
        with pytest.raises(ValueError, match='Mismatched recovery'):
            recover([row], items, [stale], {'r': pending()}, pytest.fail, 1)
