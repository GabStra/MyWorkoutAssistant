import copy
import json

import pytest
from workout_generator_pkg.api_client import _strict_parameters_compatible

from workout_generator_pkg import allocation, joint_planning, plan_review, recipe_contracts
from workout_generator_pkg.planning_tools import (
    library_fingerprint,
    set_workout_requirements,
)
from test_workout_generator_planning_tools import planning_case, requirement_messages


def recipe_case(required_coverage=None):
    equipment, requirements, _, draft = planning_case()
    equipment['equipments'] = [{'id': 'EQUIPMENT_0', 'name': 'Weight vest', 'type': 'WEIGHTVEST',
        'availableWeights': [{'weight': value} for value in range(1, 21)]}]
    weighted = copy.deepcopy(equipment['exerciseDefinitions'][0])
    weighted.update(id='weighted_press', name='Weighted Push-Up', equipmentId='EQUIPMENT_0')
    equipment['exerciseDefinitions'].append(weighted)
    requirements['sessionsPerWeek'] = 3
    requirements['auditTargets']['weeklyEffectiveSets']['chest'] = {'minimum': 15, 'maximum': 18}
    if required_coverage is not None:
        requirements['requiredCoverage'] = required_coverage
    sessions = []
    for index in range(3):
        day = copy.deepcopy(draft['workouts'][0])
        day.update(name=f'Day {index}', trainingDays=[2 * index])
        first = day['exercises'][0]
        first.update(numWorkSets=5, workSetTemplate={'reps': 8, 'additionalWeight': 0})
        first.pop('placementNotes', None)
        second = copy.deepcopy(first)
        second.update(definition_id='LIBRARY_1', numWorkSets=1)
        day['exercises'].append(second)
        sessions.append(day)
    stored = set_workout_requirements(requirements,
        [{'role': 'user', 'content': 'Use chest exercises. Include a push movement in each session.'}], equipment)
    prepared = {'definition_ids': ['LIBRARY_0', 'LIBRARY_1'],
        'candidates': {'LIBRARY_0': equipment['exerciseDefinitions'][0],
                       'LIBRARY_1': equipment['exerciseDefinitions'][1]},
        'sourceMessages': {'SOURCE_0': {'role': 'user', 'content': 'Include a push movement in each session.'}},
        'libraryFingerprint': library_fingerprint(equipment)}
    return equipment, requirements, sessions, stored, prepared


def test_reviewed_exercise_family_annotations_group_only_sourced_definition_ids():
    equipment = {'exerciseDefinitions': [
        {'id': '46b322a6-cee1-55eb-90ca-2df679f72999', 'name': 'Renamed weighted item'},
        {'id': 'c43df18d-b03e-5c4c-8554-c720c7b2ae19', 'name': 'Renamed Nordic item'},
        {'id': '904fc6ff-ebac-5ee6-bdfb-dd5e9835aea2', 'name': 'Another renamed item'},
        {'id': '683216a5-72dd-5200-9fb9-8e0ece4b969d', 'name': 'Item with an app family default',
         'exerciseFamilyId': '00000000-0000-0000-0000-000000000001'},
        {'id': 'a4a8dc45-7ddb-5044-9834-e25fc60507c4', 'name': 'A different posterior movement'},
        {'id': 'ab406af0-5c55-5ddf-b34c-b70641f14cfe', 'name': 'Dumbbell pair RDL'},
        {'id': 'unreviewed', 'name': 'Unreviewed exercise', 'movementRef': {'movementId': 'shared-animation'}},
    ]}

    evidence = recipe_contracts.reviewed_exercise_family_evidence(equipment)

    nordic_family = evidence['familyByReference']['LIBRARY_0']
    rdl_family = evidence['familyByReference']['LIBRARY_1']
    assert nordic_family == evidence['familyByReference']['LIBRARY_2'] == evidence['familyByReference']['LIBRARY_5']
    assert rdl_family == evidence['familyByReference']['LIBRARY_4']
    assert rdl_family != nordic_family
    assert evidence['familyByReference']['LIBRARY_3'] not in {nordic_family, rdl_family}
    assert evidence['sourcesByReference']['LIBRARY_0']['source'].startswith('https://')
    assert evidence['unclassifiedReferences'] == ['LIBRARY_6']


def test_reviewed_annotation_loader_rejects_duplicate_keys(monkeypatch):
    recipe_contracts._reviewed_exercise_annotations_by_definition.cache_clear()
    monkeypatch.setattr(recipe_contracts.Path, 'read_text',
        lambda *_args, **_kwargs: '{"byDefinitionId": {}, "byDefinitionId": {}}')
    with pytest.raises(ValueError, match='Duplicate reviewed exercise annotation key'):
        recipe_contracts._reviewed_exercise_annotations_by_definition()


def test_lower_body_family_metadata_preserves_execution_and_distinct_patterns():
    annotations = recipe_contracts._reviewed_exercise_annotations_by_definition()
    front = annotations['7dd91414-c838-5750-b2f2-909665497ad5']
    back = annotations['f0861ff6-c6c8-589a-beaf-4f5336f4befb']
    rdl = annotations['683216a5-72dd-5200-9fb9-8e0ece4b969d']
    stiff = annotations['efc53382-bea3-53c3-a6f5-4d4ddc93ff2e']
    nordic = annotations['46b322a6-cee1-55eb-90ca-2df679f72999']
    assert front['exerciseFamilyId'] == back['exerciseFamilyId']
    assert front['execution']['limbMode'] == 'bilateral'
    assert rdl['exerciseFamilyId'] == stiff['exerciseFamilyId'] != nordic['exerciseFamilyId']
    split_family = annotations['9cadcbaf-2d08-580c-9565-9921d6a06755']['exerciseFamilyId']
    for identifier in ('f9d1310a-1e37-5de9-b654-76699033bd73',
            'dd461d5b-03a6-5983-88ef-6c96ba88cd7b', '0c3ae710-bc65-5991-81b7-4b263d81f7a1'):
        annotation = annotations[identifier]
        assert annotation['exerciseFamilyId'] == split_family != front['exerciseFamilyId']
        assert annotation['execution']['limbMode'] == 'unilateral'


def test_aggregate_muscle_coverage_is_derived_from_primary_groups_only():
    supported = {'chest', 'biceps', 'upper_push'}
    direct_press = recipe_contracts.canonical_qualified_roles(
        {'muscleGroups': ['FRONT_CHEST'], 'secondaryMuscleGroups': ['FRONT_BICEPS']},
        ['chest', 'biceps', 'upper_push'], supported)
    arm_assist_only = recipe_contracts.canonical_qualified_roles(
        {'muscleGroups': ['FRONT_CHEST'], 'secondaryMuscleGroups': ['FRONT_BICEPS']},
        ['biceps', 'upper_push'], supported)

    assert direct_press == ['chest', 'upper_push']
    assert arm_assist_only == ['chest', 'upper_push']
    assert 'biceps' not in arm_assist_only
    assert {'chest', 'back', 'quads', 'hamstrings', 'glutes', 'shoulders',
            'biceps', 'triceps'} <= recipe_contracts.CODE_OWNED_DIRECT_COVERAGE_ROLES


def test_load_headroom_does_not_override_intended_dose_with_equipped_variants():
    equipment, requirements, sessions, _, _ = recipe_case()
    requirements['objectiveOrder'] = ['progression', 'preservation']
    for day in sessions:
        day['exercises'][0]['numWorkSets'] = 3
        day['exercises'][1]['numWorkSets'] = 2
    before = copy.deepcopy(sessions)

    result = joint_planning.solve_prescribed_week(sessions, requirements, equipment,
        reviewed_baseline_workouts=copy.deepcopy(before))

    assert result['feasible'], result
    assert [[(item['definition_id'], item['numWorkSets']) for item in day['exercises']]
            for day in result['sessions']] == [[('LIBRARY_0', 3), ('LIBRARY_1', 2)]] * 3
    assert 15 <= result['audit']['weeklyVolume']['chest']['effective'] <= 18
    assert {'load_headroom', 'load_capped'} == {margin['status'] for margin in result['progressionMargins']}
    assert all('penalty' not in margin for margin in result['progressionMargins'])
    assert result['objectiveOrderUsed'] == ['preservation']
    assert result['approvedObjectiveOrder'] == ['progression', 'preservation']
    assert sessions == before


def test_unknown_headroom_does_not_assign_a_quality_penalty_or_imply_assistance():
    equipment, _, _, _, _ = recipe_case()
    for definition in equipment['exerciseDefinitions']:
        capability = recipe_contracts.progression_capability(definition, equipment)
        margin = recipe_contracts.progression_margin({}, capability)
        assert margin['status'] == 'unknown' and 'penalty' not in margin
        assert capability['minimumSelectableLoadKg'] == 0
        assert 'do not establish unassisted ability' in capability['authority']


