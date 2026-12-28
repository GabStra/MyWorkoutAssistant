import json

import pytest

from exercise_library_generator_pkg import catalogue_review as review
from exercise_library_generator_pkg.structured_relations import ACTIONS, parse
from test_catalogue_review import model, prior, row


def test_compact_values_have_one_type_and_require_a_source_excerpt():
    values = ' '.join(ACTIONS.values()).split()
    assert len(set(values)) == len(values)
    good = ['arm', 'both', 'effort', 'forward', 'none', 'reach ahead']
    rejected = []
    facts = parse(json.dumps(dict(facts=[good, good[:-1] + ['invented'], good[:3] + ['bad', 'none', 'reach ahead']])),
                  source='Slowly reach ahead', rejected=rejected)
    assert rejected == [1, 2]
    assert len(facts) == 1 and facts[0].action == 'travel'


@pytest.mark.parametrize('a,b,citation,veto', [
    ('required', 'excluded', 'draw inward', True),
    ('required', 'excluded', 'invented', False),
    ('required', 'excluded', 'reach sideways', False),
    ('required', 'unknown', 'draw inward', False),
    ('unknown', 'excluded', 'draw inward', False),
    ('required', 'required', 'draw inward', False),
])
def test_catalogue_checks_only_independently_grounded_differences(a, b, citation, veto):
    rows = [row('a', executionCue='draw inward'), row('b', executionCue='reach sideways')]
    readings = []

    def call(messages):
        prompt, text = [m['content'] for m in messages]
        if prompt.startswith('Read ONE physical'):
            readings.append(text)
            value, quote = ('inward', 'draw inward') if 'inward' in text else ('lateral', 'reach sideways')
            return json.dumps(dict(facts=[['arm', 'both', 'effort', value, 'none', quote]]))
        if prompt.startswith(review._ALIGNMENT):
            return json.dumps(dict(actor='arm', phase='effort', axis='travel', event='Arms move inward',
                                   a=a, b=b, left=citation, right='reach sideways'))
        if prompt.startswith(review._DELTA):
            assert veto
            return json.dumps(dict(change='reversed'))
        return model(messages)

    first, second = review.audit(rows, {}, prior(*rows), call)
    assert sorted(readings) == ['Stand upright draw inward', 'Stand upright reach sideways']
    assert bool(first.get('duplicateDifferences')) == veto
    assert (second.get('duplicateOf') == 'a') != veto
