"""Bounded preselection scheduling. Final prescriptions and audit remain authoritative."""
from collections import Counter
import math
import time

from .allocation import allocate_prepared_sets
from .cp_solver import SolverSession
from .generation_audit import setup_resource_profile
from .joint_planning import (_direct_floor_tie, _protect_compounds_in_tied_order, _shared_primary_costs,
                             _shared_concentration_tie, _spread_direct_work)
from .muscle_roles import muscle_credits_per_set
from .planning_tools import library_fingerprint
from .programming_guidelines import execution_block_priority, execution_interference_profile
from .recipe_contracts import library_definitions_by_reference


def _schedule(menu, pool, policy, definitions, deadline, *, comparison=None):
    from .menu_screening import _probe_sessions, summarize_doses
    sessions = _probe_sessions(pool, policy)
    source = allocate_prepared_sets(sessions, pool, policy, select_movements=True,
        menu_probe_familiar=set(menu['familiar']), menu_probe_required=sorted(pool), menu_probe_model=True)
    if source.get('status') != 'model_only':
        return
    # Expand optional counts to one binary per executable set count. Reuse
    # the preparation model's exact volume, membership and coverage rows.
    variables, options, constraints, slots = [], [], [], []
    days = [{} for _ in sessions]
    total = menu['workingSets']
    for slot, variable in enumerate(source['variables']):
        member, = variable['members']
        day, ref = member['day'], member['reference']
        slot_options = {}
        for count in range(variable['minimumWhenSelected'], min(total, variable['upper']) + 1):
            index = len(variables)
            variables.append({'lower': 0, 'upper': 1})
            slot_options[index] = days[day][index] = count
            options.append((index, day, slot, {'items': [{'definition_id': ref}], 'count': count}))
        slots.append(slot_options)
        constraints.append((('slot', slot), 0, 1, 0, dict.fromkeys(slot_options, 1)))
    for label, low, high, fixed, coefficients in source['features']:
        constraints.append((label, low, high, fixed, {
            i: factor * count for factor, slot in zip(coefficients, slots, strict=True) if factor
            for i, count in slot.items()}))
    constraints.append((('workload',), total, total, 0, {i: n for day in days for i, n in day.items()}))
    cap = min((rule['maximumExercises'] for rule in policy.get('executionRules', [])
               if 'maximumExercises' in rule), default=len(pool))
    for day, counts in enumerate(days):
        constraints.append((('structure', day), 1, cap, 0, dict.fromkeys(counts, 1)))

    weekly = policy['auditTargets']['weeklyEffectiveSets']
    shared = _shared_primary_costs(options, sessions, definitions, weekly)
    costs = dict(shared)
    scale = _direct_floor_tie(variables, constraints, costs, options, sessions, definitions, weekly, total)
    excess = _shared_concentration_tie(variables, constraints, costs, options, sessions, definitions,
                                       weekly, total, scale, len(policy['objectiveOrder']) - 1)
    # The workload is fixed. Each subsequent count is bounded by that
    # workload, so a one-unit improvement always beats all lower priorities.
    for power, metric in enumerate(reversed(policy['objectiveOrder'][1:]), 1 + bool(excess)):
        spread = len(variables)
        variables.append({'lower': 0, 'upper': total})
        costs[spread] = (2 if excess else 1) * (total + 1) ** power * (scale + 1) * (total + 1 if scale else 1)
        for a, first in enumerate(days):
            for b, second in enumerate(days):
                if a == b:
                    continue
                row = {i: sign * (n if metric == 'session_set_balance' else 1)
                       for sign, counts in ((1, first), (-1, second)) for i, n in counts.items()}
                constraints.append(((metric, a, b), -math.inf, 0, 0, {**row, spread: -1}))
    # Screens have identical daily bounds and no day-specific assignments.
    for i, (left, right) in enumerate(zip(days, days[1:])):
        constraints.append((('day_symmetry', i), -math.inf, 0, 0,
                            {**left, **{k: -n for k, n in right.items()}}))
    solver = SolverSession(stable_search=True)
    model = [{**v, 'objectiveCost': costs.get(i, 0)} for i, v in enumerate(variables)]
    status, seed = solver.solve(model, constraints, timeout_seconds=max(0, deadline - time.monotonic()))
    if seed is None:
        return status
    bound = sum(seed[i] * c for i, c in costs.items())
    constraints.append((('approved_and_shared',), -math.inf, bound, 0, costs))

    placement_status = None

    def search(model, rows, *, diagnostics, incumbent, stage_limit):
        nonlocal placement_status
        placement_status, candidate = solver.solve(
            model, rows, diagnostics=diagnostics, incumbent=incumbent,
            timeout_seconds=min(stage_limit, max(0, deadline - time.monotonic())))
        return placement_status, candidate

    chosen, evidence = _spread_direct_work(seed, variables, constraints, options, sessions,
        definitions, weekly, search, max(0, deadline - time.monotonic()),
        compare_equivalent_doses=not policy.get('requiredCoverage'), comparison=comparison)
    if not evidence:
        return placement_status
    selected = [[] for _ in sessions]
    doses = Counter()
    for i, day, _, option in options:
        if chosen[i]:
            ref = option['items'][0]['definition_id']
            selected[day].append([ref, option['count']])
            doses[ref] += option['count']
    if set(doses) != set(pool) or sum(doses.values()) != total:
        return
    ordered = [_order(items, definitions, policy) for items in selected]
    counts = [sum(n for _, n in day) for day in ordered]
    sizes = list(map(len, ordered))
    summary = summarize_doses(pool, weekly, doses)
    for key in ('sharedDirectSets', 'directRegionalSets', 'directDeltSets', 'indirectSets'):
        menu.pop(key, None)
    menu.update(summary)
    menu['schedule'] = {key: evidence[key] for key in ('mainMovementDays', 'directMuscleDays',
        'peakLowerBackCompoundSetsOnHeavyBracingDay',
        'supportingSetsOnIsolationDays', 'peakSupportingSetsOnIsolationDay',
        'repeatedMuscleInvolvements', 'sharedAccessoryChangeDays')}
    menu['schedule'].update(_progression_counts(ordered, pool))
    menu['schedule'].update(days=ordered, balanceStatus=status, placementStatus=evidence['status'],
        setSpread=max(counts) - min(counts),
        exerciseSpread=max(sizes) - min(sizes), peakIsolationSets=evidence['peakDirectIsolationSets'],
        sharedPrimarySets=sum(r['sets'] for r in summary.get('sharedDirectSets', {}).values()),
        setupChanges=_changes(ordered, definitions))
    from .direct_work import project_week
    project_week(menu, pool, policy, definitions, source)