def test_lateral_delt_coverage_comes_only_from_reviewed_primary_anatomy():
    roles = {'lateral_delt', 'upper_push'}
    overhead_press = {'id': '8b6b9813-39b1-5c86-89bf-22ab6828556e',
        'anatomy': {'primarySubregions': ['deltoid_lateral']}}
    lateral_raise = {'id': '531463a1-bb50-5265-8eda-13fbf9a1b7e2',
        'anatomy': {'primarySubregions': ['deltoid_anterior']}}
    unreviewed = {'id': 'unreviewed-definition',
        'anatomy': {'primarySubregions': ['deltoid_lateral']}}

    assert recipe_contracts.canonical_qualified_roles(overhead_press, ['lateral_delt', 'upper_push'], roles) == ['upper_push']
    assert recipe_contracts.canonical_qualified_roles(lateral_raise, [], roles) == ['lateral_delt']
    assert recipe_contracts.canonical_qualified_roles(unreviewed, [], roles) == []


def test_retained_qualification_recomputes_code_owned_lateral_role_from_definition_id():
    definitions = {
        'LIBRARY_0': {'id': '8b6b9813-39b1-5c86-89bf-22ab6828556e'},
        'LIBRARY_1': {'id': '531463a1-bb50-5265-8eda-13fbf9a1b7e2'},
    }
    hashes = {'LIBRARY_0': 'press', 'LIBRARY_1': 'raise'}
    receipt = {'inputHashes': hashes, 'contracts': [
        {'definition_id': reference, 'satisfiesCoverage': ['lateral_delt']}
        for reference in hashes]}

    contracts, conflicts = recipe_contracts._retained_contracts(
        [], receipt, hashes, {'lateral_delt'}, definitions)

    assert conflicts == []
    assert contracts['LIBRARY_0']['satisfiesCoverage'] == []
    assert contracts['LIBRARY_1']['satisfiesCoverage'] == ['lateral_delt']


def test_progression_margin_uses_current_numeric_prescription_and_configuration():
    equipment, _, sessions, _, _ = recipe_case()
    definition = equipment['exerciseDefinitions'][1]
    capability = recipe_contracts.progression_capability(definition, equipment)
    capability['observedLoadKg'] = 20

    margin = recipe_contracts.progression_margin(sessions[0]['exercises'][1], capability)

    assert margin['status'] == 'load_headroom'
    assert margin['referenceLoadKg'] == 0  # Current prescription outranks historical observation.
    assert margin['remainingLoadSteps'] > 0
    assert 'nextDefinitionId' not in margin


def test_coverage_qualification_has_no_progression_contract_or_model_context(monkeypatch):
    equipment, _, _, stored, prepared = recipe_case(
        [{'key': 'push', 'description': 'A pushing movement', 'scope': 'eachSession'}])
    calls = []

    def qualify(_, request, **kwargs):
        schema = kwargs['output_schema']
        assert _strict_parameters_compatible(schema)
        item_schema = schema['properties']['contracts']['items']
        assert set(item_schema['properties']) == {'definition_id', 'satisfiesCoverage'}
        assert set(item_schema['required']) == {'definition_id', 'satisfiesCoverage'}
        assert 'progression' not in request[0]['content'].casefold()
        context = json.loads(request[-1]['content'])
        serialized = json.dumps(context).casefold()
        for forbidden in ('progressionplan', 'eligibleprogressiontargets', 'capability', 'selectableloads'):
            assert forbidden not in serialized
        calls.append(1)
        return json.dumps({'contracts': [
            {'definition_id': ref, 'satisfiesCoverage': ['push']} for ref in prepared['definition_ids']]}), None, None

    monkeypatch.setattr(recipe_contracts, 'chat_call', qualify)
    result = recipe_contracts.qualify_recipe_contracts(None, prepared, stored, equipment, [], {})

    assert len(calls) == 1
    assert all(set(item) == {'definition_id', 'satisfiesCoverage'} for item in result['contracts'])
    assert 'capabilities' not in result


def test_qualification_recomputes_redundant_code_owned_labels(monkeypatch):
    equipment, _, _, stored, prepared = recipe_case([
        {'key': key, 'description': key, 'scope': 'weekly'} for key in ('push', 'calves', 'chest')])

    def qualify(_, request, **kwargs):
        from jsonschema import validate
        result = {'contracts': [{'definition_id': ref, 'satisfiesCoverage': ['push', 'calves']}
            for ref in prepared['definition_ids']]}
        validate(result, kwargs['output_schema'])
        return json.dumps(result), None, None

    monkeypatch.setattr(recipe_contracts, 'chat_call', qualify)
    result = recipe_contracts.qualify_recipe_contracts(None, prepared, stored, equipment, [], {})
    assert all(item['satisfiesCoverage'] == ['chest', 'push'] for item in result['contracts'])


def test_coverage_qualification_bounds_large_menus_and_checkpoints_each_batch(monkeypatch):
    equipment, _, _, stored, prepared = recipe_case(
        [{'key': 'push', 'description': 'A pushing movement', 'scope': 'eachSession'}])
    definitions = []
    for index in range(40):
        definition = copy.deepcopy(equipment['exerciseDefinitions'][0])
        definition['id'] = f'definition-{index:02d}'
        definitions.append(definition)
    equipment['exerciseDefinitions'] = definitions
    refs = [f'LIBRARY_{index}' for index in range(40)]
    prepared['definition_ids'] = refs
    prepared['candidates'] = {ref: definition for ref, definition in zip(refs, definitions)}
    calls, checkpoints = [], []

    def qualify(_, request, **kwargs):
        context = json.loads(request[-1]['content'])
        batch_refs = [recipe['definition_id'] for recipe in context['recipes']]
        calls.append(batch_refs)
        assert 1 <= len(batch_refs) <= 10
        schema_refs = kwargs['output_schema']['properties']['contracts']['items']['properties']['definition_id']['enum']
        assert schema_refs == batch_refs
        return json.dumps({'contracts': [
            {'definition_id': ref, 'satisfiesCoverage': ['push']} for ref in batch_refs]}), None, None

    monkeypatch.setattr(recipe_contracts, 'chat_call', qualify)
    result = recipe_contracts.qualify_recipe_contracts(None, prepared, stored, equipment, [], {},
        checkpoint=lambda receipt: checkpoints.append(receipt))

    assert len(calls) == 4
    assert {ref for batch in calls for ref in batch} == set(refs)
    assert len(set(ref for batch in calls for ref in batch)) == 40
    assert [len(receipt['contracts']) for receipt in checkpoints] == [10, 20, 30, 40]
    assert all(set(receipt['inputHashes']) == set(refs) for receipt in checkpoints)
    assert result['contracts'] == checkpoints[-1]['contracts']


def test_coverage_qualification_checkpoints_successful_batches_and_resumes_only_missing(monkeypatch):
    equipment, _, _, stored, prepared = recipe_case(
        [{'key': 'push', 'description': 'A pushing movement', 'scope': 'eachSession'}])
    definitions = []
    for index in range(40):
        definition = copy.deepcopy(equipment['exerciseDefinitions'][0])
        definition['id'] = f'definition-{index:02d}'
        definitions.append(definition)
    equipment['exerciseDefinitions'] = definitions
    refs = [f'LIBRARY_{index}' for index in range(40)]
    prepared['definition_ids'] = refs
    prepared['candidates'] = {ref: definition for ref, definition in zip(refs, definitions)}
    failed_once, calls, checkpoints = set(), [], []

    def qualify(_, request, **kwargs):
        context = json.loads(request[-1]['content'])
        batch_refs = [recipe['definition_id'] for recipe in context['recipes']]
        calls.append(batch_refs)
        if batch_refs[0] == 'LIBRARY_0' and 'LIBRARY_0' not in failed_once:
            failed_once.add('LIBRARY_0')
            raise RuntimeError('simulated failed qualification batch')
        return json.dumps({'contracts': [
            {'definition_id': ref, 'satisfiesCoverage': ['push']} for ref in batch_refs]}), None, None

    monkeypatch.setattr(recipe_contracts, 'chat_call', qualify)
    with pytest.raises(RuntimeError, match='simulated failed qualification batch'):
        recipe_contracts.qualify_recipe_contracts(None, prepared, stored, equipment, [], {},
            checkpoint=lambda receipt: checkpoints.append(receipt))

    assert len(checkpoints) == 3
    retained = checkpoints[-1]
    retained_refs = {item['definition_id'] for item in retained['contracts']}
    assert len(retained_refs) == 30
    assert 'LIBRARY_0' not in retained_refs
    first_attempt_count = len(calls)
    completed = recipe_contracts.qualify_recipe_contracts(None, prepared, stored, equipment, [], {}, retained)

    assert len(calls) - first_attempt_count == 1
    assert calls[-1] == ['LIBRARY_0'] + [f'LIBRARY_{index}' for index in range(1, 10)]
    assert {item['definition_id'] for item in completed['contracts']} == set(refs)


