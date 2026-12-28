import pytest

from exercise_library_generator_pkg.movement_signature import signature


def read(setup='', laterality=None, execution='', trace=None):
    cues = dict(setupCue=setup, executionCue=execution, laterality=laterality, patterns=['vertical_pull'])
    return signature(dict(exerciseType='BODY_WEIGHT', planningProfile=dict(inferred=cues)), {}, trace or {})


@pytest.mark.parametrize('left,right', [
    ('Sit upright', 'Stand upright'),
    ('Wide grip', 'Narrow grip'),
    ('Feet on the floor', 'Feet on a bench'),
    ('Use one arm', 'Use both arms'),
    ('Use partial range', 'Use full range'),
])
def test_missing_detail_does_not_veto_but_explicit_opposites_do(left, right):
    assert not read(left).incompatible(read())
    assert read(left).incompatible(read(right))
    assert read(right).incompatible(read(left))


def test_participating_limbs_and_synchronization_are_distinct():
    alternating = read('Sit upright', 'alternating', 'Move in turn')
    both = read(laterality='bilateral')
    assert alternating != both
    assert not alternating.incompatible(both)
    assert alternating.incompatible(read(laterality='unilateral'))
    assert alternating.incompatible(read(laterality='bilateral', execution='Move simultaneously'))


def test_missing_grip_is_insufficient_for_an_automatic_match():
    trace = dict(position='hanging', contacts=['rings'], phases=[dict(action='pull')])
    sparse = read(laterality='bilateral', trace=trace)
    assert not sparse.identifiable()
    assert not sparse.incompatible(read('Overhand grip', 'bilateral', trace=trace))
    assert not sparse.can_link(read("Overhand grip", "bilateral", trace=trace))
