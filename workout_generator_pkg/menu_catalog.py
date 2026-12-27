"""Joint membership search for a complete alternative to an already scheduled week."""
import math
import time
from collections import Counter

from .allocation import allocate_prepared_sets
from .cp_solver import SolverSession
from .training_anatomy import REGIONAL_MUSCLE_PARENT, regional_rank, regional_share, retains_regions
from .menu_stimulus import add_stimulus_rows, covered, separated_pairs, stimulus_groups
from .menu_screening import _probe_sessions, _pull_pattern, summarize_doses
from .muscle_roles import (direct_coverage_rank, muscle_credits_per_set, split_direct_per_set,
                           split_direct_totals)


def _coverage(menu, weekly):
    return split_direct_totals(menu['directSets'], menu.get('sharedDirectSets', {}), weekly)


def _features(row, weekly):
    credits = row['creditsPerWorkingSet']
    shares = split_direct_per_set(credits, weekly)
    values = {m: shares.get(m, credits.get(m, {}).get('direct', 0)) for m in weekly}
    for region in REGIONAL_MUSCLE_PARENT:
        values[region] = credits.get(region, {}).get('direct', 0)
    if pattern := _pull_pattern(row):
        values[pattern] = 1
    return values


_RISK_COUNTS = ('scarceHeadroomSets', 'unverifiedProgressionSets', 'untestedSets',
                'unknownMovementSets', 'unsupportedTrunkSets')


def _daily_direct(menu, pool, weekly):
    """Use the same split-primary accounting as final placement, including projected work."""
    schedule = menu['schedule']
    days = [dict(day) for day in schedule['days']]
    for day, ref, _ in schedule.get('projectedAdditions', []):
        days[day][ref] += 1
    shares = {r: split_direct_per_set(pool[r]['creditsPerWorkingSet'], weekly)
              for day in days for r in day}
    return {m: [(sum(n for r, n in day.items() if m in shares[r]),
                 sum(n * shares[r].get(m, 0) for r, n in day.items())) for day in days]
            for m in sorted({m for row in shares.values() for m in row})}


def _effective_credit(row, muscle):
    role = row['creditsPerWorkingSet'].get(muscle, {})
    return role.get('direct', 0) + role.get('indirect', 0)


def _effective_doses(days, pool, muscle):
    return [sum(n * _effective_credit(pool[r], muscle) for r, n in day) for day in days]