def test_coverage_qualification_is_local_when_no_roles_are_approved(monkeypatch):
    equipment, _, _, stored, prepared = recipe_case()
    monkeypatch.setattr(recipe_contracts, 'chat_call',
        lambda *args, **kwargs: pytest.fail('No semantic coverage means no qualification call'))

    result = recipe_contracts.qualify_recipe_contracts(None, prepared, stored, equipment, [], {})

    assert result['contracts'] == [
        {'definition_id': ref, 'satisfiesCoverage': []} for ref in prepared['definition_ids']]


def test_invalid_coverage_qualification_is_rejected_without_prompt_retry(monkeypatch):
    equipment, _, _, stored, prepared = recipe_case(
        [{'key': 'push', 'description': 'A pushing movement', 'scope': 'eachSession'}])
    calls = []

    def invalid(*args, **kwargs):
        calls.append(1)
        return json.dumps({'contracts': [
            {'definition_id': ref, 'satisfiesCoverage': ['push', 'push']}
            for ref in prepared['definition_ids']]}), None, None

    monkeypatch.setattr(recipe_contracts, 'chat_call', invalid)

    with pytest.raises(Exception):
        recipe_contracts.qualify_recipe_contracts(None, prepared, stored, equipment, [], {})

    assert len(calls) == 1


def test_coverage_contract_cache_reuses_only_matching_coverage_context(monkeypatch):
    equipment, _, _, stored, prepared = recipe_case(
        [{'key': 'push', 'description': 'A pushing movement', 'scope': 'eachSession'}])
    calls = []

    def qualify(_, request, **kwargs):
        context = json.loads(request[-1]['content'])
        calls.append(context)
        return json.dumps({'contracts': [
            {'definition_id': ref, 'satisfiesCoverage': ['push']} for ref in prepared['definition_ids']]}), None, None

    monkeypatch.setattr(recipe_contracts, 'chat_call', qualify)
    first = recipe_contracts.qualify_recipe_contracts(None, prepared, stored, equipment, [], {})
    recipe_contracts.qualify_recipe_contracts(None, prepared, stored, equipment, [], {}, first)

    assert len(calls) == 1
    changed = copy.deepcopy(stored)
    changed['requirements']['requiredCoverage'][0]['description'] = 'A horizontal push movement'
    recipe_contracts.qualify_recipe_contracts(None, prepared, changed, equipment, [], {}, first)
    assert len(calls) == 2


def test_missing_recipe_contract_reuses_pinned_incumbent_without_overwriting_current(monkeypatch):
    from workout_generator_pkg import repair_execution

    equipment, _, _, stored, prepared = recipe_case(
        [{'key': 'push', 'description': 'A pushing movement', 'scope': 'eachSession'}])
    monkeypatch.setattr(recipe_contracts, 'chat_call', lambda *_args, **_kwargs: (
        json.dumps({'contracts': [{'definition_id': ref, 'satisfiesCoverage': ['push']}
            for ref in prepared['definition_ids']]}), None, None))
    first = recipe_contracts.qualify_recipe_contracts(None, prepared, stored, equipment, [], {})
    donor_messages = [{'role': 'tool', 'content': json.dumps({'recipeQualification': first})}]
    source = {'libraryFingerprint': library_fingerprint(equipment), 'historyFingerprint': None,
        'resolvedDecisions': {}, 'submittedDraft': {'workouts': [{'exercises': [
            {'definition_id': 'LIBRARY_1', 'satisfiesCoverage': ['push'], 'workSetTemplate': {'weight': 99}}]}]}}
    monkeypatch.setattr(repair_execution, '_incumbent_source', lambda _ref: (donor_messages, source, stored))
    monkeypatch.setattr('workout_generator_pkg.planning_tools._latest_result', lambda *_args: (0, stored))
    monkeypatch.setattr(recipe_contracts, 'chat_call', lambda *_args, **_kwargs: pytest.fail('Unexpected provider call'))
    messages = [{'role': 'system', 'incumbentPlan': {'pinned': 'receipt'}}]
    cached = copy.deepcopy(first)
    cached['contracts'] = cached['contracts'][:1]
    result = recipe_contracts.qualify_recipe_contracts(None, prepared, stored, equipment, messages, {}, cached)
    assert result == first
    cached['contracts'].append({'definition_id': 'LIBRARY_1', 'satisfiesCoverage': []})
    current = recipe_contracts.qualify_recipe_contracts(None, prepared, stored, equipment, messages, {}, cached)
    assert current['contracts'] == cached['contracts']


def test_recipe_roles_remain_pinned_to_first_valid_same_hash_batch_receipt(monkeypatch):
    equipment, _, _, stored, prepared = recipe_case(
        [{'key': 'push', 'description': 'A pushing movement', 'scope': 'eachSession'}])
    calls = []

    def qualify(_, request, **kwargs):
        context = json.loads(request[-1]['content'])
        calls.append(context)
        return json.dumps({'contracts': [
            {'definition_id': recipe['definition_id'],
             'satisfiesCoverage': ['push'] if len(calls) == 1 else []}
            for recipe in context['recipes']]}), None, None

    monkeypatch.setattr(recipe_contracts, 'chat_call', qualify)
    first_batch = copy.deepcopy(prepared)
    first_batch['definition_ids'] = ['LIBRARY_0']
    first_batch['candidates'] = {'LIBRARY_0': prepared['candidates']['LIBRARY_0']}
    first = recipe_contracts.qualify_recipe_contracts(
        None, first_batch, stored, equipment, [], {})

    drifted_receipt = copy.deepcopy(first)
    drifted_receipt['contracts'][0]['satisfiesCoverage'] = []
    # Reconstruct the first retained same-input result followed by the later
    # contradictory batch result.  The latter is also the caller's old cache.
    messages = [
        {'role': 'tool', 'content': json.dumps({'recipeQualification': first})},
        {'role': 'tool', 'content': json.dumps({'recipeQualification': drifted_receipt})},
    ]
    result = recipe_contracts.qualify_recipe_contracts(
        None, prepared, stored, equipment, messages, {}, drifted_receipt)

    assert len(calls) == 2
    assert first['inputHashes']['LIBRARY_0'] == result['inputHashes']['LIBRARY_0']
    assert [item['definition_id'] for item in calls[1]['recipes']] == ['LIBRARY_1']
    assert result['contracts'] == [
        {'definition_id': 'LIBRARY_0', 'satisfiesCoverage': ['push']},
        {'definition_id': 'LIBRARY_1', 'satisfiesCoverage': []},
    ]
    assert result['qualificationConflicts'] == [{
        'definition_id': 'LIBRARY_0',
        'inputHash': first['inputHashes']['LIBRARY_0'],
        'retainedRoles': ['push'],
        'conflictingRoles': [],
    }]


