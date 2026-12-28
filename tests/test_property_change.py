import json
from dataclasses import replace

import pytest

from exercise_library_generator_pkg import catalogue_review as review
from exercise_library_generator_pkg.structured_relations import Fact, property_change


def test_opposed_motion_skips_pair_judgment():
    rows = {'a': dict(executionCue='Flex the wrist'), 'b': dict(executionCue='Extend the wrist')}

    def call(messages):
        prompt, text = [m['content'] for m in messages]
        if prompt.startswith('Read ONE physical'):
            return json.dumps(dict(facts=[['wrist', 'right', 'effort', text.split()[0].lower(), 'none', text]]))
        assert prompt.startswith(review._ALIGNMENT)
        return json.dumps(dict(left='Flex the wrist', right='Extend the wrist', actor='wrist', phase='effort',
                               axis='joint', event='Wrist flexes', a='required', b='excluded'))

    proof = review.relationship_vetoes(rows, [('a', 'b')], call, 1)['a', 'b']
    assert proof['change'] == 'reversed'
    assert proof['property']['left'] == 'flex' and proof['property']['right'] == 'extend'


def test_property_requires_a_single_cited_value_for_the_same_role_and_phase():
    proof = dict(left='Bend then straighten', right='Straighten', actor='knee', phase='effort', axis='joint')
    a = Fact('knee', 'left', 'effort', 'joint', 'flex', 'none', 'perform')
    b = replace(a, value='extend')
    left, right = {a: ['Bend']}, {b: ['Straighten']}
    assert property_change(proof, left, right)
    assert not property_change(dict(proof, axis='assistance'), left, right)
    assert not property_change(proof, {**left, **right}, right)
    assert not property_change(proof, {a: ['uncited']}, right)
    for mismatch in (dict(phase='return'), dict(side='right'), dict(actor='hip'), dict(mode='avoid')):
        assert not property_change(proof, left, {replace(b, **mismatch): ['Straighten']})


@pytest.mark.parametrize('motion,side,quote,expected', [
    ('changing', 'both', 'Bend', True), ('unknown', 'both', 'Bend', False),
    ('changing', 'left', 'Bend', False), ('changing', 'both', 'Stand', False),
])
def test_articulation_readings_are_independent(motion, side, quote, expected):
    rows = {'a': dict(executionCue='Keep straight'), 'b': dict(setupCue='Stand', executionCue='Bend')}
    proof = dict(actor='knee', phase='effort', axis='angle', left='Keep straight', right='Stand Bend')

    def call(messages):
        text = json.loads(messages[-1]['content'])['slots']['M0']
        assert 'Stand' not in text and ('Bend' in text) != ('Keep straight' in text)
        if 'Bend' in text:
            return json.dumps(dict(quote=quote, motion=motion, side=side))
        return json.dumps(dict(quote='Keep straight', motion='fixed', side='both'))

    a = Fact('knee', 'both', 'throughout', 'angle', 'straight', 'none', 'perform')
    b = Fact('knee', 'both', 'effort', 'joint', 'flex', 'none', 'perform')
    facts = {'a': {a: ['Keep straight']}, 'b': {b: ['Bend']}}
    assert bool(review._articulations({('a', 'b'): proof}, rows, facts, call, 1)) == expected
    facts['b'] = {replace(b, phase='return'): ['Bend']}
    assert not review._articulations({('a', 'b'): proof}, rows, facts, None, 1)


def test_stroke_checks_every_stage_and_ignores_the_reset():
    from exercise_library_generator_pkg.structured_relations import stroke, stroke_differences

    def read(start, effort, finish, reset):
        facts = {Fact('knee', 'left', phase, action, value, 'none', 'perform'): [value]
                 for phase, action, value in [('start', 'angle', start), ('effort', 'joint', effort),
                                              ('end', 'angle', finish), ('return', 'joint', reset)]}
        return stroke(facts, 'straight bent flex extend')

    a = read('straight', 'flex', 'bent', 'extend')
    b = read('bent', 'extend', 'straight', 'flex')
    assert {d['phase'] for d in stroke_differences(a, b)} == {'start', 'effort', 'end'}
    assert not stroke_differences(a, read('straight', 'flex', 'bent', 'flex'))


def test_endpoint_can_contradict_an_event_even_if_alignment_selected_another_axis():
    a = Fact('hand', 'right', 'end', 'grip', 'pronated', 'none', 'perform')
    b = replace(a, value='supinated')
    proof = dict(left='palm down', right='palm up', actor='hand', phase='effort', axis='angle')
    result = property_change(proof, {a: ['palm down']}, {b: ['palm up']})
    assert result['differences'][0]['phase'] == 'end'
    assert result['property']['action'] == 'grip'
    assert not property_change(proof, {a: ['palm down']}, {replace(b, phase='start'): ['palm up']})
    assert not property_change(proof, {a: ['palm down']}, {})