def _distribution_rows(model, rows, days, refs, features, base, pool, weekly, signals):
    """Improve peaks, frequency or stimulus coverage while preserving direct work."""
    before = base['schedule']
    improvement = {}
    limit = 0
    # Control heavy exposure even when the effective-set caps would permit more.
    heavy = {r for r in pool if pool[r].get('exerciseCategory') == 'HEAVY_COMPOUND'}
    rows.append((('retain_heavy',), 0, sum(n for day in before['days'] for r, n in day if r in heavy),
                 0, {i: 1 for i, r in enumerate(refs) if r in heavy}))
    for muscle, loads in _daily_direct(base, pool, weekly).items():
        effective = _effective_doses(before['days'], pool, muscle)
        weights = {i: n for i, r in enumerate(refs) if (n := _effective_credit(pool[r], muscle))}
        rows.append((('retain_effective', muscle), 0, sum(effective), 0, weights))
        raw, split = zip(*loads)
        peak = len(model)
        improvement[peak] = 1
        limit += max(raw) - sum(map(bool, raw))
        model.append(dict(lower=0, upper=max(raw), objectiveCost=1))
        active = {}
        for day, flags in enumerate(days):
            indices = [flag - len(refs) for flag in flags]
            rows.append((('effective_peak', day, muscle), 0, max(effective), 0,
                         {i: weights[i] for i in indices if i in weights}))
            slots = [i for i in indices if features[refs[i]].get(muscle)]
            present = len(model)
            active[present] = 1
            improvement[present] = -1
            model.append(dict(lower=0, upper=1, objectiveCost=-1))
            rows.append((('direct_day', day, muscle), 0, math.inf, 0,
                         {**dict.fromkeys(slots, 1), present: -1}))
            rows.append((('direct_peak', day, muscle), -math.inf, 0, 0,
                         {**dict.fromkeys(slots, 1), peak: -1}))
            rows.append((('split_peak', day, muscle), 0, max(split), 0,
                         {i: features[refs[i]][muscle] for i in slots}))
        rows.append((('retain_primary', muscle), sum(raw), math.inf, 0,
                     {i: 1 for i, ref in enumerate(refs) if features[ref].get(muscle)}))
        rows.append((('retain_days', muscle), sum(bool(n) for n in raw), math.inf, 0, active))
    groups = stimulus_groups(pool, weekly)
    add_stimulus_rows(model, rows, refs, groups, covered(base, groups), improvement)
    # Binary coverage handles missing regions. Also seek one more direct
    # set for an underrepresented sibling within the same physical budget.
    for region, count in base.get('directRegionalSets', {}).items():
        if count >= regional_share(region, weekly):
            continue
        gain = len(model)
        improvement[gain] = -1
        model.append(dict(lower=0, upper=1, objectiveCost=-1))
        terms = {i: 1 for i, ref in enumerate(refs) if features[ref].get(region)}
        rows.append((('regional_gain', region), count, math.inf, 0, {**terms, gain: -1}))
    rows.append((('improve_distribution',), -math.inf, limit - 1, 0, improvement))
    for i, ref in enumerate(refs):
        signal = signals[ref]
        if not signal['unverifiedProgressionSets'] and (
                signal['largestNextStepPct'] > before['largestNextStepPct']
                or any(signal[k] < before[k] for k in ('minimumKnownRoomPct', 'minimumProgressionSteps',
                                                       'minimumHigherLoadOptions'))):
            model[i]['upper'] = 0


def _distribution_gain(base, option, pool, weekly):
    """Verify the rescheduled menu, since its allocation may differ from the search witness."""
    from .menu_scheduling import PROGRESSION_RISKS

    from .menu_exploration import replacement_gain, trial_sets
    trial = trial_sets(base, option)
    before, after = base['schedule'], option['schedule']
    # Allow missing history for the trial only. Keep the actual counts in all reports.
    limits = {key: before[key] + trial for key in ('untestedSets', 'unverifiedProgressionSets')}
    if (after.get('projectedAdditions') or before.get('projectedAdditions')
            or option['workingSets'] > base['workingSets'] or before.get('setupChanges') is None
            or after.get('setupChanges') is None
            or any(after[k] > limits.get(k, before[k]) for k in (*PROGRESSION_RISKS, *_RISK_COUNTS, 'setSpread',
                'exerciseSpread', 'peakSupportingSetsOnIsolationDay', 'supportingSetsOnIsolationDays',
                'repeatedMuscleInvolvements', 'sharedAccessoryChangeDays', 'largestNextStepPct',
                'peakIsolationSets', 'peakLowerBackCompoundSetsOnHeavyBracingDay', 'setupChanges'))
            or any(after[k] < before[k] for k in ('minimumKnownRoomPct', 'minimumProgressionSteps',
                'minimumHigherLoadOptions', 'mainMovementDays', 'directMuscleDays', 'repProgressSets'))
            or any(a > b for a, b in zip(after['sequenceCost'], before['sequenceCost'], strict=True))):
        return False

    def heavy(days):
        return sum(n for day in days for r, n in day if pool[r].get('exerciseCategory') == 'HEAVY_COMPOUND')

    if heavy(after['days']) > heavy(before['days']):
        return False
    original = _daily_direct(base, pool, weekly)
    proposed = _daily_direct(option, pool, weekly)
    groups = stimulus_groups(pool, weekly)
    previous, current = covered(base, groups), covered(option, groups)
    old_pairs, new_pairs = separated_pairs(base, groups), separated_pairs(option, groups)
    if not previous <= current or not old_pairs <= new_pairs:
        return False
    if trial and not old_pairs < new_pairs:
        return False
    new_regions = any(len(groups[key]) == 1 for key in current - previous)
    improved = (new_regions or old_pairs < new_pairs or replacement_gain(base, option, pool)
                or regional_rank(option.get('directRegionalSets', {}), weekly)
                < regional_rank(base.get('directRegionalSets', {}), weekly))
    for m, doses in original.items():
        if m not in proposed:
            return False
        raw, split = zip(*doses)
        new_raw, new_split = zip(*proposed[m])
        old_effective = _effective_doses(before['days'], pool, m)
        new_effective = _effective_doses(after['days'], pool, m)
        if (sum(new_effective) > sum(old_effective) or max(new_effective) > max(old_effective)
                or sum(map(bool, new_raw)) < sum(map(bool, raw))
                or sum(new_raw) < sum(raw) or sum(new_split) < sum(split)
                or max(new_raw) > max(raw) or max(new_split) > max(split)):
            return False
        improved |= (max(new_raw) < max(raw) or max(new_split) < max(split)
                     or sum(map(bool, new_raw)) > sum(map(bool, raw)))
    return improved


