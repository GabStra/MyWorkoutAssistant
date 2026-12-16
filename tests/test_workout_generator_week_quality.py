"""Quality search must respect admission, configuration identity and approval."""
import copy
import json

from workout_generator_pkg import session_drafting as drafting
from workout_generator_pkg.week_quality import progression_evidence, _variants
from test_workout_generator_weekly_shortlist import shortlist_case


def test_runway_uses_matching_sessions_and_latest_load_not_personal_record():
    item = {'minReps': 6, 'maxReps': 10}
    performances = [{'date': date, 'record': {'loadKg': 24, 'actualReps': reps}}
                    for date, reps in [('2026-03-04', 9), ('2026-03-02', 7)]]
    source = {'sourceMovementRelation': 'same_definition', 'matchingConfigurationPerformances': performances}
    row = {'daysSinceLatestSession': 2, 'candidateConfigurationHistory': {'sources': [source]},
           'loadHeadroom': {'latestSessionHeaviestLoadKg': 24, 'nextHigherSelectableLoadKg': 24.25,
                            'highestObservedComparableLoad': {'loadKg': 25}, 'maximumSelectableLoadKg': 25}}
    near = progression_evidence(row, item)
    assert near['nextIncrementKg'] == 0.25 and near['sameLoadRepChange'] == 2
    row['loadHeadroom']['maximumSelectableLoadKg'] = 40
    assert progression_evidence(row, item)['cost'] < near['cost']
    source['sourceMovementRelation'] = 'related'
    assert progression_evidence(row, item)['sameLoadRepChange'] is None


def test_limit_probes_change_one_numeric_rule_without_mutating_sources():
    policy = {'executionRules': [{'kind': 'sessionStructure', 'maximumExercises': 6},
                                {'kind': 'workSets', 'maximumSets': 3, 'minimumSets': 2}],
              'exerciseRestrictions': {'excludeNameTerms': ['example']}}
    menus = [{'submittedDraft': {'workouts': [{'exercises': [
        {'allocationBounds': {'minimum': 2, 'maximum': 3}}]}]}, 'audit': {}}]
    original = copy.deepcopy((policy, menus))
    probes = list(_variants(policy, menus))
    assert len(probes) == 2
    for change, revised, _ in probes:
        assert change['after'] == change['before'] + 1
        assert revised['exerciseRestrictions'] == policy['exerciseRestrictions']
        assert sum(a != b for a, b in zip(revised['executionRules'], policy['executionRules'])) == 1
    assert (policy, menus) == original


def test_automatic_catalog_branch_keeps_primary_and_excludes_blocked_options(monkeypatch):
    equipment, messages, _ = shortlist_case()
    original = equipment['exerciseDefinitions'][0]
    original['trainingMuscles'] = {'primary': ['chest'], 'secondary': []}
    equipment['exerciseDefinitions'].extend(dict(original, id=original['id'] + suffix, name=suffix)
                                            for suffix in ('-blocked', '-eligible'))
    for message in messages:
        if message.get('role') == 'tool':
            data = json.loads(message['content'])
            if 'requirements' in data:
                data['requirements'].update(preferenceResolution='explicit_tradeoffs',
                    objectiveOrder=['goal_tier_0', 'workload_economy'])
                from test_workout_generator_planning_tools import capability_requirement_messages
                messages = capability_requirement_messages(data, equipment)
                break
    monkeypatch.setattr(drafting, 'preparation_selection_options', lambda *args:
        {'admissibleDefinitionIds': ['LIBRARY_0', 'LIBRARY_2']})
    monkeypatch.setattr(drafting, '_prepare_week', lambda args, *a, **k: dict(args, preparationId='probe'))
    result = drafting.prepare_workout_sessions({'selectionMode': 'selected_menu',
        'definition_ids': ['LIBRARY_0']}, messages, equipment)
    assert result['semanticSelection']['definitionIds'] == [original['id']]
    assert result['alternativePreparation']['semanticSelection']['definitionIds'] == [original['id'] + '-eligible']


