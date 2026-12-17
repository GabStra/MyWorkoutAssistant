"""Source-relative probes for compact straight-set programs."""
from collections import Counter
from .weekly_refinement import session_recovery_seconds, session_work, movement_multiplier
from .programming_guidelines import block_recovery_bounds


def day_budget(day):
    work = session_work(day)
    return (sum(x['numWorkSets'] for x in day['exercises']), session_recovery_seconds(day),
            work['pairedSets'], work['rampUpExerciseCount'], *work['repRangeIncludingBothSides'])


def feasible_last_blocks(day, policy, definitions, budget):
    """The last straight-set block alone omits its outgoing transition."""
    items = day['exercises']
    bounds = [block_recovery_bounds([item], policy, definitions) for item in items]
    if not all(bounds) or any(x.get('superset') is not None for x in items):
        return None
    work = session_recovery_seconds(day) - sum(x['restAfterExerciseSeconds'] for x in items)
    minimum = work + sum(lower for lower, _ in bounds)
    return {i for i, (lower, _) in enumerate(bounds) if minimum - lower <= budget}


def fit_transitions(before, after, policy, definitions):
    """Fit a straight-set substitution using only explicit transition slack."""
    budget = session_recovery_seconds(before)
    actual = session_recovery_seconds(after)
    if budget is None or actual is None:
        return False
    excess = actual - budget
    if excess <= 0:
        return True
    changes = []
    for item in reversed(after['exercises'][:-1]):
        bounds = block_recovery_bounds([item], policy, definitions)
        if not bounds:
            continue
        current = item['restAfterExerciseSeconds']
        reduction = min(excess, max(0, current - bounds[0]))
        changes.append((item, current - reduction))
        excess -= reduction
        if not excess:
            for exercise, seconds in changes:
                exercise['restAfterExerciseSeconds'] = seconds
            return True
    return False


def within_budget(before, after, *, redistribute_reps=False):
    """Check the final order, not a model's estimated last transition."""
    if not before or len(before) != len(after):
        return False
    # Only the recovery probe may shift reps between days. Its caller also
    # checks elapsed time for each day at both ends of the rep range.
    low_delta = high_delta = 0
    for old, new in zip(before, after):
        if (old.get('trainingDays') != new.get('trainingDays')
                or old.get('timesCompletedInAWeek') != new.get('timesCompletedInAWeek')
                or new.get('supersetModes') or old.get('supersetModes')
                or any(x.get('targetSetPrescriptions') or x.get('workSetTemplate')
                       or x.get('repDurationSeconds') or x.get('durationSeconds') or x.get('superset') is not None
                       or not x.get('minReps') or not x.get('maxReps')
                       for day in (old, new) for x in day['exercises'])):
            return False
        previous, current = day_budget(old), day_budget(new)
        limit = 4 if redistribute_reps else 6
        if any(a is None or b is None or b > a for a, b in zip(previous[:limit], current[:limit])):
            return False
        low_delta += current[4] - previous[4]
        high_delta += current[5] - previous[5]
    return low_delta <= 0 and high_delta <= 0


def exposure_flags(days, policy, evidence, definitions):
    from .week_quality import progression_evidence
    # Screening signals, not hard limits for other programs. A confirmed ability
    # to do a movement is not a record of repeated high-volume sessions.
    targets = {g['metric'][9:]: -g['target'] for tier in policy.get('objectiveTiers', [])
               for g in tier if g['metric'].startswith('coverage:') and g['target'] < 0}
    dose, visits, unfamiliar = Counter(), Counter(), Counter()
    isolation = set()
    openings = Counter()
    for day in days:
        if not day['exercises']:
            continue
        openings[day['exercises'][0]['definition_id']] += 1
        roles = set()
        for item in day['exercises']:
            ref = item['definition_id']
            n = item['numWorkSets']
            for role in set(item['satisfiesCoverage']) & targets.keys():
                roles.add(role)
                if definitions[ref].get('exerciseCategory') == 'ISOLATION':
                    isolation.add(role)
                dose[role] += n
            if (n > 3 and definitions[ref].get('exerciseCategory') == 'ISOLATION'
                    and not progression_evidence(evidence.get(ref, {}), item)['comparableDates']):
                unfamiliar[ref] += 1
        visits.update(roles)
    return dict(repeatedOpeners=sum(n-1 for n in openings.values()),
        singleDayTargets=sorted(k for k in visits if k in isolation and visits[k] == 1 and dose[k] >= targets[k] >= 4),
        repeatedHighDose=sorted(k for k, n in unfamiliar.items() if n > 1),
        peakWorkingSets=max((day_budget(d)[0] for d in days), default=0))


