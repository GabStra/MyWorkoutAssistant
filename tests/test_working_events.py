import json

import pytest

from exercise_library_generator_pkg import catalogue_review as review
from exercise_library_generator_pkg.structured_relations import Fact


def test_working_events_are_cited_in_execution_and_ordered():
    reading = {
        Fact('arm', 'both', 'hold', 'role', 'fixed', 'none', 'perform'): ['hold still'],
        Fact('arm', 'both', 'effort', 'travel', 'up', 'none', 'perform'): ['lift', 'lift', 'summary'],
        Fact('arm', 'both', 'return', 'travel', 'down', 'none', 'perform'): ['lower'],
    }
    assert review._working_events(reading, 'lift, hold still, lower') == [
        ('effort', 'arm', 'both', 'lift'), ('hold', 'arm', 'both', 'hold still')]


@pytest.mark.parametrize('quote,change,expected', [
    ('reach back', 'reversed', True), ('invented', 'reversed', False),
    ('reach back', 'unknown', False), ('reach back', 'reordered', False),
])
def test_shared_setup_can_be_reconsidered_only_with_citations_and_confirmation(quote, change, expected):
    rows = {k: dict(setupCue='Stand tall', executionCue=cue)
            for k, cue in [('a', 'reach ahead'), ('b', 'reach back')]}
    calls = []

    def call(messages):
        prompt, text = [m['content'] for m in messages]
        if prompt.startswith('Read ONE physical'):
            cue = text.removeprefix('Stand tall ')
            # Body-relative and absolute coordinates still require a separate check.
            value = 'away_from_body' if cue == 'reach ahead' else 'backward'
            return json.dumps(dict(facts=[['arm', 'both', 'effort', value, 'none', cue]]))
        slot = json.loads(text)['slots']['M0']
        if prompt.startswith(review._ALIGNMENT):
            if 'strokes' not in slot:
                return json.dumps(dict(left='Stand tall', right='Stand tall', actor='body', phase='start',
                                       axis='posture', event='Standing', a='required', b='required'))
            calls.append(slot['strokes'])
            return json.dumps(dict(left='reach ahead', right=quote, actor='arm', phase='effort',
                                   axis='travel', event='Reach forward', a='required', b='excluded'))
        if prompt.startswith(review._DELTA):
            assert 'strokes' not in slot
            return json.dumps(dict(change=change))
        return '{}'

    result = review.relationship_vetoes(rows, [('a', 'b')], call, 1)
    assert bool(result) == expected
    assert calls == [[[['effort', 'arm', 'both', cue]] for cue in ('reach ahead', 'reach back')]]