def test_daily_budget_counts_both_sides_and_rejects_moving_work_to_a_short_day():
    from workout_generator_pkg.session_budget import day_budget, within_budget
    item = dict(minReps=6, maxReps=10, numWorkSets=3, restBetweenSetsSeconds=90,
                restAfterExerciseSeconds=0, generateWarmUpSets=True, intraSetRestInSeconds=30)
    days = [dict(trainingDays=[0], exercises=[item]),
            dict(trainingDays=[2], exercises=[dict(item, numWorkSets=2)])]
    assert day_budget(days[0]) == (3, 270, 3, 1, 36, 60)
    assert within_budget(days, days)
    changed = copy.deepcopy(days)
    changed[0]['exercises'], changed[1]['exercises'] = changed[1]['exercises'], changed[0]['exercises']
    assert not within_budget(days, changed)
    for field in ('minReps', 'maxReps', 'restBetweenSetsSeconds', 'intraSetRestInSeconds'):
        changed = copy.deepcopy(days)
        changed[0]['exercises'][0][field] += 1
        assert not within_budget(days, changed)


def test_distribution_detects_concentration_without_exercise_name_rules():
    from workout_generator_pkg.session_budget import exposure_flags
    policy = {'objectiveTiers': [[{'metric': 'coverage:priority', 'target': -4}]]}
    definitions = {key: {'exerciseCategory': 'ISOLATION'} for key in ('a', 'b', 'c')}
    def exercise(ref, count, roles=()):
        return dict(definition_id=ref, numWorkSets=count, satisfiesCoverage=roles, generateWarmUpSets=False)
    first = exercise('a', 4)
    days = [{'exercises': [first, exercise('b', 4, ['priority'])]}, {'exercises': [first]}]
    flags = exposure_flags(days, policy, {}, definitions)
    assert flags['repeatedOpeners'] == 1
    assert flags['repeatedHighDose'] == ['a']
    assert flags['singleDayTargets'] == ['priority']
    days = [{'exercises': [exercise('a', 3), exercise('b', 2, ['priority'])]},
            {'exercises': [exercise('c', 3), exercise('a', 3), exercise('b', 2, ['priority'])]}]
    flags = exposure_flags(days, policy, {}, definitions)
    assert not any(flags[k] for k in ('repeatedOpeners', 'repeatedHighDose', 'singleDayTargets'))


def test_direction_probe_keeps_row_and_qualifies_complement_separately(monkeypatch):
    from workout_generator_pkg import week_quality as quality
    from workout_generator_pkg import programming_policy
    definitions = {
        ref: dict(id=ref, exerciseType='WEIGHT', exerciseCategory='MODERATE_COMPOUND',
                  trainingMuscles={'primary': muscles})
        for ref, muscles in [('row', ['back', 'traps']), ('general', ['back', 'chest']),
                             ('blocked', ['back', 'chest']), ('duplicate', ['back', 'traps'])]}
    monkeypatch.setattr(quality, 'library_definitions_by_reference', lambda _: definitions)
    monkeypatch.setattr(programming_policy, 'resolve_exercise_choices', lambda *_: {'required': {'row'}})
    rule = dict(kind='coverageBalance', scope='weekly', relationship='balanced',
                first='vertical_pull', second='horizontal_pull')
    policy = dict(sessionsPerWeek=1, executionRules=[rule, dict(rule, second='vertical_push'),
                  dict(kind='sessionStructure', maximumExercises=2)],
                  auditTargets={'weeklyEffectiveSets': {k: {'preferredMinimum': 4} for k in ('back', 'chest')}})
    assert list(quality.directional_pairs(policy)) == [('horizontal_pull', 'vertical_pull')]
    eligible = ['row', 'general', 'duplicate']
    assert quality.alternative_menu(['row'], eligible, {}, policy, None) == ['row', 'general']
    policy['executionRules'][-1]['maximumExercises'] = 1
    assert quality.alternative_menu(['row'], eligible, {}, policy, None) is None


