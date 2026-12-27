import time

from test_workout_generator_menu_screening import selection
from workout_generator_pkg.menu_catalog import _joint_choice
from workout_generator_pkg.menu_screening import summarize_doses


def test_joint_search_can_replace_multiple_members_without_spending_direct_credit_twice():
    state = selection()
    policy = state['requirements']
    weekly = policy['auditTargets']['weeklyEffectiveSets']
    rows = state['exerciseCandidates']
    pool = {r: rows[r] for r in state['preparationSelectionOptions']['admissibleDefinitionIds']}
    # A single shared exercise can satisfy the raw back and chest floors
    # with seven sets but would lose split direct stimulus.
    pool['new_row'] = {**rows['LIBRARY_1'], 'trainingEvidence': {}}
    base = summarize_doses(pool, weekly, {'LIBRARY_0': 7, 'LIBRARY_1': 4})
    for ref in base['definition_ids']:
        pool[ref]['trainingEvidence']['loadSuitabilityConcerns'] = ['ceiling']
    option = _joint_choice(base, pool, policy, time.monotonic() + 3)
    assert option['definition_ids'] == ['LIBRARY_2', 'new_row']
    assert option['workingSets'] == 11
    assert option['catalogSearch']['searchStatus'] == 'optimal'
    assert option['directSets'] == base['directSets']


def test_joint_search_respects_daily_cap_and_returns_no_partial_menu():
    state = selection()
    policy = state['requirements']
    weekly = policy['auditTargets']['weeklyEffectiveSets']
    rows = state['exerciseCandidates']
    pool = {r: rows[r] for r in state['preparationSelectionOptions']['admissibleDefinitionIds']}
    base = summarize_doses(pool, weekly, {'LIBRARY_0': 7, 'LIBRARY_1': 4})
    # Eleven physical sets cannot fit into three occurrences of at most three sets.
    policy['executionRules'].append({'kind': 'sessionStructure', 'maximumExercises': 1})
    assert _joint_choice(base, pool, policy, time.monotonic() + 3) is None


def test_capped_shoulders_can_trade_secondary_work_for_primary_without_losing_progression():
    from workout_generator_pkg.menu_scheduling import _progression_counts

    policy = selection()['requirements']
    weekly = {'chest': {'minimum': 4, 'maximum': 4}, 'shoulders': {'minimum': 4, 'maximum': 4}}
    policy['auditTargets']['weeklyEffectiveSets'] = weekly
    history = {'status': 'comparable_records', 'loadHeadroom': {
        'latestSessionHeaviestLoadKg': 10, 'nextHigherSelectableLoadKg': 11,
        'maximumSelectableLoadKg': 20, 'higherLoadOptionCount': 10}}

    def row(muscle):
        return {'exerciseType': 'WEIGHT', 'name': muscle, 'trainingEvidence': history,
                'reviewedExerciseFamily': {'exerciseFamilyId': muscle},
                'creditsPerWorkingSet': {muscle: {'direct': 1, 'indirect': 0}}}

    pool = {'press': row('chest'), 'fly': row('chest'), 'raise': row('shoulders')}
    pool['press']['creditsPerWorkingSet']['shoulders'] = {'direct': 0, 'indirect': .5}
    base = summarize_doses(pool, weekly, {'press': 4, 'raise': 2})
    base['schedule'] = _progression_counts([[('press', 2)], [('press', 2)], [('raise', 2)]], pool)
    base['schedule']['days'] = [[('press', 2)], [('press', 2)], [('raise', 2)]]

    def alternative():
        return _joint_choice(base, pool, policy, time.monotonic() + 2, replace_for='shoulders')

    assert alternative() is None
    policy['directWorkAllowance'] = 1
    assert alternative() is None
    history['loadHeadroom']['strengthReference'] = dict(referenceOnly=False,
        repeatedDose=dict(weeklySets=3, peakSessionSets=3))
    result = alternative()
    assert result['workingSets'] == 7
    assert result['definition_ids'] == ['fly', 'press', 'raise']
    assert result['directSets'] == {'chest': 4, 'shoulders': 3}
    assert result['indirectSets'] == {'shoulders': 1}
    pool['fly']['trainingEvidence'] = {}
    assert alternative() is None


