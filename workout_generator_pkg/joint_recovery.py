"""Bounded joint search over audited straight-set recipes, doses, days and sequence."""
from collections import Counter
from math import ceil
from itertools import combinations

from .programming_guidelines import (block_recovery_bounds, execution_block_priority,
    execution_order_is_admissible, execution_block_order_key, execution_order_predecessors)
from .programming_policy import execution_order_phase, resolve_exercise_choices
from .progression_runway import progression_evidence
from .recipe_contracts import library_definitions_by_reference
from .session_budget import day_budget, within_budget
from .session_estimates import (SETUP_SECONDS, assess, equipment_key, fits_time, priority_load, recovery_edges,
    time_terms, tissue_weights)
from .weekly_frontier import _model, _recipes, _solve_goals


def _schedule(model, refs, definitions, policy, items, used, weights, evidence):
    """Each selected movement is a node on one path; skipped nodes self-loop."""
    positions, arcs, last, switches, adjacency, priority = {}, [], {}, [], [], []
    phase = {r: execution_order_phase(execution_block_priority([definitions[r]], policy), policy) for r in refs}
    roles = [items[r]['satisfiesCoverage'] for r in refs]
    predecessors = execution_order_predecessors(roles, policy)
    gear = {r: equipment_key(definitions[r]) for r in refs}
    for i, r in enumerate(refs, 1):
        first, last[r] = model.new_bool_var(''), model.new_bool_var('')
        arcs.extend([(0, i, first), (i, 0, last[r]), (i, i, used[r].Not())])
        positions[r] = model.new_int_var(0, len(refs)-1, '')
        model.add(positions[r] == 0).only_enforce_if(first)
        model.add(positions[r] == 0).only_enforce_if(used[r].Not())
        priority.append(positions[r] * priority_load(definitions[r], evidence.get(r, {}), items[r]))
    for i, r in enumerate(refs):
        for j in predecessors[i]:
            a = refs[j]
            model.add(positions[a] < positions[r]).only_enforce_if([used[a], used[r]])
        for j, s in enumerate(refs):
            if r == s or phase[r] > phase[s]:
                continue
            edge = model.new_bool_var('')
            arcs.append((i+1, j+1, edge))
            model.add(positions[s] == positions[r]+1).only_enforce_if(edge)
            if gear[r] != gear[s]:
                switches.append(edge)
            adjacency.append(edge * sum((weights[r] & weights[s]).values()))
    model.add_circuit(arcs)
    return positions, last, sum(switches), sum(adjacency), sum(priority)