def test_passed_reviewed_role_replaces_old_base_pin_after_feedback_resolves(monkeypatch):
    equipment, _, _, stored, _ = recipe_case(
        [{'key': 'push', 'description': 'A pushing movement', 'scope': 'eachSession'}])
    messages = [
        {'role': 'user', 'content': 'Include a push movement in each session.'},
        {'role': 'assistant', 'tool_calls': [{'id': 'requirements', 'function': {
            'name': 'set_workout_requirements', 'arguments': '{}'}}]},
        {'role': 'tool', 'tool_call_id': 'requirements', 'content': json.dumps(stored)},
    ]
    workout = copy.deepcopy(recipe_case()[2][0])
    workout['exercises'] = [workout['exercises'][0]]
    responses = iter([[], ['push']])
    qualification_calls = []

    def qualify(_, request, **kwargs):
        context = json.loads(request[-1]['content'])
        qualification_calls.append(context)
        return json.dumps({'contracts': [{
            'definition_id': recipe['definition_id'], 'satisfiesCoverage': next(responses)}
            for recipe in context['recipes']]}), None, None

    monkeypatch.setattr(recipe_contracts, 'chat_call', qualify)
    initial_workouts, initial_receipt = allocation.qualify_workout_recipes(
        None, [workout], stored, equipment, messages)
    messages.extend([
        {'role': 'assistant', 'tool_calls': [{'id': 'initial-qualification', 'function': {
            'name': 'draft_workout_sessions', 'arguments': '{}'}}]},
        {'role': 'tool', 'tool_call_id': 'initial-qualification', 'content': json.dumps({
            'recipeQualification': initial_receipt})},
    ])
    feedback = {'LIBRARY_0': [{'reason': 'Re-audit the assigned push role.'}]}
    corrected_workouts, corrected_receipt = allocation.qualify_workout_recipes(
        None, initial_workouts, stored, equipment, messages,
        review_feedback_by_definition=feedback)
    assert corrected_workouts[0]['exercises'][0]['satisfiesCoverage'] == ['push']
    messages.extend([
        {'role': 'assistant', 'tool_calls': [{'id': 'corrected-qualification', 'function': {
            'name': 'draft_workout_sessions', 'arguments': '{}'}}]},
        {'role': 'tool', 'tool_call_id': 'corrected-qualification', 'content': json.dumps({
            'recipeQualification': corrected_receipt})},
    ])
    audited = {
        'passed': True, 'requirementsId': stored['requirementsId'],
        'libraryFingerprint': library_fingerprint(equipment), 'historyFingerprint': None,
        'resolvedDecisions': {}, 'submittedDraft': {
            'requirementsId': stored['requirementsId'], 'workouts': corrected_workouts},
        'recipeQualification': corrected_receipt, 'review': {'version': 1}, 'audit': {},
    }
    messages.extend([
        {'role': 'assistant', 'tool_calls': [{'id': 'reviewed-audit', 'function': {
            'name': 'audit_workout_plan', 'arguments': '{}'}}]},
        {'role': 'tool', 'tool_call_id': 'reviewed-audit', 'content': json.dumps(audited)},
    ])
    monkeypatch.setattr(plan_review, '_require_review_receipt', lambda *args, **kwargs: None)
    monkeypatch.setattr(recipe_contracts, 'chat_call',
        lambda *args, **kwargs: pytest.fail('A current passed review already owns this role correction'))

    later_workouts, later_receipt = allocation.qualify_workout_recipes(
        None, corrected_workouts, stored, equipment, messages)

    assert qualification_calls
    assert initial_receipt['contracts'][0]['satisfiesCoverage'] == []
    assert corrected_receipt['contracts'][0]['satisfiesCoverage'] == ['push']
    assert later_workouts[0]['exercises'][0]['satisfiesCoverage'] == ['push']
    assert later_receipt['inputHashes']['LIBRARY_0'] == initial_receipt['inputHashes']['LIBRARY_0']
    assert later_receipt['contracts'] == [{'definition_id': 'LIBRARY_0', 'satisfiesCoverage': ['push']}]
    retained_definition_maps = []
    retain_contracts = recipe_contracts._retained_contracts
    def capture_retained_definitions(*args):
        retained_definition_maps.append(args[4])
        return retain_contracts(*args)
    monkeypatch.setattr(recipe_contracts, '_retained_contracts', capture_retained_definitions)
    comparison_context = allocation._joint_candidate_comparison_context(
        later_workouts, later_workouts, stored['requirements'], equipment, messages,
        None, {}, None, qualification=later_receipt)
    assert comparison_context['qualifiedRoleEvidence']['LIBRARY_0'] == ['push']
    assert retained_definition_maps[0]['LIBRARY_0']['id'] == equipment['exerciseDefinitions'][0]['id']


def test_automatic_search_forwards_current_recipe_receipt_into_comparison_context(monkeypatch):
    equipment, requirements, sessions, _, _ = recipe_case(required_coverage=[])
    requirements['objectiveOrder'] = ['session_set_balance']
    stored = set_workout_requirements(requirements,
        [{'role': 'user', 'content': 'Use chest exercises and balance sets across sessions.'}], equipment)
    messages = requirement_messages(stored)
    qualification = {'inputHashes': {'LIBRARY_0': 'hash-0', 'LIBRARY_1': 'hash-1'},
        'contracts': [{'definition_id': 'LIBRARY_0', 'satisfiesCoverage': []},
                      {'definition_id': 'LIBRARY_1', 'satisfiesCoverage': []}]}
    result = {'passed': True, 'requirementsId': stored['requirementsId'],
        'currentDraftId': 'REVISION_1', 'draftId': 'REVISION_1',
        'submittedDraft': {'requirementsId': stored['requirementsId'],
            'name': 'Candidate', 'workouts': copy.deepcopy(sessions)},
        'libraryFingerprint': library_fingerprint(equipment), 'historyFingerprint': None,
        'audit': {'errors': [], 'weeklyVolume': {}, 'workouts': []},
        'errors': [], 'recipeQualification': qualification}
    captured = []
    monkeypatch.setattr(joint_planning, 'solve_prescribed_week', lambda *_args, **_kwargs: {
        'feasible': False, 'status': 'unproven', 'errors': [], 'objectiveProgress': []})
    monkeypatch.setattr(allocation, '_joint_candidate_comparison_context',
        lambda *args, **kwargs: captured.append(kwargs.get('qualification')) or {})
    monkeypatch.setattr(joint_planning, 'compare_audited_joint_candidates', lambda *_args, **_kwargs: {
        'decision': 'retain_baseline', 'baselineAuditErrors': []})

    allocation.auto_allocate_workout(result, equipment, messages)

    assert captured == [qualification]


def test_audit_reuses_preparation_recipe_authority_after_unrelated_dialogue(monkeypatch):
    equipment, requirements, sessions, stored, prepared = recipe_case(
        [{'key': 'push', 'description': 'A pushing movement', 'scope': 'eachSession'}])
    source_snapshot = {
        'SOURCE_0': {'role': 'user', 'content': 'Use the approved push source.'},
        'SOURCE_1': {'role': 'assistant', 'content': 'Menu review question.'},
        'SOURCE_2': {'role': 'user', 'content': 'Accept this menu.'},
    }
    from workout_generator_pkg.exercise_library_tools import get_exercise_candidates
    candidates = get_exercise_candidates(
        {'definition_ids': prepared['definition_ids']}, equipment, [])['exercises']
    qualification_input = {**prepared, 'sourceMessages': source_snapshot,
        'candidates': {candidate['id']: candidate for candidate in candidates}}
    qualified_calls = []

    def qualify(_, request, **kwargs):
        context = json.loads(request[-1]['content'])
        qualified_calls.append(context)
        return json.dumps({'contracts': [
            {'definition_id': recipe['definition_id'], 'satisfiesCoverage': ['push']}
            for recipe in context['recipes']]}), None, None

    monkeypatch.setattr(recipe_contracts, 'chat_call', qualify)
    original = recipe_contracts.qualify_recipe_contracts(
        None, qualification_input, stored, equipment, [], {})
    assert original['inputHashes']['LIBRARY_0']

    preparation_id = 'prepared-menu'
    prep_authority = {
        'requirementsId': stored['requirementsId'],
        'libraryFingerprint': library_fingerprint(equipment),
        'historyFingerprint': None,
        'restrictionPolicy': copy.deepcopy(stored.get('restrictionPolicy')),
        'resolvedDecisions': {},
        'sourceMessages': source_snapshot,
    }
    preparation = {
        'preparationId': preparation_id, 'requirementsId': stored['requirementsId'],
        'baseDraftId': None, 'libraryFingerprint': library_fingerprint(equipment),
        'historyFingerprint': None, 'sourceMessages': source_snapshot,
        'sourceBudgetAuthority': prep_authority,
    }
    worker = {
        'preparationId': preparation_id, 'requirementsId': stored['requirementsId'],
        'baseDraftId': None, 'libraryFingerprint': library_fingerprint(equipment),
        'historyFingerprint': None, 'recipeQualification': original,
    }
    messages = [
        {'role': 'assistant', 'tool_calls': [{'id': 'requirements', 'function': {
            'name': 'set_workout_requirements', 'arguments': '{}'}}]},
        {'role': 'tool', 'tool_call_id': 'requirements', 'content': json.dumps(stored)},
        {'role': 'assistant', 'tool_calls': [{'id': 'preparation', 'function': {
            'name': 'prepare_workout_sessions', 'arguments': '{}'}}]},
        {'role': 'tool', 'tool_call_id': 'preparation', 'content': json.dumps(preparation)},
        {'role': 'assistant', 'tool_calls': [{'id': 'worker', 'function': {
            'name': 'draft_workout_sessions', 'arguments': '{}'}}]},
        {'role': 'tool', 'tool_call_id': 'worker', 'content': json.dumps(worker)},
        {'role': 'assistant', 'tool_calls': [{'id': 'decision', 'function': {
            'name': 'record_planning_decisions', 'arguments': '{}'}}]},
        {'role': 'tool', 'tool_call_id': 'decision', 'content': json.dumps({
            'passed': True, 'decisionReview': {'passed': True},
            'decisions': {'DECISION_0': {'choice': 'Accept the menu tradeoff.'}}})},
        {'role': 'assistant', 'content': 'Unrelated review and navigation dialogue.'},
        {'role': 'user', 'content': '/continue'},
    ]
    monkeypatch.setattr(recipe_contracts, 'chat_call',
        lambda *args, **kwargs: pytest.fail('The matching preparation already owns this recipe contract'))

    audited, receipt = allocation.qualify_workout_recipes(
        None, [sessions[0]], stored, equipment, messages, cached_qualification=original)

    assert receipt['inputHashes']['LIBRARY_0'] == original['inputHashes']['LIBRARY_0']
    assert receipt['contracts'] == original['contracts']
    assert audited[0]['exercises'][0]['satisfiesCoverage'] == ['push']
    assert len(qualified_calls) == 1


