import copy
import time

from test_workout_generator_menu_screening import selection
from workout_generator_pkg.menu_catalog import prefer_distribution
from workout_generator_pkg.menu_exploration import compare_accessory
from workout_generator_pkg.menu_scheduling import _schedule
from workout_generator_pkg.menu_screening import summarize_doses
from workout_generator_pkg.muscle_roles import muscle_credits_per_set


def example():
    policy = selection()['requirements']
    weekly = {'triceps': dict(minimum=6, maximum=6)}
    policy['auditTargets']['weeklyEffectiveSets'] = weekly
    equipment = dict(equipments=[dict(id='gear', type='DUMBBELLS', name='Pair',
                                     dumbbells=[dict(weight=2), dict(weight=4)])])
    definitions = {r: dict(id=r, name=r, equipmentId='gear', exerciseType='WEIGHT',
                           exerciseCategory='ISOLATION', muscleGroups=['BACK_TRICEPS'])
                   for r in ['pushdown', 'overhead extension']}
    pool = {r: dict(d, creditsPerWorkingSet=muscle_credits_per_set(d),
                    planningProfile=dict(review='independent_pass', inferredOnly=dict(family=r, jointAction='extension')))
            for r, d in definitions.items()}
    pool['pushdown']['trainingEvidence'] = dict(status='comparable_records', totalSessions=2,
        loadHeadroom=dict(latestSessionHeaviestLoadKg=4, maximumSelectableLoadKg=8,
                          nextHigherSelectableLoadKg=8, higherLoadOptionCount=1))
    pool['overhead extension']['trainingEvidence'] = dict(status='no_comparable_records',
        totalSessions=0, otherSetupSessionCount=0, candidateContext=dict(equipmentId='gear'))
    base = summarize_doses(pool, weekly, dict(pushdown=6))
    _schedule(base, {'pushdown': pool['pushdown']}, policy, definitions, time.monotonic() + 2)
    return base, pool, policy, definitions, equipment


def test_one_trial_preserves_existing_lift_and_records_unknown_progression():
    base, pool, policy, definitions, equipment = example()
    menus = [base]
    compare_accessory(menus, base, pool, policy, definitions, equipment, time.monotonic() + 2)
    _, option = menus
    assert option['workingSets'] == base['workingSets'] == 6
    assert option['directSets'] == base['directSets']
    assert option['schedule']['unverifiedProgressionSets'] == 2
    assert option['accessoryTrial']['sets'] == 2
    base['menuId'], option['menuId'] = 'old', 'trial'
    def preferred():
        return prefer_distribution(menus, dict(nonDominatedIds=['old', 'trial']), pool,
                                   policy['auditTargets']['weeklyEffectiveSets'])
    assert preferred() == 'trial'
    for key in ('setupChanges', 'loadConcernSets', 'unverifiedProgressionSets', 'peakSupportingSetsOnIsolationDay'):
        option['schedule'][key] += 1
        assert preferred() == 'old'
        option['schedule'][key] -= 1
    option['schedule']['days'] = [[['pushdown', 2]], [['overhead extension', 2]], [['overhead extension', 2]]]
    assert preferred() == 'old'


def test_unknown_setup_missing_progression_and_existing_evidence_exclude_exploration():
    initial = example()
    for change in ('gear', 'one_load', 'accessory', 'other_setup', 'trained', 'unreviewed', 'no_pair', 'ceiling', 'missing_attachment'):
        base, pool, policy, definitions, equipment = copy.deepcopy(initial)
        row = pool['overhead extension']
        evidence = row['trainingEvidence']
        if change == 'gear':
            equipment['equipments'].clear()
        elif change == 'one_load':
            equipment['equipments'][0]['dumbbells'].pop()
        elif change == 'accessory':
            definitions['overhead extension']['requiredAccessoryEquipmentIds'] = ['missing']
        elif change == 'other_setup':
            evidence['otherSetupSessionCount'] = 1
        elif change == 'trained':
            evidence.update(totalSessions=1, status='comparable_records')
        elif change == 'unreviewed':
            row['planningProfile']['review'] = 'pending'
        elif change == 'no_pair':
            row['planningProfile']['inferredOnly']['family'] = 'pressdown'
        elif change == 'missing_attachment':
            row['planningProfile']['inferredOnly']['setupCue'] = 'Attach rope to cable.'
        elif change == 'ceiling':
            evidence['relatedCeilingRisk'] = True
        menus = [base]
        compare_accessory(menus, base, pool, policy, definitions, equipment, time.monotonic() + 2)
        assert menus == [base], change