def _order(items, definitions, policy):
    blocks = []
    for ref, count in items:
        definition = definitions[ref]
        blocks.append({'recipe': {'identity': (ref,), 'orderPriority': execution_block_priority([definition]),
            'interferencePerRound': execution_interference_profile([definition], [1], [], policy)},
            'optionValues': {0: {'count': count, 'setupProfiles': [setup_resource_profile(definition)]}}})
    order = sorted(range(len(items)), key=lambda i: blocks[i]['recipe']['orderPriority'])
    return [items[i] for i in _protect_compounds_in_tied_order(order, blocks, policy, [1])]


def _changes(days, definitions):
    changes = 0
    for day in days:
        previous = None
        for ref, _ in day:
            definition = definitions[ref]
            if not definition.get('equipmentId') and definition.get('exerciseType') != 'BODY_WEIGHT':
                return None
            setup = (definition.get('equipmentId'), tuple(sorted(definition.get('requiredAccessoryEquipmentIds') or [])))
            changes += previous is not None and previous != setup
            previous = setup
    return changes


def schedule_menus(menus, state, equipment, *, peers=None):
    policy = state['requirements']
    if (policy.get('objectiveTiers') or policy.get('orderingPreferences')
            or set(policy['objectiveOrder']) - {'workload_economy', 'session_set_balance', 'session_exercise_balance'}
            or state.get('libraryFingerprint') != library_fingerprint(equipment)):
        return
    definitions = library_definitions_by_reference(equipment)
    from .menu_similarity import repeated_actions
    from .joint_planning import solver_search_seconds
    # Exhaust the screening stages under the same emergency limit as the planner.
    deadline = time.monotonic() + solver_search_seconds()
    report = dict(stages=[], unresolved=[], baselineCount=len(menus))
    for menu in menus:
        if time.monotonic() >= deadline:
            break
        pool = {ref: state['exerciseCandidates'][ref] for ref in menu['definition_ids']}
        if any(ref not in definitions or row['creditsPerWorkingSet'] != muscle_credits_per_set(definitions[ref])
               for ref, row in pool.items()):
            continue
        _schedule(menu, pool, policy, definitions, deadline)
    report['scheduledCount'] = sum(bool(m.get('schedule')) for m in menus)
    if report['scheduledCount'] != len(menus):
        report['unresolved'].append('baseline')
    if time.monotonic() < deadline:
        report['stages'].append('baseline')
        _compare_setup_variant(menus, state, definitions, deadline, report=report, peers=peers)
    if time.monotonic() < deadline:
        report['stages'].append('setup')
        from .menu_catalog import compare_catalog
        compare_catalog(menus, state, definitions, deadline, equipment=equipment, report=report)
    for menu in menus:
        week = menu.get('schedule')
        if week and (week['balanceStatus'] != 'optimal' or week['placementStatus'] != 'optimal'):
            report['unresolved'].append('placement')
            break
    if peers:
        report['indexedCandidates'] = len(peers)
        for menu in menus:
            pairs = repeated_actions(menu['definition_ids'], state['exerciseCandidates'], peers)
            if pairs:
                menu['similarActions'] = pairs
    report['timedOut'] = time.monotonic() >= deadline
    report['incomplete'] = report['timedOut'] or bool(report['unresolved'])
    return report