def test_policy_order_changes_preference_without_inventing_muscle_or_balance_goals():
    from workout_generator_pkg.week_resilience import preference_prefix
    policy = dict(objectiveTiers=[[dict(metric='weekly_volume:calves', target=0, scale=6)]],
                  objectiveOrder=['goal_tier_0', 'workload_economy'])
    def score(sets, missing):
        return preference_prefix(policy, {'weeklyWorkingSets': sets}, {'muscleGaps': {'calves': missing}})
    assert score(12, 0) < score(10, 1)
    policy['objectiveOrder'].reverse()
    assert score(10, 1) < score(12, 0)
    policy['objectiveOrder'].insert(0, 'exercise_preference')
    assert score(10, 1) == score(12, 0) == []


def test_stress_scenario_is_target_relative_and_does_not_change_native_credit():
    from workout_generator_pkg.week_resilience import conservative_units
    credits = {'a': 1, 'b': 1, 'c': .5, 'region': 1}
    assert conservative_units(credits, {'a', 'c'}) == {'a': 2}
    assert conservative_units(credits, {'a', 'b', 'c'}) == {'a': 1, 'b': 1}
    assert credits == {'a': 1, 'b': 1, 'c': .5, 'region': 1}


def test_overlapping_support_is_not_the_same_as_total_volume(monkeypatch):
    from workout_generator_pkg import week_quality
    from workout_generator_pkg.week_resilience import support_overlap
    monkeypatch.setattr(week_quality, 'demands', lambda definition: definition['support'])
    day = {'exercises': [dict(definition_id='x', numWorkSets=5), dict(definition_id='y', numWorkSets=2)]}
    definitions = {'x': {'support': {'grip'}}, 'y': {'support': {'grip', 'trunk'}}}
    assert support_overlap(day, definitions) == 2
    definitions['y']['support'] = {'trunk'}
    assert support_overlap(day, definitions) == 0


def test_reviewed_substitution_preserves_movement_and_required_identity():
    from workout_generator_pkg.profile_selection import alternatives

    def definition(name, pattern, support):
        return dict(id=name, equipmentId='bar', exerciseType='WEIGHT', exerciseCategory='COMPOUND',
                    trainingMuscles={'primary': ['back']},
                    planningProfile=dict(review='independent_pass', inferred=dict(
                        patterns=[pattern], laterality='bilateral', support=support,
                        demands=['grip'], progression=['load', 'reps'])))

    definitions = {'a': definition('source', 'row', 'unsupported'),
                   'b': definition('different', 'vertical_pull', 'machine'),
                   'c': definition('substitute', 'row', 'bench')}
    assert alternatives(['a'], definitions, definitions, {}, set(), []) == {'a': 'c'}
    assert not alternatives(['a'], definitions, definitions, {}, {'source'}, [])
    assert not alternatives(['a'], ['a', 'b'], definitions, {}, set(), [])
    source = {'reference': 'a', 'loadHeadroom': {'latestSessionHeaviestLoadKg': 40,
              'maximumSelectableLoadKg': 90, 'nextHigherSelectableLoadKg': 41},
              'candidateConfigurationHistory': {'sources': [{'sourceMovementRelation': 'same_definition',
              'matchingConfigurationPerformances': [{'date': '2026-03-04',
              'record': {'loadKg': 40, 'actualReps': 8}}]}]}}
    assert not alternatives(['a'], definitions, definitions, {}, set(), [source])
    definitions['a']['reviewedExecution'] = {'setupConfiguration': [
        dict(resourceId='bar', state={'preparationSupport': 'rack'},
             source='https://example.org/rack', basis='Starts in rack.')]}
    assert not alternatives(['a'], definitions, definitions, {}, set(), [])
    del definitions['a']['reviewedExecution']
    definitions['c']['planningProfile']['review'] = 'pending'
    assert not alternatives(['a'], definitions, definitions, {}, set(), [])


