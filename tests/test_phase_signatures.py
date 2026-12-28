import pytest

from exercise_library_generator_pkg.structured_relations import differences
from test_signature_evidence import read


@pytest.mark.parametrize('first,second', [
    ('Underhand grip', 'Overhand grip'),
    ('Wide grip', 'Narrow grip'),
    ('Both arms', 'One arm'),
    ('Hands on a bench', 'Hands on the floor'),
    ('Load behind the thighs', 'Load in front of the thighs'),
    ('Elbows bent', 'Elbows straight'),
])
def test_shared_comparison_respects_when_a_state_applies(first, second):
    a = read(first)
    b = read(second)
    assert differences(a.relations, b.relations) and a.incompatible(b)
    assert not a.incompatible(read(execution='Return with ' + second))
    assert not read(execution='Finish with ' + first).incompatible(read(second))
    assert read(execution='Return with ' + first).incompatible(read(execution='Return with ' + second))


def test_permanent_and_ambiguous_evidence():
    assert read('Underhand throughout').incompatible(read(execution='Return overhand'))
    assert not read('Overhand or underhand').incompatible(read('Neutral grip'))
    assert not read('Neutral grip', execution='Rotate palms up').incompatible(read('Neutral grip'))
    assert not read(execution='Palms up at the top').incompatible(read(execution='Palms down at the bottom'))
    assert not read(execution='Palms up while lowering').incompatible(read(execution='Palms down while rising'))


def test_vertical_identity_requires_a_shared_grip_phase():
    trace = dict(position='hanging', contacts=['rings'], phases=[dict(action='pull')])
    start = read('Overhand grip', 'bilateral', trace=trace)
    end = read('', 'bilateral', 'Finish overhand', trace)
    assert not start.incompatible(end)
    assert not start.can_link(end)
    assert start.can_link(read('Pronated grip', 'bilateral', trace=trace))