def joint_week(baseline, policy, equipment, alternatives, history, *, relief=False):
    try:
        from ortools.sat.python import cp_model as cp
    except ImportError:
        return None
    draft = baseline['submittedDraft']
    days = draft['workouts']
    selection = baseline.get('semanticSelection') or {}
    if (selection.get('fixedWorkouts') or selection.get('mode') != 'selected_menu'
            or not recovery_edges(days) or any(day.get('timesCompletedInAWeek') != 1 for day in days)):
        return None
    templates, credits = {}, {}
    for menu in [baseline, *alternatives]:
        workouts = menu['submittedDraft']['workouts']
        recipes, values = _recipes(workouts, menu['audit'])
        if not recipes:
            return None
        for day in workouts:
            for x in day['exercises']:
                if (not x.get('allocationBounds') or x.get('workSetTemplate') or x.get('repDurationSeconds')
                        or not x.get('minReps') or not x.get('maxReps') or x.get('durationSeconds')):
                    return None
                r = x['definition_id']
                templates.setdefault(r, x)
                credits.setdefault(r, values[r])
    refs = sorted(templates)
    if not refs or len(refs) > 30 or len(days) > 7 or not all(d.get('exercises') for d in days):
        return None
    defs = library_definitions_by_reference(equipment)
    required = resolve_exercise_choices(policy, equipment)['required']
    if not required <= {defs[r]['id'] for r in refs}:
        return None
    problem = _model(cp, days, baseline['audit'], policy, defs, [], pool=(templates, credits),
                     required=required, flexible=True)
    if not problem:
        return None
    model, items, counts, present, weekly, _ = problem
    baseline_items = [x for d in days for x in d['exercises']]
    original = Counter()
    for x in baseline_items:
        original[x['definition_id']] += x['numWorkSets']
    total = sum(original.values())
    evidence = {row['reference']: row for row in history}
    profiles = {r: progression_evidence(evidence.get(r, {}), templates[r]) for r in refs}
    from .week_quality import UNFAMILIAR_REVIEW_SETS, demands
    novel = {r for r in refs if demands(defs[r]) and not profiles[r]['comparableDates']}
    flagged = {x['definition_id'] for x in baseline_items
               if x['definition_id'] in novel and x['numWorkSets'] > UNFAMILIAR_REVIEW_SETS}
    if relief and not flagged:
        return None
    pressure = assess(days, defs, history, policy)
    weights = {r: Counter(tissue_weights(defs[r])) for r in refs}
    tissues = sorted(set().union(*weights.values()))
    # Preserve development work, target credits and historical progression
    # opportunities. Different qualified movements may supply the same role.
    for rule in policy['requiredCoverage']:
        key = rule['key']
        matches = [r for r in refs if key in templates[r]['satisfiesCoverage']]
        if rule.get('intent') == 'development' or rule['scope'] == 'weekly':
            # Only offer a one-set trade on roles supplied by a flagged
            # exercise. Explicit minimums remain enforced by the base model.
            allowance = int(relief and not flagged.isdisjoint(matches))
            model.add(sum(weekly[r] for r in matches) >= sum(original[r] for r in matches) - allowance)
    for k, bounds in policy.get('auditTargets', {}).get('weeklyEffectiveSets', {}).items():
        if bounds.get('preferredMinimum'):
            credit = {r: int(2 * credits[r].get(k, 0)) for r in refs}
            floor = sum(credit[r] * original[r] for r in refs)
            if relief:
                floor = min(floor, ceil(2 * bounds['preferredMinimum']))
            model.add(sum(credit[r] * weekly[r] for r in refs) >= floor)
    # Do not buy an apparent recovery gain by simply deleting training.
    model.add(sum(weekly.values()) == total)
    available = [r for r in refs if profiles[r]['runway'] == 'available']
    model.add(sum(weekly[r] for r in available) >= sum(original[r] for r in available))
    for key in ('cost', 'confidenceCost'):
        old = sum(original[r]*profiles[r][key] for r in refs)
        model.add(total * sum(weekly[r]*profiles[r][key] for r in refs) <= old * sum(weekly.values()))
    heavy = [r for r in refs if defs[r].get('exerciseCategory') == 'HEAVY_COMPOUND']
    old_heavy = [sum(x['numWorkSets'] for x in day['exercises'] if x['definition_id'] in heavy) for day in days]
    orders, transitions, loads, exposures = [], {}, [], {}
    switches, local, late, cut, carry = [], [], [], [], []
    cap = pressure['peak']
    if not cap:
        return None
    rep_totals = [[], []]
    if relief:
        # Keep unfamiliar repeated movements distributed, even for isolation work.
        visits = Counter(x['definition_id'] for x in baseline_items)
        for r in refs:
            if visits[r] > 1 and not profiles[r]['comparableDates']:
                model.add(sum(present[i, r] for i in range(len(days))) >= visits[r])
    for i, day in enumerate(days):
        old_time = pressure['timing'][i]
        if not old_time:
            return None
        n, timer, paired, ramp, low, high = day_budget(day)
        used = {r: present[i, r] for r in refs}
        dose = {r: counts[i, r] for r in refs}
        current = {r: items[i, r] for r in refs}
        model.add(sum(dose.values()) <= n)
        model.add(sum(used.values()) <= len(day['exercises']))
        loads.append(sum(dose[r] for r in heavy))
        model.add(sum(dose[r] for r in refs if current[r].get('intraSetRestInSeconds') is not None) <= paired)
        model.add(sum(used[r] for r in refs if current[r]['generateWarmUpSets']) <= ramp)
        order, last, changes, adj, delay = _schedule(model, refs, defs, policy, current, used, weights, evidence)
        if relief:
            for r in refs:
                if r in novel or (not profiles[r]['comparableDates'] and defs[r].get('exerciseCategory') == 'ISOLATION'):
                    model.add(dose[r] <= UNFAMILIAR_REVIEW_SETS)
            for r in novel:
                model.add(2 * order[r] + 2 <= sum(used.values())).only_enforce_if(used[r])
        orders.append(order)
        switches.append(changes)
        local.append(adj)
        late.append(delay)
        rest, timing = [], {}
        for r in refs:
            item = current[r]
            limits = block_recovery_bounds([item], policy, defs)
            if not limits:
                return None
            minimum, maximum = limits
            requested = min(maximum, max(minimum, item['restAfterExerciseSeconds']))
            active = used[r] - last[r]
            pause = transitions[i, r] = model.new_int_var(0, requested, '')
            model.add(pause >= minimum * active)
            model.add(pause <= requested * active)
            cut.append(requested * active - pause)
            rest.append((dose[r]-used[r])*item['restBetweenSetsSeconds'] + pause
                        + dose[r]*(item.get('intraSetRestInSeconds') or 0))
            timing[r] = time_terms(item, evidence.get(r, {}))
        model.add(sum(rest) <= timer)
        for k, (field, bound, seconds) in enumerate((('minReps', low, 'lowSeconds'), ('maxReps', high, 'highSeconds'))):
            reps = sum(dose[r]*current[r][field]*(2 if current[r].get('intraSetRestInSeconds') is not None else 1)
                       for r in refs)
            if relief:
                rep_totals[k].append(reps - bound)
            else:
                model.add(reps <= bound)
            model.add(sum(rest) + changes*SETUP_SECONDS + old_time['warmupSeconds'] + sum(
                dose[r]*timing[r][k] + used[r]*timing[r][2] for r in refs) <= old_time[seconds])
        for tissue in tissues:
            exposure = exposures[i, tissue] = sum(weights[r][tissue]*dose[r] for r in refs)
            model.add(exposure <= cap)
    if relief:
        for differences in rep_totals:
            model.add(sum(differences) <= 0)
    for a, b in combinations(loads, 2):
        model.add_linear_constraint(a-b, min(old_heavy)-max(old_heavy), max(old_heavy)-min(old_heavy))
    for link in pressure['recoveryLinks']:
        i, j, gap = link['source'], link['target'], link['daysApart']
        edge_terms = []
        for key in tissues:
            shared = model.new_int_var(0, cap, '')
            model.add_min_equality(shared, [exposures[i, key], exposures[j, key]])
            edge_terms.append(max(0, 4-gap)*shared)
        if relief:
            model.add(sum(edge_terms) <= link['pressure'])
        carry.extend(edge_terms)
    for link in pressure['externalLinks']:
        carry.extend(link['factor'] * exposures[link['day'], key]
                     for key in (tissues if link['general'] else link['tissues']) if key in tissues)
    model.add(sum(carry) <= pressure['carryover'] - int(relief))
    # First compare whole schedules, then minimize unnecessary timer changes.
    confidence_cost = sum(weekly[r]*profiles[r]['confidenceCost'] for r in refs)
    objectives = [sum(carry), sum(local)+sum(late), confidence_cost, sum(switches), sum(cut)]
    solution = _solve_goals(cp, model, objectives, first_budget=1.0, refinement_budget=0.6)
    if solution is None:
        return None
    proposed = []
    for i, day in enumerate(days):
        ordered = sorted((r for r in refs if solution.value(present[i,r])), key=lambda r: solution.value(orders[i][r]))
        result = [dict(items[i, r], numWorkSets=solution.value(counts[i, r]),
                       restAfterExerciseSeconds=solution.value(transitions[i, r])) for r in ordered]
        roles = [x['satisfiesCoverage'] for x in result]
        keys = [execution_block_order_key([defs[r]], requirements=policy) for r in ordered]
        if not execution_order_is_admissible(list(range(len(result))), roles, keys, policy):
            return None
        proposed.append(dict(day, exercises=result))
    if not within_budget(days, proposed, redistribute_reps=relief):
        return None
    after = assess(proposed, defs, history, policy)
    if (after['carryover'], after['adjacent']+after['late']) >= (
            pressure['carryover'], pressure['adjacent']+pressure['late']):
        return None
    if not fits_time(pressure['timing'], after['timing']):
        return None
    return dict(draft, workouts=proposed)