def test_progression_substitution_requires_evidence_for_matching_variant():
    from workout_generator_pkg.profile_selection import alternatives

    profile = dict(review='independent_pass', inferred=dict(family='curl', laterality='bilateral',
                   patterns=['isolation'], progression=['load', 'reps']))
    definitions = {k: dict(id=k, equipmentId='bar', planningProfile=profile, exerciseType='WEIGHT',
                           exerciseCategory='ISOLATION', trainingMuscles={'primary': ['biceps']})
                   for k in ('a', 'b')}
    source = {'sourceMovementRelation': 'related', 'matchingConfigurationPerformances': [
        {'date': '2026-03-04', 'record': {'loadKg': 12, 'actualReps': 9}}]}
    evidence = [{'reference': 'b', 'candidateConfigurationHistory': {'sources': [source]},
                 'loadHeadroom': {'latestSessionHeaviestLoadKg': 12, 'nextHigherSelectableLoadKg': 13,
                                  'maximumSelectableLoadKg': 24}}]
    assert not alternatives(['a'], definitions, definitions, {}, set(), evidence)
    source['sourceMovementRelation'] = 'same_definition'
    assert alternatives(['a'], definitions, definitions, {}, set(), evidence) == {'a': 'b'}


def test_related_ceiling_compares_per_hand_without_claiming_comparable_history():
    from workout_generator_pkg.progression_runway import annotate_ceiling_risks, exceeds_related_ceiling
    from workout_generator_pkg.profile_selection import compatible

    def definition(primary, side, category='MODERATE_COMPOUND'):
        return dict(exerciseType='WEIGHT', exerciseCategory=category, trainingMuscles={'primary': primary},
                    planningProfile=dict(review='independent_pass', inferred=dict(patterns=['row'], laterality=side)))

    def context(kind):
        return dict(exerciseType='WEIGHT', equipment={'type': kind}, loadMeaning='app_total_external_load')

    definitions = {'one': definition(['back'], 'unilateral'),
                   'two': definition(['back', 'traps'], 'bilateral'),
                   'bar': definition(['back'], 'bilateral', 'HEAVY_COMPOUND')}
    assert compatible(definitions['two'], definitions['bar'])
    assert not compatible(definitions['two'], definitions['one'])
    single = dict(reference='one', candidateContext=context('DUMBBELL'),
                  loadHeadroom=dict(latestSessionHeaviestLoadKg=24, maximumSelectableLoadKg=25),
                  candidateConfigurationHistory={'sources': [dict(sourceMovementRelation='same_definition',
                      matchingConfigurationPerformances=[dict(date='2026-07-14', record=dict(loadKg=24, actualReps=9))])]})
    pair = dict(reference='two', candidateContext=context('DUMBBELLS'),
                loadHeadroom=dict(maximumSelectableLoadKg=50))
    annotate_ceiling_risks([pair], definitions, [single])
    profile = progression_evidence(pair, {})
    assert profile['relatedCeilingRisk']['candidateMaximumKgPerImplement'] == 25
    assert profile['runway'] == 'unknown' and profile['latestKg'] is None
    assert not profile['relatedCeilingRisk']['loadTransferSupported']
    pair['loadHeadroom']['latestSessionHeaviestLoadKg'] = 48
    assert not exceeds_related_ceiling(pair, single)
    pair['loadHeadroom']['latestSessionHeaviestLoadKg'] = 52
    assert exceeds_related_ceiling(pair, single)
    for adjustment in (dict(totalSessions=1), dict(loadHeadroom=dict(maximumSelectableLoadKg=70))):
        target = dict(pair, **adjustment)
        del target['relatedCeilingRisk']
        annotate_ceiling_risks([target], definitions, [single])
        assert 'relatedCeilingRisk' not in target


