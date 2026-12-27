"""Bounded additions to a proven minimum-work week, before independent review."""
import time
from collections import Counter
from fractions import Fraction
from itertools import combinations, islice

from .history_relevance import supported_dose
from .training_anatomy import REGIONAL_MUSCLE_PARENT, regional_rank
from .menu_scheduling import PROGRESSION_RISKS, _progression_counts
from .muscle_roles import direct_weekly_targets, muscle_credits_per_set, split_direct_per_set
from .programming_guidelines import approved_work_set_bounds


def _addition_choices(days, audit, requirements, definitions, load_pool):
    """Rank one-set primary gains on distinct muscles, preserving every existing visit."""
    weekly = requirements['auditTargets']['weeklyEffectiveSets']
    candidates = []
    regional = Counter()
    reviewed = {}
    weekly_sets = Counter()
    session_sets = Counter()
    direct_by_day = [Counter() for _ in days]
    if any(day['timesCompletedInAWeek'] != 1 for day in days):
        return
    for index, day in enumerate(days):
        for item in day['exercises']:
            ref = item['definition_id']
            weekly_sets[ref] += item['numWorkSets']
            session_sets[index, ref] += item['numWorkSets']
            definition = definitions[ref]
            credits = muscle_credits_per_set(definition)
            reviewed[ref] = [r for r in REGIONAL_MUSCLE_PARENT if credits.get(r, {}).get('direct')]
            for region in reviewed[ref]:
                regional[region] += item['numWorkSets']
            for muscle, share in split_direct_per_set(credits, weekly).items():
                direct_by_day[index][muscle] += item['numWorkSets'] * share
            if (item.get('superset') or definition.get('exerciseCategory') != 'ISOLATION'
                    or item['numWorkSets'] >= approved_work_set_bounds(item, definition, requirements)['maximum']):
                continue
            targets = direct_weekly_targets(credits, weekly)
            if len(targets) != 1:
                continue
            muscle, = targets
            volume = audit['weeklyVolume'][muscle]
            bounds = weekly[muscle]
            if (bounds['minimum'] - volume['direct'] < 1 or
                    (bounds['maximum'] is not None and volume['effective'] + 1 > bounds['maximum'])):
                continue
            candidates.append((index, ref, muscle))
    if not candidates:
        return
    pool = load_pool(sorted({ref for _, ref, _ in candidates}))
    eligible = []
    for ref in pool:
        dose = supported_dose(pool[ref])
        if weekly_sets[ref] >= dose.get('weeklySets', 0):
            continue
        risk = _progression_counts([[(ref, 1)]], pool)
        if not any(risk[k] for k in (*PROGRESSION_RISKS, 'scarceHeadroomSets', 'unverifiedProgressionSets')):
            eligible.extend(c for c in candidates if c[1] == ref
                            and session_sets[c[0], ref] < dose.get('peakSessionSets', 0))
    counts = [day['workingSets'] for day in audit['workouts']]
    spread = max(counts) - min(counts)
    choices = []
    for size in range(1, requirements['directWorkAllowance'] + 1):
        for choice in combinations(sorted(eligible), size):
            if len({m for _, _, m in choice}) != size:
                continue
            totals = counts.copy()
            for index, _, _ in choice:
                totals[index] += 1
            imbalance = max(totals) - min(totals)
            if imbalance > spread:
                continue
            # Compare the resulting week, accounting for shared primary work
            # once. Indirect sets constrain eligibility above, never direct coverage.
            added = {(i, m) for i, _, m in choice}
            coverage, concentration = [], []
            for muscle, bounds in weekly.items():
                if not bounds.get('minimum'):
                    continue
                doses = [day[muscle] + int((i, muscle) in added) for i, day in enumerate(direct_by_day)]
                total = sum(doses)
                coverage.append(-min(Fraction(total) / Fraction(bounds['minimum']), 1))
                if total:
                    concentration.append(sum(Fraction(n, total) ** 2 for n in doses))
            proposed = regional.copy()
            for _, ref, _ in choice:
                proposed.update(reviewed[ref])
            rank = (sorted(coverage, reverse=True), sorted(concentration, reverse=True),
                    regional_rank(proposed, weekly))
            choices.append((-size, rank, imbalance, choice))
    yield from sorted(choices)


