"""Independent, bounded proposals for the explicit programming-choice gate.

Search the selected recipes jointly. The compact model is a proposal generator,
not the production feasibility audit or an override of the approved objectives.
"""
from collections import Counter, defaultdict
from itertools import combinations, islice, product
from math import ceil, floor

from .programming_guidelines import (
    approved_work_set_bounds, block_recovery_bounds, canonical_execution_order_draft,
    execution_interference_profile,
)
from .programming_policy import execution_interference_metric_names, session_balance_count
from .recipe_contracts import library_definitions_by_reference
from .weekly_refinement import prescribed_time_bounds, weekly_timers

# Bound the extra probes independently of the size of the exercise inventory.
MAX_FOCUS_PAIRS = 4
MAX_CALENDAR_GAP = 7 // 2  # Longest possible shortest gap between two days of a cyclic week.


def volume_tradeoff(before, after):
    """Allow a soft loss only for broader direct gains and a smaller total gap."""
    def rows(audit):
        return {row['muscle']: row for row in audit.get('volumePreferenceEvidence', {}).get('weekly', [])}

    old, new = rows(before), rows(after)
    if old.keys() != new.keys():
        return None
    gains, losses = {}, {}
    for key, row in old.items():
        revised = new[key]
        if ('unknown' in (row['status'], revised['status']) or revised['excess'] > row['excess']
                or not row['shortfall'] and revised['shortfall']):
            return None
        delta = row['shortfall'] - revised['shortfall']
        if delta > 0 and after['weeklyVolume'][key]['direct'] > before['weeklyVolume'][key]['direct']:
            gains[key] = delta
        elif delta < 0:
            losses[key] = -delta
    if len(gains) < 2 or sum(gains.values()) <= sum(losses.values()):
        return None
    return {'directGainsAgainstShortfall': gains, 'increasedShortfalls': losses,
        'totalShortfall': sum(row['shortfall'] for row in new.values())}


def _recipes(days, audit):
    recipes, credits = {}, {}
    for day, report in zip(days, audit['workouts'], strict=True):
        if len(report.get('contributions', [])) != len(day['exercises']):
            return {}, {}
        for item, contribution in zip(day['exercises'], report['contributions']):
            ref = item['definition_id']
            if (item.get('superset') is not None or item.get('targetSetPrescriptions')
                    or item.get('setTextOverrides')):
                return {}, {}
            # Never conflate different loads, tempos or rep prescriptions.
            recipe = {k: v for k, v in item.items() if k not in ('numWorkSets', 'restAfterExerciseSeconds',
                'restBetweenSetsSeconds', 'shortCue')}
            if ref in recipes and recipes[ref] != recipe:
                return {}, {}
            recipes[ref] = recipe
            credits[ref] = {key: (value['direct'] + value['indirect']) / item['numWorkSets']
                for key, value in contribution['credits'].items()}
    return recipes, credits


def _muscle_goals(model, policy, audit, targets, credits, counts, weekly, day_count):
    recipes = weekly.keys()

    def coefficients(key):
        return {ref: int(2 * credits[ref].get(key, 0)) for ref in recipes}

    for field in ('weeklyEffectiveSets', 'perSessionEffectiveSets'):
        for key, limits in policy['auditTargets'].get(field, {}).items():
            units = coefficients(key)
            if field == 'weeklyEffectiveSets':
                # Each recipe has one exclusive role per muscle, represented
                # in half-set units by the audited contributions above.
                if 'minimumDirect' in limits:
                    model.add(sum(weekly[r] for r in recipes if units[r] == 2) >= limits['minimumDirect'])
                if 'maximumIndirect' in limits:
                    model.add(sum(weekly[r] for r in recipes if units[r] == 1) <= int(2 * limits['maximumIndirect']))
            if not limits.get('minimum') and limits.get('maximum') is None:
                continue
            scopes = [weekly] if field == 'weeklyEffectiveSets' else [
                {ref: counts[i, ref] for ref in recipes} for i in range(day_count)]
            for scope in scopes:
                volume = sum(units[ref] * scope[ref] for ref in recipes)
                model.add(volume >= ceil(2 * limits['minimum']))
                if limits.get('maximum') is not None:
                    model.add(volume <= floor(2 * limits['maximum']))
    # Credits are direct or half-set overlap. Never round unsupported source credit.
    gaps, improved, losses = {}, {}, []
    for row in targets:
        key = row['muscle']
        units = coefficients(key)
        volume = sum(units[ref] * weekly[ref] for ref in recipes)
        # With equal shortfall, avoid losing extra work on other targeted muscles.
        # Do not reward increasing a muscle already within its preferred range.
        original = floor(2 * row['actual'])
        loss = model.new_int_var(0, original, '')
        model.add(loss >= original - volume)
        losses.append(loss)
        lower = row['preferredMinimum']
        if row['preferredMaximum'] is not None:
            model.add(volume <= floor(2 * (row['preferredMaximum'] + row['excess'])))
        if not row['shortfall']:
            model.add(volume >= ceil(2 * lower))
            continue
        gap = model.new_int_var(0, ceil(2 * lower), '')
        model.add_max_equality(gap, [0, ceil(2 * lower) - volume])
        gaps[key] = gap
        gain = model.new_bool_var('')
        model.add(volume > floor(2 * row['actual'])).only_enforce_if(gain)
        direct = sum(weekly[ref] for ref, credit in units.items() if credit == 2)
        model.add(direct > floor(audit['weeklyVolume'][key]['direct'])).only_enforce_if(gain)
        improved[key] = gain

    return improved, gaps, sum(losses)