def test_transition_budget_never_borrows_work_set_recovery_or_violates_floor():
    from workout_generator_pkg.session_budget import fit_transitions
    item = dict(definition_id='x', numWorkSets=3, restBetweenSetsSeconds=90, restAfterExerciseSeconds=150)
    before = dict(exercises=[item, dict(item, restAfterExerciseSeconds=0)])
    policy = dict(executionRules=[dict(kind='rest', context='exerciseTransition',
                                       minimumSeconds=90, maximumSeconds=150)])
    after = copy.deepcopy(before)
    first = after['exercises'][0]
    first['restBetweenSetsSeconds'] = 121
    assert not fit_transitions(before, after, policy, {})
    assert first['restAfterExerciseSeconds'] == 150
    first['restBetweenSetsSeconds'] = 120
    assert fit_transitions(before, after, policy, {})
    assert first['restAfterExerciseSeconds'] == 90 and first['restBetweenSetsSeconds'] == 120


def test_heavy_balance_moves_work_without_dropping_an_exercise_or_visits():
    from ortools.sat.python import cp_model
    from workout_generator_pkg.weekly_frontier import _heavy_placement, _solve_goals

    model = cp_model.CpModel()
    definitions = {key: {'exerciseCategory': category} for key, category in (
        ('a', 'HEAVY_COMPOUND'), ('b', 'HEAVY_COMPOUND'), ('c', 'ISOLATION'), ('d', 'ISOLATION'))}
    days = [dict(exercises=[dict(definition_id=r, numWorkSets=3) for r in refs])
            for refs in (['a', 'b', 'd'], ['a', 'c', 'd'])]
    counts, visits = {}, {}
    for i in range(2):
        for r in definitions:
            n = counts[i, r] = model.new_int_var(0, 4, '')
            used = visits[i, r] = model.new_bool_var('')
            model.add(n >= 2 * used)
            model.add(n <= 4 * used)
        model.add(sum(counts[i, r] for r in definitions) <= 9)
    weekly = {r: counts[0, r] + counts[1, r] for r in definitions}
    goals = _heavy_placement(model, days, counts, visits, weekly, definitions)
    solution = _solve_goals(cp_model, model, goals)
    assert solution is not None
    assert sorted(sum(solution.value(counts[i, r]) for r in ('a', 'b')) for i in range(2)) == [4, 5]
    for r in definitions:
        frequency = sum(any(x['definition_id'] == r for x in d['exercises']) for d in days)
        assert solution.value(weekly[r]) == 3 * frequency
        assert sum(solution.value(visits[i, r]) for i in range(2)) == frequency


def test_accessory_contrast_protects_history_and_fixed_workouts():
    from workout_generator_pkg.week_quality import _accessory_contrast

    definitions = {k: dict(exerciseCategory='HEAVY_COMPOUND' if k == 'heavy' else 'ISOLATION')
                   for k in ('heavy', 'known', 'paired', 'explicit')}
    items = [dict(definition_id=k, allocationBounds={'minimum': 2, 'maximum': 4},
                  minReps=10, maxReps=14) for k in definitions]
    items[2]['intraSetRestInSeconds'] = 30
    items[3]['workSetTemplate'] = {'reps': 12}
    selection = {'mode': 'selected_menu', 'fixedWorkouts': []}
    source = dict(semanticSelection=selection, submittedDraft=dict(workouts=[dict(exercises=items)]))
    history = [dict(reference=k, totalSessions=int(k == 'known')) for k in definitions]
    alternate = _accessory_contrast(source, definitions, history)
    assert [(x['minReps'], x['maxReps']) for x in alternate['workouts'][0]['exercises']] == [
        (10, 14), (10, 14), (9, 13), (10, 14)]
    assert items[2]['minReps'] == 10
    selection['fixedWorkouts'] = source['submittedDraft']['workouts']
    assert _accessory_contrast(source, definitions, history) is None
