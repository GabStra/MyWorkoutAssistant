import copy
import json
from pathlib import Path
import sys

import pytest

from exercise_library_generator_pkg import generator as g
from exercise_library_generator_pkg.incremental import Update
from test_catalogue_discovery import generate, gear


def library(*rows):
    return dict(schemaVersion=2, format='myworkoutassistant.exercise-library',
                equipments=[gear('db', 'DUMBBELL'), gear('pair', 'DUMBBELLS')],
                accessoryEquipments=[gear('bench', 'ACCESSORY', 'FLAT_BENCH')],
                exerciseDefinitions=list(rows), exerciseMovements=[])


def row(name='Dumbbell Curl', identifier='old', **fields):
    result = dict(name=name, id=identifier, exerciseType='WEIGHT', equipmentId='db',
                  requiredAccessoryEquipmentIds=[], bodyWeightPercentage=None,
                  exerciseCategory='ISOLATION', muscleGroups=['FRONT_BICEPS'], secondaryMuscleGroups=[])
    return {**result, **fields}


def test_update_preserves_history_and_reports_alias_and_measurement_drift():
    original = row('Bench Dip', equipmentId=None, requiredAccessoryEquipmentIds=['bench'],
                   exerciseType='BODY_WEIGHT', bodyWeightPercentage=75)
    base = library(original)
    base['exerciseMovements'] = [{'movementRef': 'old', 'compressedJsonBase64': 'example'}]
    before = copy.deepcopy(base)
    update = Update(base, base, {'Bench Dip': 'Triceps Bench Dip'})
    changed = dict(original, id='proposed', name='Triceps Bench Dip', bodyWeightPercentage=40,
                   muscleGroups=['FRONT_TRICEPS'])
    merged = update.merge(library(changed, row('Dumbbell Curl', 'new')))
    assert base == before
    assert merged['exerciseDefinitions'] == [original, row('Dumbbell Curl', 'new')]
    assert merged['exerciseMovements'] == base['exerciseMovements']
    assert update.report['matched'][0]['changes']['bodyWeightPercentage'] == dict(retained=75, proposed=40)
    assert Update(merged, merged).merge(merged) == merged


def test_removed_equipment_and_uncertain_new_setups_are_visible():
    base = library(row(), row('Bench Row', 'bench-row', requiredAccessoryEquipmentIds=['bench']))
    equipment = dict(base, accessoryEquipments=[])
    update = Update(base, equipment)
    result = update.merge(library(row('Single-Arm Dumbbell Row', 'bad', equipmentId='pair'),
                                  row('Dumbbell Curl', 'conflict', exerciseType='COUNTUP', exerciseCategory=None)))
    assert result['exerciseDefinitions'] == [row()]
    assert update.report['unavailable'][0]['id'] == 'bench-row'
    assert len(update.report['needsReview']) == 2


def test_merge_fails_closed_for_identity_collision_or_incomplete_review():
    base = library(row())
    with pytest.raises(ValueError, match='Conflicting'):
        Update(base, base).merge(library(row('Dumbbell Squat')))
    with pytest.raises(ValueError, match='reviewed'):
        Update(base, base).merge(dict(base, reviewStatus='PENDING'))
    with pytest.raises(ValueError, match='duplicate'):
        Update(library(row(), row()), base)


def test_no_change_skips_emission_review_and_planning():
    base = library(row())
    report = {}
    def forbidden(*args, **kwargs):
        pytest.fail('A retained exercise must not trigger downstream model work')
    def inventory(client, messages, *args, **kwargs):
        if 'exact equipmentId db' not in messages[-1]['content']:
            return '{"exercises":[]}'
        assert 'Dumbbell Curl' in messages[-1]['content']
        return json.dumps({'exercises': [dict(name='Single-Dumbbell Curl', equipmentId='db',
            exerciseType='WEIGHT', requiredAccessoryEquipmentIds=[], bodyWeightPercentage=None)]})
    result = g.generate_exercise_library(None, base, use_catalogue=False, base_library=base, audit_passes=0,
        inventory_call=inventory, reasoner_call=forbidden, chat_call=forbidden,
        planning_calls=(forbidden, forbidden), coverage_report=report)
    assert result == base
    assert report['update']['retained'] == ['old']
    assert report['selected'] == []