def _balance_cost(model, policy, audit, templates, weekly, counts, day_count):
    recipes = weekly.keys()
    balance = []
    if 'source_balance' in (policy.get('objectiveOrder') or []):
        for rule in policy['executionRules']:
            if rule['kind'] != 'coverageBalance':
                continue
            scopes = [weekly] if rule['scope'] == 'weekly' else [
                {ref: counts[i, ref] for ref in recipes} for i in range(day_count)]
            for scope in scopes:
                first, second = [sum(scope[ref] for ref in recipes if role in templates[ref]['satisfiesCoverage'])
                    for role in (rule['first'], rule['second'])]
                delta = model.new_int_var(0, audit['weeklyWorkingSets'], '')
                model.add(delta >= second - first)
                if rule.get('relationship') != 'first_not_less_than_second':
                    model.add(delta >= first - second)
                balance.append(delta)
    return sum(balance)


def _placement_goals(model, policy, definitions, templates, counts, present, days, limit):
    """Spread physical work and avoid shared heavy prime movers before ordering blocks."""
    heavy = {ref: session_balance_count([item], definitions, 'session_heavy_exercise_balance')
             for ref, item in templates.items()}
    if len(days) < 2:
        return
    refs = [ref for ref, value in heavy.items() if value]
    for metric in policy.get('objectiveOrder') or []:
        if metric in ('session_heavy_set_balance', 'session_heavy_exercise_balance', 'session_set_balance'):
            if metric != 'session_set_balance' and (not refs or None in heavy.values()):
                continue
            variables = counts if metric.endswith('set_balance') else present
            selected = templates if metric == 'session_set_balance' else refs
            totals = [sum(variables[i, ref] for ref in selected) for i in range(len(days))]
            spread = model.new_int_var(0, limit, metric)
            for a, b in combinations(totals, 2):
                model.add(spread >= a - b)
                model.add(spread >= b - a)
            yield spread
        elif metric == 'execution_order' and None not in heavy.values():
            profiles = {ref: execution_interference_profile([definitions[ref]], [1],
                templates[ref]['satisfiesCoverage'], policy) for ref in refs}
            if not all(profile['primaryKnown'] for profile in profiles.values()):
                continue
            costs = {'heavy_direct': [], 'heavy_support': []}
            for a, b in combinations(refs, 2):
                first, second = profiles[a], profiles[b]
                direct = first['primary'].keys() & second['primary'].keys()
                shared = ((first['primary'].keys() | first['supporting'].keys())
                          & (second['primary'].keys() | second['supporting'].keys()))
                if not shared:
                    continue
                for i in range(len(days)):
                    together = model.new_bool_var('')
                    model.add(together >= present[i, a] + present[i, b] - 1)
                    costs['heavy_direct'].append(len(direct) * together)
                    costs['heavy_support'].append(len(shared - direct) * together)
            for name in execution_interference_metric_names(policy):
                if costs.get(name):
                    yield sum(costs[name])


