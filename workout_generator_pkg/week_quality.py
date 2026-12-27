"""Transparent search heuristics for comparing weeks, never a load prescription.

All costs are ranking proxies. Missing history, movement or duration evidence
is not evidence of failure, zero fatigue, or equivalent stimuli.
"""
from collections import Counter, defaultdict
from itertools import combinations

from .programming_demands import definition_demand_facts
from .programming_guidelines import execution_supporting_muscles
from .recipe_contracts import library_definitions_by_reference
from .progression_runway import progression_evidence
from .weekly_refinement import session_recovery_seconds


# Screening threshold for a review option, never a global prescription cap.
UNFAMILIAR_REVIEW_SETS = 3


def demands(definition):
    annotated = {key for key, fact in definition_demand_facts(definition).items()
                 if fact['status'] == 'present'}
    return annotated | set(execution_supporting_muscles(definition) or ())


def directional_pairs(policy):
    """Only compare like actions across directions under an approved weekly rule."""
    for rule in policy.get('executionRules', []):
        if (rule.get('kind') != 'coverageBalance' or rule.get('scope') != 'weekly'
                or rule.get('relationship') != 'balanced'):
            continue
        a, b = rule['first'], rule['second']
        left, _, x = a.partition('_')
        right, _, y = b.partition('_')
        if x and x == y and {left, right} == {'horizontal', 'vertical'}:
            yield (a, b) if left == 'horizontal' else (b, a)