def test_live_path_only_emits_new_movements_and_preserves_omissions():
    base = library(row())
    report = {}
    def inventory(client, messages, *args, **kwargs):
        if 'exact equipmentId db' not in messages[-1]['content']:
            return '{"exercises":[]}'
        return json.dumps({'exercises': [dict(name='Dumbbell Hammer Curl', equipmentId='db',
            exerciseType='WEIGHT', requiredAccessoryEquipmentIds=[], bodyWeightPercentage=None)]})
    result = generate(base, inventory, base_library=base, audit_passes=0,
                      use_catalogue=False, coverage_report=report)
    assert result['exerciseDefinitions'][0] == row()
    assert report['selected'] == report['update']['added'] == ['Dumbbell Hammer Curl']


def test_cli_preserves_input_and_merges_offline(tmp_path, monkeypatch):
    base, additions, target = [tmp_path / f'{name}.json' for name in ('base', 'other', 'output')]
    base.write_text(json.dumps(library(row())))
    additions.write_text(json.dumps(library(row('Dumbbell Shrug', 'new'))))
    monkeypatch.setattr(g, '_resolve_api_key', lambda: pytest.fail('offline only'))
    args = ['generator', '--equipment-file', str(base), '--base-library', str(base),
            '--merge-reviewed', str(additions), '--output-file']
    monkeypatch.setattr(sys, 'argv', args + [str(base)])
    with pytest.raises(SystemExit):
        g.main()
    monkeypatch.setattr(sys, 'argv', args + [str(target)])
    g.main()
    assert len(json.loads(target.read_text())['exerciseDefinitions']) == 2
    assert json.loads(target.with_suffix('.coverage.json').read_text())['added'] == ['Dumbbell Shrug']


def test_saved_equipment_replay_preserves_supported_originals():
    folder = Path(__file__).resolve().parents[1] / 'exercise_libraries'
    base_path = folder / 'exercise_library_2026-10-14_163235.json'
    run = folder / 'live_20261226_vZClsg'
    if not all(path.exists() for path in (base_path, run / 'reviewed.json', run / 'matches.json')):
        pytest.skip('Local live-generation receipts unavailable')
    base = json.loads(base_path.read_text())
    other = json.loads((run / 'reviewed.json').read_text())
    update = Update(base, base, json.loads((run / 'matches.json').read_text()))
    merged = update.merge(other)
    kept = [r for r in base['exerciseDefinitions'] if r['name'] != 'Barbell Rear Delt Fly']
    assert len(kept) == 305 and merged['exerciseDefinitions'][:305] == kept
    assert len(merged['exerciseDefinitions']) == 412
    assert [r['name'] for r in update.report['unavailable']] == ['Barbell Rear Delt Fly']
    assert len(update.report['matched']) + len(update.report['needsReview']) + len(update.report['added']) == 361
    assert not any(g._structured_definition_errors(item, base) for item in merged['exerciseDefinitions'])


def test_unrelated_equipment_does_not_invalidate_profile_or_original():
    from exercise_library_generator_pkg.planning_profiles import enrich_library
    base = enrich_library(library(row()))
    changed = copy.deepcopy(base)
    changed['equipments'][1]['name'] = 'Replacement pair'
    assert Update(base, changed).publish([])['exerciseDefinitions'] == base['exerciseDefinitions']
    changed['equipments'][0]['name'] = 'Replacement single'
    update = Update(base, changed)
    assert update.publish([])['exerciseDefinitions'] == base['exerciseDefinitions']
    assert 'staleProfiles' not in update.report
    assert 'planningProfile' in base['exerciseDefinitions'][0]


def test_malformed_base_never_silently_disappears():
    base = library(row(), row('Other', 'other', muscleGroups=[]))
    with pytest.raises(ValueError, match='muscleGroups'):
        Update(base, base)


def test_implement_word_order_is_cosmetic_but_position_and_quantity_are_not():
    base = library(row('Seated Dumbbell Shoulder Press', equipmentId='pair'))
    update = Update(base, base)
    result = update.merge(library(row('Dumbbell Seated Shoulder Press', 'duplicate', equipmentId='pair'),
                                  row('Standing Dumbbell Shoulder Press', 'standing', equipmentId='pair'),
                                  row('Single-Arm Seated Dumbbell Shoulder Press', 'single')))
    assert [r['id'] for r in result['exerciseDefinitions']] == ['old', 'standing', 'single']


