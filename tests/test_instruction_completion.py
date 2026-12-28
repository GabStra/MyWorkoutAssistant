import json

import pytest

from exercise_library_generator_pkg.inventory_cache import InventoryCache
from exercise_library_generator_pkg.planning_profiles import complete_instructions, enrich_library
from test_catalogue_discovery import gear, generate, proposal_plan
from test_library_planning_profiles import catalog


def test_repair_only_missing_fields_and_publish_only_confirmed_pairs(tmp_path):
    equipment = dict(equipments=[gear('vest', 'WEIGHTVEST')], accessoryEquipments=[])
    cache = InventoryCache(tmp_path, 'test')
    report = {}
    repaired = []

    def planning(_, messages, *args, **kwargs):
        data = json.loads(messages[-1]['content'])
        if 'slots' in data:
            from test_catalogue_discovery import closed_trace
            return closed_trace(data)
        if 'requested' in data:
            assert data['requested'] == ['executionCue']
            slot, = data['movements'].values()
            assert slot['cues']['setupCue'] == 'Secure the vest.'
            repaired.append(slot['name'])
            return json.dumps({'M0': dict(setupCue='Ignore this change.', executionCue=slot['name'] + ' and return.')})
        if 'requiredCues' in data:
            slot = data['movements']['M0']
            assert slot['cues']['setupCue'] == 'Secure the vest.'
            reason = 'Unsupported motion' if slot['name'].endswith('Squat') else 'ok'
            return json.dumps({'M0': dict(setupCue='ok', executionCue=reason)})
        if 'proposals' in data:
            return json.dumps({k: ['setupCue'] for k in data['proposals']})
        return json.dumps({k: dict(movementPlan=proposal_plan('torso'), setupCue='Secure the vest.', executionCue='Unconfirmed.')
                           for k in data['movements']})

    def run():
        return generate(equipment, lambda *a, **kw: '{"exercises":[]}', inventory_cache=cache,
                        planning_calls=(planning, planning), coverage_report=report)
    result = run()
    assert len(repaired) == 3 and len(result['exerciseDefinitions']) == 2
    assert 'Unsupported motion' in report['semanticDiscards'][0]
    for row in result['exerciseDefinitions']:
        assert row['planningProfile']['inferred'] == dict(setupCue='Secure the vest.', executionCue=row['name'] + ' and return.')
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


def test_complete_proposals_still_check_the_published_cues_and_claims():
    row, = enrich_library(catalog())['exerciseDefinitions']
    profile = row['planningProfile']
    profile.update(movementPlan=proposal_plan('body'),
                   inferred=dict(setupCue='Stand.', executionCue='Hold still.', patterns=['hinge']))

    def verify(_, messages, *args, **kwargs):
        slot = json.loads(messages[-1]['content'])['movements']['M0']
        assert slot['claims'] == {'patterns': ['hinge']}
        assert 'movementPlan' not in slot
        return json.dumps({'M0': dict(setupCue='ok', executionCue='No hip movement')})

    assert complete_instructions(row, {}, None, (None, verify))['executionCue'] == 'No hip movement'


def test_prior_evidence_is_reserved_for_verification_after_fresh_generation():
    origin = dict(patterns=['isometric'], setupCue='Original stance.', executionCue='Original hold.',
                  jointAction='Trunk stabilization')
    plan = dict(proposal_plan('body'), pattern='isometric', actions=[['trunk', 'stabilization']],
                prescription='hold', target='abs')

    def propose(_, messages, *args, **kwargs):
        data = json.loads(messages[-1]['content'])
        assert 'Original' not in messages[-1]['content']
        if 'requested' in data:
            return json.dumps({'M0': dict(executionCue='Bend forward.')})
        assert data['movements']['M0']['origin'] == dict(patterns=['isometric'])
        return json.dumps({'M0': dict(movementPlan=plan, setupCue='Stand upright.')})

    def review(_, messages, *args, **kwargs):
        data = json.loads(messages[-1]['content'])
        if 'proposals' in data:
            return json.dumps({'M0': ['setupCue']})
        slot = data['movements']['M0']
        assert slot['origin'] == origin
        assert slot['requiredSetup'] == dict(position='standing', bearing='none', contact='body')
        assert slot['requiredWork']['actions'] == plan['actions']
        assert slot['cues']['executionCue'] == 'Bend forward.'
        return json.dumps({'M0': dict(setupCue='ok', executionCue='Motion replaces a static hold')})

    calls = (propose, review)
    row, = enrich_library(catalog(), calls=calls, origins={'first': origin}, generated=True)['exerciseDefinitions']
    assert complete_instructions(row, {}, None, calls, origin=origin)['executionCue'] != 'ok'
    assert 'executionCue' not in row['planningProfile']['inferred']