def _model(cp, days, audit, policy, definitions, targets, *, pool=None, required=(), flexible=False):
    recipes, credits = _recipes(days, audit)
    if not recipes:
        return None
    if pool:
        recipes, credits = pool
    model = cp.CpModel()
    present, counts, items = {}, {}, {}
    frequencies = [day['timesCompletedInAWeek'] for day in days]
    templates = {}
    for day in days:
        for item in day['exercises']:
            ref = item['definition_id']
            if ref not in templates or item['restBetweenSetsSeconds'] < templates[ref]['restBetweenSetsSeconds']:
                templates[ref] = item
    if pool:
        templates = recipes
    changes, timers = [], []
    for i, day in enumerate(days):
        existing = {item['definition_id']: item for item in day['exercises']}
        if len(existing) != len(day['exercises']):
            return None
        rests = []
        for ref, template in templates.items():
            item = items[i, ref] = existing.get(ref, template)
            approved = approved_work_set_bounds(item, definitions[ref], policy)
            declared = item.get('allocationBounds') or approved
            low = max(approved['minimum'], declared['minimum'])
            high = min(approved['maximum'], declared['maximum'])
            used = present[i, ref] = model.new_bool_var('')
            sets = counts[i, ref] = model.new_int_var(0, high, '')
            model.add(sets >= low * used)
            model.add(sets <= high * used)
            if flexible:
                seed = existing.get(ref, {}).get('numWorkSets', 0)
                model.add_hint(sets, min(seed, high))
                model.add_hint(used, int(seed > 0))
            if ref not in existing:
                changes.append(used)
            # Approximate block transitions only for shortlisting. Recompute final timers
            # after canonical ordering, which removes the last transition.
            bounds = block_recovery_bounds([item], policy, definitions)
            transition = bounds[0] if bounds else item['restAfterExerciseSeconds']
            rests.append((sets - used) * item['restBetweenSetsSeconds'] + used * transition
                + sets * (item.get('intraSetRestInSeconds') or 0))
        slots = sum(present[i, ref] for ref in recipes)
        if flexible:
            caps = [r['maximumExercises'] for r in policy['executionRules']
                    if r['kind'] == 'sessionStructure' and r.get('maximumExercises')]
            model.add(slots >= 1)
            model.add(slots <= min(caps, default=len(existing)))
        else:
            model.add(slots == len(existing))
        timers.append(sum(rests))
        for rule in policy.get('requiredCoverage', []):
            if rule['scope'] == 'eachSession':
                model.add(sum(present[i, ref] for ref in recipes
                    if rule['key'] in templates[ref]['satisfiesCoverage']) >= 1)
    weekly = {ref: sum(f * counts[i, ref] for i, f in enumerate(frequencies)) for ref in recipes}
    for ref, total in weekly.items():
        if not pool or definitions[ref]['id'] in required:
            model.add(total >= 1)
    for rule in policy.get('requiredCoverage', []):
        refs = [ref for ref in recipes if rule['key'] in templates[ref]['satisfiesCoverage']]
        if pool and rule['scope'] == 'weekly':
            model.add(sum(weekly[ref] for ref in refs) >= 1)
        if rule.get('minimumWeeklySets'):
            model.add(sum(weekly[ref] for ref in refs) >= rule['minimumWeeklySets'])
        if rule.get('minimumSessions') and refs:
            visits = []
            for i, frequency in enumerate(frequencies):
                included = model.new_bool_var('')
                model.add_max_equality(included, [present[i, ref] for ref in refs])
                visits.append(frequency * included)
            model.add(sum(visits) >= rule['minimumSessions'])
    if any(not float(2 * value).is_integer() for row in credits.values() for value in row.values()):
        return None
    if pool:
        _muscle_goals(model, policy, audit, [], credits, counts, weekly, len(days))
        return model, items, counts, present, weekly, timers
    improved, gaps, loss = _muscle_goals(model, policy, audit, targets, credits, counts, weekly, len(days))
    peak = model.new_int_var(0, 10**7, '')
    model.add_max_equality(peak, timers)
    # Prefer separating newly repeated prescriptions, including across the week boundary.
    adjacent = []
    scheduled = [(i, date) for i, day in enumerate(days) for date in day.get('trainingDays', [])]
    for ref in recipes:
        if sum(any(x['definition_id'] == ref for x in day['exercises']) for day in days) != 1:
            continue
        if not any(credits[ref].get(key) == 1 for key in improved):
            continue
        for (i, a), (j, b) in combinations(scheduled, 2):
            distance = min(abs(a - b), 7 - abs(a - b))
            if i != j and distance < MAX_CALENDAR_GAP:
                repeated = model.new_bool_var('')
                model.add(repeated >= present[i, ref] + present[j, ref] - 1)
                adjacent.append((MAX_CALENDAR_GAP - distance) * repeated)
    balance = _balance_cost(model, policy, audit, templates, weekly, counts, len(days))
    return model, items, counts, present, sum(weekly.values()), improved, gaps, (
        loss, balance, sum(adjacent), peak, sum(changes))