def direct_peak_excess(menu, pool, weekly):
    """Sum per-muscle peaks above the smallest integer peak for the same direct dose."""
    excess = 0
    for doses in _daily_direct(menu, pool, weekly).values():
        raw, _ = zip(*doses)
        excess += max(raw) - math.ceil(sum(raw) / len(raw))
    return excess


def prefer_distribution(menus, frontier, candidates, weekly):
    """Promote only a fully scheduled improvement over the existing recommendation."""
    eligible = [menu for menu in menus if menu['menuId'] in frontier['nonDominatedIds']]
    best = eligible[0]
    for option in eligible[1:]:
        if (not set(best.get('directPullPatterns', [])) <= set(option.get('directPullPatterns', []))
                or not retains_regions(best, option, weekly)
                or direct_coverage_rank(option['directSets'], option.get('sharedDirectSets', {}), weekly)
                > direct_coverage_rank(best['directSets'], best.get('sharedDirectSets', {}), weekly)):
            continue
        if _distribution_gain(best, option, candidates, weekly):
            best = option
    return best['menuId']


def _supported_gain(base, pool, muscle, days):
    """Recheck increased target doses after both menu search and actual scheduling."""
    from .history_relevance import supported_dose

    original = Counter()
    for day in base['schedule']['days']:
        for ref, count in day:
            original[ref] += count
    counts = Counter()
    peak = Counter()
    for day in days:
        for ref, count in day:
            counts[ref] += count
            peak[ref] = max(peak[ref], count)
    extra = sum(counts.values()) - base['workingSets']
    if extra <= 0:
        return True
    covered = 0
    for ref, count in counts.items():
        if count <= original[ref] or not pool[ref]['creditsPerWorkingSet'].get(muscle, {}).get('direct'):
            continue
        dose = supported_dose(pool[ref])
        if count <= dose.get('weeklySets', 0) and peak[ref] <= dose.get('peakSessionSets', 0):
            covered += count - original[ref]
    return covered >= extra


