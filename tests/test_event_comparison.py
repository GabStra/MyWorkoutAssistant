import json

import pytest

from exercise_library_generator_pkg import catalogue_review as review
from exercise_library_generator_pkg.structured_relations import needs_alignment, parse


def events(text, *rows):
    return parse(json.dumps(dict(facts=rows)), source=text, events=True)


def test_limb_travel_unifies_distal_actor_but_support_does_not():
    def compare(value):
        a = events('first', ['foot', 'right', 'effort', value, 'none', 'first'])
        b = events('second', ['leg', 'right', 'effort', value, 'none', 'second'])
        return needs_alignment(a, b, 'first', 'second')

    assert not compare('forward')
    assert compare('floor')


def test_shared_order_requires_unique_anchors_and_positive_evidence():
    lift = ['arm', 'both', 'effort', 'up', 'none', 'lift']
    wait = ['body', 'unknown', 'hold', 'static', 'none', 'wait']
    a = events('lift then wait', lift, wait)
    b = events('wait then lift', wait, lift)
    assert needs_alignment(a, b, 'lift then wait', 'wait then lift')
    assert not needs_alignment(a, b, 'lift then wait then lift', 'wait then lift')
    assert not needs_alignment(a, events('lift', lift), 'lift then wait', 'lift')


@pytest.mark.parametrize('change, expected', [
    ('substituted', True), ('unchanged', False), ('unknown', False), ('invented', False),
])
def test_event_veto_requires_structured_change(change, expected):
    rows = {'a': dict(executionCue='rest on forearms', jointAction='summary A'),
            'b': dict(executionCue='rest on palms', jointAction='summary B')}
    seen = []

    def call(messages):
        prompt, text = [m['content'] for m in messages]
        if prompt.startswith('Read ONE physical'):
            part, quote = ('forearm', 'forearms') if 'forearms' in text else ('hand', 'palms')
            return json.dumps(dict(facts=[[part, 'both', 'hold', 'floor', 'none', quote]]))
        request = json.loads(text)['slots']['M0']
        seen.append(request)
        assert 'summary' not in text
        if prompt.startswith(review._DELTA):
            return json.dumps(dict(change=change))
        return json.dumps(dict(actor='hand', phase='hold', axis='contact', event='Forearms support the body',
                               a='required', b='excluded', left='rest on forearms', right='rest on palms'))

    result = review.relationship_vetoes(rows, [('a', 'b')], call, 1)
    assert bool(result) == expected
    assert seen[0]['left'] == ' '.join(seen[1]['second'])
    assert seen[0]['right'] == ' '.join(seen[1]['first'])
    if expected:
        assert result['a', 'b']['change'] == change


@pytest.mark.parametrize('axis, expected', [('posture', True), ('invented', False)])
def test_configuration_check_is_independent_of_the_proposed_event(axis, expected):
    rows = {'a': dict(setupCue='Sit down'), 'b': dict(setupCue='Stand up')}

    def call(messages):
        prompt, text = [m['content'] for m in messages]
        if prompt.startswith('Read ONE physical'):
            state = 'seated' if text == 'Sit down' else 'standing'
            return json.dumps(dict(facts=[['body', 'unknown', 'start', state, 'none', text]]))
        if prompt.startswith(review._ALIGNMENT):
            return json.dumps(dict(actor='body', phase='start', axis=axis, event='Start seated',
                                   a='required', b='excluded', left='Sit down', right='Stand up'))
        assert prompt == review._DELTA
        assert json.loads(text)['slots']['M0'] == dict(first=['Stand up'], second=['Sit down'], axis=axis)
        return json.dumps(dict(change='substituted'))

    assert bool(review.relationship_vetoes(rows, [('a', 'b')], call, 1)) == expected


def test_timing_anchor_can_belong_to_either_side():
    rows = {'left': dict(executionCue='Pause then rise'), 'right': dict(executionCue='Rise then pause')}

    def call(messages):
        prompt, text = [m['content'] for m in messages]
        if prompt.startswith('Read ONE physical'):
            return json.dumps(dict(facts=[
                ['body', 'unknown', 'hold', 'static', 'none', text[:5] if text.startswith('Pause') else 'pause'],
                ['body', 'unknown', 'effort', 'up', 'none', text[-4:] if text.startswith('Pause') else 'Rise']]))
        if prompt == review._ALIGNMENT:
            return json.dumps(dict(actor='body', phase='hold', axis='order', event='Rise precedes pause',
                                   a='excluded', b='required', left='Pause then rise', right='Rise then pause'))
        assert prompt == review._DELTA
        assert json.loads(text)['slots']['M0'] == dict(first=['Pause then rise'], second=['Rise then pause'],
                                                       axis='order', observation='Rise precedes pause')
        return json.dumps(dict(change='reordered'))

    proof = review.relationship_vetoes(rows, [('left', 'right')], call, 1)['left', 'right']
    assert proof['left'] == 'Pause then rise' and proof['change'] == 'reordered'