def _days(sessions):
    return [[(item['definition_id'], item['numWorkSets']) for item in day['exercises']] for day in sessions]


def sequence_cost(days, definitions):
    """Compare actual ordered doses. Grip hints never change volume or clearance."""
    from .programming_guidelines import execution_interference_profile, execution_interference_score

    scores = []
    peak = 0
    for day in days:
        profiles = [execution_interference_profile([definitions[r]], [n], [], {}) for r, n in day]
        scores.append(execution_interference_score(range(len(day)), profiles))
        run = 0
        for profile in profiles:
            n = profile['gripHintSets']
            run = run + n if n else 0
            peak = max(peak, run)
    prior = [max(score[i] for score in scores) for i in range(2, 6)]
    return [*prior, sum(score[6] for score in scores), sum(score[7] for score in scores), peak]


def _ordered_choices(days, audit, requirements, definitions, load_pool, allowed=None):
    from .menu_scheduling import _changes, _order

    base = _days(days)
    if any(item.get('superset') is not None for day in days for item in day['exercises']):
        # Straight-set projections cannot represent interleaved rounds.
        return [((size, coverage, spread), choice) for size, coverage, spread, choice in
                islice(_addition_choices(days, audit, requirements, definitions, load_pool), 3)]
    cache = {}
    choices = _addition_choices(days, audit, requirements, definitions, load_pool)
    ranked = []
    for size, coverage, spread, choice in islice(choices, 12):
        added = {(i, ref) for i, ref, _ in choice}
        proposed = [[(r, n + int((i, r) in added)) for r, n in day] for i, day in enumerate(base)]
        if allowed and not allowed(proposed):
            continue
        ordered = []
        for day in proposed:
            key = tuple(day)
            if key not in cache:
                cache[key] = _order(day, definitions, requirements)
            ordered.append(cache[key])
        changes = _changes(ordered, definitions)
        rank = (size, coverage, spread, sequence_cost(ordered, definitions), changes if changes is not None else float('inf'))
        ranked.append((rank, choice))
    return sorted(ranked)


def additions(seed, requirements, definitions, equipment, history):
    if not hasattr(history, 'evidence'):
        return

    def load_pool(refs):
        evidence = [item for start in range(0, len(refs), 100)
                    for item in history.evidence({'definition_ids': refs[start:start + 100]}, equipment)['exercises']]
        return {row['reference']: {**definitions[row['reference']], 'trainingEvidence': row} for row in evidence}

    for rank, choice in _ordered_choices(seed['sessions'], seed['audit'], requirements, definitions, load_pool):
        yield rank[:3], choice


def project_week(menu, pool, policy, definitions, source):
    """Screen optional direct sets using the original preparation rows, before membership freezes."""
    schedule = menu['schedule']
    schedule.pop('projectedAdditions', None)
    base = schedule['days']
    schedule['sequenceCost'] = sequence_cost(base, definitions)
    if (policy.get('directWorkAllowance') not in (1, 2) or policy.get('requiredCoverage')
            or policy['objectiveOrder'][:1] != ['workload_economy'] or schedule['setupChanges'] is None):
        return
    days = [dict(timesCompletedInAWeek=1, exercises=[dict(definition_id=r, numWorkSets=n) for r, n in day])
            for day in base]
    audit = dict(workouts=[dict(workingSets=sum(n for _, n in day)) for day in base],
                 weeklyVolume={m: dict(direct=n, effective=n + menu.get('indirectSets', {}).get(m, 0))
                               for m, n in menu['directSets'].items()})

    def allowed(proposed):
        counts = [dict(day) for day in proposed]
        values = []
        for slot in source['variables']:
            member, = slot['members']
            n = counts[member['day']].get(member['reference'], 0)
            if n and not slot['minimumWhenSelected'] <= n <= slot['upper']:
                return False
            values.append(n)
        for _, low, high, fixed, coefficients in source['features']:
            if not low <= fixed + sum(c * v for c, v in zip(coefficients, values, strict=True)) <= high:
                return False
        return True

    for rank, choice in _ordered_choices(days, audit, policy, definitions,
            lambda refs: {r: pool[r] for r in refs}, allowed):
        if rank[-1] != schedule['setupChanges']:
            continue
        schedule['projectedAdditions'] = [[i, r, m] for i, r, m in choice]
        schedule['sequenceCost'] = rank[3]
        break