def _solve_goals(cp, probe, goals, solution=None, *, first_budget=0.12, refinement_budget=0.12):
    for goal in goals:
        if isinstance(goal, int):
            continue
        solver = cp.CpSolver()
        solver.parameters.num_search_workers = 1
        solver.parameters.max_deterministic_time = first_budget if solution is None else refinement_budget
        solver.parameters.max_time_in_seconds = 3.0 if solution is None and first_budget > 0.12 else 1.0
        probe.minimize(goal)
        status = solver.solve(probe)
        if status not in (cp.OPTIMAL, cp.FEASIBLE):
            break
        solution = solver
        probe.add(goal <= solver.value(goal))
    return solution


def _place_prescriptions(cp, probe, solution, days, items, counts, present, policy, definitions, limit, ties):
    """Only permute prescribed doses across equally frequent sessions, never reallocate them."""
    templates = {ref: item for (_, ref), item in items.items()}
    goals = tuple(_placement_goals(probe, policy, definitions, templates, counts, present, days, limit))
    if not goals:
        return solution
    # _recipes already checked the other prescription fields. Only the outgoing
    # transition is recalculated from the final order.
    groups = defaultdict(list)
    for (i, ref), item in items.items():
        key = (ref, days[i]['timesCompletedInAWeek'], item['restBetweenSetsSeconds'], item.get('shortCue'))
        groups[key].append(counts[i, ref])
    for variables in groups.values():
        frequencies = Counter(solution.value(var) for var in variables)
        if len(frequencies) == 1:
            for var in variables:
                probe.add(var == solution.value(var))
            continue
        by_dose = defaultdict(list)
        for var in variables:
            choices = {dose: probe.new_bool_var('') for dose in frequencies}
            probe.add_exactly_one(choices.values())
            probe.add(var == sum(dose * used for dose, used in choices.items()))
            for dose, used in choices.items():
                by_dose[dose].append(used)
        for dose, matches in by_dose.items():
            probe.add(sum(matches) == frequencies[dose])
    return _solve_goals(cp, probe, (*goals, *ties), solution)


def _dose_objectives(model, tier, policy, credits, templates, weekly):
    """Integer half-set shortfalls, normalized and grouped as in goal_programming_costs."""
    from fractions import Fraction
    from math import lcm
    from .programming_policy import goal_total_weights

    gaps, scales = [], []
    for goal in tier:
        kind, _, key = goal['metric'].partition(':')
        if kind == 'coverage':
            actual = 2 * sum(value for ref, value in weekly.items() if key in templates[ref]['satisfiesCoverage'])
            target = -2 * goal['target']
            terms = [0, int(target) - actual]
        else:
            limits = policy['auditTargets']['weeklyEffectiveSets'][key]
            actual = sum(int(2 * credits[ref].get(key, 0)) * value for ref, value in weekly.items())
            target = 2 * limits['preferredMinimum']
            terms = [0, ceil(target) - actual]
            if limits.get('preferredMaximum') is not None:
                terms.append(actual - floor(2 * limits['preferredMaximum']))
        gap = model.new_int_var(0, 10**5, '')
        model.add_max_equality(gap, terms)
        gaps.append(gap)
        scales.append(Fraction(1, 2) / Fraction(str(goal['scale'])))
    weights = [scale * weight for scale, weight in zip(scales, goal_total_weights(tier))]
    unit = lcm(*(w.denominator for w in weights + scales))
    total = sum(int(unit * w) * gap for w, gap in zip(weights, gaps))
    worst = model.new_int_var(0, 10**9, '')
    model.add_max_equality(worst, [int(unit * w) * gap for w, gap in zip(scales, gaps)])
    return total, worst, unit


