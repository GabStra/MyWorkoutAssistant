from dataclasses import replace
import json

import pytest

from exercise_library_generator_pkg.structured_relations import Fact, conflicts, differences, parse

FLEX = Fact('elbow', 'left', 'effort', 'joint', 'flex', 'none', 'perform')
EXTEND = replace(FLEX, value='extend')


def test_strict_reading_and_deduplication():
    row = list(vars(FLEX).values())
    assert parse(json.dumps({'facts': [row, row]})) == (FLEX,)
    assert parse('{"facts": []}') == ()
    for bad in [None, {}, {'facts': [], 'claim': 1}, {'facts': [row] * 41},
                {'facts': [row[:-1]]}, {'facts': [row[:4] + ['floor'] + row[5:]]},
                {'facts': [row[:5] + ['leg', 'perform']]}, {'facts': [[None] + row[1:]]}]:
        with pytest.raises(ValueError):
            parse(json.dumps(bad))


@pytest.mark.parametrize('change', [dict(side='right'), dict(actor='knee'), dict(phase='return'),
                                    dict(phase='unknown'), dict(value='rotate_in')])
def test_same_role_required(change):
    other = replace(EXTEND, **change)
    assert not conflicts([FLEX, other])
    assert not differences([FLEX], [other])


def test_modes_and_timing():
    assert conflicts([FLEX, EXTEND])
    assert not conflicts([FLEX, replace(EXTEND, mode='resist')])
    for mode in ('resist', 'avoid'):
        rule = replace(FLEX, phase='throughout', mode=mode)
        assert conflicts([FLEX, rule]) and differences([rule], [FLEX])
    assert not differences([FLEX], [])


def test_compare_support_and_direction_without_rejecting_combined_motion():
    support = Fact('hand', 'both', 'start', 'support', 'floor', 'none', 'perform')
    assert differences([support], [replace(support, value='bench')])
    assert conflicts([support, replace(support, value='free')])
    forward = Fact('arm', 'both', 'effort', 'travel', 'forward', 'none', 'perform')
    lateral = replace(forward, value='lateral')
    assert differences([forward], [lateral])
    assert not conflicts([forward, lateral])
    assert not differences([forward, lateral], [forward])


def test_load_sources_can_coexist_but_are_not_interchangeable():
    line = Fact('hand', 'both', 'throughout', 'load', 'cable', 'none', 'perform')
    band = replace(line, value='band')
    assert differences([line], [band])
    assert not conflicts([line, band])
    assert not differences([line, band], [line])
