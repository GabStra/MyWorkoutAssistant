import json
from copy import deepcopy

import pytest

from exercise_library_generator_pkg.legacy_estimates import agreement, attach, estimate, read_values
from exercise_library_generator_pkg.legacy_physics import reconstruct
from test_incremental_library import library, row


def test_separate_blind_readings_preserve_unknowns_and_existing_evidence():
    rows = [row('Standing movement')]
    gear = library(*rows)
    records = reconstruct(rows, gear, {}, {})
    records['old']['multiple'] = ['plane']
    prompts = []
    def invoke(messages):
        prompts.append(messages[0]['content'])
        item = json.loads(messages[1]['content'])['items']['R0']
        assert set(item) == {'name', 'implement', 'accessories'}
        return json.dumps({'R0': ['seated', 'unilateral', 'flat', 'low', ['forward'],
                                  'row' if len(prompts) == 1 else 'hinge', 'frontal']})
    estimates = estimate(rows, gear, records, invoke, 'test', workers=1)
    assert len(set(prompts)) == 2
    before = deepcopy(records['old']['attributes'])
    attach(rows, gear, records, estimates)
    hints = records['old']['estimates']
    assert records['old']['attributes'] == before
    assert hints['laterality'] == dict(status='agreed', value='unilateral')
    assert hints['pattern'] == dict(status='disagreed', value=None)
    assert hints['plane']['status'] == 'multiple'
    assert hints['travel']['status'] == 'invalid'
    assert not {'position', 'bench', 'pulley'} & hints.keys()
    changed = [dict(rows[0], name='Renamed')]
    stale = reconstruct(changed, gear, {}, {})
    attach(changed, gear, stale, estimates)
    assert 'estimates' not in stale['old']
    readings = estimates['records']['old']['readings']
    readings['audit']['request'] = readings['setup']['request']
    with pytest.raises(ValueError, match='distinct'):
        attach(rows, gear, records, estimates)


def test_invalid_or_partial_answer_never_supplies_a_consensus():
    result = read_values(['standing', None, None, None, ['up', 'down'], 'made_up', 'sagittal'])
    assert result['invalid'] == ['travel', 'pattern']
    assert not read_values(['bad length'])['values']
    other = read_values([None, None, None, None, 'up', 'row', 'sagittal'])
    readings = dict(setup=result, audit=other)
    assert agreement(readings, 'position') == ('abstained', None)
    assert agreement(readings, 'travel') == ('invalid', None)
    assert agreement(readings, 'plane') == ('agreed', 'sagittal')


def test_solver_never_requests_unique_paths_timed_work_or_unavailable_supports():
    from exercise_library_generator_pkg.legacy_estimates import geometry
    rows = [row('Movement'), row('Timed', 'timed', exerciseType='COUNTDOWN'),
            row('Unknown support', 'other', requiredAccessoryEquipmentIds=['missing'])]
    gear = library(*rows)
    records = reconstruct(rows, gear, {}, {})
    paths = geometry(rows, gear, records, lambda _: pytest.fail('unnecessary model call'))['records']
    assert paths['old']['travel'] == dict(status='solver', value=['up'])
    assert 'pulley' not in paths['old'] and 'timed' not in paths
    assert paths['other']['travel']['status'] == 'unsupported'


def test_solver_requires_consensus_on_one_complete_available_path():
    from exercise_library_generator_pkg.legacy_estimates import geometry
    from test_catalogue_discovery import gear
    rows = [row('Standing movement', equipmentId='line')]
    equipment = library(*rows)
    equipment['equipments'] = [gear('line', 'PLATELOADEDCABLE', 'SINGLE_HANDLE_ATTACHMENT', 'ADJUSTABLE_PULLEY', 'HIGH_PULLEY', 'LOW_PULLEY')]
    records = reconstruct(rows, equipment, {}, {})
    before = deepcopy(records)
    def resolve(decisions):
        def invoke(messages):
            item = json.loads(messages[-1]['content'])['items']['R0']
            assert 'attributes' not in item
            options = item['options']
            choice = next(decisions)
            if choice in ('high', 'low'):
                choice = next(k for k, v in options.items() if v['pulley'] == choice)
            return json.dumps({'R0': choice})
        return geometry(rows, equipment, records, invoke, 'test', workers=1)['records']['old']

    for choices in [('low', 'high'), ('invalid', 'invalid'), (None, None)]:
        result = resolve(iter(choices))
        assert not result['travel']['value'] and not result['pulley']['value']
    result = resolve(iter(['low', 'low']))
    selected = result['options'][result['selected']]
    assert result['pulley']['value'] == 'low'
    assert result['travel']['value'] == selected['travel']
    assert records == before