def test_changed_approved_requirements_do_not_reuse_preparation_recipe_contract(monkeypatch):
    equipment, requirements, sessions, stored, prepared = recipe_case(
        [{'key': 'push', 'description': 'A pushing movement', 'scope': 'eachSession'}])
    calls = []

    def qualify(_, request, **kwargs):
        context = json.loads(request[-1]['content'])
        calls.append(context)
        return json.dumps({'contracts': [
            {'definition_id': recipe['definition_id'], 'satisfiesCoverage': ['push']}
            for recipe in context['recipes']]}), None, None

    monkeypatch.setattr(recipe_contracts, 'chat_call', qualify)
    original = recipe_contracts.qualify_recipe_contracts(None, prepared, stored, equipment, [], {})
    changed_requirements = copy.deepcopy(requirements)
    changed_requirements['requiredCoverage'][0]['description'] = 'A horizontal pushing movement'
    changed = set_workout_requirements(changed_requirements,
        [{'role': 'user', 'content': 'Use a horizontal push movement.'}], equipment)
    source_snapshot = {'SOURCE_0': {'role': 'user', 'content': 'Earlier approved source.'}}
    preparation_id = 'old-preparation'
    source_authority = {
        'requirementsId': stored['requirementsId'],
        'libraryFingerprint': library_fingerprint(equipment),
        'historyFingerprint': None,
        'restrictionPolicy': copy.deepcopy(stored.get('restrictionPolicy')),
        'resolvedDecisions': {},
        'sourceMessages': source_snapshot,
    }
    preparation = {
        'preparationId': preparation_id, 'requirementsId': stored['requirementsId'],
        'baseDraftId': None, 'libraryFingerprint': library_fingerprint(equipment),
        'historyFingerprint': None, 'sourceMessages': source_snapshot,
        'sourceBudgetAuthority': source_authority,
    }
    worker = {
        'preparationId': preparation_id, 'requirementsId': stored['requirementsId'],
        'baseDraftId': None, 'libraryFingerprint': library_fingerprint(equipment),
        'historyFingerprint': None, 'recipeQualification': original,
    }
    messages = [
        {'role': 'assistant', 'tool_calls': [{'id': 'requirements', 'function': {
            'name': 'set_workout_requirements', 'arguments': '{}'}}]},
        {'role': 'tool', 'tool_call_id': 'requirements', 'content': json.dumps(changed)},
        {'role': 'assistant', 'tool_calls': [{'id': 'old-preparation-call', 'function': {
            'name': 'prepare_workout_sessions', 'arguments': '{}'}}]},
        {'role': 'tool', 'tool_call_id': 'old-preparation-call', 'content': json.dumps(preparation)},
        {'role': 'assistant', 'tool_calls': [{'id': 'old-worker-call', 'function': {
            'name': 'draft_workout_sessions', 'arguments': '{}'}}]},
        {'role': 'tool', 'tool_call_id': 'old-worker-call', 'content': json.dumps(worker)},
    ]
    approved_sources = allocation._recipe_qualification_source_messages(
        messages, changed, equipment, None)
    assert approved_sources != source_snapshot
    changed_context = {**prepared, 'sourceMessages': approved_sources}

    result = recipe_contracts.qualify_recipe_contracts(
        None, changed_context, changed, equipment, messages, {}, original)

    assert len(calls) == 2
    assert result['inputHashes']['LIBRARY_0'] != original['inputHashes']['LIBRARY_0']


@pytest.mark.parametrize('changed_authority', ['libraryFingerprint', 'historyFingerprint'])
def test_changed_library_or_history_does_not_reuse_preparation_recipe_context(changed_authority):
    equipment, _, _, stored, _ = recipe_case()
    source_snapshot = {'SOURCE_0': {'role': 'user', 'content': 'Prepared source snapshot.'}}
    old_library_fingerprint = library_fingerprint(equipment)
    old_history_fingerprint = None
    if changed_authority == 'libraryFingerprint':
        equipment['exerciseDefinitions'][0]['name'] += ' revised'
    history_fingerprint = 'new-history' if changed_authority == 'historyFingerprint' else None
    preparation_id = 'prepared-menu'
    authority = {
        'requirementsId': stored['requirementsId'],
        'libraryFingerprint': old_library_fingerprint,
        'historyFingerprint': old_history_fingerprint,
        'restrictionPolicy': copy.deepcopy(stored.get('restrictionPolicy')),
        'resolvedDecisions': {},
        'sourceMessages': source_snapshot,
    }
    preparation = {
        'preparationId': preparation_id, 'requirementsId': stored['requirementsId'],
        'baseDraftId': None, 'libraryFingerprint': old_library_fingerprint,
        'historyFingerprint': old_history_fingerprint, 'sourceMessages': source_snapshot,
        'sourceBudgetAuthority': authority,
    }
    worker = {
        'preparationId': preparation_id, 'requirementsId': stored['requirementsId'],
        'baseDraftId': None, 'libraryFingerprint': old_library_fingerprint,
        'historyFingerprint': old_history_fingerprint, 'recipeQualification': {'contracts': []},
    }
    messages = [
        {'role': 'assistant', 'tool_calls': [{'id': 'preparation', 'function': {
            'name': 'prepare_workout_sessions', 'arguments': '{}'}}]},
        {'role': 'tool', 'tool_call_id': 'preparation', 'content': json.dumps(preparation)},
        {'role': 'assistant', 'tool_calls': [{'id': 'worker', 'function': {
            'name': 'draft_workout_sessions', 'arguments': '{}'}}]},
        {'role': 'tool', 'tool_call_id': 'worker', 'content': json.dumps(worker)},
    ]

    source_messages = allocation._recipe_qualification_source_messages(
        messages, stored, equipment, history_fingerprint)
    approved_source_messages = allocation._recipe_qualification_source_messages(
        [], stored, equipment, history_fingerprint)

    assert source_messages == approved_source_messages
    assert source_messages != source_snapshot


def test_coverage_repair_feedback_invalidates_only_its_cached_contract(monkeypatch):
    equipment, _, _, stored, prepared = recipe_case(
        [{'key': 'push', 'description': 'A pushing movement', 'scope': 'eachSession'}])
    requests = []

    def qualify(_, request, **kwargs):
        context = json.loads(request[-1]['content'])
        requests.append(context)
        contracts = []
        for recipe in context['recipes']:
            ref = recipe['definition_id']
            contracts.append({'definition_id': ref, 'satisfiesCoverage': []})
        return json.dumps({'contracts': contracts}), None, None

    monkeypatch.setattr(recipe_contracts, 'chat_call', qualify)
    cached = recipe_contracts.qualify_recipe_contracts(None, prepared, stored, equipment, [], {})
    prepared['reviewFeedbackByDefinition'] = {'LIBRARY_0': [{
        'findingIndex': 2, 'reason': 'Coverage role was assigned to the wrong exercise.',
        'finding': {'field': 'satisfiesCoverage', 'message': 'Re-audit push-role suitability.'}}]}

    refreshed = recipe_contracts.qualify_recipe_contracts(None, prepared, stored, equipment, [], {}, cached)

    assert len(requests) == 2
    assert [recipe['definition_id'] for recipe in requests[1]['recipes']] == ['LIBRARY_0']
    assert requests[1]['recipes'][0]['reviewFeedback'] == prepared['reviewFeedbackByDefinition']['LIBRARY_0']
    assert refreshed['inputHashes']['LIBRARY_0'] != cached['inputHashes']['LIBRARY_0']
    assert refreshed['inputHashes']['LIBRARY_1'] == cached['inputHashes']['LIBRARY_1']


def test_recipe_qualification_rejects_duplicate_definition_ids():
    equipment, _, _, stored, prepared = recipe_case()
    prepared['definition_ids'] = ['LIBRARY_0', 'LIBRARY_0']
    prepared['candidates'] = {'LIBRARY_0': equipment['exerciseDefinitions'][0]}

    with pytest.raises(ValueError, match='exactly once'):
        recipe_contracts.qualify_recipe_contracts(None, prepared, stored, equipment, [], {})