def _record(row, totals, *, load=4, maximum=8):
    from test_workout_generator_history_relevance import TODAY, session
    from workout_generator_pkg.history_relevance import strength_reference

    sessions = []
    for i, total in enumerate(totals):
        day = session(2 + 7 * i, total // 2, load=load)
        second = copy.deepcopy(day['performances'][0])
        second['startTime'] = day['date'] + 'T09:05:00'
        second['record']['actualReps'] = total - total // 2
        day['performances'].append(second)
        sessions.append(day)
    h = dict(latestSessionHeaviestLoadKg=load, maximumSelectableLoadKg=maximum,
             nextHigherSelectableLoadKg=maximum if load < maximum else None,
             higherLoadOptionCount=int(load < maximum), observedAtCurrentEquipmentMaximum=load == maximum,
             progression=dict(context='straightSets', repCountingMode='TOTAL', latestEndReason='COMPLETED',
                              topReps=(totals[0] + 1) // 2))
    h['strengthReference'] = strength_reference(sessions, h, {}, TODAY)
    row['trainingEvidence'] = dict(status='comparable_records', totalSessions=len(totals),
                                   candidateContext=dict(equipmentId='gear'), loadHeadroom=h)
    return sessions


def test_repeated_performance_guides_rep_progress_without_changing_effort_or_load():
    from workout_generator_pkg.menu_exploration import accessory_response
    from workout_generator_pkg.prescription_choices import straight_effort
    from workout_generator_pkg.menu_scheduling import _progression_counts

    _, pool, *_ = example()
    row = pool['overhead extension']
    item = dict(minReps=10, maxReps=15, repCountingMode='TOTAL')
    effort = dict(minimum=1, maximum=2)
    for totals, expected in [([22], 'retain'), ([20, 22], 'retain'), ([20, 20, 20], 'retain'),
                             ([20, 22, 24], 'compare_replacement'), ([24, 22, 20], 'progress_reps')]:
        _record(row, totals)
        assert accessory_response(row) == expected
        cue = straight_effort(row, effort, item)
        assert ('Build reps' in cue['acceptanceCriterion']) == (expected == 'progress_reps')
        assert (cue['minimumRIR'], cue['maximumRIR']) == (1, 2)
        counts = _progression_counts([[('overhead extension', 2)]], pool)
        assert counts['repProgressSets'] == (2 if expected == 'progress_reps' else 0)
    for override in [dict(repCountingMode='PER_SIDE'), dict(superset='pair'), dict(minReps=13),
                     dict(workSetTemplate={'reps': 11})]:
        assert 'Build reps' not in straight_effort(row, effort, item | override)['acceptanceCriterion']
    _record(row, [30, 28, 26])
    assert 'Repeat the top' in straight_effort(row, effort, item)['acceptanceCriterion']
    _record(row, [22, 20], load=8)
    assert accessory_response(row) == 'compare_replacement'


def test_measured_complement_is_retained_and_only_replaced_after_repeated_decline():
    base, pool, policy, definitions, equipment = example()
    old = 'overhead extension'
    new = 'other overhead extension'
    pool[new] = dict(copy.deepcopy(pool[old]), id=new, name=new)
    definitions[new] = dict(definitions[old], id=new, name=new)
    _record(pool[old], [24, 22, 20])
    menus = [base]
    compare_accessory(menus, base, pool, policy, definitions, equipment, time.monotonic() + 2)
    _, retained = menus
    assert old in retained['definition_ids'] and 'accessoryTrial' not in retained
    assert retained['schedule']['repProgressSets'] == 2
    _record(pool[new], [24, 22, 20])
    for totals in ([20, 22], [20, 22, 24]):
        _record(pool[old], totals)
        _schedule(retained, {r: pool[r] for r in retained['definition_ids']}, policy, definitions, time.monotonic() + 2)
        menus = [retained]
        compare_accessory(menus, retained, pool, policy, definitions, equipment, time.monotonic() + 2)
        if len(totals) == 2:
            assert menus == [retained]
    _, swapped = menus
    assert swapped['accessoryReplacement'] == dict(replaced=old, introduced=new, sets=2)
    assert set(swapped['definition_ids']) == {'pushdown', new}
    assert swapped['directSets'] == retained['directSets']
    assert swapped['schedule']['unverifiedProgressionSets'] == 0
    retained['menuId'], swapped['menuId'] = 'old', 'new'
    assert prefer_distribution(menus, dict(nonDominatedIds=['old', 'new']), pool,
                               policy['auditTargets']['weeklyEffectiveSets']) == 'new'


def test_changed_context_and_incomplete_work_break_a_trend():
    from test_workout_generator_history_relevance import TODAY
    from workout_generator_pkg.history_relevance import strength_reference
    from workout_generator_pkg.menu_exploration import accessory_response

    _, pool, *_ = example()
    row = pool['overhead extension']
    for change in ('early', 'date', 'count', 'load', 'units', 'fallback', 'stale'):
        days = _record(row, [24, 22, 20])
        h = row['trainingEvidence']['loadHeadroom']
        middle = days[1]
        second = middle['performances'][1]
        if change == 'early':
            middle['endReason'] = 'FINISHED_EARLY'
        elif change == 'date':
            days[1] = days[0]
        elif change == 'count':
            middle['performances'].pop()
        elif change == 'load':
            second['record']['loadKg'] += 2
        elif change == 'units':
            second['repCountingMode'] = 'PER_SIDE'
        elif change == 'fallback':
            second['equipmentContext']['source'] = 'workout_occurrence_fallback'
        elif change == 'stale':
            days[0]['date'] = '2025-01-01'
        h['strengthReference'] = strength_reference(days, h, {}, TODAY)
        assert accessory_response(row) in ('retain', None), change


def test_effort_worker_uses_only_bound_history_and_keeps_user_prescriptions():
    import json
    from workout_generator_pkg import session_drafting as drafting
    from test_workout_generator_numeric_prescriptions import example as numeric

    payload, sources, selections, *_ = numeric()
    row = payload['candidates'].pop('A')
    row['exerciseCategory'] = 'ISOLATION'
    _record(row, [24, 22, 20])
    evidence = dict(row.pop('trainingEvidence'), reference='LIBRARY_0', definitionId='lift')
    equipment = dict(exerciseDefinitions=[dict(id='lift', name='Test', exerciseType='WEIGHT')])
    payload.update(candidates={'LIBRARY_0': row}, historyFingerprint='actual')
    for day in selections:
        day['exercises'][0].update(definition_id='LIBRARY_0', minReps=10, maxReps=15, repCountingMode='TOTAL')
    for identity in ('different', 'actual'):
        result = dict(historyFingerprint=identity, libraryFingerprint=drafting.library_fingerprint(equipment),
                      exercises=[evidence])
        messages = sources + [dict(role='assistant', tool_calls=[dict(id='history', function=dict(name='get_training_evidence'))]),
                              dict(role='tool', tool_call_id='history', content=json.dumps(result))]
        candidates = drafting._structured_effort_candidates(payload, payload, selections, messages, equipment=equipment)
        day = copy.deepcopy(selections[0])
        drafting._canonical_worker_session(selections[0], day, equipment, payload['requirements'], effort_candidates=candidates)
        item = day['exercises'][0]
        assert ('Build reps' in item['effortAcceptance']['acceptanceCriterion']) == (identity == 'actual')
        assert (item['minReps'], item['maxReps']) == (10, 15)


def test_complementary_positions_need_separate_working_days():
    from workout_generator_pkg.menu_stimulus import separated_pairs

    groups = {'positions': ({'a'}, {'b'}), 'region': ({'a'},)}
    def pairs(*days):
        return separated_pairs(dict(schedule=dict(days=days)), groups)

    assert not pairs([('a', 2), ('b', 2)], [('b', 0)])
    assert pairs([('a', 2), ('b', 2)], [('a', 2)]) == {'positions'}


def test_catalog_challenges_recommended_week_before_general_search(monkeypatch):
    from workout_generator_pkg import menu_catalog, menu_exploration

    base, pool, policy, definitions, equipment = example()
    worse = copy.deepcopy(base)
    worse['schedule']['sharedAccessoryChangeDays'] += 1
    state = dict(requirements=policy, exerciseCandidates=pool,
                 preparationSelectionOptions=dict(admissibleDefinitionIds=list(pool)))
    probes = []
    monkeypatch.setattr(menu_exploration, 'compare_accessory',
                        lambda menus, week, *args: probes.append(('accessory', week)))
    monkeypatch.setattr(menu_catalog, '_compare_option',
                        lambda menus, week, *args, **kwargs: probes.append(('general', week)))
    menu_catalog.compare_catalog([worse, base], state, definitions, time.monotonic() + 2, equipment=equipment)
    assert probes[0] == ('accessory', base)
    assert probes[1] == ('general', base)
