from workout_generator_pkg import joint_planning as joint
from workout_generator_pkg.cp_solver import solve
from workout_generator_pkg.menu_scheduling import _order


def test_daily_peak_breaks_weekly_support_tie_with_identical_movement_doses():
    definitions = {
        'p': dict(id='p', exerciseCategory='MODERATE_COMPOUND', muscleGroups=['FRONT_CHEST'],
                  secondaryMuscleGroups=['BACK_TRICEPS']),
        't': dict(id='t', exerciseCategory='ISOLATION', muscleGroups=['BACK_TRICEPS'])}
    options = [(i, day, None, dict(items=[{'definition_id': ref}], count=count))
               for i, (day, ref, count) in enumerate([(0, 'p', 4), (0, 'p', 3), (0, 't', 2),
                                                       (1, 'p', 2), (1, 'p', 3), (1, 't', 2)])]
    rows = [(('slot', i), 1, 1, 0, dict.fromkeys(group, 1))
            for i, group in enumerate([[0, 1], [2], [3, 4], [5]])]
    seed = [1, 0, 1, 1, 0, 1]
    result, info = joint._spread_direct_work(seed, [dict(lower=0, upper=1) for _ in options], rows, options,
        [{'timesCompletedInAWeek': 1}] * 2, definitions, {'chest': {'minimum': 6}, 'triceps': {'minimum': 4}},
        lambda model, constraints, **kw: solve(model, constraints, timeout_seconds=3), 3)

    # No seed is admissible when the comparison requires an impossible support cap.
    _, rejected = joint._spread_direct_work(seed, [dict(lower=0, upper=1) for _ in options], rows, options,
        [{'timesCompletedInAWeek': 1}] * 2, definitions, {'chest': {'minimum': 6}, 'triceps': {'minimum': 4}},
        lambda model, constraints, **kw: solve(model, constraints, timeout_seconds=3), 3,
        comparison=dict(mainMovementDays=2, directMuscleDays=4, peakIsolationSets=2,
                        peakSupportingSetsOnIsolationDay=1, supportingSetsOnIsolationDays=6,
                        repeatedMuscleInvolvements=10, sharedAccessoryChangeDays=0))
    assert rejected is None
    assert result == [0, 1, 1, 0, 1, 1]
    assert info['peakSupportingSetsOnIsolationDay'] == 3
    assert info['supportingSetsOnIsolationDays'] == 6 and info['directMuscleDays'] == 4


def test_tied_order_uses_actual_sets_to_separate_overlapping_compounds_without_losing_work():
    definitions = {key: dict(id=key, equipmentId=gear, exerciseType='WEIGHT', exerciseCategory=kind,
                            muscleGroups=tags, secondaryMuscleGroups=support)
        for key, gear, kind, tags, support in [
            ('pullover', 'bench', 'MODERATE_COMPOUND', ['FRONT_CHEST', 'BACK_UPPER_BACK'], []),
            ('row', 'bench', 'MODERATE_COMPOUND', ['BACK_UPPER_BACK'], ['FRONT_BICEPS']),
            ('extension', 'cable', 'ISOLATION', ['BACK_TRICEPS'], []),
            ('raise', 'pair', 'ISOLATION', ['FRONT_DELTOIDS'], [])]}
    items = [('pullover', 3), ('row', 2), ('extension', 2), ('raise', 2)]
    ordered = _order(items, definitions, {'objectiveOrder': ['workload_economy']})
    assert sorted(ordered) == sorted(items)
    assert ordered[0] == ('row', 2) and ordered[1] != ('pullover', 3)


