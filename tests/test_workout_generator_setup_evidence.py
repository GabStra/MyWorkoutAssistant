import pytest

from workout_generator_pkg.generation_audit import (
    _setup_resource_transition, executable_setup_evidence, session_setup_evidence, setup_resource_profile,
)
from workout_generator_pkg import joint_planning


def test_missing_resource_references_remain_unknown_for_optimization():
    profile = setup_resource_profile({})
    assert profile['resourceIds'] == []
    assert profile['resourceEvidence'] == 'no_declared_resources'
    assert profile['physicalConfigurationKnown'] is False
    evidence = executable_setup_evidence({'exercises': [{'definition_id': 'unknown', 'numWorkSets': 1}]}, {})
    assert evidence['unknownSetupEvidenceKey'] != '[]'
    assert evidence['resourceIdentityComplete'] is False


def test_exact_same_and_changed_loads_are_distinguished_but_calibration_stays_unknown():
    definition = {'id': 'barbell_row', 'equipmentId': 'bar',
        'requiredAccessoryEquipmentIds': [], 'exerciseType': 'WEIGHT'}
    first = setup_resource_profile(definition, {'definition_id': 'barbell_row',
        'targetSetPrescriptions': [{'workSetIndex': 0, 'weight': 40, 'reps': 8}],
        'requiresLoadCalibration': False})
    same = setup_resource_profile(definition, {'definition_id': 'barbell_row',
        'targetSetPrescriptions': [{'workSetIndex': 0, 'weight': 40, 'reps': 8}],
        'requiresLoadCalibration': False})
    changed = setup_resource_profile(definition, {'definition_id': 'barbell_row',
        'targetSetPrescriptions': [{'workSetIndex': 0, 'weight': 45, 'reps': 8}],
        'requiresLoadCalibration': False})
    calibration = setup_resource_profile(definition, {'definition_id': 'barbell_row',
        'targetSetPrescriptions': [{'workSetIndex': 0, 'weight': 40, 'reps': 8}],
        'requiresLoadCalibration': True})

    assert _setup_resource_transition(first, same)['configurationRelation'] == 'known_same'
    assert _setup_resource_transition(first, changed)['configurationRelation'] == 'known_changed'
    assert _setup_resource_transition(first, calibration)['configurationRelation'] == 'unknown_configuration'
    assert calibration['preparationTaskKey']['configuration'] == 'unknown'
    assert first['physicalConfigurationKnown'] is False


def test_setup_evidence_reports_resource_reuse_returns_and_unknown_physical_setup():
    sources = {
        'squat': ({'numWorkSets': 3}, {}, {}, {'libraryDefinitionId': 'squat'}),
        'raise': ({'numWorkSets': 2}, {}, {}, {'libraryDefinitionId': 'raise'}),
        'crunch': ({'numWorkSets': 2}, {}, {}, {'libraryDefinitionId': 'crunch'}),
        'press': ({'numWorkSets': 3}, {}, {}, {'libraryDefinitionId': 'press'}),
    }
    definitions = {
        'squat': {'id': 'squat', 'equipmentId': 'bar', 'requiredAccessoryEquipmentIds': ['bench']},
        'raise': {'id': 'raise', 'equipmentId': 'dumbbells', 'requiredAccessoryEquipmentIds': []},
        'crunch': {'id': 'crunch', 'equipmentId': 'cable', 'requiredAccessoryEquipmentIds': ['rope']},
        'press': {'id': 'press', 'equipmentId': 'bar', 'requiredAccessoryEquipmentIds': ['bench']},
    }
    artifact = {'components': [
        {'type': 'Exercise', 'id': 'squat'},
        {'type': 'Superset', 'exercises': [{'id': 'raise'}, {'id': 'crunch'}]},
        {'type': 'Exercise', 'id': 'press'},
    ]}

    evidence = session_setup_evidence(artifact, sources, definitions)

    assert evidence['blockCount'] == 3
    assert evidence['supersetGroupCount'] == 1
    assert evidence['distinctEquipmentIds'] == ['bar', 'cable', 'dumbbells']
    assert evidence['distinctAccessoryIds'] == ['bench', 'rope']
    assert evidence['resourceReferenceReturnCount'] == 2
    block_transitions = [item for item in evidence['transitions'] if item['scope'] != 'within_exercise']
    assert block_transitions[0]['scope'] == 'between_blocks'
    assert block_transitions[0]['resourceSelection'] == 'changed_references'
    assert block_transitions[1]['scope'] == 'superset_member'
    assert block_transitions[1]['scheduledRepeatsPerRound'] == 2
    assert block_transitions[1]['scheduledTransitionCount'] == 1
    assert block_transitions[2]['scope'] == 'superset_round_return'
    assert block_transitions[2]['scheduledTransitionCount'] == 1
    assert block_transitions[3]['scope'] == 'superset_member'
    assert evidence['scheduledTransitionOccurrenceCount'] == 9
    assert block_transitions[-1]['scope'] == 'between_blocks'
    assert block_transitions[-1]['resourceSelection'] == 'changed_references'
    assert all(item['configurationRelation'] == 'unknown_configuration'
        and item['physicalConfigurationKnown'] is False
        for item in evidence['transitions'])
    assert 'not proven station returns' in evidence['interpretation']