def _joint_choice(base, pool, policy, deadline, *, replace_for=None, distribute=False, report=None):
    """Use the preparation constraints, with optional membership for every eligible slot."""
    from .menu_scheduling import PROGRESSION_RISKS, _progression_counts

    weekly = policy['auditTargets']['weeklyEffectiveSets']
    sessions = _probe_sessions(pool, policy)
    source = allocate_prepared_sets(sessions, pool, policy, select_movements=True,
                                    menu_probe_familiar=set(), menu_probe_model=True)
    if source.get('status') != 'model_only':
        if report is not None:
            report['unresolved'].append('catalogModel')
        return
    slots = source['variables']
    refs = [v['members'][0]['reference'] for v in slots]
    rows = [(label, lo, hi, fixed, {i: c for i, c in enumerate(coeffs) if c})
            for label, lo, hi, fixed, coeffs in source['features']]
    total = base['workingSets']
    if replace_for:
        allowance = policy.get('directWorkAllowance')
        if type(allowance) is not int or allowance not in (1, 2):
            return
        total += allowance
    if replace_for or distribute:
        rows.append((('new_member',), 1, math.inf, 0,
                     {i: 1 for i, r in enumerate(refs) if r not in base['definition_ids']}))
    rows.append((('budget',), 0, total, 0, dict.fromkeys(range(len(slots)), 1)))
    floors = {m: min(n, weekly[m]['minimum']) for m, n in _coverage(base, weekly).items()}
    if replace_for:
        # A shared primary credit alone cannot buy the extra set budget.
        floors[replace_for] += 1
    if replace_for or distribute:
        for muscle, bounds in weekly.items():
            n = min(base['directSets'][muscle], bounds['minimum']) + int(muscle == replace_for)
            if n:
                rows.append((('primary', muscle), n, math.inf, 0, {
                    i: pool[r]['creditsPerWorkingSet'][muscle]['direct'] for i, r in enumerate(refs)
                    if pool[r]['creditsPerWorkingSet'].get(muscle, {}).get('direct')}))
    regions = base.get('directRegionalSets', base.get('directDeltSets', {}))
    for region, n in regions.items():
        parent = REGIONAL_MUSCLE_PARENT[region]
        if weekly.get(parent, {}).get('minimum'):
            # Retain breadth and weakest evidenced dose, without freezing a surplus.
            weakest = min(v for k, v in regions.items() if REGIONAL_MUSCLE_PARENT[k] == parent)
            floors[region] = max(weakest, floors.get(region, 0))
    if 'back' in weekly:
        for ref in base['definition_ids']:
            if pattern := _pull_pattern(pool[ref]):
                floors[pattern] = 1
    features = {r: _features(row, weekly) for r, row in pool.items()}
    for key, floor in floors.items():
        rows.append((('preserve', key), floor, math.inf, 0,
                     {i: features[r][key] for i, r in enumerate(refs) if features[r].get(key)}))

    # Integer sets and an occurrence flag, linked in both directions. Each
    # lower objective has at most total units across the whole week.
    signals = {r: _progression_counts([[(r, 1)]], pool) for r in pool}
    if replace_for or distribute:
        for key in (*PROGRESSION_RISKS, *_RISK_COUNTS):
            rows.append((('risk', key), 0, base['schedule'][key], 0,
                         {i: signals[r][key] for i, r in enumerate(refs) if signals[r][key]}))

    def cost(ref):
        value = 1
        for key in (*PROGRESSION_RISKS, 'unverifiedProgressionSets', 'untestedSets'):
            value = value * (total + 1) + signals[ref][key]
        return value

    model = [dict(lower=0, upper=v['upper'], objectiveCost=cost(r)) for v, r in zip(slots, refs, strict=True)]
    days = [{} for _ in sessions]
    for i, slot in enumerate(slots):
        flag = len(model)
        model.append(dict(lower=0, upper=1, objectiveCost=0))
        days[slot['members'][0]['day']][flag] = 1
        rows.append((('min', i), 0, math.inf, 0, {i: 1, flag: -slot['minimumWhenSelected']}))
        rows.append((('max', i), -math.inf, 0, 0, {i: 1, flag: -slot['upper']}))
    cap = min((rule['maximumExercises'] for rule in policy['executionRules']
               if rule.get('maximumExercises')), default=len(pool))
    for day, flags in enumerate(days):
        rows.append((('structure', day), 1, cap, 0, flags))
    # Do not buy a cheaper alternative with worse approved daily balance.
    for goal, field in [('session_set_balance', 'setSpread'), ('session_exercise_balance', 'exerciseSpread')]:
        if goal not in policy['objectiveOrder']:
            continue
        spread = base['schedule'][field]
        for a, first in enumerate(days):
            for b in range(a):
                delta = {i: 1 for i in first} | {i: -1 for i in days[b]}
                if goal == 'session_set_balance':
                    delta = {i - len(slots): v for i, v in delta.items()}
                rows.append(((goal, a, b), -spread, spread, 0, delta))
    if distribute:
        _distribution_rows(model, rows, days, refs, features, base, pool, weekly, signals)
    status, chosen = SolverSession(stable_search=True).solve(
        model, rows, timeout_seconds=max(0, deadline - time.monotonic()))
    if report is not None:
        stage = 'distribution' if distribute else f'direct:{replace_for}' if replace_for else 'catalog'
        report['stages'].append(stage)
        report.setdefault('solverStatus', {})[stage] = status
        if status not in ('optimal', 'infeasible'):
            report['unresolved'].append(stage)
    if chosen is None:
        return
    doses = Counter()
    selected_days = [[] for _ in sessions] if replace_for else None
    for i, ref in enumerate(refs):
        if chosen[i]:
            doses[ref] += chosen[i]
            if replace_for:
                selected_days[slots[i]['members'][0]['day']].append((ref, chosen[i]))
    if replace_for and not _supported_gain(base, pool, replace_for, selected_days):
        return
    option = summarize_doses(pool, weekly, doses)
    option['catalogSearch'] = dict(searchStatus=status, candidates=len(pool), setBudget=total)
    return option


