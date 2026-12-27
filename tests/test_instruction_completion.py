import json

import pytest

from exercise_library_generator_pkg.inventory_cache import InventoryCache
from exercise_library_generator_pkg.planning_profiles import complete_instructions, enrich_library
from test_catalogue_discovery import gear, generate
from test_library_planning_profiles import catalog


def test_repair_only_missing_fields_and_publish_only_confirmed_pairs(tmp_path):
    equipment = dict(equipments=[gear('vest', 'WEIGHTVEST')], accessoryEquipments=[])
    cache = InventoryCache(tmp_path, 'test')
    report = {}
    repaired = []

    def planning(_, messages, *args, **kwargs):
        data = json.loads(messages[-1]['content'])
        if 'requested' in data:
            assert data['requested'] == ['executionCue']
            slot, = data['movements'].values()
            assert slot['cues']['setupCue'] == 'Secure the vest.'
            repaired.append(slot['name'])
            return json.dumps({'M0': dict(setupCue='Ignore this change.', executionCue='Move under control.')})
        if 'requiredCues' in data:
            slot = data['movements']['M0']
            assert slot['cues']['setupCue'] == 'Secure the vest.'
            reason = 'Unsupported motion' if slot['name'].endswith('Squat') else 'ok'
            return json.dumps({'M0': dict(setupCue='ok', executionCue=reason)})
        if 'proposals' in data:
            return json.dumps({k: ['setupCue'] for k in data['proposals']})
        return json.dumps({k: dict(setupCue='Secure the vest.', executionCue='Unconfirmed.')
                           for k in data['movements']})

    def run():
        return generate(equipment, lambda *a, **kw: '{"exercises":[]}', inventory_cache=cache,
                        planning_calls=(planning, planning), coverage_report=report)
    result = run()
    assert len(repaired) == 3 and len(result['exerciseDefinitions']) == 2
    assert 'Unsupported motion' in report['semanticDiscards'][0]
    for row in result['exerciseDefinitions']:
        assert row['planningProfile']['inferred'] == dict(setupCue='Secure the vest.', executionCue='Move under control.')
    repaired.clear()
    assert run() == result
    assert len(repaired) == 1


@pytest.mark.parametrize('bad', [{}, {'setupCue': 'Hold for 12 seconds.'}])
def test_bad_replacement_cannot_create_a_partial_instruction_pair(bad):
    row, = enrich_library(catalog())['exerciseDefinitions']
    def proposal(*args, **kwargs):
        return json.dumps({'M0': dict(bad, executionCue='Stay still.')})
    decisions = complete_instructions(row, {}, None, (proposal, None))
    assert decisions['setupCue'] != 'ok'
    assert not row['planningProfile']['inferred']


@pytest.mark.parametrize('repeat', [False, True])
def test_echoed_cues_are_not_review_decisions(repeat):
    row, = enrich_library(catalog(), calls=(lambda *a, **kw: '{"M0":{}}', lambda *a, **kw: '{"M0":[]}'))['exerciseDefinitions']
    cues = dict(setupCue='Stand tall.', executionCue='Hold still.')
    replies = iter([cues, cues, cues if repeat else dict.fromkeys(cues, 'ok')])

    def respond(*args, **kwargs):
        return json.dumps({'M0': next(replies)})

    decisions = complete_instructions(row, {}, None, (respond, respond))
    if repeat:
        assert all('without a verdict' in v for v in decisions.values())
        assert not row['planningProfile']['inferred']
    else:
        assert decisions == dict.fromkeys(cues, 'ok')
        assert row['planningProfile']['inferred'] == cues