def test_reviewed_metadata_overlay_preserves_unknowns_and_separates_regional_credits(monkeypatch):
    definition_id = '00000000-0000-0000-0000-000000000123'
    source = 'https://example.org/reviewed-exercise-evidence'
    monkeypatch.setattr(recipe_contracts, '_reviewed_exercise_annotations_by_definition', lambda: {
        definition_id: {
            'exerciseFamilyId': '00000000-0000-0000-0000-000000000321',
            'source': source,
            'basis': 'Controlled family fixture.',
            'anatomy': {
                'primarySubregions': ['deltoid_lateral'],
                'secondarySubregions': ['deltoid_lateral', 'deltoid_anterior'],
                'source': source,
                'basis': 'Controlled evidence fixture.',
            },
            'programmingDemands': {
                'axial_loading': {'present': True, 'source': source},
                'unsupported_trunk': {'present': False, 'source': source},
            },
        },
    })
    payload = {'exerciseDefinitions': [
        {'id': definition_id, 'name': 'Reviewed'},
        {'id': 'unreviewed', 'name': 'Unknown'},
    ]}

    overlaid = recipe_contracts.apply_reviewed_exercise_annotations(payload)
    reviewed, unknown = overlaid['exerciseDefinitions']

    from workout_generator_pkg.programming_demands import definition_demand_facts
    assert definition_demand_facts(reviewed)['axial_loading']['status'] == 'present'
    assert definition_demand_facts(reviewed)['unsupported_trunk']['status'] == 'absent'
    assert definition_demand_facts(reviewed)['eccentric_emphasis']['status'] == 'unknown'
    assert reviewed['reviewedExerciseFamily'] == {
        'exerciseFamilyId': '00000000-0000-0000-0000-000000000321',
        'source': source,
        'basis': 'Controlled family fixture.',
    }
    credits = recipe_contracts.regional_muscle_credits(reviewed, working_sets=4)
    assert credits == {'deltoid_lateral': 4, 'deltoid_anterior': 2.0}
    assert recipe_contracts.regional_muscle_credit_roles(reviewed, working_sets=4) == {
        'deltoid_anterior': {'direct': 0, 'indirect': 2.0},
        'deltoid_lateral': {'direct': 4, 'indirect': 0},
    }
    assert recipe_contracts.regional_muscle_credits({'id': definition_id}, working_sets=4) == credits
    facts = recipe_contracts.regional_muscle_facts(reviewed, working_sets=4)
    assert facts['deltoid_lateral']['status'] == 'present'
    assert facts['deltoid_lateral']['effectiveSets'] == 4
    assert facts['deltoid_anterior']['effectiveSets'] == 2.0
    projected = recipe_contracts.regional_muscle_facts({'libraryDefinitionId': definition_id}, 4)
    assert projected['deltoid_lateral']['source'] == source
    exported = recipe_contracts.regional_muscle_facts({
        'id': '00000000-0000-0000-0000-000000000999',
        'exerciseDefinitionId': definition_id,
    }, 4)
    raw_definition = recipe_contracts.regional_muscle_facts({'id': definition_id}, 4)
    assert exported == projected == raw_definition
    assert facts['latissimus_dorsi']['status'] == 'unknown'
    assert recipe_contracts.regional_muscle_credits(unknown) == {}
    assert recipe_contracts.regional_muscle_credits({'id': 'unreviewed'}) == {}
    assert payload['exerciseDefinitions'][0].get('anatomy') is None
    assert payload['exerciseDefinitions'][1].get('programmingDemands') is None


def test_reviewed_execution_properties_are_definition_scoped_and_unknown_stays_unknown():
    equipment = {'exerciseDefinitions': [
        {'id': 'f0861ff6-c6c8-589a-beaf-4f5336f4befb', 'equipmentId': 'a247d19d-e625-4c84-af6a-f643bb1d076c'},
        {'id': '9cadcbaf-2d08-580c-9565-9921d6a06755'},
        {'id': 'e6f75beb-edb8-52c4-b4fd-b4f8e21f57fc'},
        {'id': 'unreviewed-definition'},
        {'id': 'f9d1310a-1e37-5de9-b654-76699033bd73'},
        {'id': '7dd91414-c838-5750-b2f2-909665497ad5'},
        {'id': 'dd461d5b-03a6-5983-88ef-6c96ba88cd7b'},
        {'id': '0c3ae710-bc65-5991-81b7-4b263d81f7a1'},
    ]}

    overlaid = recipe_contracts.apply_reviewed_exercise_annotations(equipment)

    expected_properties = {
        'f0861ff6-c6c8-589a-beaf-4f5336f4befb': {'limbMode': 'bilateral', 'supportingMuscles': ['lowerBack', 'abs']},
        '9cadcbaf-2d08-580c-9565-9921d6a06755': {'limbMode': 'unilateral'},
        'e6f75beb-edb8-52c4-b4fd-b4f8e21f57fc': {'limbMode': 'alternating'},
        'f9d1310a-1e37-5de9-b654-76699033bd73': {'limbMode': 'unilateral', 'balanceControl': True},
        '7dd91414-c838-5750-b2f2-909665497ad5': {'limbMode': 'bilateral', 'supportingMuscles': ['lowerBack', 'abs']},
        'dd461d5b-03a6-5983-88ef-6c96ba88cd7b': {'limbMode': 'unilateral'},
        '0c3ae710-bc65-5991-81b7-4b263d81f7a1': {'limbMode': 'unilateral'},
    }
    for definition_id, expected in expected_properties.items():
        definition = next(item for item in equipment['exerciseDefinitions'] if item['id'] == definition_id)
        resolved = recipe_contracts.reviewed_execution_properties({'exerciseDefinitions': [definition]})
        execution = next(item['reviewedExecution'] for item in overlaid['exerciseDefinitions']
                         if item['id'] == definition_id)
        if definition_id == 'f0861ff6-c6c8-589a-beaf-4f5336f4befb':
            setup, = execution['setupConfiguration']
            assert setup['resourceId'] == definition['equipmentId']
            assert setup['state'] == {'preparationSupport': 'rack'}
            expected['setupConfiguration'] = [setup]
        assert resolved['propertiesByReference'] == {'LIBRARY_0': expected}
        assert resolved['sourcesByReference'] == {'LIBRARY_0': {
            'source': execution['source'], 'basis': execution['basis']}}
        resolved['sourcesByReference']['LIBRARY_0']['basis'] = 'Changed result only.'
        assert recipe_contracts.reviewed_execution_properties(
            {'exerciseDefinitions': [definition]})['sourcesByReference']['LIBRARY_0']['basis'] == execution['basis']
        assert resolved['unclassifiedReferences'] == []
    unresolved = recipe_contracts.reviewed_execution_properties(
        {'exerciseDefinitions': [{'id': 'unreviewed-definition'}]}
    )
    assert unresolved['propertiesByReference'] == {}
    assert unresolved['sourcesByReference'] == {}
    assert unresolved['unclassifiedReferences'] == ['LIBRARY_0']
    execution_by_id = {item['id']: item.get('reviewedExecution') for item in overlaid['exerciseDefinitions']}
    assert execution_by_id['f0861ff6-c6c8-589a-beaf-4f5336f4befb']['limbMode'] == 'bilateral'
    assert execution_by_id['f0861ff6-c6c8-589a-beaf-4f5336f4befb']['source'].startswith('https://')
    assert execution_by_id['9cadcbaf-2d08-580c-9565-9921d6a06755']['limbMode'] == 'unilateral'
    assert execution_by_id['9cadcbaf-2d08-580c-9565-9921d6a06755']['basis']
    assert execution_by_id['e6f75beb-edb8-52c4-b4fd-b4f8e21f57fc']['limbMode'] == 'alternating'
    assert execution_by_id['unreviewed-definition'] is None
    assert execution_by_id['f9d1310a-1e37-5de9-b654-76699033bd73']['balanceControl'] is True
    assert execution_by_id['f9d1310a-1e37-5de9-b654-76699033bd73']['source'].startswith('https://')
    assert execution_by_id['7dd91414-c838-5750-b2f2-909665497ad5']['limbMode'] == 'bilateral'
    assert execution_by_id['dd461d5b-03a6-5983-88ef-6c96ba88cd7b']['limbMode'] == 'unilateral'
    assert execution_by_id['0c3ae710-bc65-5991-81b7-4b263d81f7a1']['limbMode'] == 'unilateral'


@pytest.mark.parametrize(('first', 'second', 'status'), [
    ('bilateral', 'unilateral', 'documented_complementary'),
    ('unilateral', 'bilateral', 'documented_complementary'),
    ('bilateral', 'bilateral', 'documented_repeated_form'),
    ('unilateral', 'unilateral', 'documented_repeated_form'),
    ('alternating', 'alternating', 'documented_repeated_form'),
    ('bilateral', 'alternating', 'unknown'),
    ('unilateral', None, 'unknown'),
    (None, None, 'unknown'),
    ('unreviewed', 'unreviewed', 'unknown'),
])
def test_reviewed_limb_form_pair_evidence_preserves_unknown(first, second, status):
    assert recipe_contracts.reviewed_limb_form_pair_evidence(
        {'limbMode': first} if first is not None else None,
        {'limbMode': second} if second is not None else None) == {
            'status': status, 'limbModes': [first, second]}