@pytest.mark.parametrize('grouped, expected_blocks', [(False, 3), (True, 2)])
def test_working_block_count_matches_draft_and_emitted_artifact(grouped, expected_blocks):
    definitions = {reference: {'id': reference, 'equipmentId': resource, 'exerciseType': 'WEIGHT'}
        for reference, resource in [('press', 'bar'), ('raise', 'db'), ('calf', 'bar')]}
    exercises = [{'id': reference, 'definition_id': reference, 'numWorkSets': 2,
        'superset': 'accessories' if grouped and reference != 'press' else None,
        'generateWarmUpSets': reference == 'press'} for reference in definitions]
    sources = {exercise['id']: (exercise, {}, {}, {'libraryDefinitionId': exercise['definition_id']})
        for exercise in exercises}
    members = [{'type': 'Exercise', 'id': exercise['id']} for exercise in exercises]
    accessory_blocks = ([{'type': 'Superset', 'exercises': members[1:]}] if grouped else members[1:])
    artifact = {'components': [
        {'type': 'Exercise', 'id': 'general_warmup', 'exerciseType': 'COUNTDOWN'},
        members[0], {'type': 'Rest', 'timeInSeconds': 120}, *accessory_blocks]}

    draft = executable_setup_evidence({'exercises': exercises}, definitions)
    emitted = session_setup_evidence(artifact, sources, definitions)

    assert draft['workingBlockCount'] == emitted['workingBlockCount'] == expected_blocks
    assert draft['blockCount'] == expected_blocks
    assert emitted['blockCount'] == expected_blocks + 1
    assert draft['supersetGroupCount'] == emitted['supersetGroupCount'] == int(grouped)
    assert draft['physicalPrimaryInventorySwitchCount'] == (4 if grouped else 2)
    assert emitted['physicalPrimaryInventorySwitchCount'] is None


@pytest.mark.parametrize('second_load, relation', [(40, 'known_same'), (60, 'known_changed')])
def test_known_load_transition_is_reported_across_distinct_exercises_sharing_equipment(second_load, relation):
    first = setup_resource_profile({'id': 'row', 'equipmentId': 'bar', 'exerciseType': 'WEIGHT'}, {
        'definition_id': 'row', 'requiresLoadCalibration': False,
        'targetSetPrescriptions': [{'weight': 40}]})
    second = setup_resource_profile({'id': 'press', 'equipmentId': 'bar', 'exerciseType': 'WEIGHT'}, {
        'definition_id': 'press', 'requiresLoadCalibration': False,
        'targetSetPrescriptions': [{'weight': second_load}]})

    transition = _setup_resource_transition(first, second)

    assert transition['configurationRelation'] == relation
    assert transition['resourceSelection'] == 'same_references'
    assert transition['preparationTaskRelation'] == ('same_task' if second_load == 40 else 'different_task')
    assert transition['physicalConfigurationKnown'] is False


@pytest.mark.parametrize('middle,last,groups,changes,reuses', [
    ('other', 'flat', None, 0, 1),
    ('other', 'incline', None, 1, 0),
    ('unannotated', 'flat', None, 0, 0),
    ('partial', 'flat', None, 0, 0),
    ('other', 'flat', [['BENCH', 'OTHER']], 0, 0),
])
def test_sourced_required_setup_states_track_returns_without_inventing_actual_configurations(
        middle, last, groups, changes, reuses):
    definitions = {name: {'id': name, 'equipmentId': 'BAR', 'exerciseType': 'WEIGHT',
        'requiredAccessoryEquipmentIds': ['BENCH'], 'requiresLoadCalibration': True,
        'reviewedExecution': {'setupConfiguration': [{'resourceId': 'BENCH',
            'state': {'angleDegrees': angle, 'support': 'bench'},
            'source': 'https://example.test/reviewed-setup', 'basis': 'Controlled required-state fixture.'}]}}
        for name, angle in [('flat', 0), ('incline', 45)]}
    definitions['other'] = {'id': 'other', 'equipmentId': 'OTHER', 'exerciseType': 'WEIGHT'}
    definitions['unannotated'] = {'id': 'unannotated', 'equipmentId': 'BENCH', 'exerciseType': 'WEIGHT'}
    definitions['partial'] = {**definitions['flat'], 'id': 'partial', 'reviewedExecution': {
        'setupConfiguration': [{**definitions['flat']['reviewedExecution']['setupConfiguration'][0],
            'state': {'angleDegrees': 0}}]}}
    sources = [{'definition_id': name, 'numWorkSets': 1, 'requiresLoadCalibration': True,
        'workSetTemplate': {'weight': 0}} for name in ('flat', middle, last)]
    evidence = executable_setup_evidence({'exercises': sources}, definitions, groups)
    assert evidence['knownPhysicalConfigurationChanges'] == changes
    assert evidence['sameDeclaredPhysicalConfigurationStates'] == reuses
    assert evidence['unknownPhysicalConfigurationTransitions'] > 0
    assert evidence['physicalConfigurationEvidencePartial'] is True
    assert evidence['physicalResourceIndependenceVerified'] is False
    for source in sources:
        profile = setup_resource_profile(definitions[source['definition_id']], source)
        assert profile['physicalConfigurationKnown'] is False
        assert profile['configurationStatus'] == 'unknown'
    transition = _setup_resource_transition(setup_resource_profile(definitions['flat']),
        setup_resource_profile(definitions['incline']))
    assert transition['physicalConfigurationRelation'] == 'required_change'
    assert transition['configurationRelation'] == 'unknown_configuration'
    required = next(row['requiredConfiguration'] for row in evidence['physicalConfigurationTransitions']
        if row['requiredConfiguration'])
    assert required['source'] == 'https://example.test/reviewed-setup'


