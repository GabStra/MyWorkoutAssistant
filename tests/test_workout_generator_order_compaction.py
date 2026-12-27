import copy

from workout_generator_pkg.joint_planning import _add_selection_order_feasibility, _execution_order
from workout_generator_pkg.programming_guidelines import (
    audit_execution_rules, execution_block_priority,
)
import pytest


def _ordering_model(blocks, rules=()):
    variables = []
    constraints = []

    def variable(upper=1, cost=0, domain_identity=None, lower=0, integer=True):
        index = 1000 + len(variables)
        variables.append({'index': index, 'upper': upper, 'lower': lower,
                          'integer': integer, 'domainIdentity': domain_identity})
        return index

    def constraint(label, lower, upper, coefficients, intercept=0):
        constraints.append((label, lower, upper, intercept, coefficients))

    _add_selection_order_feasibility(blocks,
        {'executionRules': list(rules)}, variable, constraint, 0)
    return variables, constraints


def _accepts(blocks, variables, constraints, order):
    values = {index: int(index in order) for block in blocks for index in block['options']}
    for var in variables:
        identity = var['domainIdentity']
        i = identity['blockIndex']
        if identity['kind'] == 'execution_presence':
            values[var['index']] = int(i in order)
        else:
            assert identity['kind'] == 'execution_rank'
            values[var['index']] = order.index(i) + 1 if i in order else 0
    return all(lower <= intercept + sum(v * values[i] for i, v in coefficients.items()) <= upper
               for _, lower, upper, intercept, coefficients in constraints)


def _blocks(count):
    # Reverse stable identities to distinguish ordering from input position.
    return [{'options': [index],
             'optionValues': {index: {'count': 1, 'items': [{'numWorkSets': 1}], 'setupProfiles': []}},
             'recipe': {'roles': {f'role-{index}'},
                        'definitionRecords': [{'id': f'LIBRARY_{count - index:03d}'}]}}
            for index in range(count)]


def test_compact_selection_only_allocates_ranks_for_real_precedence_edges():
    blocks = _blocks(40)
    assert _ordering_model(blocks) == ([], [])
    selected = {0, 7, 13, 39}
    chosen = [int(i in selected) for i in range(len(blocks))]
    assert _execution_order(blocks, chosen, {}) == [39, 13, 7, 0]
    rules = [dict(kind='order', before=f'role-{i}', after=f'role-{i+1}') for i in range(len(blocks)-1)]
    variables, constraints = _ordering_model(blocks, rules)
    assert len(variables) == 2 * len(blocks)
    assert len(constraints) == 2 * len(blocks) + len(rules)
    assert _accepts(blocks, variables, constraints, list(range(len(blocks))))
    assert not _accepts(blocks, variables, constraints, list(reversed(range(len(blocks)))))


def test_approved_order_readiness_preserves_stable_topological_first_block():
    blocks = _blocks(4)
    blocks[0]['recipe']['roles'] = blocks[3]['recipe']['roles'] = {'after'}
    blocks[2]['recipe']['roles'] = {'before'}
    rules = [dict(kind='order', before='before', after='after')]
    variables, constraints = _ordering_model(blocks, rules)
    order = _execution_order(blocks, [1] * 4, {'executionRules': rules})
    assert order == [2, 3, 1, 0]
    assert _accepts(blocks, variables, constraints, order)
    assert not _accepts(blocks, variables, constraints, [3, 2, 1, 0])


def test_compact_ordering_matches_constructor_for_every_small_selection():
    from itertools import permutations

    blocks = _blocks(4)
    for rules in ([], [dict(kind='order', before='role-0', after='role-2')]):
        variables, constraints = _ordering_model(blocks, rules)
        for mask in range(1, 1 << len(blocks)):
            selected = {index for index in range(len(blocks)) if mask & (1 << index)}
            chosen = [int(index in selected) for index in range(len(blocks))]
            actual = _execution_order(blocks, chosen, {'executionRules': rules})
            # The compact feasibility model enforces hard precedences, not arbitrary
            # tie-breaks. The constructor chooses a stable order among legal paths.
            legal = []
            for order in permutations(selected):
                valid = not rules or not {0, 2} <= selected or order.index(0) < order.index(2)
                assert _accepts(blocks, variables, constraints, order) == valid
                if valid:
                    legal.append(order)
            assert tuple(actual) == max(legal)


def test_compact_ordering_charges_every_setup_independently_of_first_block():
    from test_workout_generator_joint_prescriptions import two_recipe_order_case
    from workout_generator_pkg import joint_planning

    results = []
    for rules in ([], [{'kind': 'order', 'before': 'second', 'after': 'first'}]):
        equipment, requirements, sessions = two_recipe_order_case()
        for day in sessions:
            for item in day['exercises']:
                item.pop('placementNotes', None)
        equipment['accessoryEquipments'] = [{'id': f'ACCESSORY_{i}', 'name': f'Handle {i}'} for i in range(2)]
        for index, definition in enumerate(equipment['exerciseDefinitions']):
            definition['requiredAccessoryEquipmentIds'] = [f'ACCESSORY_{index}']
        requirements['objectiveOrder'] = ['workload_economy', 'setup_economy']
        rules = rules + [dict(kind='straightSets', coverageKey=key) for key in ('first', 'second')]
        requirements['executionRules'] = rules
        result = joint_planning.solve_prescribed_week(sessions, requirements, equipment)
        assert result['feasible'], result
        results.append(result)

    source_order, approved_order = results
    assert [item['definition_id'] for item in source_order['sessions'][0]['exercises']] == [
        'LIBRARY_0', 'LIBRARY_1']
    assert [item['definition_id'] for item in approved_order['sessions'][0]['exercises']] == [
        'LIBRARY_1', 'LIBRARY_0']
    for result in results:
        assert result['audit']['errors'] == []
        assert result['audit']['workouts'][0]['workingSets'] == 10
        assert next(stage for stage in result['objectiveProgress'] if stage['goal'] == 'setup_economy')['value'] == 2