def test_alias_suppression_respects_equipment_and_explicit_variants():
    base = library(row('Dumbbell Plank Drag'))
    update = Update(base, base)
    proposed = library(row('Dumbbell Plank Pull-Through', 'alias'),
                       row('Dumbbell Plank Pull-Through', 'pair-version', equipmentId='pair'),
                       row('Dumbbell Side Plank Pull-Through', 'side'))
    merged = update.merge(proposed)
    assert [r['id'] for r in merged['exerciseDefinitions']] == ['old', 'pair-version', 'side']
    assert update.report['matched'][0]['proposedId'] == 'alias'


def reviewed_inventory():
    from exercise_library_generator_pkg.planning_profiles import enrich_library, _reconcile
    base = enrich_library(library(row()))
    profile = base['exerciseDefinitions'][0]['planningProfile']
    profile.update(review='independent_pass', inferred=dict(setupCue='Stand with one weight.',
                                                           executionCue='Bend the elbow and return.'))
    _reconcile(profile)
    return base


def test_inventory_rebuilds_only_candidates_and_preserves_a_separate_origin():
    from exercise_library_generator_pkg.incremental import reviewed_seeds
    base = reviewed_inventory()
    before = copy.deepcopy(base)
    current = copy.deepcopy(base)
    current['equipments'][0]['name'] = 'Renamed implement'
    catalogue = [g._validate_candidate(dict(name='Dumbbell Curl', equipmentId='db', exerciseType='WEIGHT',
                                            requiredAccessoryEquipmentIds=[], bodyWeightPercentage=None), current)]
    seeds, origins = reviewed_seeds(base, current, catalogue, {})
    assert len(seeds) == 1
    assert not {'id', 'planningProfile', 'muscleGroups'} & seeds[0].keys()
    assert origins[g._candidate_key(seeds[0])] == base['exerciseDefinitions'][0]['planningProfile']['inferred']
    assert base == before


def test_inventory_holds_removed_equipment_and_fails_closed_on_stale_review():
    from exercise_library_generator_pkg.incremental import reviewed_seeds
    base = reviewed_inventory()
    report = {}
    assert reviewed_seeds(base, dict(base, equipments=[]), [], report) == ([], {})
    assert report['movementInventory']['unavailable'][0]['id'] == 'old'
    base['exerciseDefinitions'][0]['name'] = 'Changed movement'
    with pytest.raises(ValueError, match='Stale'):
        reviewed_seeds(base, base, [], {})


def test_solver_archive_requires_the_same_setup_cues_and_current_physics():
    from exercise_library_generator_pkg.incremental import reviewed_seeds, restore_plans
    from exercise_library_generator_pkg.planning_profiles import enrich_library, _reconcile
    from test_structured_discovery import proposal, _expand, _vocabulary, compile_cues
    base = enrich_library(library(row('Single Arm Dumbbell Floor Press', muscleGroups=['FRONT_CHEST'],
                                     exerciseCategory='MODERATE_COMPOUND')))
    load = base['equipments'][0]
    plan = _expand(proposal(), _vocabulary(load))
    cues = compile_cues(plan, load, {})
    profile = base['exerciseDefinitions'][0]['planningProfile']
    profile.update(inferred=copy.deepcopy(cues), review='independent_pass')
    _reconcile(profile)
    seeds, _ = reviewed_seeds(base, base, [], {})
    record = dict(candidate=seeds[0], plan=plan, cues=cues)
    archive = [('old', dict(physicalPlans={'old': record}))]
    assert restore_plans(base, base, seeds, archive, {}) == {g._candidate_key(seeds[0]): record}
    for change in (dict(candidate=dict(seeds[0], equipmentId='pair')),
                   dict(cues=dict(cues, executionCue='Pull down.')), dict(plan=dict(plan, gripHands=2))):
        bad = [('other', dict(physicalPlans={'old': dict(record, **change)}))]
        report = {}
        assert not restore_plans(base, base, seeds, bad, report)
        assert report['planReuse']['rejected'][0]['id'] == 'old'


