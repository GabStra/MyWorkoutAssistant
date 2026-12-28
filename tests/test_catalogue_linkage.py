from dataclasses import replace
import json

import pytest

from exercise_library_generator_pkg import catalogue_review as review
from exercise_library_generator_pkg.movement_signature import Signature
from exercise_library_generator_pkg.motion_evidence import Motion
from test_catalogue_review import model, row


def test_recheck_requires_positive_compatible_trace():
    trace = Signature(('gear', 'time', False), 'bilateral', frozenset({'platform'}),
                      ('step',), 'standing', None, frozenset(), frozenset())
    assert trace.same_trace(replace(trace, limbs='alternating'))
    for mismatch in (dict(actions=()), dict(actions=('other',)), dict(contacts=frozenset()),
                     dict(position='unknown'), dict(limbs='unilateral'), dict(load=('gear', 'time', True))):
        assert not trace.same_trace(replace(trace, **mismatch))
    assert not replace(trace, contacts=frozenset()).same_trace(replace(trace, contacts=frozenset()))


def test_binding_differences_preserve_quantities_without_relying_on_accessory_order():
    a = dict(requiredAccessoryEquipmentIds=['a', 'b'], bodyWeightPercentage=40, exerciseType='BODY_WEIGHT')
    b = dict(a, requiredAccessoryEquipmentIds=['b', 'a'])
    assert not review._binding_differences(a, b)
    assert review._binding_differences(a, dict(b, bodyWeightPercentage=45)) == ['bodyWeightPercentage']
    assert review._binding_differences(a, dict(b, requiredAccessoryEquipmentIds=['b'])) == ['requiredAccessoryEquipmentIds']


@pytest.mark.parametrize('family,reverse,linked', [
    ('shared', 'same', True), ('other', 'same', False), ('different', 'same', False),
    ('shared', 'uncertain', False), ('shared', 'different', False),
])
def test_sparse_limb_timing_requires_common_family_and_reverse_agreement(family, reverse, linked):
    rows = [row('a', family='shared', laterality='alternating'),
            row('b', family=family, laterality='bilateral', executionCue='Straighten the elbows')]
    trace = dict(position='standing', contacts=['platform'], phases=[dict(action='step')])
    disputes = {'a': {}, 'b': {}}

    def call(messages):
        prompt = messages[0]['content']
        if prompt.startswith('Read ONE physical'):
            return json.dumps(dict(facts=[]))
        if prompt.startswith((review._RECONCILE, review._DIFFERENCE)):
            verdict = reverse if prompt.startswith(review._DIFFERENCE) else 'same'
            return json.dumps(dict(verdict=verdict, left='Stand upright', right='Stand upright', reason='Comparison'))
        return model(messages)

    motions = {k: Motion.read(trace, {}) for k in disputes}
    result = review.duplicates(rows, {}, call, 1, motions=motions, disputes=disputes)
    assert bool(result) == linked
    assert bool(disputes['a']) == (reverse == 'uncertain')