@pytest.mark.parametrize('groups', [[], [['BENCH', 'OTHER']]])
def test_execution_comparison_preserves_shared_physical_setup_evidence_and_station_scope(groups):
    definitions = {name: {'id': name, 'equipmentId': 'BENCH', 'exerciseType': 'WEIGHT',
        'reviewedExecution': {'setupConfiguration': [{'resourceId': 'BENCH', 'state': {'angle': angle},
            'source': 'https://example.test/reviewed-setup', 'basis': 'Controlled requirement fixture.'}]}}
        for name, angle in [('flat', 0), ('incline', 45)]}
    definitions['other'] = {'id': 'other', 'equipmentId': 'OTHER', 'exerciseType': 'WEIGHT'}
    workout = {'timesCompletedInAWeek': 2, 'exercises': [{'definition_id': name, 'numWorkSets': 1,
        'requiresLoadCalibration': True, 'workSetTemplate': {'weight': 0}} for name in ('flat', 'other', 'incline')]}
    requirements = {'executionRules': [{'kind': 'supersetNoReconfiguration', 'sharedResourceGroups': groups}]}
    expected = executable_setup_evidence(workout, definitions, groups)
    projected = joint_planning._candidate_setup_transition_evidence(workout, definitions, requirements)
    result = joint_planning.evaluate_audited_execution({'workouts': [workout],
        'audit': {'workouts': [{'estimatedSeconds': 0}]}}, definitions, requirements)
    assert result['sessions'][0]['setup'] == projected
    assert all(expected[key] == value for key, value in projected.items())
    assert result['weeklyKnownPhysicalConfigurationChanges'] == (0 if groups else 2)
    assert result['weeklyUnknownPhysicalConfigurationTransitions'] == 2 * expected['unknownPhysicalConfigurationTransitions']
    assert projected['physicalConfigurationTransitions'][-1]['requiredConfiguration']['source'] == (
        'https://example.test/reviewed-setup')


def test_superset_evidence_counts_interleaved_work_from_earlier_rounds():
    from workout_generator_pkg.generation_audit import session_interference_evidence

    members = [{'id': 'rdl'}, {'id': 'nordic'}]
    sources = {
        'rdl': ({'numWorkSets': 2, 'satisfiesCoverage': []}, {}, {},
            {'libraryDefinitionId': 'rdl'}),
        'nordic': ({'numWorkSets': 2, 'satisfiesCoverage': []}, {}, {},
            {'libraryDefinitionId': 'nordic'}),
    }
    definitions = {
        'rdl': {'muscleGroups': ['BACK_HAMSTRING'], 'secondaryMuscleGroups': [],
            'reviewedExecution': {'supportingMuscles': ['hamstrings', 'lowerBack'],
                'source': 'https://example.test/reviewed-support', 'basis': 'Controlled execution-support fixture.'}},
        'nordic': {'muscleGroups': ['BACK_HAMSTRING'], 'secondaryMuscleGroups': []},
    }

    evidence = session_interference_evidence({'components': [
        {'type': 'Superset', 'exercises': members}]}, sources, definitions, {}, {}, {})

    group = evidence['wholeSessionSupersetEvidence']['groups'][0]
    assert group['scheduledRounds'] == 2
    assert group['memberExposure'][0]['firstRoundPriorExposure']['primaryWorkingSets']['hamstrings'] == 0
    assert group['memberExposure'][1]['firstRoundPriorExposure']['primaryWorkingSets']['hamstrings'] == 1
    assert group['memberExposure'][0]['finalRoundPriorExposure']['primaryWorkingSets']['hamstrings'] == 2
    assert group['memberExposure'][1]['finalRoundPriorExposure']['primaryWorkingSets']['hamstrings'] == 3
    assert group['memberExposure'][0]['supportingMuscles'] == ['lowerBack']
    assert group['memberExposure'][0]['executionSupportEvidence']['source'] == 'https://example.test/reviewed-support'
    assert group['memberExposure'][1]['executionSupportEvidence']['status'] == 'unknown'
    assert group['memberExposure'][1]['executionSupportEvidence']['supportingMuscles'] is None
    assert group['memberExposure'][0]['finalRoundPriorExposure'][
        'priorSupportingWorkingSetsOnSupportingMuscles'] == {'lowerBack': 1}
    assert evidence['wholeSessionExposure']['totalMemberWorkingSets'] == 4
    assert evidence['wholeSessionExposure']['supersetMemberWorkingSets'] == 4
    assert evidence['wholeSessionExposure']['supersetPrimaryWorkingSetsByMuscle']['hamstrings'] == 4


