"""Refine direct stimulus on an audited week without adding volume or changing exercises."""
import time
from fractions import Fraction
from itertools import combinations, permutations

from .muscle_roles import muscle_credits_per_set, split_direct_per_set


def _profile(days, credits, shares, dates):
    """Compare concentration separately for raw primary, split primary and effective work."""
    muscles = sorted({m for day in days for r in day for m in shares[r]})
    concentration, peaks, spacing = [], [], []
    for m in muscles:
        primary = [sum(n for r, n in day.items() if m in shares[r]) for day in days]
        split = [sum(n * shares[r].get(m, 0) for r, n in day.items()) for day in days]
        effective = [n + sum(k * credits[r].get(m, {}).get('indirect', 0) for r, k in day.items())
                     for n, day in zip(primary, days)]
        # Never lose a direct day or concentrate a larger dose on any one day.
        peaks.extend([-sum(bool(n) for n in primary), max(primary), max(split), max(effective)])
        for values in (split, primary):
            total = sum(values)
            concentration.append(sum(Fraction(n, total) ** 2 for n in values))
        if dates:
            for i, j in combinations(range(len(days)), 2):
                distance = abs(dates[i] - dates[j])
                gap = min(distance, 7 - distance)
                if gap <= 2:
                    direct_pair = Fraction(split[i] + split[j], sum(split)) if split[i] and split[j] else 0
                    effective_pair = (Fraction(effective[i] + effective[j]) / Fraction(sum(effective))
                                      if effective[i] and effective[j] else 0)
                    spacing.append((gap, direct_pair, effective_pair))
    # Short calendar windows include the end-of-week boundary. Keep indirect
    # exposure as a separate recovery guard, never a substitute for direct work.
    short = sorted(((-gap, direct) for gap, direct, _ in spacing), reverse=True)
    recovery = sorted(((-gap, total) for gap, _, total in spacing), reverse=True)
    return peaks, sorted(concentration, reverse=True), short, recovery


def _alternatives(days, dates):
    if dates and 2 < len(days) <= 5:
        for order in permutations(range(len(days))):
            if order != tuple(range(len(days))):
                yield [days[i] for i in order]
    for i, j in combinations(range(len(days)), 2):
        for a, n in days[i].items():
            for b, k in days[j].items():
                if a == b:
                    continue
                proposed = list(days)
                left, right = days[i].copy(), days[j].copy()
                proposed[i], proposed[j] = left, right
                if a in right and b in left:
                    # Shift one set each way without adding a visit.
                    if n <= 1 or k <= 1:
                        continue
                    left[a] -= 1
                    right[a] += 1
                    left[b] += 1
                    right[b] -= 1
                elif a not in right and b not in left and n == k:
                    left[b], right[a] = left.pop(a), right.pop(b)
                else:
                    continue
                yield proposed


def _ranked(days, definitions, targets, dates, deadline):
    refs = {r for day in days for r in day}
    credits = {r: muscle_credits_per_set(definitions[r]) for r in refs}
    shares = {r: split_direct_per_set(c, targets) for r, c in credits.items()}
    peaks, spread, short, recovery = _profile(days, credits, shares, dates)
    ranked = []
    for proposal in _alternatives(days, dates):
        if time.monotonic() >= deadline:
            break
        limits, distribution, windows, exposure = _profile(proposal, credits, shares, dates)
        if (any(new > old for new, old in zip(limits, peaks)) or exposure > recovery
                or (distribution, windows) >= (spread, short)):
            continue
        ranked.append(((distribution, windows, exposure), proposal))
    return [proposal for _, proposal in sorted(ranked, key=lambda pair: pair[0])]


def refine_distribution(seed, sessions, requirements, equipment, definitions, arguments):
    from .direct_work import _days, sequence_cost
    from .joint_planning import _solve_prescribed_week, _selected_session_work
    from .menu_scheduling import _changes

    days = _days(seed['sessions'])
    if (requirements.get('requiredCoverage') or requirements.get('exerciseSelection')
            or requirements.get('orderingPreferences') or requirements.get('notes')
            or any(day.get('timesCompletedInAWeek') != 1 or any(e.get('superset') is not None
                   for e in day['exercises']) for day in seed['sessions'])
            or any(len(dict(day)) != len(day) for day in days)):
        return seed
    calendar = [d.get('trainingDays') or [] for d in seed['sessions']]
    dates = [d[0] for d in calendar] if all(len(d) == 1 for d in calendar) else []
    deadline = min(arguments['search_deadline'], time.monotonic() + 1)
    targets = requirements['auditTargets']['weeklyEffectiveSets']
    ranked = _ranked(list(map(dict, days)), definitions, targets, dates, deadline)
    before = seed['directPlacement']
    guards = ('peakLowerBackCompoundSetsOnHeavyBracingDay', 'peakDirectIsolationSets',
              'peakSupportingSetsOnIsolationDay', 'supportingSetsOnIsolationDays',
              'repeatedMuscleInvolvements', 'sharedAccessoryChangeDays', 'peakGripHintSets')
    changes = _changes(days, definitions)
    if changes is None:
        return seed
    for proposal in ranked[:3]:
        if time.monotonic() >= deadline:
            break
        fixed = [{definitions[r]['id']: n for r, n in day.items()} for day in proposal]
        candidate = _solve_prescribed_week(sessions, requirements, equipment,
            **{**arguments, 'search_deadline': deadline}, _fixed_session_work=fixed)
        after = candidate.get('directPlacement')
        if (not candidate.get('feasible') or not after or candidate['audit']['errors']
                or candidate.get('status') != 'optimal'
                or [day.get('trainingDays') or [] for day in candidate['sessions']] != calendar
                or any(item.get('superset') is not None for day in candidate['sessions'] for item in day['exercises'])
                or _selected_session_work(candidate['sessions'], definitions) != fixed
                or candidate['audit']['weeklyVolume'] != seed['audit']['weeklyVolume']
                or after['mainMovementDays'] < before['mainMovementDays']
                or any(after[k] > before[k] for k in guards)):
            continue
        actual = _days(candidate['sessions'])
        if (any(new > old for new, old in zip(sequence_cost(actual, definitions), sequence_cost(days, definitions)))
                or _changes(actual, definitions) > changes):
            continue
        candidate['directDistribution'] = dict(scope='Fixed weekly work, audited session placement',
                                               minimumObjectives=seed['objectiveProgress'])
        return candidate
    return seed