def compare_catalog(menus, state, definitions, deadline, *, equipment=None, report=None):
    from .menu_screening import rank_weekly_menus

    policy = state['requirements']
    weekly = policy['auditTargets']['weeklyEffectiveSets']
    scheduled = [m for m in menus if m.get('schedule')]
    if not scheduled or time.monotonic() >= deadline:
        return
    candidates = state['exerciseCandidates']
    pool = {r: candidates[r] for r in sorted(state['preparationSelectionOptions']['admissibleDefinitionIds'])
            if r in candidates and r in definitions and weekly.keys() & candidates[r].get('creditsPerWorkingSet', {}).keys()
            and candidates[r]['creditsPerWorkingSet'] == muscle_credits_per_set(definitions[r])}
    rank_weekly_menus(scheduled, candidates, policy)
    base = scheduled[0]
    if not set(base['definition_ids']) <= pool.keys():
        if report is not None:
            report['unresolved'].append('catalog')
        return
    if equipment and time.monotonic() < deadline and not state.get('resolvedDecisions'):
        from .menu_exploration import compare_accessory
        compare_accessory(menus, base, pool, policy, definitions, equipment, deadline, report)
        if report is not None and time.monotonic() < deadline:
            report['stages'].append('accessory')
    if time.monotonic() < deadline:
        _compare_option(menus, base, pool, policy, definitions, deadline, report=report)
    groups = stimulus_groups(pool, weekly)
    if (time.monotonic() < deadline and not base['schedule'].get('projectedAdditions')
            and not policy.get('exerciseSelection') and not policy.get('notes')
            and (any(max(n for n, _ in loads) > min(n for n, _ in loads)
                     for loads in _daily_direct(base, pool, weekly).values())
                 or covered(base, groups) != groups.keys()
                 or any(count < regional_share(r, weekly)
                        for r, count in base.get('directRegionalSets', {}).items()))):
        _compare_option(menus, base, pool, policy, definitions, deadline, distribute=True, report=report)
    # At a weekly ceiling, another direct set requires freeing secondary credit elsewhere.
    if not policy.get('directWorkAllowance') or time.monotonic() >= deadline:
        return
    headrooms = [(pool[r].get('trainingEvidence') or {}).get('loadHeadroom') or {} for r in base['definition_ids']]
    if any((h.get('strengthReference') or {}).get('recordedStrengthGapDays') for h in headrooms):
        return
    for muscle, bounds in weekly.items():
        direct = base['directSets'][muscle]
        maximum = bounds.get('maximum')
        if (direct < bounds['minimum'] and maximum is not None
                and direct + base.get('indirectSets', {}).get(muscle, 0) + 1 > maximum):
            _compare_option(menus, base, pool, policy, definitions, deadline, replace_for=muscle, report=report)
            if time.monotonic() >= deadline:
                break