def test_lateral_lunge_reviewed_limb_form_preserves_partial_setup_and_unknowns():
    identifier = 'b9a5c835-5d6b-5f1f-8ced-bf2d917e1243'
    original = {'exerciseDefinitions': [{'id': identifier, 'name': 'Renamed definition',
        'requiredAccessoryEquipmentIds': ['a247d19d-e625-4c84-af6a-f643bb1d076c']}]}
    annotated = recipe_contracts.apply_reviewed_exercise_annotations(original)
    execution = annotated['exerciseDefinitions'][0]['reviewedExecution']
    assert execution['limbMode'] == 'unilateral'
    assert execution['source'] == 'https://www.dvidshub.net/video/549286/barbell-lateral-lunge'
    assert execution['setupConfiguration'][0]['state'] == {'preparationSupport': 'rack'}
    assert set(execution) == {'limbMode', 'source', 'basis', 'setupConfiguration'}
    assert 'reviewedExecution' not in original['exerciseDefinitions'][0]
    evidence = recipe_contracts.reviewed_execution_properties(original)
    assert evidence['propertiesByReference']['LIBRARY_0'] == {
        'limbMode': 'unilateral', 'setupConfiguration': execution['setupConfiguration']}
    assert evidence['sourcesByReference']['LIBRARY_0'] == {
        'source': execution['source'], 'basis': execution['basis']}


def test_reviewed_execution_support_preserves_sources_and_muscle_volume():
    from workout_generator_pkg.exercise_contracts import execution_supporting_muscles
    from workout_generator_pkg.exercise_library_tools import _selection_entry
    from workout_generator_pkg.generation_audit import muscle_credits_per_set
    from workout_generator_pkg.muscle_roles import project_training_muscles

    definitions = [
        {'id': '683216a5-72dd-5200-9fb9-8e0ece4b969d',
         'muscleGroups': ['BACK_HAMSTRING', 'BACK_GLUTEAL'], 'secondaryMuscleGroups': ['BACK_ADDUCTORS']},
        {'id': '3c366a30-29b9-5b1d-86d6-3bc55935584a',
         'muscleGroups': ['BACK_UPPER_BACK'], 'secondaryMuscleGroups': ['FRONT_BICEPS', 'BACK_DELTOIDS']},
    ]
    definitions += [
        {'id': '7dd91414-c838-5750-b2f2-909665497ad5',
         'muscleGroups': ['FRONT_QUADRICEPS', 'BACK_GLUTEAL'], 'secondaryMuscleGroups': []},
        {'id': 'a782884c-2643-50fb-a29a-700854c9befd',
         'muscleGroups': ['BACK_UPPER_BACK'], 'secondaryMuscleGroups': ['FRONT_BICEPS']},
        {'id': 'f81fe880-37cb-59bd-ad8e-42130833e0a4',
         'equipmentId': 'a247d19d-e625-4c84-af6a-f643bb1d076c',
         'muscleGroups': ['BACK_HAMSTRING', 'BACK_GLUTEAL'], 'secondaryMuscleGroups': []},
        {'id': 'f0861ff6-c6c8-589a-beaf-4f5336f4befb',
         'equipmentId': 'a247d19d-e625-4c84-af6a-f643bb1d076c',
         'muscleGroups': ['FRONT_QUADRICEPS', 'BACK_GLUTEAL'], 'secondaryMuscleGroups': ['BACK_ADDUCTORS']},
        {'id': '81b9bf9f-ba5c-5a56-b5cf-ace2c5b61664',
         'equipmentId': 'a247d19d-e625-4c84-af6a-f643bb1d076c',
         'requiredAccessoryEquipmentIds': ['e3f0e0ee-3433-4435-bed9-c926e23a8468'],
         'muscleGroups': ['FRONT_CHEST'], 'secondaryMuscleGroups': ['BACK_TRICEPS']},
        {'id': '8b6b9813-39b1-5c86-89bf-22ab6828556e',
         'equipmentId': 'a247d19d-e625-4c84-af6a-f643bb1d076c',
         'muscleGroups': ['FRONT_DELTOIDS'], 'secondaryMuscleGroups': ['BACK_TRICEPS']},
    ]
    expected = [['lowerBack', 'abs'], ['lowerBack', 'abs'], ['lowerBack', 'abs'],
        ['lowerBack', 'glutes', 'hamstrings'], ['lowerBack'], ['lowerBack', 'abs'], ['abs'], ['abs']]
    original = copy.deepcopy(definitions)
    annotated = recipe_contracts.apply_reviewed_exercise_annotations({'exerciseDefinitions': definitions})
    assert definitions == original
    for before, after, muscles in zip(definitions, annotated['exerciseDefinitions'], expected, strict=True):
        assert execution_supporting_muscles(after) == set(muscles)
        execution = after['reviewedExecution']
        candidate = _selection_entry(after, {}, 'LIBRARY_0')
        context = recipe_contracts._recipe_context({'candidates': {'LIBRARY_0': candidate}}, {}, 'LIBRARY_0')
        assert context['candidate']['reviewedExecution'] == execution
        evidence = recipe_contracts.reviewed_execution_properties({'exerciseDefinitions': [before]})
        assert evidence['propertiesByReference']['LIBRARY_0']['supportingMuscles'] == muscles
        assert evidence['sourcesByReference'] == {'LIBRARY_0': {
            'source': execution['source'], 'basis': execution['basis']}}
        evidence['propertiesByReference']['LIBRARY_0']['supportingMuscles'].clear()
        assert recipe_contracts.reviewed_execution_properties({'exerciseDefinitions': [before]})[
            'propertiesByReference']['LIBRARY_0']['supportingMuscles'] == muscles
        projected = project_training_muscles(copy.deepcopy(before))
        assert after['muscleGroups'] == projected['muscleGroups']
        assert after['secondaryMuscleGroups'] == projected['secondaryMuscleGroups']
        assert muscle_credits_per_set(after) == muscle_credits_per_set(before)

    from workout_generator_pkg.programming_guidelines import execution_interference_profile, execution_interference_score
    row, squat = [annotated['exerciseDefinitions'][index] for index in (1, 5)]
    profiles = [execution_interference_profile([{**definition, 'exerciseCategory': 'HEAVY_COMPOUND'}],
        [count], [], {}) for definition, count in ((row, 2), (squat, 3))]
    assert execution_interference_score([0, 1], profiles)[3] == 4
    assert execution_interference_score([1, 0], profiles)[3] == 6
    assert execution_supporting_muscles({'name': 'Barbell Romanian Deadlift'}) is None
    for muscles in ([], ['lowerBack', 'lowerBack'], ['BACK_LOWER_BACK'], ['unrecognized']):
        assert execution_supporting_muscles({'reviewedExecution': {
            'supportingMuscles': muscles, 'source': execution['source'], 'basis': execution['basis']}}) is None
    assert execution_supporting_muscles({'reviewedExecution': {'supportingMuscles': ['abs']}}) is None


def test_reviewed_setup_configuration_projects_partial_sourced_declared_resources(monkeypatch):
    from workout_generator_pkg.exercise_contracts import validate_setup_configuration

    facts = [{'resourceId': 'bench', 'state': {'inclination': 'flat'},
        'source': 'https://example.org/technique', 'basis': 'Controlled setup requirements fixture.'}]
    monkeypatch.setattr(recipe_contracts, '_reviewed_exercise_annotations_by_definition',
        lambda: {'definition': {'execution': {'setupConfiguration': facts}}})
    equipment = {'exerciseDefinitions': [{'id': 'definition', 'equipmentId': 'bar',
        'requiredAccessoryEquipmentIds': ['bench']}]}
    original = copy.deepcopy(equipment)
    annotated = recipe_contracts.apply_reviewed_exercise_annotations(equipment)
    evidence = recipe_contracts.reviewed_execution_properties(equipment)
    assert evidence['propertiesByReference'] == {'LIBRARY_0': {'setupConfiguration': facts}}
    assert evidence['sourcesByReference'] == {}  # Each partial fact retains its own source and basis.
    assert evidence['unclassifiedReferences'] == []
    assert annotated['exerciseDefinitions'][0]['reviewedExecution']['setupConfiguration'] == facts
    assert equipment == original
    annotated['exerciseDefinitions'][0]['reviewedExecution']['setupConfiguration'][0]['state']['inclination'] = 'changed'
    assert facts[0]['state'] == {'inclination': 'flat'}
    equipment['exerciseDefinitions'][0]['requiredAccessoryEquipmentIds'] = []
    with pytest.raises(ValueError, match='declared resources'):
        recipe_contracts.apply_reviewed_exercise_annotations(equipment)
    for state in ({}, {'angle': float('nan')}, {'angle': []}, {'angle': ''}):
        with pytest.raises(ValueError, match='state'):
            validate_setup_configuration([{**facts[0], 'state': state}], {'bench'})
    with pytest.raises(ValueError, match='nonempty list'):
        validate_setup_configuration([])
    with pytest.raises(ValueError, match='unique declared resources'):
        validate_setup_configuration(facts + facts, {'bench'})