def _comparable_action(old, new):
    """Conservative screening only. Never transfer load or execution clearance."""
    from .menu_screening import _hints
    left, right = _hints(old), _hints(new)
    if (old.get('exerciseType') != new.get('exerciseType')
            or old.get('exerciseCategory') != new.get('exerciseCategory')
            or not old.get('creditsPerWorkingSet')
            or old['creditsPerWorkingSet'] != new.get('creditsPerWorkingSet')
            or not set(left.get('patterns', ())).intersection(right.get('patterns', ()))
            or set(right.get('demands', ())) - set(left.get('demands', ()))
            or set(left.get('planes', ())) != set(right.get('planes', ()))):
        return False

    def family(row):
        return (row.get('reviewedExerciseFamily') or {}).get('exerciseFamilyId')

    if family(old) and family(new) and family(old) != family(new):
        return False
    # Inferred family names vary in specificity. A generic family match
    # must not erase a difference in the documented joint action or grip.
    actions = [' '.join((h.get('jointAction') or '').casefold().rstrip('.').split()) for h in (left, right)]
    if any(actions):
        shorter, longer = sorted(actions, key=len)
        return bool(shorter and (shorter == longer or longer.startswith(shorter + ',')))
    return bool((family(old) and family(old) == family(new))
                or (left.get('family') and left['family'].casefold() == (right.get('family') or '').casefold()))


def _headroom(row):
    """Compare within each setup's own load convention, never across raw kilograms."""
    from .menu_screening import _familiar
    history = row.get('trainingEvidence') or {}
    h = history.get('loadHeadroom') or {}
    current, maximum = h.get('latestSessionHeaviestLoadKg'), h.get('maximumSelectableLoadKg')
    next_load, steps = h.get('nextHigherSelectableLoadKg'), h.get('higherLoadOptionCount')
    if ((h.get('progression') or {}).get('status') == 'unverified_top_set'
            or (h.get('strengthReference') or {}).get('referenceOnly')
            or not _familiar(row) or history.get('relatedCeilingRisk') or h.get('latestObservedLoadsNotSelectableNow')
            or type(steps) is not int or steps <= 0
            or not all(type(v) in (float, int) and math.isfinite(v) for v in (current, maximum, next_load))
            or not 0 < current < next_load <= maximum):
        return None
    trend = h.get('progression') or {}
    if trend.get('repCountingMode'):
        from .plan_contract import generated_counting
        intended = generated_counting(row).get('repCountingMode')
        if intended and intended != trend['repCountingMode']:
            return None
    return (round(100 * (maximum - current) / current, 2), steps)


def movement_progression_rank(row):
    # Use the same evidence as scheduled weeks, before visit counts narrow the catalog.
    counts = _progression_counts([[('movement', 1)]], {'movement': row})
    return _progression_rank(counts), not row.get('supportsLoadProgression')