def test_distribution_search_changes_membership_and_rechecks_actual_placement():
    from workout_generator_pkg.menu_catalog import _compare_option, direct_peak_excess, prefer_distribution
    from workout_generator_pkg.menu_scheduling import _schedule
    from workout_generator_pkg.muscle_roles import muscle_credits_per_set

    policy = selection()['requirements']
    weekly = {m: dict(minimum=6, maximum=6) for m in ['chest', 'back']}
    policy['auditTargets']['weeklyEffectiveSets'] = weekly
    policy['objectiveOrder'].extend(['session_set_balance', 'session_exercise_balance'])
    definitions = {r: dict(id=r, name=r, equipmentId='gear', exerciseType='WEIGHT',
                           exerciseCategory='ISOLATION', muscleGroups=[group])
                   for r, group in zip('abcdef', ['FRONT_CHEST', 'BACK_UPPER_BACK'] * 3)}
    pool = {r: dict(d, creditsPerWorkingSet=muscle_credits_per_set(d), trainingEvidence={})
            for r, d in definitions.items()}
    base = summarize_doses(pool, weekly, dict(a=3, b=3, c=3, d=3))
    _schedule(base, {r: pool[r] for r in 'abcd'}, policy, definitions, time.monotonic() + 2)
    base['schedule'].update(days=[[['a', 3], ['b', 3]], [['c', 3]], [['d', 3]]],
                            setSpread=3, exerciseSpread=1, peakIsolationSets=6, directMuscleDays=4)
    menus = [base]
    _compare_option(menus, base, pool, policy, definitions, time.monotonic() + 3, distribute=True)
    _, option = menus
    assert set(option['definition_ids']) - set(base['definition_ids'])
    assert option['workingSets'] == base['workingSets'] == 12
    assert option['directSets'] == base['directSets']
    assert option['schedule']['directMuscleDays'] == 6
    assert [direct_peak_excess(m, pool, weekly) for m in menus] == [2, 0]
    base['menuId'], option['menuId'] = 'old', 'new'
    frontier = dict(nonDominatedIds=['old', 'new'])
    assert prefer_distribution(menus, frontier, pool, weekly) == 'new'
    for key in ('peakSupportingSetsOnIsolationDay', 'scarceHeadroomSets', 'sharedAccessoryChangeDays'):
        option['schedule'][key] += 1
        assert prefer_distribution(menus, frontier, pool, weekly) == 'old'
        option['schedule'][key] -= 1
    # The catalog witness is insufficient if scheduling loses its improvement.
    option['schedule'] = base['schedule']
    assert prefer_distribution(menus, frontier, pool, weekly) == 'old'


def test_slow_baseline_keeps_comparisons_until_configured_timeout(monkeypatch):
    from types import SimpleNamespace
    from workout_generator_pkg import menu_catalog, menu_scheduling

    state = selection()
    state['libraryFingerprint'] = 'same'
    monkeypatch.setattr(menu_scheduling, 'library_fingerprint', lambda equipment: 'same')
    monkeypatch.setattr(menu_scheduling, 'library_definitions_by_reference', lambda equipment: {})
    clock = SimpleNamespace(now=0)
    monkeypatch.setattr(menu_scheduling, 'time', SimpleNamespace(monotonic=lambda: clock.now))

    def schedule(menu, *args):
        clock.now += 6
        menu['schedule'] = dict(balanceStatus='optimal', placementStatus='optimal')

    monkeypatch.setattr(menu_scheduling, '_schedule', schedule)
    monkeypatch.setattr(menu_scheduling, '_compare_setup_variant', lambda *args, **kwargs: None)
    monkeypatch.setattr(menu_catalog, 'compare_catalog',
                        lambda *args, report, **kwargs: report['stages'].append('catalog'))
    monkeypatch.setenv('MYWORKOUT_SOLVER_SEARCH_SECONDS', '20')
    result = menu_scheduling.schedule_menus([dict(definition_ids=[])], state, {})
    assert result['stages'] == ['baseline', 'setup', 'catalog']
    assert not result['incomplete']

    monkeypatch.setenv('MYWORKOUT_SOLVER_SEARCH_SECONDS', '5')
    result = menu_scheduling.schedule_menus([dict(definition_ids=[])], state, {})
    assert result['timedOut'] and result['incomplete']
    assert 'catalog' not in result['stages']