def test_setup_task_count_distinguishes_same_barbell_exercise_loads():
    source_rows = {
        'same': {'numWorkSets': 3, 'targetSetPrescriptions': [
            {'workSetIndex': index, 'weight': 40, 'reps': 8} for index in range(3)], 'requiresLoadCalibration': False},
        'changed': {'numWorkSets': 3, 'targetSetPrescriptions': [
            {'workSetIndex': index, 'weight': 45, 'reps': 8} for index in range(3)], 'requiresLoadCalibration': False},
    }
    sources = {identifier: (source_rows[row], {}, {}, {'libraryDefinitionId': 'row'})
        for identifier, row in [('row1', 'same'), ('row2', 'changed'), ('row3', 'same')]}
    evidence = session_setup_evidence({'components': [
        {'type': 'Exercise', 'id': 'row1'}, {'type': 'Exercise', 'id': 'row2'},
        {'type': 'Exercise', 'id': 'row3'},]}, sources,
        {'row': {'id': 'row', 'equipmentId': 'bar', 'exerciseType': 'WEIGHT'}})

    assert evidence['distinctEquipmentIds'] == ['bar']
    assert evidence['preparationTaskCount'] == 2
    assert evidence['preparationTasks'][0]['configurationStatus'] == 'known'
    assert [item['configurationRelation'] for item in evidence['transitions']
        if item['scope'] == 'between_blocks'] == [
        'known_changed', 'known_changed']


def test_executable_and_emitted_setup_evaluate_the_same_round_specific_load_edges():
    definitions = {name: {'id': name, 'equipmentId': 'bar', 'exerciseType': 'WEIGHT'}
        for name in ('row', 'press', 'curl')}
    exercises = [{'id': name, 'definition_id': name, 'numWorkSets': len(loads),
        'superset': group, 'targetSetPrescriptions': [{'weight': load} for load in loads]}
        for name, group, loads in [('row', 'PAIR', [40, 50]),
            ('press', 'PAIR', [40, 50]), ('curl', None, [50, 55, 55])]]
    sources = {item['id']: (item, {}, {}, {'libraryDefinitionId': item['definition_id']})
        for item in exercises}
    artifact = {'components': [{'type': 'Superset', 'exercises': [{'id': 'row'}, {'id': 'press'}]},
        {'type': 'Exercise', 'id': 'curl'}]}

    evidence = executable_setup_evidence({'exercises': exercises}, definitions)

    assert evidence == session_setup_evidence(artifact, sources, definitions)
    assert evidence['preparationTaskCount'] == 2
    assert evidence['scheduledTransitionOccurrenceCount'] == 6
    assert [item['configurationRelation'] for item in evidence['transitions']] == [
        'known_same', 'known_changed', 'known_same', 'known_same', 'known_changed', 'known_same']
    assert evidence['knownDeclaredChanges'] == 2
    assert evidence['unknownTransitions'] == 0


def test_missing_load_is_unknown_while_declared_equipment_switch_remains_known():
    definitions = {'row': {'id': 'row', 'equipmentId': 'bar', 'exerciseType': 'WEIGHT'},
        'press': {'id': 'press', 'equipmentId': 'dumbbells', 'exerciseType': 'WEIGHT'}}
    exercises = [{'definition_id': name, 'numWorkSets': 1,
        'workSetTemplate': {'weight': None}} for name in definitions]

    evidence = executable_setup_evidence({'exercises': exercises}, definitions)

    assert evidence['knownDeclaredChanges'] == 1
    assert evidence['unknownTransitions'] == 0
    assert evidence['unknownConfigurationTransitions'] == 1
    assert all(item['configurationStatus'] == 'unknown' for item in evidence['preparationTasks'])
    exercises[1]['definition_id'] = 'row'
    evidence = executable_setup_evidence({'exercises': exercises}, definitions)
    assert evidence['knownDeclaredChanges'] == 0
    assert evidence['unknownTransitions'] == 1