def test_reviewed_execution_loader_validates_support_and_partial_setup_facts(monkeypatch):
    identifier = '00000000-0000-0000-0000-000000000123'
    setup = {'setupConfiguration': [{'resourceId': 'bench', 'state': {'inclination': 'flat'},
        'source': 'https://example.org/technique', 'basis': 'Controlled setup fixture.'}]}
    support = {'supportingMuscles': ['lowerBack'], 'source': 'https://example.org/technique',
        'basis': 'Controlled support fixture.'}
    try:
        with monkeypatch.context() as patch:
            for execution in (setup, support):
                recipe_contracts._reviewed_exercise_annotations_by_definition.cache_clear()
                patch.setattr(recipe_contracts.Path, 'read_text', lambda *_args, **_kwargs:
                    json.dumps({'byDefinitionId': {identifier: {'execution': execution}}}))
                assert recipe_contracts._reviewed_exercise_annotations_by_definition()[identifier]['execution'] == execution
            for execution in ({**support, 'supportingMuscles': []},
                    {'setupConfiguration': [{**setup['setupConfiguration'][0], 'physicalIndependence': True}]}):
                recipe_contracts._reviewed_exercise_annotations_by_definition.cache_clear()
                patch.setattr(recipe_contracts.Path, 'read_text', lambda *_args, **_kwargs:
                    json.dumps({'byDefinitionId': {identifier: {'execution': execution}}}))
                with pytest.raises(ValueError):
                    recipe_contracts._reviewed_exercise_annotations_by_definition()
    finally:
        recipe_contracts._reviewed_exercise_annotations_by_definition.cache_clear()


def test_recipe_qualification_uses_approved_sources_across_later_choices_but_refreshes_real_changes(monkeypatch):
    equipment, _, _, stored, prepared = recipe_case(
        [{'key': 'push', 'description': 'A pushing movement', 'scope': 'eachSession'}])
    calls = []
    def qualify(_, request, **kwargs):
        context = json.loads(request[-1]['content'])
        calls.append(context)
        return json.dumps({'contracts': [{'definition_id': item['definition_id'], 'satisfiesCoverage': ['push']}
            for item in context['recipes']]}), None, None
    monkeypatch.setattr(recipe_contracts, 'chat_call', qualify)
    initial = recipe_contracts.qualify_recipe_contracts(None, prepared, stored, equipment, [], {})
    later = copy.deepcopy(prepared)
    later['sourceMessages']['SOURCE_1'] = {'role': 'user', 'content': 'Choose weighted pull-up and count woodchoppers per direction.'}
    before = copy.deepcopy(later)
    reused = recipe_contracts.qualify_recipe_contracts(None, later, stored, equipment, [], {}, initial)
    assert reused == initial and len(calls) == 1
    assert later == before
    changes = []
    changed_source = copy.deepcopy(stored)
    changed_source['sourceMessages'].append({'role': 'user', 'content': 'Count only horizontal pushes for this role.'})
    changes.append((later, changed_source))
    changed_coverage = copy.deepcopy(stored)
    changed_coverage['requirements']['requiredCoverage'][0]['description'] = 'Only horizontal pushing movements'
    changes.append((later, changed_coverage))
    feedback = copy.deepcopy(later)
    feedback['reviewFeedbackByDefinition'] = {'LIBRARY_0': [{'reason': 'Recheck whether this satisfies the push role.'}]}
    changes.append((feedback, stored))
    for candidate, requirements in changes:
        refreshed = recipe_contracts.qualify_recipe_contracts(None, candidate, requirements, equipment, [], {}, initial)
        assert refreshed['inputHashes']['LIBRARY_0'] != initial['inputHashes']['LIBRARY_0']
    assert len(calls) == 4
    expanded_equipment = copy.deepcopy(equipment)
    expanded_equipment['exerciseDefinitions'].append({**equipment['exerciseDefinitions'][0],
        'id': 'zz_new', 'name': 'Another pushing movement'})
    expanded = copy.deepcopy(later)
    expanded['definition_ids'].append('LIBRARY_2')
    expanded['candidates']['LIBRARY_2'] = expanded_equipment['exerciseDefinitions'][-1]
    qualified = recipe_contracts.qualify_recipe_contracts(None, expanded, stored, expanded_equipment, [], {}, initial)
    assert [item['definition_id'] for item in calls[-1]['recipes']] == ['LIBRARY_2']
    assert len(qualified['contracts']) == 3 and len(calls) == 5


def test_recipe_context_legacy_source_fallback_and_pinned_snapshot_are_independent_copies():
    _, requirements, _, stored, prepared = recipe_case()
    legacy = recipe_contracts._recipe_context(prepared, requirements, 'LIBRARY_0')
    assert legacy['sourceMessages'] == prepared['sourceMessages']
    pinned = recipe_contracts._recipe_context(prepared, requirements, 'LIBRARY_0',
        source_messages=stored['sourceMessages'])
    from workout_generator_pkg.planning_tools import source_message_context
    assert pinned['sourceMessages'] == source_message_context(stored['sourceMessages'])
    pinned['sourceMessages']['SOURCE_0']['content'] = 'Only the copied projection changes.'
    assert stored['sourceMessages'][0]['content'] != pinned['sourceMessages']['SOURCE_0']['content']


def test_qualification_reuses_structured_schedule_changes_but_retains_semantic_sources(monkeypatch):
    from workout_generator_pkg.requirement_accounting import STRUCTURED_REQUIREMENTS_MARKER

    equipment, _, _, stored, prepared = recipe_case(
        [{'key': 'push', 'description': 'A pushing movement', 'scope': 'eachSession'}])
    policy = {'sessionsPerWeek': 3, 'trainingDays': [0, 2, 4], 'preferredSessionSeconds': 3000,
        'durationBalanceToleranceSeconds': 300, 'auditTargets': {'maximumSessionSeconds': 3600},
        'requiredCoverage': stored['requirements']['requiredCoverage'], 'notes': 'Keep pushes horizontal.'}

    def source(values):
        return {'role': 'user', 'content': 'Preserve the movement instructions.\n'
            + STRUCTURED_REQUIREMENTS_MARKER + '\n' + json.dumps(values) + '\nKeep the supplied image binding.',
            'imageAttachments': [{'name': 'movement.png', 'sha256': 'original-image'}]}

    stored['sourceMessages'] = [source(policy)]
    calls = []

    def qualify(_, request, **kwargs):
        context = json.loads(request[-1]['content'])
        calls.append(context)
        return json.dumps({'contracts': [{'definition_id': recipe['definition_id'], 'satisfiesCoverage': ['push']}
            for recipe in context['recipes']]}), None, None

    monkeypatch.setattr(recipe_contracts, 'chat_call', qualify)
    initial = recipe_contracts.qualify_recipe_contracts(None, prepared, stored, equipment, [], {})
    changed = copy.deepcopy(stored)
    schedule = copy.deepcopy(policy)
    schedule.update(sessionsPerWeek=2, trainingDays=[1, 5], preferredSessionSeconds=2400,
        durationBalanceToleranceSeconds=180, auditTargets={'maximumSessionSeconds': 3000})
    changed['sourceMessages'] = [source(schedule)]
    before = copy.deepcopy(changed)
    assert recipe_contracts.qualify_recipe_contracts(None, prepared, changed, equipment, [], {}, initial) == initial
    assert len(calls) == 1 and changed == before
    assert 'Keep pushes horizontal.' in calls[0]['sourceMessages']['SOURCE_0']['content']
    assert calls[0]['sourceMessages']['SOURCE_0']['images'][0]['sha256'] == 'original-image'

    semantic = copy.deepcopy(policy)
    semantic['requiredCoverage'][0]['description'] = 'Only horizontal pushing movements'
    notes = copy.deepcopy(policy)
    notes['notes'] = 'Count only horizontal pushes.'
    unknown = {**policy, 'futureCoverageQualifier': 'Only horizontal pushes'}
    variants = [[source(semantic)], [source(notes)], [source(unknown)],
        [{**source(policy), 'content': source(policy)['content'] + '\nCount only horizontal pushes.'}],
        [{**source(policy), 'imageAttachments': [{'name': 'movement.png', 'sha256': 'changed-image'}]}]]
    for sources in variants:
        changed['sourceMessages'] = sources
        refreshed = recipe_contracts.qualify_recipe_contracts(None, prepared, changed, equipment, [], {}, initial)
        assert refreshed['inputHashes'] != initial['inputHashes']
    assert len(calls) == 1 + len(variants)


def test_coverage_source_projection_retains_unrecognized_or_invalid_structured_text():
    from workout_generator_pkg.requirement_accounting import STRUCTURED_REQUIREMENTS_MARKER

    for text in ('Use a two-day schedule.', STRUCTURED_REQUIREMENTS_MARKER + '\n{broken json',
            STRUCTURED_REQUIREMENTS_MARKER + '\n{"sessionsPerWeek":3,"sessionsPerWeek":4}',
            STRUCTURED_REQUIREMENTS_MARKER + '\n{"preferredSessionSeconds":NaN}'):
        sources = {'SOURCE_0': {'role': 'user', 'content': text}}
        assert recipe_contracts._coverage_source_context(sources) == sources