def _heavy_placement(model, days, counts, present, weekly, definitions):
    """Improve heavy-set spread without buying it with lost doses or visits."""
    heavy = {r for r in weekly if definitions[r].get('exerciseCategory') == 'HEAVY_COMPOUND'}
    previous = [{x['definition_id']: x['numWorkSets'] for x in day['exercises']} for day in days]
    old = [sum(n for r, n in doses.items() if r in heavy) for doses in previous]
    old_visits = [len(heavy.intersection(doses)) for doses in previous]
    if max(old) - min(old) < 2:
        return None
    changed = []
    for r in weekly:
        model.add(weekly[r] == sum(d.get(r, 0) for d in previous))
        model.add(sum(present[i, r] for i in range(len(days))) == sum(r in d for d in previous))
        for i, d in enumerate(previous):
            if r in d:
                changed.append(1 - present[i, r])
    loads = [sum(counts[i, r] for r in heavy) for i in range(len(days))]
    visits = [sum(present[i, r] for r in heavy) for i in range(len(days))]
    gap = model.new_int_var(0, max(old) - min(old) - 1, 'heavy_set_spread')
    slots = model.new_int_var(0, max(old_visits) - min(old_visits), 'heavy_visit_spread')
    for i, j in combinations(range(len(days)), 2):
        for values, limit in ((loads, gap), (visits, slots)):
            model.add(values[i] - values[j] <= limit)
            model.add(values[j] - values[i] <= limit)
    return gap, slots, sum(changed)