def test_incomplete_per_set_loads_are_unknown_but_a_template_repeats():
    definition = {'id': 'row', 'equipmentId': 'bar', 'exerciseType': 'WEIGHT'}
    partial = setup_resource_profile(definition, {'numWorkSets': 3,
        'targetSetPrescriptions': [{'weight': 40}]})
    template = executable_setup_evidence({'exercises': [{'definition_id': 'row',
        'numWorkSets': 3, 'workSetTemplate': {'weight': 40}}]}, {'row': definition})

    assert partial['configurationStatus'] == 'unknown'
    assert template['scheduledTransitionOccurrencesByConfigurationRelation'] == {'known_same': 2}


def test_joint_objective_and_candidate_comparator_count_same_bar_different_exercises_as_two_tasks():
    from test_workout_generator_joint_prescriptions import two_recipe_order_case

    equipment, requirements, sessions = two_recipe_order_case()
    requirements['objectiveOrder'] = ['setup_economy']
    equipment['equipments'] = [{'id': 'EQUIPMENT_0', 'name': 'Adjustable barbell', 'type': 'BARBELL',
        'barWeight': 20, 'sleeveLength': 100,
        'availablePlates': [{'weight': 20, 'thickness': 10}] * 2}]
    for index, definition in enumerate(equipment['exerciseDefinitions']):
        definition.update(exerciseType='WEIGHT', equipmentId='EQUIPMENT_0', bodyWeightPercentage=None)
        sessions[0]['exercises'][index].update(workSetTemplate={
            'reps': 9, 'weight': 20 if index == 0 else 60})

    result = joint_planning.solve_prescribed_week(sessions, requirements, equipment)

    assert result['feasible'], result.get('rejectedOptions')
    stages = {stage['goal']: stage for stage in result['objectiveProgress']}
    assert stages['setup_economy']['value'] == 2
    definitions = {f'LIBRARY_{index}': definition for index, definition in enumerate(
        sorted(equipment['exerciseDefinitions'], key=lambda item: item['id']))}
    costs = joint_planning._joint_candidate_objective_costs(
        {'workouts': result['sessions'], 'audit': result['audit']}, requirements,
        {'setupDefinitions': definitions})
    assert costs['setup_economy'] == stages['setup_economy']['value'] == 2


@pytest.mark.parametrize('calibration', [False, True])
def test_required_physical_change_counts_even_when_load_is_equal_or_unknown(calibration):
    def definition(name, state):
        return {'id': name, 'equipmentId': 'bar', 'exerciseType': 'WEIGHT',
            'requiredAccessoryEquipmentIds': ['bench'], 'reviewedExecution': {'setupConfiguration': [{
                'resourceId': 'bench', 'state': {'backrest': state},
                'source': 'https://example.test/bench', 'basis': 'Controlled required bench state.'}]}}
    source = {'numWorkSets': 1, 'requiresLoadCalibration': calibration, 'workSetTemplate': {'weight': 40}}
    flat = setup_resource_profile(definition('flat', 'flat'), source)
    incline = setup_resource_profile(definition('incline', 'inclined'), source)
    transition = _setup_resource_transition(flat, incline)
    assert transition['physicalConfigurationRelation'] == 'required_change'
    assert transition['declaredResourceChange'] is True
    assert transition['configurationRelation'] == ('unknown_configuration' if calibration else 'known_same')
    assert transition['physicalConfigurationKnown'] is False
    assert source['workSetTemplate'] == {'weight': 40}