def improve_direct_work(seed, sessions, requirements, equipment, arguments):
    from .joint_planning import _selected_session_work, _solve_prescribed_week
    from .recipe_contracts import library_definitions_by_reference
    from .menu_scheduling import _changes

    definitions = library_definitions_by_reference(equipment)
    original = _selected_session_work(seed['sessions'], definitions)
    minimum = seed['audit']['weeklyWorkingSets']

    def transitions(result):
        return _changes([[(e['definition_id'], e['numWorkSets']) for e in day['exercises']]
                         for day in result['sessions']], definitions)

    from .history_relevance import recorded_strength_gap
    if gap := recorded_strength_gap(getattr(arguments['training_history'], 'exposure', None)):
        return {**seed, 'directWorkTradeoff': dict(minimumWorkingSets=minimum,
            allowance=requirements['directWorkAllowance'], addedSets=0, additions=[],
            recordedStrengthGapDays=gap, scope='Retain the audited minimum after a gap in recorded strength work.')}
    before = seed['directPlacement']
    best = None
    choices = additions(seed, requirements, definitions, equipment, arguments['training_history'])
    for attempt, (priority, choice) in enumerate(choices):
        if (best and priority != best[0]) or attempt >= 3 or time.monotonic() >= arguments['search_deadline']:
            break
        selected = [day.copy() for day in original]
        for index, ref, _ in choice:
            selected[index][definitions[ref]['id']] += 1
        candidate = _solve_prescribed_week(sessions, requirements, equipment, **arguments,
            _fixed_session_work=selected)
        after = candidate.get('directPlacement')
        if (not candidate.get('feasible') or not after or candidate['audit']['errors']
                or candidate['audit']['weeklyWorkingSets'] != minimum + len(choice)
                or _selected_session_work(candidate['sessions'], definitions) != selected
                or transitions(candidate) != transitions(seed)
                or any(after[key] > before[key] for key in ('peakSupportingSetsOnIsolationDay',
                    'supportingSetsOnIsolationDays', 'repeatedMuscleInvolvements', 'sharedAccessoryChangeDays'))
                or any(candidate['audit']['weeklyVolume'][m]['direct'] != seed['audit']['weeklyVolume'][m]['direct'] + 1
                       for _, _, m in choice)):
            continue
        candidate['directWorkTradeoff'] = dict(minimumWorkingSets=minimum,
            allowance=requirements['directWorkAllowance'], addedSets=len(choice),
            additions=[dict(sessionIndex=i, definitionId=ref, muscle=m) for i, ref, m in choice],
            scope='Fixed visits with verified progression room and repeated same-load work in two recent weeks. '
                  'Optimality is conditional on selected counts.')
        candidate['optimizationScope'] = candidate['directWorkTradeoff']['scope']
        candidate['directWorkTradeoff']['minimumObjectives'] = seed['objectiveProgress']
        if 'completeCandidateRefinement' in seed:
            candidate['directWorkTradeoff']['minimumRefinementStatus'] = seed['completeCandidateRefinement']['status']
        if any(e.get('superset') is not None for day in candidate['sessions'] for e in day['exercises']):
            return best[2] if best else candidate
        cost = sequence_cost(_days(candidate['sessions']), definitions)
        candidate['directWorkTradeoff']['sequenceCost'] = cost
        if best is None or cost < best[1]:
            best = priority, cost, candidate
    return best[2] if best else seed