def test_conventional_intent_survives_additive_publication_and_rejects_stale_evidence():
    from exercise_library_generator_pkg.incremental import persist_plans, reviewed_seeds, restore_plans
    from exercise_library_generator_pkg.plan_metadata import record_plans
    base = reviewed_inventory()
    seeds, _ = reviewed_seeds(base, base, [], {})
    movement = dict(position='standing', bearing='none', laterality='unilateral', target='biceps',
                    actions=[['elbow', 'flexion']], prescription='repetitions', pattern='isolation', contact='grip')
    original = base['exerciseDefinitions'][0]
    original['planningProfile']['movementPlan'] = movement
    report, next_report, intents = {}, {}, {}
    record_plans([original], {}, report)
    legacy = {}
    persist_plans(base, legacy, dict(report, exerciseDefinitions=[original]))
    assert legacy['basePlanReuse']['restored']['old']['source'] == 'proposal'
    persist_plans(base, report)
    persist_plans(base, next_report, report)
    assert 'movementPlan' not in original['planningProfile']
    restore_plans(base, base, seeds, [('sidecar', next_report)], {}, intents=intents)
    assert intents == {g._candidate_key(seeds[0]): movement}
    alternate = copy.deepcopy(report)
    alternate['movementPlans']['old']['movement']['laterality'] = 'bilateral'
    persist_plans(base, alternate)
    disputed, receipts = {}, {}
    restore_plans(base, base, seeds, [('first', report), ('second', alternate)], receipts, intents=disputed)
    assert not disputed and not receipts['planReuse']['restored']
    assert 'Conflicting' in receipts['planReuse']['rejected'][0]['reason']
    original['planningProfile']['inferred']['setupCue'] = 'Sit upright.'
    rejected = {}
    restore_plans(base, base, seeds, [('sidecar', next_report)], rejected, intents={})
    assert rejected['planReuse']['rejected'][0]['reason'].startswith('Stale')


def test_changed_instructions_or_dependencies_cannot_inherit_review():
    base = reviewed_inventory()
    for field in ('setupCue', 'executionCue', 'requiredCapabilities'):
        edited = copy.deepcopy(base)
        profile = edited['exerciseDefinitions'][0]['planningProfile']
        if field == 'requiredCapabilities':
            profile[field].clear()
        else:
            profile['inferred'][field] = 'Move slowly.'
        with pytest.raises(ValueError, match='Stale'):
            Update(edited, base)
        with pytest.raises(ValueError, match='Stale'):
            Update(base, base).merge(edited)


def test_temporary_equipment_loss_preserves_review_and_alias_when_reconnected():
    base = reviewed_inventory()
    base['exerciseDefinitions'].append(row('Other', 'other', equipmentId='pair'))
    reduced = dict(base, equipments=base['equipments'][1:])
    offline = Update(base, reduced, {'Dumbbell Curl': 'Arm Curl'}).publish([])
    assert [r['id'] for r in offline['exerciseDefinitions']] == ['other']
    assert Update(offline, reduced).publish([]) == offline
    recovered = Update(offline, base)
    assert not recovered.select(row('Arm Curl', 'another'))
    active = recovered.publish([])
    assert 'inactiveDefinitions' not in active
    assert {r['id']: r for r in active['exerciseDefinitions']} == {r['id']: r for r in base['exerciseDefinitions']}


def test_only_new_and_unbound_neighbors_need_physical_reading(monkeypatch):
    from exercise_library_generator_pkg import movement_identity as identity, semantic_neighbors
    from exercise_library_generator_pkg.incremental import persist_plans
    from test_movement_identity import reading
    base = reviewed_inventory()
    old = base['exerciseDefinitions'][0]
    other = dict(old, id='unrelated')
    fresh = dict(old, id='new')
    saved = dict(physicalIdentities={'old': identity.project(reading())})
    persist_plans(base, saved)
    seen = []
    def collect(pool, *args):
        seen.extend(r['id'] for r in pool)
        return {r['id']: reading() for r in pool}
    monkeypatch.setattr(semantic_neighbors, 'shortlist', lambda rows: {'new': ['old']})
    monkeypatch.setattr(identity, 'collect', collect)
    for name in ('requirements', 'audit', 'compare'):
        monkeypatch.setattr(identity, name, lambda *args: {})
    def run():
        seen.clear()
        identity.prepare([fresh], [old, other], g._all_equipment_items(base),
                         {'movementPlans': {}}, {}, None, None, 1, previous=saved)
        return seen
    assert run() == ['new']
    saved['physicalIdentities']['old']['support'] = 'changed'
    assert run() == ['new', 'old']