def _progression_variant(old, new):
    """Offer different compound mechanics only for a documented family and actual load gain."""
    from .menu_screening import _hints
    old_family = (old.get('reviewedExerciseFamily') or {}).get('exerciseFamilyId')
    compound = {'MODERATE_COMPOUND', 'HEAVY_COMPOUND'}
    if (not old_family or old_family != (new.get('reviewedExerciseFamily') or {}).get('exerciseFamilyId')
            or old.get('exerciseCategory') not in compound or new.get('exerciseCategory') not in compound
            or old.get('exerciseType') != new.get('exerciseType')
            or not _hints(old).get('patterns') or _hints(old)['patterns'] != _hints(new).get('patterns')
            or _hints(old).get('planes') != _hints(new).get('planes')):
        return False
    # Retain all documented roles, including regional evidence. Any additional
    # roles are still checked against the entire approved week after scheduling.
    credits = old.get('creditsPerWorkingSet') or {}
    if not credits or any(new['creditsPerWorkingSet'].get(k) != v for k, v in credits.items()):
        return False
    prior, proposed = _headroom(old), _headroom(new)
    if not prior or not proposed:
        return False
    return movement_progression_rank(new) < movement_progression_rank(old)


PROGRESSION_RISKS = ('loadConcernSets', 'nearLimitSets', 'oversizedStepSets')


def _progression_rank(schedule, *, include_overlap=False):
    # Avoid an observed limitation before preferring familiarity. Unknown
    # evidence still loses to demonstrated usable headroom, all else equal.
    overlap = (schedule['peakSupportingSetsOnIsolationDay'], schedule['repeatedMuscleInvolvements']) if include_overlap else ()
    return (*(schedule[key] for key in PROGRESSION_RISKS), *overlap, schedule['unverifiedProgressionSets'],
            -schedule['minimumKnownRoomPct'], schedule['largestNextStepPct'],
            -schedule['minimumProgressionSteps'], -schedule['repProgressSets'],
            -schedule['minimumHigherLoadOptions'])


def _progression_counts(days, candidates):
    """Count actual scheduled sets, never infer progression from equipment capacity."""
    from .menu_screening import _familiar, _hints
    from .progression_runway import scarce_headroom
    from .menu_exploration import accessory_response
    known = []
    increments, steps = [], []
    totals = dict(scarceHeadroomSets=0, nearLimitSets=0, oversizedStepSets=0, repProgressSets=0,
                  unsupportedTrunkSets=0, loadConcernSets=0, untestedSets=0, unverifiedProgressionSets=0, unknownMovementSets=0)
    for day in days:
        for ref, count in day:
            row = candidates[ref]
            history = row.get('trainingEvidence') or {}
            headroom = history.get('loadHeadroom') or {}
            if (history.get('loadSuitabilityConcerns') or history.get('relatedCeilingRisk')
                    or headroom.get('observedAtCurrentEquipmentMaximum')):
                totals['loadConcernSets'] += count
            if not _familiar(row):
                totals['untestedSets'] += count
            room = _headroom(row)
            if room is None:
                totals['unverifiedProgressionSets'] += count
            else:
                known.append(room)
                trend = headroom.get('progression') or {}
                reference_only = (headroom.get('strengthReference') or {}).get('referenceOnly')
                baseline = headroom['latestSessionHeaviestLoadKg']
                if scarce_headroom((headroom['maximumSelectableLoadKg'] - baseline) / baseline, room[1]):
                    totals['scarceHeadroomSets'] += count
                jump = headroom['nextHigherSelectableLoadKg'] - baseline
                increments.append(100 * jump / baseline)
                steps.append(trend.get('historicalSizeSteps', room[1]))
                if trend.get('status') == 'within_observed_span':
                    totals['nearLimitSets'] += count
                if trend.get('medianIncreaseKg') and jump > trend['medianIncreaseKg'] + 0.001:
                    totals['oversizedStepSets'] += count
                response = accessory_response(row)
                if response == 'progress_reps' or (not response and not reference_only
                                                   and trend.get('sameLoadRepChange', 0) > 0):
                    totals['repProgressSets'] += count
            if ((row.get('programmingDemandFacts') or {}).get('unsupported_trunk') or {}).get('status') == 'present':
                totals['unsupportedTrunkSets'] += count
            if not (_hints(row).get('jointAction') or row.get('reviewedExerciseFamily')):
                totals['unknownMovementSets'] += count
    totals['largestNextStepPct'] = round(max(increments, default=0), 2)
    totals['minimumProgressionSteps'] = min(steps, default=0)
    totals['minimumKnownRoomPct'] = min((pct for pct, _ in known), default=0)
    totals['minimumHigherLoadOptions'] = min((n for _, n in known), default=0)
    return totals