def test_compound_core_and_mixed_supersets_use_primary_library_metadata():
    core = {'exerciseCategory': 'MODERATE_COMPOUND', 'muscleGroups': ['FRONT_ABS']}
    heavy = {'exerciseCategory': 'HEAVY_COMPOUND', 'muscleGroups': ['FRONT_QUADRICEPS'],
             'secondaryMuscleGroups': ['FRONT_ABS']}
    lateral = {'exerciseCategory': 'ISOLATION', 'muscleGroups': ['FRONT_DELTOIDS']}
    moderate = {'exerciseCategory': 'MODERATE_COMPOUND', 'muscleGroups': ['BACK_HAMSTRING']}
    assert execution_block_priority([core]) == 3
    assert execution_block_priority([heavy]) == 0
    assert execution_block_priority([lateral]) == 2
    assert execution_block_priority([moderate]) == 1
    assert execution_block_priority([core, heavy]) == 3
    assert execution_block_priority([{}]) == 0


def test_audit_blocks_bad_phase_order_and_respects_explicit_order():
    exercises = [{'superset': None, 'numWorkSets': 2, 'satisfiesCoverage': ['core']},
                 {'superset': None, 'numWorkSets': 2, 'satisfiesCoverage': ['main']}]
    draft = {'workouts': [{'name': 'Day', 'exercises': exercises}]}
    plan = {'workouts': [{'exerciseIds': ['core', 'main']}], 'exercises': [
        {'id': 'core', 'exerciseCategory': 'MODERATE_COMPOUND', 'muscleGroups': ['FRONT_ABS']},
        {'id': 'main', 'exerciseCategory': 'HEAVY_COMPOUND', 'muscleGroups': ['FRONT_QUADRICEPS']}]}
    report = {'issues': [], 'errors': []}
    audit_execution_rules(draft, {'orderingPreferences': {'phaseOrder': [['HEAVY_COMPOUND'], ['CORE']]}},
                          report, plan)
    assert [error['code'] for error in report['errors']] == ['execution_order']
    assert report['errors'][0]['path'] == '/workouts/0/exercises'
    report = {'issues': [], 'errors': []}
    audit_execution_rules(draft, {'executionRules': [
        {'kind': 'order', 'before': 'core', 'after': 'main'}]}, report, plan)
    assert report['errors'] == []


def test_default_order_preserves_occurrence_lineage_and_passes_final_native_audit():
    from test_workout_generator_joint_prescriptions import two_recipe_order_case
    from workout_generator_pkg import joint_planning

    equipment, requirements, sessions = two_recipe_order_case()
    definitions = sorted(equipment['exerciseDefinitions'], key=lambda item: item['id'])
    definitions[0]['exerciseCategory'] = 'ISOLATION'
    definitions[1]['exerciseCategory'] = 'HEAVY_COMPOUND'
    for item in sessions[0]['exercises']:
        item.pop('placementNotes', None)
    requirements['objectiveOrder'] = ['workload_economy']
    result = joint_planning.solve_prescribed_week(sessions, requirements, equipment)
    assert result['feasible'], result
    assert [item['definition_id'] for item in result['sessions'][0]['exercises']] == ['LIBRARY_1', 'LIBRARY_0']
    assert result['audit']['errors'] == []
    assert result['audit']['workouts'][0]['workingSets'] == 10
    assert result['occurrenceLineage'] == [[[0, 1], [0, 0]]]


@pytest.mark.parametrize('reverse', [False, True])
def test_superset_member_order_preserves_rest_slots_and_exact_source_lineage(reverse):
    from test_workout_generator_joint_prescriptions import two_recipe_order_case
    from workout_generator_pkg import joint_planning

    equipment, requirements, sessions = two_recipe_order_case()
    definitions = sorted(equipment['exerciseDefinitions'], key=lambda item: item['id'])
    definitions[0]['exerciseCategory'] = 'ISOLATION'
    definitions[1]['exerciseCategory'] = 'HEAVY_COMPOUND'
    if reverse:
        sessions[0]['exercises'].reverse()
    for index, item in enumerate(sessions[0]['exercises']):
        item.pop('placementNotes', None)
        item.update(superset='PAIR', restBetweenSetsSeconds=0,
            restAfterSupersetExerciseSeconds=20 if index == 0 else 100,
            restAfterExerciseSeconds=0 if index == 0 else 17)
    original = copy.deepcopy(sessions)
    result = joint_planning.solve_prescribed_week(sessions, requirements, equipment, preserve_source_selection=True)
    assert result['feasible'], result
    items = result['sessions'][0]['exercises']
    # Members within the same approved phase retain source order.
    expected = original[0]['exercises']
    assert [item['definition_id'] for item in items] == [item['definition_id'] for item in expected]
    assert items[0]['superset'] == items[1]['superset'] is not None
    assert [item['restAfterSupersetExerciseSeconds'] for item in items] == [20, 100]
    assert [item['restAfterExerciseSeconds'] for item in items] == [0, 17]
    assert [item['satisfiesCoverage'] for item in items] == [item['satisfiesCoverage'] for item in expected]
    assert result['occurrenceLineage'] == [[[0, 0], [0, 1]]]
    assert result['audit']['errors'] == []
    assert sessions == original