def practical_week(baseline, policy, equipment, *, alternatives=(), history=(), preserve_met=False, strategy=None, balance_pairs=(), balance_tolerance=0):
    """Propose, never approve, a straight-set week from compatible audited menus.

    Keep the calendar. Portfolio probes may use fewer slots or fill authorized capacity. Only use audited per-set credits and
    prescriptions. The caller must re-audit the result and review membership changes.
    """
    from .programming_policy import resolve_exercise_choices
    tiers = policy.get('objectiveTiers')
    draft = baseline['submittedDraft']
    days = draft['workouts']
    from .week_resilience import probe_stages
    rebalance = strategy == 'heavy_balance'
    robust = rebalance or strategy in ('resilience', 'support_relief', 'profile_swap')
    stages = probe_stages(policy)
    legacy_order = (policy.get('objectiveOrder') or [])[:2] == ['goal_tier_0', 'workload_economy']
    if (not tiers or not tiers[0] or not (stages if robust else legacy_order) or len(days) < 2
            or any(day['timesCompletedInAWeek'] != 1 for day in days)):
        return None
    for goal in tiers[0]:
        kind, _, key = goal['metric'].partition(':')
        if kind == 'weekly_volume' and not goal['target']:
            if policy['auditTargets']['weeklyEffectiveSets'].get(key, {}).get('preferredMinimum') is not None:
                continue
        if kind != 'coverage' or goal['target'] > 0:
            return None
    try:
        from ortools.sat.python import cp_model
    except ImportError:
        return None
    definitions = library_definitions_by_reference(equipment)
    templates, credits, ranges = {}, {}, {}
    for menu in (baseline, *alternatives):
        sessions = menu['submittedDraft']['workouts']
        recipes, values = _recipes(sessions, menu['audit'])
        if not recipes:
            return None
        for day in sessions:
            for item in day['exercises']:
                ref = item['definition_id']
                source = templates.setdefault(ref, item)
                if (robust or balance_pairs) and menu is not baseline and all(
                        item.get(k) and source.get(k) and item[k] <= source[k] for k in ('minReps', 'maxReps')
                ) and (item['minReps'], item['maxReps']) != (source['minReps'], source['maxReps']):
                    ignored = {'numWorkSets', 'minReps', 'maxReps', 'restAfterExerciseSeconds'}
                    if all(item.get(k) == source.get(k) for k in (item.keys() | source.keys()) - ignored):
                        ranges.setdefault(ref, item)
                credits.setdefault(ref, values[ref])
    if rebalance:
        # Keep the qualified pool fixed. An alternative may contribute a
        # reviewed accessory rep band, never a new lift or a shorter range.
        original = {x['definition_id'] for day in days for x in day['exercises']}
        templates = {ref: item for ref, item in templates.items() if ref in original}
        credits = {ref: credits[ref] for ref in templates}
        ranges = {ref: item for ref, item in ranges.items() if ref in original
                  and definitions[ref].get('exerciseCategory') != 'HEAVY_COMPOUND'
                  and item['maxReps'] - item['minReps'] >= templates[ref]['maxReps'] - templates[ref]['minReps']}
    required = resolve_exercise_choices(policy, equipment)['required']
    if not required <= {definitions[ref]['id'] for ref in templates}:
        return None
    audit = baseline['audit']
    problem = _model(cp_model, days, audit, policy, definitions, [], pool=(templates, credits), required=required,
        flexible=strategy is not None)
    if not problem:
        return None
    model, items, counts, present, weekly, timers = problem
    work = sum(weekly.values())
    if strategy == 'session_budget' or robust:
        from .session_budget import compact_goals
        if any(not x.get('minReps') or not x.get('maxReps') or x.get('durationSeconds') for x in items.values()):
            return None
        total, worst, unit = _dose_objectives(model, tiers[0], policy, credits, templates, weekly)
        priorities, switches = compact_goals(model, days, items, counts, present, weekly, policy, definitions, history, total, work,
            balance_pairs=balance_pairs, ranges=ranges, robust=robust, tolerance=balance_tolerance, rebalance_heavy=rebalance)
        if rebalance:
            placement = _heavy_placement(model, days, counts, present, weekly, definitions)
            if placement is None:
                return None
        if robust:
            from .week_resilience import resilience_goals
            evidence = {row['reference']: row for row in history}
            risk, overlap, runway = resilience_goals(model, days, items, counts, weekly, policy,
                credits, definitions, evidence)
            # Retain the approved dose and economy stages. Secondary probes
            # never change a requirement, including a hard balance rule.
            if strategy == 'support_relief':
                from .week_resilience import support_overlap
                previous = sum(support_overlap(day, definitions) for day in days)
                if not previous:
                    return None
                model.add(overlap < previous)
                # Compare placement and dose, not documentation completeness.
                # An unannotated replacement is not evidence of less fatigue.
                original = {x['definition_id'] for day in days for x in day['exercises']}
                for ref, count in weekly.items():
                    model.add(count >= 1 if ref in original else count == 0)
                # Isolate a support-versus-role tradeoff without shifting a
                # muscle shortfall to a different target.
                met = [row for row in audit['volumePreferenceEvidence']['weekly']
                       if row.get('status') == 'within_preferred' and row.get('preferredMinimum') is not None]
                _muscle_goals(model, policy, audit, met, credits, counts, weekly, len(days))
            elif stages[0].startswith('goal_tier_0_') and all(not r['shortfall'] and not r['excess'] for r in
                   audit['volumePreferenceEvidence']['weekly']) and all(
                    g['metric'].startswith('weekly_volume:') or
                    audit['weeklyCoverageSets'].get(g['metric'][9:], 0) >= -g['target'] for g in tiers[0]):
                model.add(total == 0)
            _, _, _, ranges_changed, balance, _, recovery = priorities
            modelled = dict(goal_tier_0_total=total, goal_tier_0_worst=worst,
                            workload_economy=work, source_balance=balance)
            concentration = 0
            if strategy == 'profile_swap':
                from .profile_selection import substitution_goals
                concentration = substitution_goals(model, days, templates, weekly, counts, definitions,
                                                   policy, required, history)
                if concentration is None:
                    return None
            priorities = (*(modelled[k] for k in stages), risk, runway, concentration, overlap, ranges_changed, recovery)
            if rebalance:
                gap, slots, changes = placement
                priorities = (gap, slots, ranges_changed, overlap, changes, recovery)
        elif balance_pairs:
            # A focused proposal must not buy symmetry by shifting the shortfall.
            model.add(total == 0)
        solution = _solve_goals(cp_model, model, priorities, first_budget=1.0)
        if solution is None:
            return None
        for (i, ref), item in items.items():
            if ref in switches and solution.value(switches[ref]):
                items[i, ref] = dict(item, minReps=ranges[ref]['minReps'], maxReps=ranges[ref]['maxReps'])
        ordered = _ordered_solution(solution, days, counts, items, draft, policy, equipment, history)
        if rebalance:
            from .session_budget import fit_transitions, within_budget
            if (not all(fit_transitions(old, new, policy, definitions)
                        for old, new in zip(days, ordered['workouts']))
                    or not within_budget(days, ordered['workouts'])):
                return None
        return ordered
    if preserve_met:
        met = [row for row in audit['volumePreferenceEvidence']['weekly']
               if row['status'] == 'within_preferred' and row.get('preferredMinimum') is not None]
        _muscle_goals(model, policy, audit, met, credits, counts, weekly, len(days))
    total, worst, unit = _dose_objectives(model, tiers[0], policy, credits, templates, weekly)
    goals = (total, worst) if policy.get('goalAggregation') == 'total_then_worst' else (worst, total)
    limit = sum(max(approved_work_set_bounds(item, definitions[ref], policy)['maximum']
        for ref, item in templates.items()) * len(day['exercises']) for day in days)
    if strategy:
        limit = max(limit, len(days) * len(templates) * max(
            approved_work_set_bounds(item, definitions[ref], policy)['maximum'] for ref, item in templates.items()))
    balance = _balance_cost(model, policy, {'weeklyWorkingSets': limit}, templates, weekly, counts, len(days))
    # Prefer familiar anchors, not one lift repeated every day or a different
    # untried variant in every slot. Never infer a starting weight from frequency.
    familiar = {row['reference'] for row in history
        if any(source.get('sourceMovementRelation') == 'same_definition'
               and source.get('matchingConfigurationPerformanceCount', 0) > 0
               for source in row.get('candidateConfigurationHistory', {}).get('sources', []))}
    capped = {row['reference'] for row in history
        if row.get('loadHeadroom', {}).get('observedAtCurrentEquipmentMaximum') is True}
    repeats, untested, paired = [], [], []
    for ref, item in templates.items():
        visits = sum(present[i, ref] for i in range(len(days)))
        repeated = model.new_bool_var('')
        model.add(visits < len(days)).only_enforce_if(repeated.Not())
        repeats.append(repeated)
        if ref not in familiar or ref in capped:
            untested.append(visits)
        if item.get('intraSetRestInSeconds') is not None:
            paired.append(weekly[ref])
    peak = model.new_int_var(0, 10**7, '')
    model.add_max_equality(peak, timers)
    # Account for documented support across heavy AND moderate blocks. The
    # adjacency pass alone cannot undo a day overloaded with shared support.
    from .programming_guidelines import execution_supporting_muscles
    support = defaultdict(list)
    for ref in templates:
        for muscle in execution_supporting_muscles(definitions[ref]) or ():
            support[muscle].append(ref)
    collisions = []
    for refs in support.values():
        if len(refs) < 2:
            continue
        for i in range(len(days)):
            overlap = model.new_int_var(0, len(refs), '')
            model.add_max_equality(overlap, [0, sum(present[i, ref] for ref in refs) - 1])
            penalty = model.new_int_var(0, len(refs)**2, '')
            model.add_multiplication_equality(penalty, [overlap, overlap])
            collisions.append(penalty)
    # Spread direct work across the available sessions instead of stacking
    # multiple exercises for one target while leaving another day empty.
    duplicates = []
    for key in policy['auditTargets']['weeklyEffectiveSets']:
        direct = [ref for ref in templates if credits[ref].get(key) == 1]
        if len(direct) > 1:
            for i in range(len(days)):
                extra = model.new_int_var(0, len(direct), '')
                model.add_max_equality(extra, [0, sum(present[i, ref] for ref in direct) - 1])
                duplicates.append(extra)
    if strategy:
        from .week_quality import portfolio_goals
        priorities = portfolio_goals(model, strategy, days, templates, definitions, counts, present,
            weekly, history, limit, work, peak, timers, total, unit, balance, collisions, duplicates)
        solution = _solve_goals(cp_model, model, priorities, first_budget=0.45)
        if solution is None:
            return None
        return _ordered_solution(solution, days, counts, items, draft, policy, equipment, history)
    side_peak = model.new_int_var(0, limit, '')
    for i in range(len(days)):
        model.add(side_peak >= sum(counts[i, ref] for ref, item in templates.items()
            if item.get('intraSetRestInSeconds') is not None))
    shared_peak = model.new_int_var(0, len(templates), '')
    heavy_peak = model.new_int_var(0, len(templates), '')
    short_repeats = []
    for i, j in combinations(range(len(days)), 2):
        shared, heavy_shared = [], []
        for ref in templates:
            same = model.new_bool_var('')
            model.add(same >= present[i, ref] + present[j, ref] - 1)
            shared.append(same)
            if definitions[ref].get('exerciseCategory') == 'HEAVY_COMPOUND':
                heavy_shared.append(same)
            if ref not in familiar and len(days[i].get('trainingDays', [])) == len(days[j].get('trainingDays', [])) == 1:
                distance = abs(days[i]['trainingDays'][0] - days[j]['trainingDays'][0])
                short_repeats.append((MAX_CALENDAR_GAP - min(distance, 7 - distance)) * same)
        model.add(shared_peak >= sum(shared))
        model.add(heavy_peak >= sum(heavy_shared))
    placement = tuple(_placement_goals(model, policy, definitions, templates, counts, present, days, limit))
    solution = _solve_goals(cp_model, model, (*goals, work, balance,
        sum(repeats) + sum(untested), sum(repeats), sum(paired), sum(collisions), sum(duplicates), side_peak, heavy_peak,
        *placement, shared_peak, sum(short_repeats), peak, sum(timers)), first_budget=1.0)
    if solution is None:
        return None
    return _ordered_solution(solution, days, counts, items, draft, policy, equipment, history)


