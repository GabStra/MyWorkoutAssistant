from exercise_library_generator_pkg.movement_keys import neighbors


def _row(key, **facts):
    return dict(id=key, name='Identical label', equipmentId='load', exerciseType='WEIGHT',
                planningProfile={'inferred': facts})


def test_alias_ranking_ignores_labels_and_optional_supports():
    facts = dict(patterns=['isolation'], laterality='bilateral', jointAction='Elbow extension',
                 executionCue='Straighten both elbows', planes=['sagittal'])
    target = _row('target', **facts)
    target['requiredAccessoryEquipmentIds'] = ['aid']
    peer = dict(_row('peer', **facts), name='Unrelated words')
    others = [_row(str(i), **dict(facts, jointAction='Elbow flexion',
                                  executionCue='Bend both elbows')) for i in range(6)]
    items = {'aid': {'capabilities': ['BALANCE']}}
    rows = [target, *others, peer]
    assert neighbors(rows, items)['target'] == ['peer', '0', '1', '2']
    assert neighbors(reversed(rows), items, limit=1)['target'] == ['peer']


def test_sparse_profiles_preserve_physical_cues_and_inventory_boundaries():
    target = _row('a', jointAction='Rotate shoulders')
    peer = _row('b', jointAction='Rotate shoulder')
    rows = [target, peer, dict(target, id='c', equipmentId='different'),
            dict(target, id='d', exerciseType='COUNTDOWN'), _row('e', family='Rotate shoulders')]
    assert neighbors(rows, {}) == {'a': ['b'], 'b': ['a'], 'c': [], 'd': [], 'e': []}


def test_reviewed_limb_mode_and_setup_rank_inferred_counterpart_first():
    target = dict(_row('a', patterns=['horizontal_press']), reviewedExecution={
        'limbMode': 'unilateral', 'setupConfiguration': [{'state': {'backrestMode': 'inclined'}}]})
    rows = [target, _row('b', patterns=['horizontal_press'], laterality='bilateral', bench='flat'),
            _row('c', patterns=['horizontal_press'], laterality='unilateral', bench='incline')]
    assert neighbors(rows, {}, limit=1)['a'] == ['c']
