from types import SimpleNamespace
import pytest
from exercise_library_generator_pkg import catalogue_review, discovery, execution, semantic_neighbors
from exercise_library_generator_pkg.movement_keys import physical_identity


def test_cycle_keeps_order_and_equipment_but_ignores_start_and_load_slot():
    items = {'w': {'type': 'WEIGHTVEST'}}
    row = dict(equipmentId='w', exerciseType='BODY_WEIGHT')
    def key(positions, actions, **fields):
        motion = SimpleNamespace(positions=tuple(positions), actions=tuple(actions))
        return physical_identity(dict(row, **fields), items, motion)
    basic = key('abca', '123')
    assert basic == key('bcab', '234', equipmentId=None, requiredAccessoryEquipmentIds=['w'])
    assert basic != key('acba', '123')
    assert basic != key('abca', '123', requiredAccessoryEquipmentIds=['seat'])
    assert key('aaa', '12') != key('aaa', '13')
    assert key('aa', '1', exerciseType='COUNTDOWN') is None
    assert key(('unknown','a'), '1') is None


@pytest.mark.parametrize('reverse,remaining', [('same', 1), ('different', 2), ('uncertain', 2)])
def test_embedding_alone_cannot_merge(monkeypatch, reverse, remaining):
    rows = [dict(name=name, movementKey=name, exerciseType='BODY_WEIGHT', requiredCapabilities=[],
                 equipmentId=None, requiredAccessoryEquipmentIds=[]) for name in ['One', 'Two']]
    monkeypatch.setattr(semantic_neighbors, 'similarities', lambda texts: [[1, .99], [.99, 1]])
    monkeypatch.setattr(execution, '_ask', lambda *args: {})
    decisions = iter(['same', reverse])
    def check(requests, *args):
        return {key:dict(verdict=next(decisions)) for key, _ in requests}
    monkeypatch.setattr(catalogue_review, '_compare', check)
    report = dict(filtered=[],loadBindings=[dict(name='One')])
    kept = discovery.canonical_inventory(rows, {}, None, 1, report)
    assert len(kept)==remaining and rows[1] in kept
    assert report['identitySearch']['semanticOnly']==1
    rows[1]['requiredAccessoryEquipmentIds']=['other']
    assert discovery.canonical_inventory(rows, {}, None, 1, report)==rows