def test_solver_groups_equal_required_bench_states_and_matches_native_transition_cost():
    from workout_generator_pkg import cp_solver
    from workout_generator_pkg.programming_guidelines import execution_interference_profile

    requirements = {'objectiveOrder': ['setup_economy'], 'executionRules': []}
    definitions, sources, blocks, variables, constraints = {}, [], [], [], []

    def variable(upper=1, lower=0, integer=True, domain_identity=None):
        index = len(variables)
        variables.append({'upper': upper, 'lower': lower, 'integer': integer,
            'domainIdentity': domain_identity, 'objectiveCost': 0})
        return index

    def constraint(label, lower, upper, coefficients, intercept=0):
        constraints.append((label, lower, upper, intercept, coefficients))

    for index, state in enumerate(('flat', 'inclined', 'flat')):
        reference = f'exercise_{index}'
        definition = {'id': reference, 'equipmentId': 'bar', 'exerciseType': 'WEIGHT',
            'requiredAccessoryEquipmentIds': ['bench'], 'muscleGroups': ['FRONT_CHEST'],
            'reviewedExecution': {'setupConfiguration': [{'resourceId': 'bench',
                'state': {'backrest': state}, 'source': 'https://example.test/bench',
                'basis': 'Controlled partial requirement, not an actual retained configuration.'}]}}
        definitions[reference] = definition
        source = {'definition_id': reference, 'numWorkSets': 1, 'superset': None,
            'requiresLoadCalibration': False, 'workSetTemplate': {'weight': 40}}
        sources.append(source)
        first, option = variable(), variable(lower=1)
        blocks.append({'first': first, 'options': [option],
            'optionValues': {option: {'count': 1, 'setupProfiles': [setup_resource_profile(definition, source)]}},
            'recipe': {'roles': set(), 'orderPriority': 0,
                'interferencePerRound': execution_interference_profile([definition], [1], [], requirements)}})
    constraint(('first',), 1, 1, {blocks[0]['first']: 1})
    costs, _ = joint_planning._add_execution_sequence(blocks, requirements, variable, constraint, 0, 1)
    objective = costs['setup_economy_transitions']
    status, chosen = cp_solver.solve([{**item, 'objectiveCost': objective.get(i, 0)}
        for i, item in enumerate(variables)], constraints, timeout_seconds=5)
    assert status == 'optimal'
    order = joint_planning._execution_order(blocks, chosen, requirements)
    assert order == [0, 2, 1]
    assert executable_setup_evidence({'exercises': sources}, definitions)['knownPhysicalConfigurationChanges'] == 2
    evidence = executable_setup_evidence({'exercises': [sources[i] for i in order]}, definitions)
    assert sum(chosen[i] * cost for i, cost in objective.items()) == evidence['knownDeclaredChanges'] == 1
    assert evidence['knownPhysicalConfigurationChanges'] == 1
    assert evidence['preparationTaskCount'] == 2
    assert evidence['distinctDeclaredResourceConfigurationCount'] == 2
    assert evidence['unclassifiedConfigurationResourceIds'] == ['bar']
    reused = next(row for row in evidence['declaredResourceConfigurations'] if row['state']['backrest'] == 'flat')
    assert reused['definitionIds'] == ['exercise_0', 'exercise_2']
    assert reused['evidence'][0]['source'] == 'https://example.test/bench'
    assert evidence['physicalConfigurationEvidencePartial'] is True
    assert evidence['physicalResourceIndependenceVerified'] is False



def test_physical_preparation_is_invariant_to_definition_identity_and_missing_evidence_stays_explicit():
    import json

    definition = {'id': 'row', 'equipmentId': 'bar', 'exerciseType': 'WEIGHT'}
    definitions = {'row': definition, 'clone': {**definition, 'id': 'identity-only-clone'}}
    rows = [{'definition_id': name, 'numWorkSets': 2, 'requiresLoadCalibration': True,
        'workSetTemplate': {'weight': 0}} for name in ('row', 'clone')]
    repeated = executable_setup_evidence({'exercises': [rows[0], rows[0]]}, definitions)
    cloned = executable_setup_evidence({'exercises': rows}, definitions)
    for key in ('preparationTaskCount', 'physicalPreparationTaskCount', 'physicalPreparationCount',
                'knownPhysicalRequiredChanges', 'unknownPhysicalPreparationCount'):
        assert repeated[key] == cloned[key]
    assert cloned['physicalPreparationCount'] == 1
    assert cloned['unknownPhysicalPreparationCount'] == 4
    # Physical counts are unchanged, but each definition keeps its own
    # missing-evidence record so one cannot supply clearance for another.
    original, = json.loads(repeated['unknownSetupEvidenceKey'])
    assert original['definitionId'] == 'row' and original['loadKnown'] is False
    assert json.loads(cloned['unknownSetupEvidenceKey']) == [
        dict(original, definitionId='identity-only-clone'), original]


def test_shared_inventory_domains_preserve_single_pair_quantity_and_exact_resource_roles():
    from workout_generator_pkg.generation_audit import physical_setup_requirements

    equipment = {'single': {'type': 'DUMBBELL'}, 'pair': {'type': 'DUMBBELLS'}}
    groups = [['single', 'pair', 'bench']]
    source = {'numWorkSets': 1, 'workSetTemplate': {'weight': 20}}
    profiles = [setup_resource_profile({'id': gear, 'equipmentId': gear, 'exerciseType': 'WEIGHT',
        'requiredAccessoryEquipmentIds': ['bench']}, source, groups, equipment) for gear in ('single', 'pair')]
    requirements = [physical_setup_requirements(profile) for profile in profiles]
    for resources in requirements:
        assert [row['role'] for row in resources] == ['accessory', 'equipment']
        assert all(row['conflictDomain'] == ['bench', 'pair', 'single'] for row in resources)
    assert [next(row['implementQuantity'] for row in rows if row['role'] == 'equipment')
        for rows in requirements] == [1, 2]
    assert profiles[0]['physicalPreparationTaskKeys'] != profiles[1]['physicalPreparationTaskKeys']
    assert profiles[0]['resourceIds'] == ['bench', 'single']
    assert profiles[1]['resourceIds'] == ['bench', 'pair']