def _ordered_solution(solution, days, counts, items, draft, policy, equipment, history):
    proposed = [dict(day, exercises=[]) for day in days]
    for (i, ref), count in counts.items():
        if solution.value(count):
            proposed[i]['exercises'].append(dict(items[i, ref], numWorkSets=solution.value(count)))
    return canonical_execution_order_draft(dict(draft, workouts=proposed), policy, equipment, history=history)


def coordinated_weeks(baseline, policy, equipment, stats):
    """Probe the current workload and neighboring smaller workloads without new model calls."""
    audit, draft = baseline['audit'], baseline['submittedDraft']
    targets = audit.get('volumePreferenceEvidence', {}).get('weekly', [])
    if (any(row['actual'] is None for row in targets)
            or sum(row['shortfall'] > 0 for row in targets) < 2):
        return
    days = draft['workouts']
    timers = weekly_timers(days)
    if not timers:
        return
    try:
        from ortools.sat.python import cp_model
    except ImportError:
        return
    definitions = library_definitions_by_reference(equipment)
    problem = _model(cp_model, days, audit, policy, definitions, targets)
    if not problem:
        return
    model, items, counts, present, work, improved, gaps, tie_breakers = problem
    bounds = prescribed_time_bounds(days)
    priorities = sorted((row for row in targets if row['shortfall']), key=lambda row: -row['shortfall'])
    pairs = list(islice(combinations([row['muscle'] for row in priorities], 2), MAX_FOCUS_PAIRS))
    seen = set()
    for reduction, pair in product((1, 0), pairs):
        probe = model.clone()
        probe.add(work == audit['weeklyWorkingSets'] - reduction)
        for key in pair:
            probe.add(improved[key] == 1)
        goals = (sum(gaps[key] for key in pair), sum(gaps.values()), *tie_breakers)
        solution = _solve_goals(cp_model, probe, goals[:-1])
        if solution is None:
            continue
        solution = _solve_goals(cp_model, probe.clone(), goals[-1:], solution)
        solution = _place_prescriptions(cp_model, probe, solution, days, items, counts, present,
            policy, definitions, audit['weeklyWorkingSets'], goals[-2:])
        proposed = [dict(day, exercises=[]) for day in days]
        for (i, ref), count in counts.items():
            if solution.value(count):
                proposed[i]['exercises'].append(dict(items[i, ref], numWorkSets=solution.value(count)))
        stats['coordinatedWeeksExamined'] += 1
        ordered = canonical_execution_order_draft(dict(draft, workouts=proposed), policy, equipment)
        if ordered is None:
            continue
        peak, total = weekly_timers(ordered['workouts'])
        if peak > timers[0] or total > timers[1]:
            continue
        if bounds:
            revised = prescribed_time_bounds(ordered['workouts'])
            if not revised or max(high for _, high in revised) > max(high for _, high in bounds):
                continue
        identity = tuple(tuple((item['definition_id'], item['numWorkSets']) for item in day['exercises'])
            for day in ordered['workouts'])
        if identity in seen:
            continue
        seen.add(identity)
        stats['auditsAttempted'] += 1
        yield 'coordinated', ordered


def frontier_options(coordinated):
    """Keep distinct low-gap and lower-work choices, rather than many placements of one dose."""
    def rank(choice):
        facts = choice['weeklyTradeoff']
        return (facts['totalShortfall'], sum(facts['increasedShortfalls'].values()), len(facts['increasedShortfalls']),
            choice['audit']['weeklyWorkingSets'], weekly_timers(choice['submittedDraft']['workouts']))

    if not coordinated:
        return {}
    balanced = min(coordinated, key=rank)
    options = {'balanced': balanced}
    compact = min(coordinated, key=lambda option: (option['audit']['weeklyWorkingSets'], rank(option)))
    if compact['audit']['weeklyWorkingSets'] < balanced['audit']['weeklyWorkingSets']:
        options['compact'] = compact
    return options
