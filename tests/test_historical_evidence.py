from copy import deepcopy

from exercise_library_generator_pkg.historical_evidence import collect
from exercise_library_generator_pkg.mechanical_novelty import aliases
from test_incremental_library import gear, library, row
from workout_generator_pkg.library_profiles import binding, FIELDS, review_revision


def test_archived_profile_must_bind_to_both_definitions_and_current_equipment():
    current = row()
    equipment = library(current)
    inventory = {r['id']: r for r in equipment['equipments']}
    profile = dict(version=1, inferred=dict(setupCue='Sit upright'), sourced={},
                   binding=binding(current, inventory), review='independent_pass',
                   unresolved=sorted(FIELDS - {'setupCue'}))
    profile['revision'] = review_revision(profile)
    source = [('checkpoint', library(dict(current, planningProfile=profile)))]
    assert collect([current], equipment, source)['old']['facts'] == {
        'reviewedInference': {'setupCue': 'Sit upright'}}
    assert not collect([dict(current, name='Changed')], equipment, source)
    equipment['equipments'][0]['name'] = 'Different'
    assert collect([current], equipment, source)
    profile['inferred']['setupCue'] = 'Lie down.'
    assert not collect([current], equipment, source)
    assert 'planningProfile' not in current


def test_draft_setup_must_be_unambiguous_and_compatible():
    current = row('Cable Movement', equipmentId='line')
    equipment = library(current)
    equipment['equipments'] = [gear('line', 'PLATELOADEDCABLE', 'HIGH_PULLEY', 'LOW_PULLEY',
                                    'SINGLE_HANDLE_ATTACHMENT')]
    draft = dict(name=current['name'], exerciseType='WEIGHT', equipmentId='line',
                 requiredAccessoryEquipmentIds=[], bodyWeightPercentage=None, exerciseCategory='ISOLATION',
                 requiredCapabilities=['HIGH_PULLEY', 'SINGLE_HANDLE_ATTACHMENT'],
                 implementUsage=[dict(equipmentId='line', quantity=1)], jointDemand='SINGLE_JOINT',
                 loadingDemand='MODERATE', warmupDemand='MODERATE')
    source = [('cache', dict(candidates=[draft]))]
    assert collect([current], equipment, source)['old']['facts'] == {'draftRequirements': ['HIGH_PULLEY']}
    assert not collect([current, dict(current, id='other')], equipment, source)
    assert not collect([dict(current, requiredAccessoryEquipmentIds=['bench'])], equipment, source)
    opposite = dict(draft, requiredCapabilities=['LOW_PULLEY', 'SINGLE_HANDLE_ATTACHMENT'])
    record = collect([current], equipment, source + [('other', dict(candidates=[opposite]))])['old']
    assert record['disputed'] == ['draftRequirements'] and not record['facts']


def test_historical_disagreement_holds_both_directions_without_claiming_equivalence():
    prior = row()
    original = deepcopy(prior)
    for verdict in (True, False):
        receipt = {}
        def ask(prompt, data, keys):
            if 'proposals' in data:
                return {'a': 'R0'}
            enriched = 'historicalEvidence' in data['pairs']['a']
            return {'a': verdict != enriched}
        excluded = aliases({'a': dict(description=dict(name='Alternative'))}, gear('db', 'DUMBBELL'),
                           [prior], ask, receipt, historical={'old': dict(facts={'reviewedInference':
                               {'executionCue': 'Pull upward'}})})
        assert excluded == {'a'} and receipt['needsReview']
        assert receipt['aliasReviews'][0]['disputed'] and not receipt['aliasReviews'][0]['confirmed']
    assert prior == original


def test_partial_reconstruction_does_not_invent_an_anchor_or_assume_a_static_pose():
    from exercise_library_generator_pkg.legacy_physics import reconstruct
    current = row('Seated-to-Standing High Pull', equipmentId='line')
    equipment = library(current)
    line = gear('line', 'PLATELOADEDCABLE', 'ADJUSTABLE_PULLEY')
    equipment['equipments'] = [line]
    facts = dict(draftRequirements=['ADJUSTABLE_PULLEY', 'LOW_PULLEY'],
                 reviewedInference=dict(setupCue='Handle at chest height'))
    evidence = {'old': dict(binding=binding(current, {'line': line}), facts=facts)}
    attrs = reconstruct([current], equipment, evidence, {})['old']['attributes']
    assert attrs['position']['confidence'] == 'conflict'
    assert attrs['position']['value'] is None
    assert attrs['pulley']['confidence'] == 'draft' and attrs['pulley']['value'] == 'low'
    assert attrs['travel']['confidence'] == attrs['bench']['confidence'] == 'unknown'
    changed = dict(current, name='High Pull')
    assert reconstruct([changed], equipment, evidence, {})['old']['attributes']['pulley']['value'] is None


def test_physical_contradiction_blocks_confident_alias_without_granting_novelty():
    from exercise_library_generator_pkg.legacy_physics import reconstruct
    from exercise_library_generator_pkg.structured_discovery import enumerate_plans
    prior = row('Seated movement')
    equipment = library(prior)
    primary = equipment['equipments'][0]
    plan = next(p for p in enumerate_plans(primary, {}) if p['position'] == 'standing')
    entry = dict(description=dict(name='Other label'), plan=plan)
    def ask(prompt, data, keys):
        return {'a': 'R0' if 'proposals' in data else True}
    receipt = {}
    assert aliases({'a': entry}, primary, [prior], ask, receipt,
                   legacy=reconstruct([prior], equipment, {}, {})) == {'a'}
    assert receipt['legacyComparisons'][0]['differences'] == ['position']
    assert receipt['aliasReviews'][0]['disputed'] and not receipt['aliasReviews'][0]['confirmed']
    assert receipt['needsReview']


def test_reviewed_cue_component_is_not_exact_travel_and_draft_does_not_override_conflicts():
    from exercise_library_generator_pkg.legacy_physics import reconstruct, compare
    current = row('Single-Arm Low-Pulley Movement', equipmentId='line')
    equipment = library(current)
    line = gear('line', 'PLATELOADEDCABLE', 'ADJUSTABLE_PULLEY')
    equipment['equipments'] = [line]
    facts = dict(draftRequirements=['HIGH_PULLEY'],
                 reviewedInference=dict(executionCue='Pull the handle back, then return.'))
    evidence = {'old': dict(binding=binding(current, {'line': line}), facts=facts)}
    record = reconstruct([current], equipment, evidence, {})['old']
    assert record['attributes']['pulley']['confidence'] == 'conflict'
    assert record['attributes']['laterality']['value'] == 'unilateral'
    plan = dict(position='standing', plane='sagittal', laterality='unilateral', pattern='row',
                supports={}, contact='handle', anchor='forward', travel='back',
                extension=dict(anchor=['forward', 'down'], travel=['back', 'up']))
    comparison = compare(record, plan)
    assert comparison['travel']['relation'] == 'consistent'
    assert comparison['pulley']['relation'] == 'conflict'