def test_known_categorical_changes_survive_unknown_loads_and_shared_aliases_only_lose_proof():
    definitions = {name: {'id': name, 'equipmentId': 'bar', 'exerciseType': 'WEIGHT',
        'requiredAccessoryEquipmentIds': ['bench'], 'reviewedExecution': {'setupConfiguration': [{
            'resourceId': 'bench', 'state': {'angle': angle}, 'source': 'https://example.test/setup',
            'basis': 'Controlled required-state fixture.'}]}}
        for name, angle in [('flat', 0), ('incline', 45)]}
    rows = [{'definition_id': name, 'numWorkSets': 2, 'requiresLoadCalibration': True,
        'workSetTemplate': {'weight': 0}} for name in ('flat', 'incline')]
    evidence = executable_setup_evidence({'exercises': rows}, definitions)
    assert evidence['knownPhysicalConfigurationChanges'] == evidence['knownPhysicalRequiredChanges'] == 1
    assert evidence['physicalPreparationCount'] == 3
    assert evidence['unknownPhysicalPreparationCount'] > 0
    definitions['other'] = {'id': 'other', 'equipmentId': 'other', 'exerciseType': 'WEIGHT'}
    alias_rows = [rows[0], {'definition_id': 'other', 'numWorkSets': 1}, rows[1]]
    aliased = executable_setup_evidence({'exercises': alias_rows}, definitions, [['bench', 'other']])
    assert aliased['knownPhysicalRequiredChanges'] == 0
    assert any(row['retainedStateProofLost'] and row['unknownConfiguration']
        for row in aliased['physicalConfigurationTransitions'])
    assert aliased['physicalPreparationCount'] == aliased['initialResourceActivationCount'] == 3


def test_independent_ready_floor_requirement_is_retained_through_repeated_other_resource_accesses():
    definitions = {name: {'id': name, 'equipmentId': name, 'exerciseType': 'BODY_WEIGHT',
        'reviewedExecution': {'setupConfiguration': [{'resourceId': name, 'state': {'support': name},
            'source': 'https://example.test/setup', 'basis': 'Controlled independent requirement.'}]}}
        for name in ('floor', 'bar')}
    rows = [{'definition_id': name, 'numWorkSets': 3, 'superset': 'pair',
        'workSetTemplate': {'additionalWeight': 0}} for name in definitions]
    evidence = executable_setup_evidence({'exercises': rows}, definitions)
    assert evidence['physicalPreparationCount'] == evidence['initialResourceActivationCount'] == 2
    assert evidence['knownPhysicalRequiredChanges'] == 0
    assert evidence['readyResourceAccesses'] == 4
    assert evidence['unknownPhysicalPreparationCount'] == 2  # Initial retained states have not been observed.
    assert evidence['declaredResourceSwitches'] == 5



def test_confirmed_dumbbell_inventory_activates_once_without_losing_quantity_or_assuming_rebuilds():
    definitions = {gear: {'id': gear, 'equipmentId': gear, 'exerciseType': 'WEIGHT'}
        for gear in ('single', 'pair')}
    equipment = {'single': {'type': 'DUMBBELL'}, 'pair': {'type': 'DUMBBELLS'}}
    rows = [{'definition_id': gear, 'numWorkSets': 1, 'workSetTemplate': {'weight': 20}}
        for gear in ('pair', 'single', 'pair')]
    shared = executable_setup_evidence({'exercises': rows}, definitions, [['single', 'pair']], equipment)
    separate = executable_setup_evidence({'exercises': rows}, definitions, [], equipment)
    assert shared['physicalPreparationCount'] == shared['initialResourceActivationCount'] == 1
    assert separate['initialResourceActivationCount'] == 2
    assert shared['knownPhysicalRequiredChanges'] == 0
    assert shared['unknownPhysicalPreparationCount'] > 0
    assert {row['physicalRequirement']['implementQuantity']
        for row in shared['physicalConfigurationTransitions']} == {1, 2}
    untyped = executable_setup_evidence({'exercises': rows}, definitions, [['single', 'pair']])
    assert untyped['initialResourceActivationCount'] == 2


@pytest.mark.parametrize('calibration', [False, True])
def test_physical_inventory_switches_ignore_loads_and_share_confirmed_dumbbells(calibration):
    definitions = {'bar': {'id': 'bar', 'equipmentId': 'bar', 'exerciseType': 'WEIGHT'},
        'single': {'id': 'single', 'equipmentId': 'single', 'exerciseType': 'WEIGHT'},
        'pair': {'id': 'pair', 'equipmentId': 'pair', 'exerciseType': 'WEIGHT'}}
    gear = {'single': {'type': 'DUMBBELL'}, 'pair': {'type': 'DUMBBELLS'}}
    sources = [{'definition_id': ref, 'numWorkSets': 3,
        'superset': 'ab' if index < 2 else None,
        'requiresLoadCalibration': calibration, 'workSetTemplate': {'weight': 20 + index * 30}}
        for index, ref in enumerate(('bar', 'single', 'pair'))]
    evidence = executable_setup_evidence({'exercises': sources}, definitions,
        [['single', 'pair']], gear)
    assert evidence['physicalPrimaryInventorySwitchCount'] == 5
    assert evidence['unknownPrimaryInventoryCount'] == 0
    assert evidence['declaredResourceSwitches'] > 5
    unknown = executable_setup_evidence({'exercises': [*sources,
        {'definition_id': 'unknown', 'numWorkSets': 2}]}, definitions)
    assert unknown['physicalPrimaryInventorySwitchCount'] is None
    assert unknown['unknownPrimaryInventoryCount'] == 1
    bodyweight = executable_setup_evidence({'exercises': [
        {'definition_id': 'bodyweight', 'numWorkSets': 2}]},
        {'bodyweight': {'id': 'bodyweight', 'exerciseType': 'BODY_WEIGHT'}})
    assert bodyweight['physicalPrimaryInventorySwitchCount'] == 0
    assert bodyweight['unknownPrimaryInventoryCount'] == 0