def _worth_extra_transition(before, after):
    # A single extra setup can resolve a measured load ceiling. Unknown
    # progression evidence cannot buy this exception.
    return (after['scarceHeadroomSets'] < before['scarceHeadroomSets']
            and after['minimumKnownRoomPct'] > before['minimumKnownRoomPct']
            and all(after[k] <= before[k] for k in (*PROGRESSION_RISKS, 'unverifiedProgressionSets')))


def _history_swap(old, new):
    """Check execution evidence only. Final rep ranges still need prescription_history_match."""
    from .menu_screening import _hints
    from .plan_contract import generated_counting
    from .exercise_contracts import rep_counting_mode
    history = new.get('trainingEvidence') or {}
    if ((old.get('trainingEvidence') or {}).get('status') != 'no_comparable_records'
            or history.get('sessionOffset') or history.get('loadSuitabilityConcerns')
            or ((history.get('loadHeadroom') or {}).get('strengthReference') or {}).get('referenceOnly')
            or not _headroom(new) or not _comparable_action(old, new)
            or set(_hints(old)['patterns']) != set(_hints(new)['patterns'])):
        return False
    trend = history['loadHeadroom'].get('progression') or {}
    top = trend.get('topReps')
    return (type(top) is int and top > 0 and trend.get('latestEndReason') == 'COMPLETED'
            and trend.get('context') == 'straightSets' and trend.get('intraSetRestInSeconds') is None
            and trend.get('repCountingMode') == rep_counting_mode(
                dict(exerciseType=new['exerciseType'], **generated_counting(new))))


def _history_gain(before, after):
    if (after['untestedSets'] >= before['untestedSets']
            or after['unverifiedProgressionSets'] >= before['unverifiedProgressionSets']
            or any(after[k] > before[k] for k in (*PROGRESSION_RISKS, 'scarceHeadroomSets',
                                                   'unsupportedTrunkSets', 'unknownMovementSets'))):
        return False
    return (not before['minimumKnownRoomPct']
            or (after['largestNextStepPct'] <= before['largestNextStepPct']
                and all(after[k] >= before[k] for k in ('minimumKnownRoomPct', 'minimumProgressionSteps',
                                                        'minimumHigherLoadOptions', 'repProgressSets'))))


def _menu_neighbors(base, rows, eligible, definitions, *, prioritize_setup=False, deadline=math.inf, peers=None):
    """Rank complete one- and two-movement alternatives before bounded re-solving."""
    from itertools import combinations
    from .menu_screening import _hints
    selected = set(base['definition_ids'])
    before = base['schedule']
    swaps = []
    for old in sorted(selected):
        for ref in eligible:
            if ref not in selected and (
                    (_hints(rows[ref]).get('support') != 'unsupported'
                     and _comparable_action(rows[old], rows[ref]))
                    or _progression_variant(rows[old], rows[ref])):
                swaps.append((old, ref))

    familiar = {(a, b) for a, b in swaps if _history_swap(rows[a], rows[b])}

    def trial(changes):
        replace = dict(changes)
        if len(replace) != len(changes) or len(set(replace.values())) != len(changes):
            return
        days = [[(replace.get(r, r), n) for r, n in day] for day in before['days']]
        switches = _changes(days, definitions)
        if switches is None or switches > before['setupChanges'] + 1:
            return
        progression = _progression_counts(days, rows)
        extra = switches > before['setupChanges']
        history = all(pair in familiar for pair in changes) and _history_gain(before, progression)
        if extra and (prioritize_setup or not (history or _worth_extra_transition(before, progression))):
            return
        if switches == before['setupChanges'] and _progression_rank(progression) >= _progression_rank(before):
            return
        # Only break ties between substitutions that passed every structural and load check.
        proximity = 0
        for old, new in changes:
            ranked = (peers or {}).get(old, ())
            if new in ranked:
                proximity += len(ranked) - ranked.index(new)
        return (_progression_rank(progression), progression['unknownMovementSets'], switches, len(changes),
                -proximity, changes)

    # Two substitutions may share a station even when neither saves a visit alone.
    trials = []
    for size in (1, 2):
        for changes in combinations(swaps, size):
            if time.monotonic() >= deadline:
                return sorted(trials)
            result = trial(changes)
            if result is not None:
                trials.append(result)
    return sorted(trials)