def _compare_option(menus, base, pool, policy, definitions, deadline, *, replace_for=None, distribute=False, report=None):
    from .menu_scheduling import PROGRESSION_RISKS, _schedule
    from .session_drafting import PREPARE_WORKOUT_SESSIONS_TOOL

    weekly = policy['auditTargets']['weeklyEffectiveSets']
    option = _joint_choice(base, pool, policy, deadline, replace_for=replace_for, distribute=distribute, report=report)
    if not option:
        return
    limit = PREPARE_WORKOUT_SESSIONS_TOOL['function']['parameters']['properties']['definition_ids']['maxItems']
    ids = option['definition_ids']
    if len(ids) > limit or time.monotonic() >= deadline:
        return
    for menu in menus:
        if menu.get('schedule') and set(ids) == set(menu['definition_ids']) and option['workingSets'] == menu['workingSets']:
            if not replace_for and not distribute:
                menu['catalogSearch'] = option['catalogSearch']
            return
    status = _schedule(option, {r: pool[r] for r in ids}, policy, definitions, deadline)
    after = option.get('schedule')
    if not after:
        if status != 'infeasible' and report is not None:
            report['unresolved'].append('catalogPlacement')
        return
    # Scheduling can redistribute the search doses. Verify the actual witness again.
    coverage = _coverage(option, weekly)
    if any(coverage[m] < min(n, weekly[m]['minimum']) for m, n in _coverage(base, weekly).items()):
        return
    if not retains_regions(base, option, weekly):
        return
    if any(goal in policy['objectiveOrder'] and after[key] > base['schedule'][key]
           for goal, key in [('session_set_balance', 'setSpread'), ('session_exercise_balance', 'exerciseSpread')]):
        return
    if replace_for:
        before = base['schedule']
        if (not _supported_gain(base, pool, replace_for, after['days'])
                or coverage[replace_for] < _coverage(base, weekly)[replace_for] + 1
                or ('back' in weekly and not {_pull_pattern(pool[r]) for r in base['definition_ids']} - {None}
                    <= {_pull_pattern(pool[r]) for r in ids})
                or (before['setupChanges'] is not None
                    and (after['setupChanges'] is None or after['setupChanges'] > before['setupChanges']))
                or any(option['directSets'][m] < min(base['directSets'][m], b['minimum']) + int(m == replace_for)
                       for m, b in weekly.items())
                or any(after[k] > before[k] for k in (*PROGRESSION_RISKS, *_RISK_COUNTS,
                    'peakSupportingSetsOnIsolationDay', 'supportingSetsOnIsolationDays',
                    'repeatedMuscleInvolvements', 'sharedAccessoryChangeDays', 'largestNextStepPct', 'peakIsolationSets'))
                or any(after[k] < before[k] for k in ('minimumKnownRoomPct', 'minimumProgressionSteps',
                    'minimumHigherLoadOptions', 'mainMovementDays', 'directMuscleDays'))):
            return
        option['catalogSearch']['directGainFor'] = replace_for
    if distribute:
        patterns = {_pull_pattern(pool[r]) for r in base['definition_ids']} - {None}
        if not patterns <= {_pull_pattern(pool[r]) for r in ids}:
            return
        if not _distribution_gain(base, option, pool, weekly):
            return
        groups = stimulus_groups(pool, weekly)
        gained = covered(option, groups) - covered(base, groups)
        if gained:
            option['catalogSearch']['stimulusCoverageAdded'] = sorted(gained)
        else:
            option['catalogSearch']['directDistributionImproved'] = True
    menus.append(option)