def compact_goals(model, days, items, counts, present, weekly, policy, definitions, history, dose, work, *, balance_pairs=(), ranges=None, robust=False, tolerance=0, rebalance_heavy=False):
    from .week_quality import progression_evidence, demands
    evidence = {x['reference']: x for x in history}
    refs = list(weekly)
    peak = model.new_int_var(0, max(day_budget(d)[0] for d in days), '')
    pressure, total_rest = [], []
    high_visits = Counter()
    range_choices = {}
    source = exposure_flags(days, policy, evidence, definitions)
    for i, day in enumerate(days):
        cap, timer, paired, ramp, low, high = day_budget(day)
        sets = sum(counts[i, ref] for ref in refs)
        model.add(sets <= cap)
        model.add(sets <= peak)
        measures = [[], [], [], []]
        rests, transitions = [], []
        for ref in refs:
            item, n, used = items[i, ref], counts[i, ref], present[i, ref]
            switch = item.get('intraSetRestInSeconds')
            sides = movement_multiplier(item)
            measures[0].append(int(switch is not None) * n)
            measures[1].append(int(item['generateWarmUpSets']) * used)
            alternate = (ranges or {}).get(ref)
            if alternate:
                # One qualified range per lift for the week. Never mix the
                # lower bound of one recipe with the upper bound of another.
                if ref not in range_choices:
                    range_choices[ref] = model.new_bool_var('')
                changed = range_choices[ref]
                switched = model.new_int_var(0, cap, '')
                model.add(switched == n).only_enforce_if(changed)
                model.add(switched == 0).only_enforce_if(changed.Not())
            for index, key in enumerate(('minReps', 'maxReps'), 2):
                reps = item[key] * n
                if alternate:
                    reps += (alternate[key] - item[key]) * switched
                measures[index].append(reps * sides)
            bounds = block_recovery_bounds([item], policy, definitions)
            transition = item['restAfterExerciseSeconds']
            if bounds:
                transition = bounds[0] if rebalance_heavy else min(bounds[1], max(bounds[0], transition))
            transitions.append((used, transition))
            rests.append((n-used)*item['restBetweenSetsSeconds'] + used*transition + n*(switch or 0))
            profile = progression_evidence(evidence.get(ref, {}), item)
            if robust and not profile['comparableDates'] and definitions[ref].get('exerciseCategory') == 'ISOLATION':
                high_dose = model.new_bool_var('')
                model.add(n <= 3).only_enforce_if(high_dose.Not())
                model.add(n > 3).only_enforce_if(high_dose)
                high_visits[ref] += high_dose
            elif ref in source['repeatedHighDose'] or (balance_pairs and not profile['comparableDates']
                    and definitions[ref].get('exerciseCategory') == 'ISOLATION'
                    and sum(any(x['definition_id'] == ref for x in d['exercises']) for d in days) > 1):
                model.add(n <= 3)
            if not profile['comparableDates'] and demands(definitions[ref]):
                pressure.append(used * 3)
            pressure.append(used * profile['cost'])
        # Reserve enough time for any allowed last block, even when ordering
        # subsequently changes to protect a different opening exercise.
        maximum = max(t for _, t in transitions)
        omitted = model.new_int_var(0, maximum, '')
        model.add_min_equality(omitted, [t + (maximum-t)*(1-used) for used, t in transitions])
        rests.append(-omitted)
        for terms, maximum in zip(measures, (paired, ramp, low, high)):
            model.add(sum(terms) <= maximum)
        model.add(sum(rests) <= timer)
        total_rest.extend(rests)
    for count in high_visits.values():
        model.add(count <= 1)
    if balance_pairs:
        for first, second in balance_pairs:
            left, right = [sum(weekly[ref] for ref in refs if role in items[0, ref]['satisfiesCoverage'])
                           for role in (first, second)]
            model.add(left - right <= tolerance)
            model.add(right - left <= tolerance)
            prior = [sum(x['numWorkSets'] for day in days for x in day['exercises']
                         if role in x['satisfiesCoverage']) for role in (first, second)]
            for count in (left, right):
                model.add(count >= max(1, min(prior)))
    if not robust and not balance_pairs and source['peakWorkingSets'] > min(day_budget(d)[0] for d in days):
        model.add(peak < source['peakWorkingSets'])
    # Ordinary role repairs retain daily development work. Fixed-dose heavy
    # redistribution keeps exercise frequencies and explicit coverage rules,
    # but two weekly accessories may land on the same day.
    protected = {rule['key'] for rule in policy['requiredCoverage']
                 if not rebalance_heavy and rule.get('intent') == 'development'
                 and rule['key'] in policy['auditTargets']['weeklyEffectiveSets'] and all(
                     any(rule['key'] in item['satisfiesCoverage'] for item in d['exercises']) for d in days)}
    distributed = set(source['singleDayTargets'])
    for goal in policy.get('objectiveTiers', [[]])[0]:
        if not goal['metric'].startswith('coverage:'):
            continue
        role = goal['metric'][9:]
        visits = sum(any(role in item['satisfiesCoverage'] for item in d['exercises']) for d in days)
        if visits >= 2 and any(definitions[ref].get('exerciseCategory') == 'ISOLATION'
                               and role in items[0, ref]['satisfiesCoverage'] for ref in refs):
            distributed.add(role)
    for role in sorted(protected | distributed):
        role_refs = [ref for ref in refs if role in items[0, ref]['satisfiesCoverage']]
        visits = []
        for i in range(len(days)):
            visit = model.new_bool_var('')
            model.add_max_equality(visit, [present[i, ref] for ref in role_refs])
            visits.append(visit)
        model.add(sum(visits) >= (len(days) if role in protected else 2))
    from .weekly_frontier import _balance_cost
    balance = _balance_cost(model, policy, {'weeklyWorkingSets': sum(day_budget(d)[0] for d in days)},
        {ref: items[0, ref] for ref in refs}, weekly, counts, len(days))
    return (dose, peak, work, sum(range_choices.values()), balance, sum(pressure), sum(total_rest)), range_choices