def alternative_menu(selected, eligible, equipment, policy, training_history):
    """Propose substitutions from the full admissible catalog for normal qualification.

    Muscle and configuration similarity only route candidates. Never transfer
    coverage, prescriptions or capability approvals between definitions.
    """
    from .programming_policy import resolve_exercise_choices
    definitions = library_definitions_by_reference(equipment)
    required = resolve_exercise_choices(policy, equipment)['required']
    if not set(selected) <= set(eligible):
        return None
    from .profile_selection import alternatives, hints
    if any(hints(definitions[ref]) for ref in selected):
        evidence = []
        if training_history is not None:
            refs = sorted(ref for ref in set(eligible) if hints(definitions[ref]))
            for i in range(0, len(refs), 50):
                evidence.extend(training_history.evidence(
                    {'definition_ids': refs[i:i+50], 'session_limit': 6}, equipment)['exercises'])
        swaps = alternatives(selected, eligible, definitions, policy, required, evidence)
        if swaps:
            return [swaps.get(ref, ref) for ref in selected]

    def signature(ref):
        d = definitions[ref]
        return frozenset((d.get('trainingMuscles') or {}).get('primary', []))
    options = defaultdict(list)
    for ref in sorted(set(eligible) - set(selected)):
        if signature(ref):
            options[signature(ref)].append(ref)
    # Complement rather than remove a sole carrier of a required role. This
    # only shortlists definitions; the normal preparation must qualify each one.
    targets = {key for key, bounds in policy.get('auditTargets', {}).get('weeklyEffectiveSets', {}).items()
               if bounds.get('preferredMinimum')}
    slots = min((r['maximumExercises'] for r in policy.get('executionRules', [])
                 if r['kind'] == 'sessionStructure' and r.get('maximumExercises')), default=0)
    spare = slots * (policy.get('sessionsPerWeek') or 0) - len(selected)
    if spare > 0 and targets:
        represented = {signature(ref) & targets for ref in selected}
        def setup(d):
            return d.get('equipmentId'), frozenset(d.get('requiredAccessoryEquipmentIds') or [])
        setups = {setup(definitions[ref]) for ref in selected}
        complements = {}
        for original in selected:
            source = definitions[original]
            primary = signature(original) & targets
            if len(primary) != 1:
                continue
            for muscles, refs in options.items():
                pair = muscles & targets
                if len(pair) != 2 or pair in represented or not primary < pair:
                    continue
                for ref in refs:
                    other = definitions[ref]
                    if any(source.get(k) != other.get(k) for k in ('exerciseCategory', 'exerciseType')):
                        continue
                    rank = (source.get('equipmentId') != other.get('equipmentId'),
                            setup(other) not in setups, len(muscles - targets), ref)
                    if pair not in complements or rank < complements[pair]:
                        complements[pair] = rank
        if complements:
            return list(selected) + [row[-1] for row in sorted(complements.values())[:min(2, spare)]]
    candidates = sorted({ref for original in selected for ref in options[signature(original)]})
    if not candidates:
        return None
    evidence = {}
    if training_history is not None:
        for i in range(0, len(candidates), 20):
            rows = training_history.evidence({'definition_ids': candidates[i:i+20]}, equipment)['exercises']
            evidence.update({row['reference']: progression_evidence(row, {}) for row in rows})
    menu = list(selected)
    for i, original in enumerate(selected):
        source = definitions[original]
        if source['id'] in required or hints(source):
            continue
        def rank(ref):
            other = definitions[ref]
            same_family = bool(source.get('exerciseFamilyId') and
                               source['exerciseFamilyId'] == other.get('exerciseFamilyId'))
            return (not same_family, other.get('exerciseCategory') != source.get('exerciseCategory'),
                    evidence.get(ref, {}).get('cost', 4), len(demands(other) & demands(source)), ref)
        choices = [ref for ref in options[signature(original)] if ref not in menu
                   and definitions[ref].get('exerciseType') == source.get('exerciseType')]
        if choices:
            menu[i] = min(choices, key=rank)
        if sum(a != b for a, b in zip(menu, selected)) >= max(1, len(selected) // 3):
            break
    return menu if menu != selected else None


def review_week(draft, audit, policy, equipment, history, durations=None):
    """Independent post-order pass over actual prescriptions, not solver estimates."""
    definitions = library_definitions_by_reference(equipment)
    evidence = {row['reference']: row for row in history}
    from .session_budget import exposure_flags
    exposure = exposure_flags(draft['workouts'], policy, evidence, definitions)
    days, exposures, progression = [], {}, {}
    visits = Counter()
    findings = []
    development = {rule['key'] for rule in policy['requiredCoverage'] if rule.get('intent') == 'development'}
    doses = defaultdict(list)
    from .programming_guidelines import movement_pair_evidence
    from .recipe_contracts import reviewed_execution_properties, reviewed_exercise_family_evidence
    refs = sorted({x['definition_id'] for day in draft['workouts'] for x in day['exercises']})
    family = reviewed_exercise_family_evidence(equipment, refs)['familyByReference']
    execution = reviewed_execution_properties(equipment, refs)['propertiesByReference']
    pairs = movement_pair_evidence([x for day in draft['workouts'] for x in day['exercises']], family, execution)
    overlaps = Counter()
    for day in draft['workouts']:
        roles = Counter()
        sets = ramps = heavy = paired = changes = late = novelty = 0
        resources, previous, support, families = set(), None, Counter(), Counter()
        for index, item in enumerate(day['exercises']):
            ref, n = item['definition_id'], item['numWorkSets']
            d = definitions[ref]
            profile = progression_evidence(evidence.get(ref, {}), item)
            progression[ref] = profile
            visits[ref] += 1
            doses[ref].append(n)
            roles.update(set(item['satisfiesCoverage']) & development)
            if profile['relatedCeilingRisk']:
                findings.append({'exercise': ref, 'review': 'related_equipment_ceiling_risk',
                                 **profile['relatedCeilingRisk']})
            if profile['runway'] == 'limited':
                findings.append({'exercise': ref, 'review': 'limited_load_headroom'})
            if not profile['comparableDates'] and n > UNFAMILIAR_REVIEW_SETS and demands(d):
                findings.append({'exercise': ref, 'review': 'unfamiliar_high_demand_volume'})
            if index >= len(day['exercises']) // 2 and not profile['comparableDates'] and demands(d):
                findings.append({'exercise': ref, 'review': 'late_unfamiliar_support_demand'})
            sets += n
            ramps += int(item['generateWarmUpSets'])
            heavy += n * (d.get('exerciseCategory') == 'HEAVY_COMPOUND')
            if item.get('intraSetRestInSeconds') is not None:
                paired += n
            current = (d.get('equipmentId'), tuple(sorted(d.get('requiredAccessoryEquipmentIds') or [])))
            resources.add(current)
            changes += int(previous is not None and previous != current)
            previous = current
            for key in demands(d):
                support[key] += n
            family = (d.get('reviewedExerciseFamily') or {}).get('exerciseFamilyId')
            if family:
                families[family] += 1
            if not profile['comparableDates'] and item['generateWarmUpSets']:
                novelty += n
                late += index * n
        for role, count in roles.items():
            if count > 1:
                findings.append({'role': role, 'review': 'concentrated_development_role'})
        for weekday in day.get('trainingDays', []):
            exposures[weekday] = support
        overlaps.update({key: count - 1 for key, count in families.items() if count > 1})
        inventory = [definitions[x['definition_id']]['id'] for x in day['exercises']]
        if policy.get('generalWarmupDefinitionId'):
            inventory.append(policy['generalWarmupDefinitionId'])
        observed = (durations or {}).get(tuple(sorted(inventory)), [])
        days.append(dict(observedDurationRangeSeconds=[min(observed), max(observed)] if observed else None,
            workingSets=sets, heavySets=heavy, rampUps=ramps, pairedSets=paired,
            configurations=len(resources), configurationChanges=changes, supportSets=dict(support),
            unfamiliarRampSets=novelty, lateUnfamiliarWork=late, recoverySeconds=session_recovery_seconds(day)))
    close = sum(sum((exposures[a] & exposures[b]).values()) for a, b in combinations(exposures, 2)
                if min(abs(a-b), 7-abs(a-b)) <= 2)
    gaps = {row['muscle']: row['shortfall'] + row['excess']
            for row in audit['volumePreferenceEvidence']['weekly'] if row.get('actual') is not None}
    roles = {g['metric'].split(':')[1]: max(0, -g['target'] -
        audit['weeklyCoverageSets'].get(g['metric'].split(':')[1], 0))
        for tier in policy.get('objectiveTiers', []) for g in tier if g['metric'].startswith('coverage:')}
    # Normalize by work so dropping a set is not itself a progression win.
    runway = Counter()
    penalty = 0
    for ref, counts in doses.items():
        n = sum(counts)
        runway[progression[ref]['runway']] += n
        penalty += n * progression[ref]['cost']
    return dict(runwaySets=dict(runway), runwayCost=penalty / max(1, sum(runway.values())),
        days=days, exposure=exposure, findings=findings, doseSpread=sum(max(v)-min(v) for v in doses.values()),
        visits=dict(visits), movementPairs=pairs, progression=progression, repeatedFamilies=dict(overlaps),
        closeSupportOverlap=close, muscleGaps=gaps, movementGaps=roles,
        directionalSets={a: [audit['weeklyCoverageSets'].get(k, 0) for k in (a, b)]
                         for a, b in directional_pairs(policy)},
        recoverySeconds=sum(day['recoverySeconds'] for day in days),
        peakRecoverySeconds=max(day['recoverySeconds'] for day in days),
        evidenceLimits='Recorded support and setup proxies only. Unrecorded ROM, joint angles, fatigue, setup time and current capability remain unknown.')

STRATEGIES = ('balanced', 'progression', 'compact', 'recovery', 'coverage', 'minimal')


def portfolio_goals(model, strategy, days, templates, definitions, counts, present, weekly,
                    history, limit, work, peak, timers, dose, unit, balance, collisions, duplicates):
    """Bounded tradeoff probes, not changes to approved objective precedence."""
    evidence = {row['reference']: row for row in history}
    risks, overload, ramp, paired, setup, family_cost = [], [], [], [], [], []
    profiles = {ref: progression_evidence(evidence.get(ref, {}), item) for ref, item in templates.items()}
    supports = {ref: demands(definitions[ref]) for ref in templates}
    families = defaultdict(list)
    for ref, item in templates.items():
        profile = profiles[ref]
        risks.append(profile['cost'] * weekly[ref])
        if len(days) > 2:
            repeated = model.new_bool_var('')
            model.add(sum(present[i, ref] for i in range(len(days))) < len(days)).only_enforce_if(repeated.Not())
            family_cost.append(3 * repeated)
        if item.get('intraSetRestInSeconds') is not None:
            paired.append(weekly[ref])
        family = (definitions[ref].get('reviewedExerciseFamily') or {}).get('exerciseFamilyId')
        if family:
            families[family].append(ref)
    adjacent, distribution, fourth = [], [], []
    visits = {}
    high = model.new_int_var(0, limit, '')
    for i, day in enumerate(days):
        resources = defaultdict(list)
        model.add(high >= sum(counts[i, ref] for ref in templates))
        for ref, item in templates.items():
            n, used = counts[i, ref], present[i, ref]
            resources[definitions[ref].get('equipmentId')].append(used)
            extra = model.new_int_var(0, limit, '')
            model.add_max_equality(extra, [0, n - 3])
            fourth.append(extra)
            if item.get('generateWarmUpSets'):
                ramp.append(used)
                if not profiles[ref]['comparableDates']:
                    overload.append(extra + extra * len(supports[ref]))
        for group in resources.values():
            configured = model.new_bool_var('')
            model.add_max_equality(configured, group)
            setup.append(configured)
        for group in families.values():
            if len(group) > 1:
                extra = model.new_int_var(0, limit, '')
                model.add_max_equality(extra, [0, sum(present[i, ref] for ref in group) - 1])
                family_cost.append(extra)
        for key in sorted(set().union(*supports.values())):
            refs = [ref for ref in templates if key in supports[ref]]
            total = sum(counts[i, ref] for ref in refs)
            visits[i, key] = total
            distribution.append(total)
    support_peak = model.new_int_var(0, limit, '')
    model.add_max_equality(support_peak, distribution or [0])
    calendar = [(i, date) for i, day in enumerate(days) for date in day.get('trainingDays', [])]
    for (i, a), (j, b) in combinations(calendar, 2):
        if i == j or min(abs(a-b), 7-abs(a-b)) > 2:
            continue
        for key in sorted(set().union(*supports.values())):
            shared = model.new_int_var(0, limit, '')
            model.add_min_equality(shared, [visits[i, key], visits[j, key]])
            adjacent.append(shared)
    # One point is a relative comparison unit, not a minute or a physiological threshold.
    fatigue = 4 * sum(overload) + sum(collisions) + support_peak + sum(adjacent)
    practical = sum(ramp) + sum(setup) + 3 * sum(paired) + 3 * high
    variety = sum(duplicates) + sum(family_cost)
    dose_cost = model.new_int_var(0, 10**7, '')
    model.add_division_equality(dose_cost, 1000 * dose, unit)
    penalties = {'balanced': (1, 1, 1, 1), 'progression': (1, 3, 1, 1),
                 'compact': (2, 1, 2, 1), 'recovery': (1, 1, 1, 4),
                 'minimal': (1, 1, 1, 1), 'coverage': (1, 1, 1, 1)}
    economy, progress, setup_cost, recovery = penalties[strategy]
    cost = (5 * economy * work + progress * sum(risks) + setup_cost * practical +
            recovery * fatigue + 3 * variety + balance)
    if strategy == 'minimal':
        cost += 10 * sum(fourth)
    if strategy == 'coverage':
        return (dose, work, cost, peak, sum(timers))
    return (dose_cost + cost, dose, high, peak, sum(timers))


def compare_cost(review):
    """Review candidates on actual day-level facts. Costs only rank proposals."""
    days = review['days']
    gaps = list(review['muscleGaps'].values())
    role_gaps = list(review['movementGaps'].values())
    exposure = review['exposure']
    return {
        'direction': 4 * sum(abs(a-b) for a, b in review['directionalSets'].values()),
        'distribution': 5 * (exposure['repeatedOpeners'] + len(exposure['singleDayTargets'])
            + len(exposure['repeatedHighDose'])),
        'review': 9 * len(review['findings']) + 2 * review['doseSpread'],
        'dose': 12 * sum(gaps) + 10 * max(gaps, default=0) + 25 * sum(role_gaps),
        'work': 2 * sum(d['workingSets'] + d['pairedSets'] for d in days) + 2 * max(d['workingSets'] for d in days)
            + 3 * max(d['workingSets'] + d['pairedSets'] for d in days),
        'setup': sum(d['configurationChanges'] + d['rampUps'] + d['pairedSets'] for d in days),
        'recovery': (review['recoverySeconds'] + 2 * review['peakRecoverySeconds']) / 120,
        'fatigue': review['closeSupportOverlap'] + max(d['heavySets'] for d in days)
            + max((max(d['supportSets'].values(), default=0) for d in days), default=0),
        'progression': sum(d['unfamiliarRampSets'] / 2 + d['lateUnfamiliarWork'] / 4 for d in days)
            + sum(row['cost'] * review['visits'][ref] for ref, row in review['progression'].items()),
        'complementarity': 5 * sum(n == len(days) for n in review['visits'].values()) + 3 * sum(p['status'] == 'documented_overlap' for p in review['movementPairs'])
            + sum(review['repeatedFamilies'].values()),
    }


def _variants(policy, menus):
    """Probe one numeric change at a time; a wider policy is never selectable."""
    from copy import deepcopy
    for i, rule in enumerate(policy['executionRules']):
        if rule.get('kind') == 'workSets' and not rule.get('coverageKey'):
            field = 'maximumSets'
        elif rule.get('kind') == 'sessionStructure':
            field = 'maximumExercises'
        else:
            continue
        old = rule.get(field)
        if not old:
            continue
        # Compare the stricter neighboring cap when an allowance already exists.
        delta = -1 if field == 'maximumSets' and old > 3 else 1
        if field == 'maximumSets' and old + delta < rule.get('minimumSets', 1):
            continue
        revised = deepcopy(policy)
        revised['executionRules'][i][field] = old + delta
        changed = []
        for menu in menus:
            draft = deepcopy(menu['submittedDraft'])
            if field == 'maximumSets':
                for day in draft['workouts']:
                    for item in day['exercises']:
                        bounds = item.get('allocationBounds')
                        if bounds and bounds['maximum'] == old and bounds['minimum'] <= old + delta:
                            bounds['maximum'] = old + delta
            changed.append(dict(submittedDraft=draft, audit=menu['audit']))
        yield {'path': f'/executionRules/{i}/{field}', 'before': old, 'after': old + delta}, revised, changed


def _smooth_doses(draft, policy, equipment, history):
    from copy import deepcopy
    from .programming_guidelines import canonical_execution_order_draft
    revised = deepcopy(draft)
    groups = defaultdict(list)
    for day in revised['workouts']:
        for item in day['exercises']:
            if item.get('targetSetPrescriptions') or item.get('superset') is not None or item.get('setTextOverrides'):
                return None
            groups[item['definition_id'], item.get('minReps'), item.get('maxReps')].append(item)
    for items in groups.values():
        low, remainder = divmod(sum(x['numWorkSets'] for x in items), len(items))
        for index, item in enumerate(sorted(items, key=lambda x: -x['numWorkSets'])):
            desired = low + int(index < remainder)
            bounds = item.get('allocationBounds') or {}
            if not bounds.get('minimum', desired) <= desired <= bounds.get('maximum', desired):
                return None
            item['numWorkSets'] = desired
    return canonical_execution_order_draft(revised, policy, equipment, history=history)


def _redistributions(draft, policy, equipment, history, *, budgets=None):
    """Second pass: challenge day placement without losing a single weekly set."""
    from .programming_guidelines import canonical_execution_order_draft
    definitions = library_definitions_by_reference(equipment)
    needs = {rule['key'] for rule in policy['requiredCoverage'] if rule['scope'] == 'eachSession'}
    days = draft['workouts']
    if any(day['timesCompletedInAWeek'] != 1 or any(x.get('superset') is not None
           or x.get('targetSetPrescriptions') or x.get('setTextOverrides') for x in day['exercises']) for day in days):
        return
    development = {rule['key'] for rule in policy['requiredCoverage'] if rule.get('intent') == 'development'}
    def cost(items):
        refs = {item['definition_id'] for item in items}
        if len(refs) != len(items) or not needs <= {role for item in items for role in item['satisfiesCoverage']}:
            return None
        work = sum(item['numWorkSets'] for item in items)
        side = sum(item['numWorkSets'] for item in items if item.get('intraSetRestInSeconds') is not None)
        heavy = sum(item['numWorkSets'] for item in items
            if definitions[item['definition_id']].get('exerciseCategory') == 'HEAVY_COMPOUND')
        loads = Counter()
        for item in items:
            for key in demands(definitions[item['definition_id']]):
                loads[key] += item['numWorkSets']
        roles = Counter(role for item in items for role in item['satisfiesCoverage'] if role in development)
        duplicate = sum(n - 1 for n in roles.values())
        return (2 * work**2 + (work + side)**2 + heavy**2 + sum(x*x for x in loads.values())
                + 2 * work * duplicate)
    original = [cost(day['exercises']) for day in days]
    if None in original:
        return
    swaps = []
    for i, j in combinations(range(len(days)), 2):
        for a in range(len(days[i]['exercises'])):
            for b in range(len(days[j]['exercises'])):
                left, right = list(days[i]['exercises']), list(days[j]['exercises'])
                left[a], right[b] = right[b], left[a]
                x, y = cost(left), cost(right)
                if x is None or y is None:
                    continue
                gain = original[i] + original[j] - x - y
                if gain > 0:
                    revised = list(days)
                    revised[i], revised[j] = dict(days[i], exercises=left), dict(days[j], exercises=right)
                    swaps.append((gain, revised))
    from .session_budget import day_budget, fit_transitions, within_budget
    emitted = 0
    for _, workouts in sorted(swaps, key=lambda x: -x[0]):
        if budgets:
            # Prune infeasible volumes before spending time on ordering; an
            # impossible high-scoring swap should not hide a feasible one.
            if any(any(a is None or b is None or b > a for k, (a, b) in enumerate(zip(day_budget(old), day_budget(new))) if k != 1)
                   for old, new in zip(budgets, workouts)):
                continue
        proposal = canonical_execution_order_draft(dict(draft, workouts=workouts), policy, equipment, history=history)
        if budgets:
            # Do not disturb a session outside the exchange. Its final
            # position and prescriptions are still audited with the week.
            for i, original_day in enumerate(days):
                if workouts[i] is original_day:
                    proposal['workouts'][i] = original_day
        if budgets and (not all(fit_transitions(old, new, policy, definitions)
                                for old, new in zip(budgets, proposal['workouts']))
                        or not within_budget(budgets, proposal['workouts'])):
            continue
        yield proposal
        emitted += 1
        if emitted == 2:
            break


HEAVY_BALANCE_PROBES = {'session_budget_heavy_balance'}


def _challenge_order(draft, rules, equipment, definitions, history, budget_days, *, redistribute_reps=False):
    """Compare final placements, not just the intermediate solver order."""
    from .programming_guidelines import canonical_execution_order_draft, EXACT_ORDER_BLOCK_LIMIT
    from .session_budget import fit_transitions, within_budget
    if 'execution_order' not in rules.get('objectiveOrder', []):
        return None, []
    days = draft['workouts']
    if not any(1 < len(day['exercises']) <= EXACT_ORDER_BLOCK_LIMIT for day in days):
        return None, []
    review = []
    budgets = [session_recovery_seconds(day) for day in budget_days] if budget_days else None
    ordered = canonical_execution_order_draft(draft, rules, equipment, history=history,
        order_review=review, recovery_budgets=budgets)
    if not ordered or not any(row.get('improved') for row in review):
        return None, review
    for i, row in enumerate(review):
        if not row.get('improved'):
            ordered['workouts'][i] = days[i]
        elif budget_days and not fit_transitions(budget_days[i], ordered['workouts'][i], rules, definitions):
            return None, review
    if budget_days and not within_budget(budget_days, ordered['workouts'], redistribute_reps=redistribute_reps):
        return None, review
    return ordered, review


def _accessory_contrast(baseline, definitions, history):
    """Offer a small, separately audited range shift only on uncalibrated accessories."""
    from copy import deepcopy
    selection = baseline.get('semanticSelection') or {}
    if selection.get('mode') != 'selected_menu' or selection.get('fixedWorkouts'):
        return None
    evidence = {row['reference']: row for row in history}
    draft = deepcopy(baseline['submittedDraft'])
    changed = False
    for day in draft['workouts']:
        for item in day['exercises']:
            ref = item['definition_id']
            if (not item.get('allocationBounds') or item.get('targetWeight') is not None
                    or item.get('workSetTemplate') or item.get('targetSetPrescriptions')
                    or item.get('repDurationSeconds') or item.get('setTextOverrides')
                    or not item.get('minReps') or not item.get('maxReps')
                    or item['minReps'] >= item['maxReps']
                    or definitions[ref].get('exerciseCategory') not in ('ISOLATION', 'MODERATE_COMPOUND')
                    or ref not in evidence or evidence[ref].get('totalSessions') != 0
                    or evidence[ref].get('relatedCeilingRisk')):
                continue
            # At most two repetitions per set including both sides. Retain
            # the full width of the progression window; never prescribe kg.
            shift = min(item['minReps'] - 8, 1 if item.get('intraSetRestInSeconds') is not None else 2)
            if shift > 0:
                item['minReps'] -= shift
                item['maxReps'] -= shift
                changed = True
    return draft if changed else None


def _shorter_weeks(draft, definitions, evidence):
    """One dose or redundant slot at a time; don't shorten rest intervals."""
    from copy import deepcopy
    from .session_estimates import time_terms
    visits = Counter(x['definition_id'] for d in draft['workouts'] for x in d['exercises'])
    probes = []
    for i, day in enumerate(draft['workouts']):
        for j, x in enumerate(day['exercises']):
            ref = x['definition_id']
            minimum = (x.get('allocationBounds') or {}).get('minimum')
            if not minimum or not x.get('minReps') or not x.get('maxReps'):
                continue
            _, seconds, ramp = time_terms(x, evidence.get(ref, {}))
            saved = seconds + (x.get('restBetweenSetsSeconds') or 0)
            if x['numWorkSets'] > minimum:
                probes.append((saved, i, j, False))
            if (visits[ref] > 1 and len(day['exercises']) > 1 and not x.get('satisfiesCoverage')
                    and definitions[ref].get('exerciseCategory') == 'ISOLATION'):
                probes.append((saved*x['numWorkSets'] + ramp, i, j, True))
    for _, i, j, remove in sorted(probes, reverse=True):
        trial = deepcopy(draft)
        rows = trial['workouts'][i]['exercises']
        if remove:
            rows.pop(j)
            rows[-1]['restAfterExerciseSeconds'] = 0
        else:
            rows[j]['numWorkSets'] -= 1
        yield trial


def search_weeks(baseline, policy, equipment, alternatives, history, audit_candidate, *, explore_limits=True, durations=None, keep_session_budget=False):
    """Run independent probes and audit every distinct candidate under its own policy.

    Only artifacts passing the caller's native checks under *current* authority
    may enter the choice gate. Counterfactuals have separate, nonselectable receipts.
    """
    from .weekly_frontier import practical_week
    from .profile_selection import fixed_slot_progression, profile_review, hints
    from .week_resilience import preference_prefix, stress_test, support_overlap
    from .session_budget import within_budget, exposure_flags
    from .session_estimates import assess, fits_time
    from .joint_recovery import joint_week
    from .block_policy import efficient
    economy = efficient()
    menus = [baseline, *alternatives]
    source_days = baseline['submittedDraft']['workouts']
    if any(day.get('supersetModes') or session_recovery_seconds(day) is None
            or day.get('timesCompletedInAWeek') != 1
            or any(item.get('superset') is not None or item.get('targetSetPrescriptions')
                   or item.get('setTextOverrides') for item in day['exercises'])
            for menu in menus for day in menu['submittedDraft']['workouts']):
        return [], []
    source_refs = {x['definition_id'] for day in source_days for x in day['exercises']}
    source_peak = max(sum(x['numWorkSets'] for x in d['exercises']) for d in source_days)
    uneven = any(sum(x['numWorkSets'] for x in d['exercises']) < source_peak for d in source_days)
    source_flags = exposure_flags(source_days, policy, {row['reference']: row for row in history},
                                  library_definitions_by_reference(equipment))
    definitions = library_definitions_by_reference(equipment)
    baseline_load = assess(source_days, definitions, history, policy)
    source_support = [support_overlap(day, definitions) for day in source_days]
    source_overlap = sum(source_support)
    pairs = tuple(directional_pairs(policy)) if 'source_balance' in policy.get('objectiveOrder', []) else ()
    coverage = baseline['audit'].get('weeklyCoverageSets', {})
    imbalance = any(coverage.get(a, 0) != coverage.get(b, 0) for a, b in pairs)
    seen, options, receipts = set(), [], []
    def evaluate(strategy, draft, rules, change=None):
        if not draft:
            return
        capped = keep_session_budget or strategy.startswith('session_budget')
        relief = strategy == 'session_budget_joint_relief'
        order_review = []
        if strategy != 'session_budget_short' and not strategy.startswith('source_') and not (baseline.get('semanticSelection') or {}).get('fixedWorkouts'):
            ordered, order_review = _challenge_order(draft, rules, equipment, definitions, history,
                                                     source_days if capped else None, redistribute_reps=relief)
            if ordered:
                draft = ordered
            elif strategy == 'session_budget_order':
                return
        bounded = within_budget(source_days, draft['workouts'], redistribute_reps=relief)
        if capped and not bounded:
            return
        identity = tuple(tuple((x['definition_id'], x['numWorkSets'], x['restBetweenSetsSeconds'],
            x['restAfterExerciseSeconds'], x.get('intraSetRestInSeconds'), x.get('generateWarmUpSets'),
            x.get('minReps'), x.get('maxReps')) for x in day['exercises']) for day in draft['workouts'])
        key = (identity, change['path'] if change else None)
        if key in seen:
            return
        load = assess(draft['workouts'], definitions, history, rules)
        if strategy == 'session_budget_joint' and (
                load['carryover'], load['adjacent'] + load['late']) >= (
                baseline_load['carryover'], baseline_load['adjacent'] + baseline_load['late']):
            return
        if capped and not fits_time(baseline_load['timing'], load['timing']):
            return
        result = audit_candidate(draft, rules)
        if (not result or result['audit'].get('errors')
                or any(row.get('actual') is None for row in result['audit'].get(
                    'volumePreferenceEvidence', {}).get('weekly', []))):
            return
        review = review_week(draft, result['audit'], rules, equipment, history, durations)
        if relief:
            # Check the final order with generic execution and ramp times too:
            # old logged windows must not be the only reason a rearrangement fits.
            from .session_estimates import elapsed
            fallback = [elapsed(d, definitions, {}, rules) for d in draft['workouts']]
            if not fits_time([elapsed(d, definitions, {}, policy) for d in source_days], fallback):
                return
            review['fallbackTiming'] = fallback
        if relief and (load['carryover'] >= baseline_load['carryover'] or any(
                f['review'] in ('unfamiliar_high_demand_volume', 'late_unfamiliar_support_demand')
                for f in review['findings'])):
            return
        flags = review['exposure']
        balanced = (imbalance and bounded and not change
                    and all(review['directionalSets'][a][0] == review['directionalSets'][a][1]
                            >= max(1, min(coverage.get(a, 0), coverage.get(b, 0))) for a, b in pairs)
                    and not any(review['muscleGaps'].values()) and not any(review['movementGaps'].values()))
        repaired = (bounded and not flags['repeatedOpeners'] and not flags['singleDayTargets']
            and not flags['repeatedHighDose'] and (balanced or not uneven or flags['peakWorkingSets'] < source_peak)
            and all(gap == 0 for gap in review['movementGaps'].values()))
        if strategy == 'session_budget_balanced' and not (balanced and repaired):
            return
        seen.add(key)
        review['sessionEstimates'] = load
        review['orderReview'] = order_review
        review['profileEvidence'] = profile_review(draft['workouts'], definitions)
        review['stimulusStressTest'] = stress_test(draft['workouts'], result['audit'], rules)
        review['supportOverlap'] = [support_overlap(day, definitions) for day in draft['workouts']]
        if strategy.startswith('session_budget_support_relief') and (
                set(review['visits']) != source_refs or sum(review['supportOverlap']) >= source_overlap):
            return
        review['priorityPrefix'] = preference_prefix(rules, result['audit'], review)
        costs = compare_cost(review)
        if not pairs:
            costs.pop('direction')
        loads = [d['heavySets'] for d in review['days']]
        review['heavySets'] = loads
        if 'session_heavy_set_balance' in rules.get('objectiveOrder', []):
            costs['heavySpread'] = max(loads) - min(loads)
        if strategy in HEAVY_BALANCE_PROBES:
            if (not receipts or review['runwayCost'] > receipts[0]['review']['runwayCost']
                    or review['runwaySets'].get('available', 0) < receipts[0]['review']['runwaySets'].get('available', 0)):
                return
        if economy:
            costs['minutes'] = (sum(x['highSeconds'] for x in load['timing']) / 60
                                if all(load['timing']) else 0)
        if strategy == 'session_budget_short':
            old = receipts[0]['review']
            if (not costs['minutes'] < receipts[0]['costs']['minutes']
                    or review['priorityPrefix'] > old['priorityPrefix']
                    or any(review[k].get(m, 0) > gap for k in ('muscleGaps', 'movementGaps')
                           for m, gap in old[k].items())
                    or any(row['shortfall'] > (old['stimulusStressTest'] or {}).get(m, {}).get('shortfall', 0)
                           for m, row in (review['stimulusStressTest'] or {}).items())):
                return
        costs['carryover'] = load['carryover'] / 100
        costs['peakExposure'] = load['peak'] / 4
        costs['localFatigue'] = (load['adjacent'] + load['late']) / 4
        costs['confidence'] = sum(row['confidenceCost'] * review['visits'][ref]
                                  for ref, row in review['progression'].items())
        costs['orderMiss'] = 0
        costs['runway'] = review['runwayCost']
        costs['sharedSupport'] = sum(review['supportOverlap'])
        costs['addedPeakSupport'] = max(0, max(review['supportOverlap']) - max(source_support))
        if review['stimulusStressTest'] is not None:
            costs['stressShortfall'] = sum(row['shortfall'] for row in review['stimulusStressTest'].values())
        # Prefer an established movement when a new one offers little benefit.
        costs['newDefinitions'] = len(set(review['visits']) - source_refs)
        receipt = dict(strategy=strategy, balancedRepair=balanced and repaired, withinSessionBudget=bounded, distributionRepair=repaired, review=review, costs=costs, score=round(sum(costs.values()), 3),
            requirementChange=change, selectable=change is None)
        receipts.append(receipt)
        if change is None:
            options.append((receipt, result))
    for index, menu in enumerate(menus):
        evaluate('source_' + str(index), menu['submittedDraft'], policy)
    if receipts and receipts[0]['strategy'] == 'source_0':
        evaluate('session_budget_order', baseline['submittedDraft'], policy)
        if receipts[-1]['strategy'] == 'session_budget_order':
            # Count only demonstrable, audited within-session improvements.
            # Otherwise a cheaper setup can dominate an order-only alternative
            # before the full programming comparator ever sees it.
            source = receipts[0]
            checks = receipts[-1]['review']['orderReview']
            source['costs']['orderMiss'] = sum(bool(row.get('improved')) for row in checks)
            source['score'] = round(sum(source['costs'].values()), 3)
    if (economy and receipts and receipts[0]['strategy'] == 'source_0'
            and all(baseline_load['timing']) and not (baseline.get('semanticSelection') or {}).get('fixedWorkouts')
            and (receipts[0]['review']['muscleGaps'] or receipts[0]['review']['movementGaps'])):
        current = baseline['submittedDraft']
        evidence = {row['reference']: row for row in history}
        from itertools import islice
        remaining = 12
        while remaining:
            for trial in islice(_shorter_weeks(current, definitions, evidence), remaining):
                remaining -= 1
                previous = len(options)
                evaluate('session_budget_short', trial, policy)
                if len(options) > previous:
                    current = options[-1][1]['submittedDraft']
                    break
            else:
                break
    for menu in alternatives:
        contrast = fixed_slot_progression(baseline['submittedDraft'], menu['submittedDraft'],
                                          definitions, policy, history)
        if contrast:
            evaluate('session_budget_profile_swap_fixed', contrast, policy)
            if sum(support_overlap(day, definitions) for day in contrast['workouts']) > source_overlap:
                for proposal in _redistributions(contrast, policy, equipment, history, budgets=source_days):
                    evaluate('session_budget_profile_swap_distributed', proposal, policy)
    if receipts and receipts[0]['strategy'] == 'source_0' and all(baseline_load['timing']):
        evaluate('session_budget_joint', joint_week(baseline, policy, equipment, alternatives, history), policy)
        if any(f['review'] == 'unfamiliar_high_demand_volume' for f in receipts[0]['review']['findings']):
            evaluate('session_budget_joint_relief', joint_week(
                baseline, policy, equipment, alternatives, history, relief=True), policy)
    distribution_issue = any(source_flags[k] for k in ('repeatedOpeners', 'singleDayTargets', 'repeatedHighDose'))
    # Challenge even a week that already meets its nominal targets. Exact
    # symmetry and a one-set neighbourhood are probes, not new requirements.
    if policy.get('objectiveTiers') and all(x.get('minReps') and x.get('maxReps')
            for d in source_days for x in d['exercises']):
        if ('session_heavy_set_balance' in policy.get('objectiveOrder', []) and receipts
                and receipts[0]['strategy'] == 'source_0' and receipts[0]['costs']['heavySpread'] > 1
                and not (baseline.get('semanticSelection') or {}).get('fixedWorkouts')):
            def rebalance(pool):
                return practical_week(baseline, policy, equipment, alternatives=pool,
                                      history=history, strategy='heavy_balance')
            proposal = rebalance([])
            if not proposal:
                variant = _accessory_contrast(baseline, definitions, history)
                approved = audit_candidate(variant, policy) if variant else None
                if approved and not approved['audit'].get('errors'):
                    proposal = rebalance([approved])
            evaluate('session_budget_heavy_balance', proposal, policy)
        strategies = ['resilience', 'support_relief']
        if alternatives and any(hints(definitions[ref]) for ref in source_refs):
            strategies.insert(0, 'profile_swap')
        for strategy in strategies:
            for tolerance in ((0, 1) if pairs else (0,)):
                proposal = practical_week(baseline, policy, equipment, alternatives=alternatives,
                    history=history, strategy=strategy, balance_pairs=pairs, balance_tolerance=tolerance)
                evaluate('session_budget_' + strategy + ('_near' if tolerance else ''), proposal, policy)
    if imbalance:
        evaluate('session_budget_balanced', practical_week(baseline, policy, equipment, alternatives=alternatives,
            history=history, strategy='session_budget', balance_pairs=pairs), policy)
    if keep_session_budget or distribution_issue:
        pools = [[], alternatives] if alternatives else [[]]
        for pool in pools:
            evaluate('session_budget', practical_week(baseline, policy, equipment, alternatives=pool,
                history=history, strategy='session_budget'), policy)
    evaluate('fixed_slots', practical_week(baseline, policy, equipment, alternatives=alternatives,
        history=history), policy)
    for strategy in STRATEGIES:
        evaluate(strategy, practical_week(baseline, policy, equipment, alternatives=alternatives,
            history=history, strategy=strategy), policy)
    candidates = sorted(options, key=lambda pair: pair[0]['score'])[:3]
    for source, artifact in candidates:
        for proposal in _redistributions(artifact['submittedDraft'], policy, equipment, history):
            evaluate(source['strategy'] + '_redistributed', proposal, policy)
    for source, artifact in sorted(options, key=lambda pair: pair[0]['score'])[:4]:
        if source['review']['doseSpread']:
            evaluate(source['strategy'] + '_even', _smooth_doses(artifact['submittedDraft'],
                policy, equipment, history), policy)
    # Challenge remaining conflicts after dose smoothing. Compare only full
    # audited weeks; a useful swap does not prove its resulting order works.
    for source, artifact in sorted(options, key=lambda pair: pair[0]['score'])[:2]:
        for proposal in _redistributions(artifact['submittedDraft'], policy, equipment, history):
            evaluate(source['strategy'] + '_review', proposal, policy)
    if explore_limits and not keep_session_budget:
        for change, revised, changed in _variants(policy, menus):
            proposal = practical_week(changed[0], revised, equipment, alternatives=changed[1:],
                history=history, strategy='coverage')
            evaluate('limit_probe', proposal, revised, change)
    def dominates(a, b):
        return a.keys() == b.keys() and all(a[k] <= b[k] for k in b) and any(a[k] < b[k] for k in b)
    for receipt in receipts:
        receipt['dominated'] = any(dominates(other['costs'], receipt['costs']) for other in receipts
            if other['selectable'] == receipt['selectable']
            and other['review']['priorityPrefix'] <= receipt['review']['priorityPrefix']
            and (not receipt['withinSessionBudget'] or other['withinSessionBudget']))
    # Quality proxies only break ties after the supported user-owned stages.
    # An unevaluable stage must not reward a shorter tuple.
    depth = min((len(r['review']['priorityPrefix']) for r, _ in options), default=0)
    options.sort(key=lambda pair: (pair[0]['review']['priorityPrefix'][:depth],
        pair[0]['costs'].get('stressShortfall', 0), pair[0]['costs'].get('minutes', 0), pair[0]['costs']['runway'],
        pair[0]['costs']['addedPeakSupport'], pair[0]['score']))
    return [(receipt, artifact) for receipt, artifact in options if not receipt['dominated']], receipts