def test_setup_alternative_rechecks_eligibility_history_and_exact_muscle_roles():
    import time
    from workout_generator_pkg.menu_scheduling import _compare_setup_variant, _schedule
    from workout_generator_pkg.menu_screening import _probe
    from workout_generator_pkg.muscle_roles import muscle_credits_per_set

    definitions = {key: dict(id=key, equipmentId=equipment, exerciseType='WEIGHT',
                            exerciseCategory='ISOLATION', muscleGroups=[primary])
                   for key, equipment, primary in [('curl', 'dumbbell', 'FRONT_BICEPS'),
                                                   ('extension', 'cable', 'BACK_TRICEPS'),
                                                   ('alternative', 'cable', 'FRONT_BICEPS')]}
    rows = {key: dict(name=key, exerciseType='WEIGHT', exerciseCategory='ISOLATION',
                      creditsPerWorkingSet=muscle_credits_per_set(definition),
                      trainingEvidence={'status': 'no_comparable_records'},
                      planningProfile={'review': 'independent_pass', 'inferredOnly': {
                          'patterns': ['isolation'], 'family': 'flexion' if key != 'extension' else 'extension'}})
            for key, definition in definitions.items()}
    policy = dict(sessionsPerWeek=2, objectiveOrder=['workload_economy', 'session_set_balance'],
                  executionRules=[dict(kind='workSets', coverageKey=None, minimumSets=2, maximumSets=2)],
                  auditTargets={'weeklyEffectiveSets': {m: dict(minimum=4, maximum=4)
                                                          for m in ['biceps', 'triceps']}})
    pool = {r: rows[r] for r in ('curl', 'extension')}
    state = dict(requirements=policy, exerciseCandidates=rows,
                 preparationSelectionOptions={'admissibleDefinitionIds': list(pool)})
    base = _probe(pool, policy, require_members=True)
    _schedule(base, pool, policy, definitions, time.monotonic() + 2)
    menus = [base]

    def compare():
        _compare_setup_variant(menus, state, definitions, time.monotonic() + 2)

    compare()
    assert menus == [base]
    state['preparationSelectionOptions']['admissibleDefinitionIds'].append('alternative')
    alternative = rows['alternative']
    alternative['trainingEvidence']['relatedCeilingRisk'] = True
    compare()
    assert menus == [base]
    alternative['trainingEvidence'].pop('relatedCeilingRisk')
    alternative['creditsPerWorkingSet']['forearms'] = dict(direct=0, indirect=.5)
    compare()
    assert menus == [base]
    alternative['creditsPerWorkingSet'].pop('forearms')
    compare()
    assert menus[1]['setupAlternative'] == dict(replaces='curl', **{'with': 'alternative'}, fewerChanges=2)
    assert menus[1]['directSets'] == base['directSets']
    assert menus[1]['schedule']['setupChanges'] == 0


def test_completed_history_can_justify_one_setup_change_without_moving_work():
    import time
    from workout_generator_pkg.menu_scheduling import _compare_setup_variant, _schedule
    from workout_generator_pkg.menu_screening import _probe
    from workout_generator_pkg.muscle_roles import muscle_credits_per_set

    definitions = {key: dict(id=key, equipmentId='cable' if key == 'known' else 'dumbbell',
                             exerciseType='WEIGHT', exerciseCategory='ISOLATION', muscleGroups=[primary])
                   for key, primary in [('curl', 'FRONT_BICEPS'), ('extension', 'BACK_TRICEPS'),
                                        ('known', 'FRONT_BICEPS')]}
    rows = {key: dict(name=key, exerciseType='WEIGHT', exerciseCategory='ISOLATION',
                      creditsPerWorkingSet=muscle_credits_per_set(definition),
                      trainingEvidence={'status': 'no_comparable_records'},
                      planningProfile=dict(review='independent_pass', inferredOnly=dict(
                          patterns=['isolation'], family='extension' if key == 'extension' else 'flexion')))
            for key, definition in definitions.items()}
    trend = dict(latestEndReason='COMPLETED', topReps=10, context='straightSets', repCountingMode='TOTAL')
    rows['known']['trainingEvidence'] = dict(status='comparable_records', loadHeadroom=dict(
        latestSessionHeaviestLoadKg=10, maximumSelectableLoadKg=25, nextHigherSelectableLoadKg=10.5,
        higherLoadOptionCount=30, progression=trend))
    policy = dict(sessionsPerWeek=1, objectiveOrder=['workload_economy'],
                  executionRules=[dict(kind='workSets', coverageKey=None, minimumSets=2, maximumSets=2)],
                  auditTargets={'weeklyEffectiveSets': {m: dict(minimum=2, maximum=2)
                                                          for m in ['biceps', 'triceps']}})
    pool = {r: rows[r] for r in ('curl', 'extension')}
    state = dict(requirements=policy, exerciseCandidates=rows,
                 preparationSelectionOptions={'admissibleDefinitionIds': list(rows)})
    base = _probe(pool, policy, require_members=True)
    _schedule(base, pool, policy, definitions, time.monotonic() + 2)

    def options():
        menus = [base]
        _compare_setup_variant(menus, state, definitions, time.monotonic() + 2)
        return menus[1:]

    alternative, = options()
    assert alternative['historyAlternative'] == dict(substitutions={'curl': 'known'},
                                                     newlyFamiliarSets=2, setupChangeDelta=1)
    assert alternative['directSets'] == base['directSets']
    assert alternative['schedule']['untestedSets'] == 2
    for key, value in [('latestEndReason', 'FINISHED_EARLY'), ('repCountingMode', 'PER_SIDE'),
                       ('context', 'superset'), ('status', 'within_observed_span')]:
        original = trend.copy()
        trend[key] = value
        assert not options()
        trend.clear()
        trend.update(original)
    policy['objectiveOrder'].append('setup_economy')
    assert not options()