def _compare_setup_variant(menus, state, definitions, deadline, *, report=None, peers=None):
    from .menu_screening import _familiar, _hints, _probe
    from .muscle_roles import direct_coverage_rank

    policy = state['requirements']
    weekly = policy['auditTargets']['weeklyEffectiveSets']
    rows = state['exerciseCandidates']
    scheduled = [m for m in menus if m.get('schedule', {}).get('setupChanges') is not None]
    if not scheduled:
        return
    eligible = []
    for ref in sorted(state['preparationSelectionOptions']['admissibleDefinitionIds']):
        if ref not in rows or ref not in definitions:
            continue
        row = rows[ref]
        history = row.get('trainingEvidence') or {}
        if (row.get('exerciseType') == 'WEIGHT' and row.get('exerciseCategory') in (
                'ISOLATION', 'MODERATE_COMPOUND', 'HEAVY_COMPOUND')
                and _hints(row).get('patterns') and definitions[ref].get('equipmentId')
                and not history.get('loadSuitabilityConcerns') and not history.get('relatedCeilingRisk')
                and not (history.get('loadHeadroom') or {}).get('observedAtCurrentEquipmentMaximum')
                and (_familiar(row) or history.get('status') == 'no_comparable_records')
                and row.get('creditsPerWorkingSet') == muscle_credits_per_set(definitions[ref])):
            eligible.append(ref)

    seen = {frozenset(m['definition_ids']) for m in menus}

    for base in sorted(scheduled, key=lambda m: (direct_coverage_rank(
            m['directSets'], m.get('sharedDirectSets', {}), weekly), m['workingSets'])):
        before = base['schedule']
        for *_, changes in _menu_neighbors(
                base, rows, eligible, definitions, prioritize_setup='setup_economy' in policy['objectiveOrder'], deadline=deadline, peers=peers):
            if time.monotonic() >= deadline:
                return
            replace = dict(changes)
            ids = frozenset(replace.get(ref, ref) for ref in base['definition_ids'])
            if ids in seen:
                continue
            seen.add(ids)
            if report is not None:
                report['setupProbes'] = report.get('setupProbes', 0) + 1
            pool = {r: rows[r] for r in sorted(ids)}
            option = _probe(pool, policy, require_members=True)
            if not option or option['workingSets'] != base['workingSets'] or time.monotonic() >= deadline:
                continue
            status = _schedule(option, pool, policy, definitions, deadline, comparison=before)
            after = option.get('schedule')
            if not after:
                if status != 'infeasible' and report is not None and 'setup' not in report['unresolved']:
                    report['unresolved'].append('setup')
                continue
            history = (_history_gain(before, after)
                       and all(_history_swap(rows[a], rows[b]) for a, b in changes))
            if history:
                # A new allocation must not earn familiarity by moving work between days.
                expected = [dict((replace.get(r, r), n) for r, n in day) for day in before['days']]
                if expected != [dict(day) for day in after['days']]:
                    continue
            if (after['setupChanges'] is None or after['setupChanges'] > before['setupChanges'] + 1
                    or (after['setupChanges'] > before['setupChanges']
                        and ('setup_economy' in policy['objectiveOrder'] or not (history or _worth_extra_transition(before, after))))
                    or any(option.get(k) != base.get(k) for k in ('directSets', 'directRegionalSets', 'directDeltSets', 'indirectSets'))
                    or any(after[k] < before[k] for k in ('mainMovementDays', 'directMuscleDays'))
                    or any(after[k] > before[k] for k in ('setSpread', 'exerciseSpread', 'sharedPrimarySets',
                        'peakIsolationSets', 'peakSupportingSetsOnIsolationDay', 'supportingSetsOnIsolationDays',
                        'repeatedMuscleInvolvements', 'sharedAccessoryChangeDays', 'loadConcernSets',
                        'unknownMovementSets'))):
                continue
            saved = before['setupChanges'] - after['setupChanges']
            if not saved and _progression_rank(after) >= _progression_rank(before):
                continue
            if history:
                option['historyAlternative'] = dict(substitutions=replace,
                    newlyFamiliarSets=before['untestedSets'] - after['untestedSets'], setupChangeDelta=-saved)
            elif saved < 0 or any(_progression_variant(rows[a], rows[b]) for a, b in changes):
                option['progressionAlternative'] = {'substitutions': replace,
                    **({'additionalChanges': -saved} if saved < 0 else {'fewerChanges': saved})}
            elif len(changes) == 1:
                old, ref = changes[0]
                option['setupAlternative'] = {'replaces': old, 'with': ref, 'fewerChanges': saved}
            else:
                option['setupAlternative'] = {'substitutions': replace, 'fewerChanges': saved}
            menus.append(option)
