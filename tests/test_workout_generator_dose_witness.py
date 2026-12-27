import pytest

from test_workout_generator_joint_prescriptions import prescription_case
from workout_generator_pkg import joint_planning as joint


@pytest.mark.parametrize('total, shared', [(5, 2), (6, 3)])
def test_shared_credit_breaks_ties_only_after_approved_balance(total, shared):
    equipment, requirements, sessions = prescription_case()
    sessions = sessions[:2]
    definitions = equipment['exerciseDefinitions']
    definitions.append(dict(definitions[0], id='shared', name='Shared',
                            muscleGroups=['FRONT_CHEST', 'BACK_UPPER_BACK']))
    for day in sessions:
        day['exercises'][0]['numWorkSets'] = 3
        day['exercises'].append(dict(day['exercises'][0], definition_id='LIBRARY_1'))
    requirements.update(sessionsPerWeek=2,
        objectiveOrder=['workload_economy', 'session_set_balance', 'session_exercise_balance'],
        executionRules=[dict(kind='workSets', coverageKey=None, minimumSets=2, maximumSets=4)])
    requirements['auditTargets'] = dict(weeklyEffectiveSets=dict(
        chest=dict(minimum=total, maximum=total), back=dict(minimum=2, maximum=4)),
        perSessionEffectiveSets={})
    result = joint.solve_prescribed_week(sessions, requirements, equipment,
        semantic_selection=dict(mode='selected_menu', definitionIds=['press', 'shared']))
    assert result['feasible'] and not result['audit']['errors']
    assert result['doseWitness']['sharedPrimarySets'] == shared
    assert result['audit']['weeklyVolume']['back']['direct'] == shared
    assert result['audit']['weeklyVolume']['chest']['direct'] == total
    assert sorted(day['workingSets'] for day in result['audit']['workouts']) == [total // 2, 3]
    assert all(len(day['exercises']) == 1 for day in result['sessions'])


def test_direct_placement_spreads_arms_without_counting_secondary_work_as_direct():
    from workout_generator_pkg.cp_solver import solve

    # Two presses and two isolations. The initial solution puts both presses
    # together and both isolations together. Each press also involves triceps.
    definitions = {
        'p': dict(id='p', muscleGroups=['FRONT_CHEST'], secondaryMuscleGroups=['BACK_TRICEPS'],
                  exerciseCategory='HEAVY_COMPOUND'),
        'b': dict(id='b', muscleGroups=['FRONT_BICEPS'], exerciseCategory='ISOLATION'),
        't': dict(id='t', muscleGroups=['BACK_TRICEPS'], exerciseCategory='ISOLATION')}
    targets = {m: {'minimum': 2} for m in ['chest', 'biceps', 'triceps']}
    sessions = [{'timesCompletedInAWeek': 1}] * 2
    options = [(i, i // 4, None, {'items': [{'definition_id': ref}], 'count': 2})
               for i, ref in enumerate('ppbtppbt')]
    variables = [dict(lower=0, upper=1) for _ in options]
    rows = [(('day', day), 2, 2, 0, {i: 1 for i, d, _, _ in options if day == d})
            for day in range(2)]

    def search(model, constraints, *, diagnostics, incumbent, stage_limit):
        return solve(model, constraints, diagnostics=diagnostics, incumbent=incumbent,
                     timeout_seconds=stage_limit)

    seed = [1, 1, 0, 0, 0, 0, 1, 1]
    result, info = joint._spread_direct_work(seed, variables, rows, options, sessions,
                                            definitions, targets, search, 5)
    assert info['changed'] and info['directMuscleDays'] == 4
    assert info['peakDirectIsolationSets'] == 2
    assert sum(result[:2]) == sum(result[4:6]) == 1
    assert result[2] + result[6] == result[3] + result[7] == 1
    assert len(result) == len(seed) and len(rows) == 2
    retained, info = joint._spread_direct_work(seed, variables, rows, options, sessions,
        definitions, targets, lambda *args, **kwargs: ('unproven', None), 0)
    assert retained == seed and not info['changed']


@pytest.mark.parametrize('seed', [[1, 1, 0, 0, 0, 0, 1, 1], [1, 0, 1, 0, 0, 1, 0, 1]])
def test_placement_balances_main_patterns_then_avoids_same_day_support_overlap(seed):
    from workout_generator_pkg.cp_solver import solve

    def definition(name, category, primary, pattern, secondary=()):
        return dict(id=name, exerciseCategory=category, muscleGroups=[primary],
                    secondaryMuscleGroups=list(secondary), planningProfile={
                        'review': 'independent_pass', 'inferred': {'patterns': [pattern]}})

    definitions = {
        'p': definition('p', 'HEAVY_COMPOUND', 'FRONT_CHEST', 'horizontal_press', ['BACK_TRICEPS']),
        'r': definition('r', 'MODERATE_COMPOUND', 'BACK_UPPER_BACK', 'row', ['FRONT_BICEPS']),
        't': definition('t', 'ISOLATION', 'BACK_TRICEPS', 'extension'),
        'b': definition('b', 'ISOLATION', 'FRONT_BICEPS', 'flexion')}
    targets = {m: {'minimum': 2} for m in ['chest', 'back', 'biceps', 'triceps']}
    sessions = [{'timesCompletedInAWeek': 1}] * 2
    options = [(i, i // 4, None, {'items': [{'definition_id': ref}], 'count': 2})
               for i, ref in enumerate('prtbprtb')]
    variables = [dict(lower=0, upper=1) for _ in options]
    rows = [(('day', day), 2, 2, 0, {i: 1 for i, d, _, _ in options if day == d})
            for day in range(2)]

    def search(model, constraints, *, diagnostics, incumbent, stage_limit):
        return solve(model, constraints, diagnostics=diagnostics, incumbent=incumbent,
                     timeout_seconds=stage_limit)

    result, info = joint._spread_direct_work(seed, variables, rows, options, sessions,
                                            definitions, targets, search, 5)
    assert info['changed'] and info['mainMovementDays'] == 2
    assert info['supportingSetsOnIsolationDays'] == 0
    assert result[:4] in ([1, 0, 0, 1], [0, 1, 1, 0])
    assert result[4:] == [1 - value for value in result[:4]]


@pytest.mark.parametrize('shared_support', [False, True])
def test_session_placement_avoids_repeated_support_before_grouping_equipment(shared_support):
    from workout_generator_pkg.cp_solver import solve

    definitions = {}
    for i, tag in enumerate(['FRONT_CHEST', 'BACK_UPPER_BACK', 'FRONT_QUADRICEPS', 'BACK_GLUTEAL']):
        definitions[i] = dict(id=str(i), exerciseCategory='MODERATE_COMPOUND',
            equipmentId='station' if i < 2 else 'dumbbell', muscleGroups=[tag],
            secondaryMuscleGroups=['FRONT_BICEPS'] if shared_support and i < 2 else [])
    targets = {m: {'minimum': 2} for m in ['chest', 'back', 'quads', 'glutes']}
    options = [(i, i // 4, None, {'items': [{'definition_id': i % 4}], 'count': 2}) for i in range(8)]
    rows = [(('day', day), 2, 2, 0, {i: 1 for i, d, _, _ in options if day == d})
            for day in range(2)]
    seed = [1, 1, 0, 0, 0, 0, 1, 1] if shared_support else [1, 0, 1, 0, 0, 1, 0, 1]

    def search(model, constraints, *, diagnostics, incumbent, stage_limit):
        return solve(model, constraints, diagnostics=diagnostics, incumbent=incumbent,
                     timeout_seconds=stage_limit)

    result, info = joint._spread_direct_work(seed, [dict(lower=0, upper=1) for _ in options],
        rows, options, [{'timesCompletedInAWeek': 1}] * 2, definitions, targets, search, 5)
    assert info['changed'] and info['repeatedMuscleInvolvements'] == 0
    assert info['distinctDeclaredSetupsAcrossSessions'] == (4 if shared_support else 2)
    assert result[4:] == [1 - value for value in result[:4]]


@pytest.mark.parametrize('compare, matching, expected', [(False, True, 1), (True, False, 1), (True, True, 2)])
def test_main_dose_exchange_preserves_fixed_counts_and_requested_support(compare, matching, expected):
    from workout_generator_pkg.cp_solver import solve

    definitions = {ref: dict(id=ref, exerciseCategory='MODERATE_COMPOUND',
        muscleGroups=['BACK_UPPER_BACK'], secondaryMuscleGroups=['FRONT_BICEPS'],
        planningProfile={'review': 'independent_pass', 'inferred': {'patterns': [pattern]}})
        for ref, pattern in [('a', 'row'), ('b', 'vertical_pull')]}
    if not matching:
        definitions['b']['secondaryMuscleGroups'] = []
    # Both members remain required. Only a 2+4 split has a second-day recipe.
    options = [(i, day, None, {'items': [{'definition_id': ref}], 'count': count})
               for i, (day, ref, count) in enumerate([(0, 'a', 3), (0, 'b', 3), (0, 'a', 2), (1, 'b', 4)])]
    rows = [('a', 1, 1, 0, {0: 1, 2: 1}), ('b', 1, 1, 0, {1: 1, 3: 1})]

    def search(model, constraints, *, diagnostics, incumbent, stage_limit):
        return solve(model, constraints, diagnostics=diagnostics, incumbent=incumbent,
                     timeout_seconds=stage_limit)

    result, info = joint._spread_direct_work([1, 1, 0, 0], [dict(lower=0, upper=1) for _ in options],
        rows, options, [{'timesCompletedInAWeek': 1}] * 2, definitions,
        {'back': {'minimum': 6}, 'biceps': {'minimum': 0}}, search, 5,
        compare_equivalent_doses=compare)
    assert info['mainMovementDays'] == expected
    assert result == ([0, 0, 1, 1] if expected == 2 else [1, 1, 0, 0])


@pytest.mark.parametrize('review,separate', [('independent_pass', True), ('pending', False)])
def test_heavy_bracing_uses_reviewed_compound_hints_only_for_placement(review, separate):
    from workout_generator_pkg.cp_solver import solve
    from workout_generator_pkg.muscle_roles import muscle_credits_per_set

    definitions = {i: dict(id=str(i), exerciseCategory='MODERATE_COMPOUND', muscleGroups=[tag])
        for i, tag in enumerate(['FRONT_CHEST', 'BACK_UPPER_BACK', 'FRONT_QUADRICEPS', 'BACK_GLUTEAL'])}
    definitions[0].update(exerciseCategory='HEAVY_COMPOUND', secondaryMuscleGroups=['BACK_LOWER_BACK'])
    definitions[1]['planningProfile'] = dict(review=review, inferred=dict(stabilizers=['lowerBack']))
    targets = {m: {'minimum': 2} for m in ['chest', 'back', 'quads', 'glutes']}
    options = [(i, i // 4, None, {'items': [{'definition_id': i % 4}], 'count': 2}) for i in range(8)]
    rows = [(('day', day), 2, 2, 0, {i: 1 for i, d, _, _ in options if day == d})
            for day in range(2)]
    seed = [1, 1, 0, 0, 0, 0, 1, 1]

    def search(model, constraints, *, diagnostics, incumbent, stage_limit):
        return solve(model, constraints, diagnostics=diagnostics, incumbent=incumbent,
                     timeout_seconds=stage_limit)

    result, info = joint._spread_direct_work(seed, [dict(lower=0, upper=1) for _ in options],
        rows, options, [{'timesCompletedInAWeek': 1}] * 2, definitions, targets, search, 5)
    assert 'lowerBack' not in muscle_credits_per_set(definitions[1])
    assert info['peakLowerBackCompoundSetsOnHeavyBracingDay'] == 2
    assert (result[0] != result[1]) == separate
    assert result[4:] == [1 - value for value in result[:4]]


def test_regional_days_break_placement_tie_without_adding_parent_sets():
    from workout_generator_pkg.cp_solver import solve

    definitions = {r: dict(id=r, muscleGroups=['FRONT_DELTOIDS'], exerciseCategory='ISOLATION',
        anatomy=dict(primarySubregions=[region], secondarySubregions=[],
                     source='https://example.org/review', basis='Reviewed role fixture'))
        for r, region in [('a', 'deltoid_lateral'), ('b', 'deltoid_posterior')]}
    options = [(i, i // 4, None, dict(items=[dict(definition_id=r)], count=2))
               for i, r in enumerate('aabbaabb')]
    rows = [(('day', day), 2, 2, 0, {i: 1 for i, d, _, _ in options if day == d})
            for day in range(2)]

    def search(model, constraints, *, diagnostics, incumbent, stage_limit):
        return solve(model, constraints, diagnostics=diagnostics, incumbent=incumbent,
                     timeout_seconds=stage_limit)

    result, info = joint._spread_direct_work([1, 1, 0, 0, 0, 0, 1, 1],
        [dict(lower=0, upper=1) for _ in options], rows, options,
        [dict(timesCompletedInAWeek=1)] * 2, definitions, {'shoulders': {'minimum': 8}}, search, 5)
    assert info['changed'] and info['directRegionDays'] == 4 and info['directMuscleDays'] == 2
    assert [sum(result[i:i+2]) for i in range(0, 8, 2)] == [1, 1, 1, 1]