def test_reviewed_grip_hint_balances_actual_sets_without_changing_weekly_dose():
    definition = dict(id='lift', exerciseCategory='MODERATE_COMPOUND', muscleGroups=['FRONT_CHEST'],
                      planningProfile=dict(review='independent_pass', inferred={'demands': ['grip']}))
    options = [(i, day, None, dict(items=[{'definition_id': 'lift'}], count=n))
               for i, (day, n) in enumerate([(0, 4), (0, 3), (1, 2), (1, 3)])]
    rows = [(('slot', day), 1, 1, 0, dict.fromkeys(group, 1))
            for day, group in enumerate([[0, 1], [2, 3]])]
    result, info = joint._spread_direct_work([1, 0, 1, 0], [dict(lower=0, upper=1) for _ in options],
        rows, options, [{'timesCompletedInAWeek': 1}] * 2, {'lift': definition}, {'chest': {'minimum': 6}},
        lambda model, constraints, **kw: solve(model, constraints, timeout_seconds=3), 3)
    assert result == [0, 1, 0, 1]
    assert info['peakGripHintSets'] == 3 and info['directMuscleDays'] == 2


def test_grip_buffer_breaks_order_tie_only_with_reviewed_hints():
    definitions = {key: dict(id=key, equipmentId='station', exerciseType='WEIGHT', exerciseCategory=kind,
                            muscleGroups=[primary], planningProfile=dict(
                                review='independent_pass', inferred={'demands': ['grip'] if key != 'rest' else []}))
                   for key, kind, primary in [('row', 'MODERATE_COMPOUND', 'BACK_UPPER_BACK'),
                                              ('curl', 'ISOLATION', 'FRONT_BICEPS'),
                                              ('rest', 'ISOLATION', 'BACK_TRICEPS')]}
    items = [('row', 2), ('curl', 3), ('rest', 2)]
    policy = {'objectiveOrder': ['workload_economy']}
    assert _order(items, definitions, policy) == [items[0], items[2], items[1]]
    definitions['curl']['planningProfile']['review'] = 'pending'
    assert _order(items, definitions, policy) == items


def test_grip_buffer_can_trade_only_shared_support_and_reuse_primary_equipment():
    from workout_generator_pkg.direct_work import sequence_cost

    def movement(key, equipment, primary, secondary, grip=False, compound=False):
        return dict(id=key, equipmentId=equipment, exerciseType='WEIGHT',
                    exerciseCategory='MODERATE_COMPOUND' if compound else 'ISOLATION',
                    muscleGroups=primary, secondaryMuscleGroups=secondary,
                    planningProfile=dict(review='independent_pass', inferred={'demands': ['grip'] if grip else []}))

    definitions = {
        'pull': movement('pull', 'cable', ['BACK_UPPER_BACK'],
                         ['FRONT_BICEPS', 'BACK_TRAPEZIUS', 'FRONT_DELTOIDS'], True, True),
        'curl': movement('curl', 'single', ['FRONT_BICEPS'], [], True),
        'pullover': movement('pullover', 'single', ['BACK_UPPER_BACK', 'FRONT_CHEST'], [], compound=True),
        'raise': movement('raise', 'pair', ['FRONT_DELTOIDS'], ['BACK_TRAPEZIUS'])}
    definitions['pullover']['requiredAccessoryEquipmentIds'] = ['bench']
    items = [('pull', 2), ('curl', 2), ('pullover', 3), ('raise', 2)]
    policy = {'objectiveOrder': ['workload_economy']}
    ordered = _order(items, definitions, policy)
    assert ordered == [items[0], items[3], items[1], items[2]]
    before, after = (sequence_cost([day], definitions) for day in (items, ordered))
    assert before[:5] == after[:5]
    assert before[-2:] == [2, 4] and after[-2:] == [4, 2]
    # The same numerical trade is inadmissible if the overlap involves a primary muscle.
    definitions['raise'].update(muscleGroups=['FRONT_DELTOIDS', 'BACK_TRAPEZIUS'], secondaryMuscleGroups=[])
    assert _order(items, definitions, policy) == items
