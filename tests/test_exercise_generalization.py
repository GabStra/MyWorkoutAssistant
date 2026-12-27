"""Focused metric and split integrity checks, with no network calls."""
import importlib.util
from pathlib import Path
import sys

import pytest


@pytest.fixture(scope='module')
def bench():
    directory = Path(__file__).resolve().parents[1] / 'benchmarks/exercise_generalization'
    spec = importlib.util.spec_from_file_location('exercise_generalization', directory / 'benchmark.py')
    module = importlib.util.module_from_spec(spec)
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(directory))
        patch.delitem(sys.modules, 'generate', raising=False)
        spec.loader.exec_module(module)
    return module


def test_separate_uncertainty_wrong_reasons_and_no_denominator(bench):
    entries = [dict(verdict='problem', status='REVIEW', match=False),
               dict(verdict='verify', status='REJECT'), dict(verdict='problem', status='PASS')]
    result = bench.metrics(entries)
    assert result['detection'] == (1, 2)
    assert result['explanations'] == (0, 1)
    assert result['explainedDetection'] == (0, 2)
    assert result['uncertain'] == (1, 1)
    assert bench.ratio(result['falseAlarms']) == '—'


def test_pair_requires_control_pass_and_defect_match(bench):
    control = dict(pair='p', arm='control', status='REVIEW')
    changed = dict(pair='p', arm='mutation', status='REJECT', match=False)
    assert bench.paired([control, changed])['flips'] == 0
    control['status'] = 'PASS'
    assert bench.paired([control, changed]) == dict(total=1, flips=1, explained=0)
    with pytest.raises(ValueError):
        bench.paired([changed])


def test_identity_and_grade_guards(bench):
    with pytest.raises(ValueError):
        bench.decisions([dict(id='x')], [dict(id='y')])
    with pytest.raises(ValueError):
        bench.grade([dict(key='a', name='n', verdict='problem', status='REVIEW',
                          expected='missing connection', actual=['review'])], [])


def test_family_and_combination_normalization(bench):
    assert bench.family(dict(name='Single-Arm Dumbbell Row')) == bench.family(dict(name='Cable Row'))
    assert bench.family(dict(name='Unclassified pattern')) is None
    one = dict(equipmentId='a', requiredAccessoryEquipmentIds=['x', 'y'])
    assert bench.combo(one) == bench.combo(dict(one, requiredAccessoryEquipmentIds=['y', 'x']))
    assert bench.combo(one) != bench.combo(dict(one, equipmentId='b'))


def test_transfer_and_single_change_invariants(bench):
    _, gear, groups, combos = bench.exposure()
    cases = bench.cases()
    source, items = bench.render(cases, 'control', gear)
    changed, other = bench.render(cases, 'mutation', gear)
    for case, before, after in zip(cases, source, changed, strict=True):
        if case['principle'] == 'family_transfer':
            assert bench.family(before) and bench.family(before) not in groups
        if case['principle'] == 'equipment_transfer':
            assert bench.combo(before) not in combos and bench.family(before) in groups
        keys = {k for k in before if before[k] != after[k]} - {'id'}
        assert len(keys) == 1
        if 'removeCapability' in case['change']:
            assert set(items[before['equipmentId']]['capabilities']) - set(
                other[after['equipmentId']]['capabilities']) == {case['change']['removeCapability']}


def test_blind_geometry_collisions_and_exact_diagonal_paths(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'benchmarks/exercise_generalization'))
    from geometry_blind import mask, score, digest
    assert mask('Seated High-to-Low Movement') == mask('Seated Low-Pulley Movement') == 'Seated Movement'
    plan = dict(anchor='forward', travel='back', supports={}, pattern='row', contact='handle',
                laterality='unilateral', position='standing', plane='sagittal')
    diagonal = dict(plan, extension=dict(anchor=['forward', 'down'], travel=['back', 'up']))
    entries = [dict(plan=diagonal), dict(plan=plan)]
    hints = dict(travel=dict(status='agreed', value=['back']), pulley=dict(status='agreed', value='low'))
    records = {'x': dict(estimates=hints)}
    mixed = score({'x': entries}, records, set())
    assert len(mixed) == 2 and all(r['expected'] is None for r in mixed)
    height, travel = score({'x': entries[:1]}, records, {digest(entries[0])})
    assert height['audited'] and height['expected'] == 'low'
    assert travel['expected'] == ['back', 'up'] and travel['value'] != travel['expected']