@pytest.mark.parametrize('exercise_type', ['BODY_WEIGHT', 'COUNTDOWN', 'COUNTUP'])
def test_no_primary_implement_is_known_for_rep_or_time_tracked_accessory_work(exercise_type):
    definitions = {'bar': {'id': 'bar', 'exerciseType': 'WEIGHT', 'equipmentId': 'bar'},
        'unloaded': {'id': 'unloaded', 'exerciseType': exercise_type, 'equipmentId': None,
            'requiredAccessoryEquipmentIds': ['station']}}
    sources = [{'definition_id': ref, 'numWorkSets': 2} for ref in ('bar', 'unloaded', 'bar')]
    evidence = executable_setup_evidence({'exercises': sources}, definitions)
    assert evidence['physicalPrimaryInventorySwitchCount'] == 2
    assert evidence['unknownPrimaryInventoryCount'] == 0
    assert 'station' in evidence['distinctAccessoryIds']
    assert evidence['unknownPhysicalPreparationCount'] > 0
    # A load-tracked definition without its primary implement remains incomplete.
    definitions['unloaded']['exerciseType'] = 'WEIGHT'
    unknown = executable_setup_evidence({'exercises': sources}, definitions)
    assert unknown['physicalPrimaryInventorySwitchCount'] is None
    assert unknown['unknownPrimaryInventoryCount'] == 1


def test_native_inventory_switch_cost_matches_scheduled_audit_and_local_order():
    from workout_generator_pkg import cp_solver
    from workout_generator_pkg.programming_guidelines import execution_interference_profile, execution_order_indices
    requirements = {'objectiveOrder': ['setup_economy'], 'executionRules': []}
    definitions = {name: {'id': name, 'equipmentId': resource, 'exerciseType': 'WEIGHT',
        'muscleGroups': ['FRONT_CHEST']} for name, resource in
        (('a', 'bar'), ('b', 'db'), ('c', 'db'))}
    sources = [{'definition_id': ref, 'numWorkSets': 3,
        'requiresLoadCalibration': True, 'superset': 'ab' if ref in ('a', 'b') else None}
        for ref in definitions]
    variables, constraints, blocks = [], [], []
    def variable(upper=1, lower=0, integer=True, domain_identity=None):
        index = len(variables)
        variables.append({'upper': upper, 'lower': lower, 'integer': integer,
            'domainIdentity': domain_identity, 'objectiveCost': 0})
        return index
    def constraint(label, lower, upper, coefficients, intercept=0):
        constraints.append((label, lower, upper, intercept, coefficients))
    for members in (sources[:2], sources[2:]):
        first, option = variable(), variable(lower=1)
        profiles = [setup_resource_profile(definitions[item['definition_id']], item) for item in members]
        blocks.append({'first': first, 'options': [option],
            'optionValues': {option: {'count': 3, 'setupProfiles': profiles}},
            'recipe': {'roles': set(), 'orderPriority': 0, 'interferencePerRound':
                execution_interference_profile([definitions[item['definition_id']] for item in members],
                    [3] * len(members), [], requirements)}})
    costs, evidence = joint_planning._add_execution_sequence(
        blocks, requirements, variable, constraint, 0, 2)
    objective = costs['setup_economy_resource_switches']
    status, chosen = cp_solver.solve([{**item, 'objectiveCost': objective.get(i, 0)}
        for i, item in enumerate(variables)], constraints, timeout_seconds=5)
    assert status == 'optimal' and evidence['primaryInventoryComplete']
    order = joint_planning._execution_order(blocks, chosen, requirements)
    assert order == [0, 1]
    audit = executable_setup_evidence({'exercises': sources}, definitions)
    assert sum(chosen[i] * cost for i, cost in objective.items()) == 2 * audit['physicalPrimaryInventorySwitchCount'] == 10
    # Starting at the DB straight block adds a DB-to-bar switch before the superset.
    profiles = [next(iter(block['optionValues'].values()))['setupProfiles'] for block in blocks]
    local = execution_order_indices([set(), set()], [(0, 1), (0, 0)], requirements,
        setup_profiles=profiles, setup_rounds=[3, 3])
    assert local == [0, 1]
