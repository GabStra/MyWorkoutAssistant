"""Bounded weekly alternatives. Only native audits and the normal choice gate admit a draft."""
import json
from collections import Counter, defaultdict
from itertools import combinations, islice

from .programming_guidelines import approved_work_set_bounds, canonical_execution_order_draft
from .recipe_contracts import library_definitions_by_reference

# Search budgets, not training rules. Keep expensive ordering and native checks bounded.
MAX_MOVES = 4096
MAX_ORDERS = 64
MAX_AUDITS = 12


def session_recovery_seconds(day):
    """Count main-work timers, including paired sets and non-final round transitions."""
    if day.get('supersetModes'):
        return None  # Timed blocks can override the member timers.
    seconds = 0
    items = day['exercises']
    for index, item in enumerate(items):
        group = item.get('superset')
        count = item.get('numWorkSets')
        rest = item.get('restBetweenSetsSeconds' if group is None else 'restAfterSupersetExerciseSeconds')
        transition = item.get('restAfterExerciseSeconds')
        if not all(type(value) is int for value in (count, rest, transition)):
            return None
        continues = group is not None and index + 1 < len(items) and items[index + 1].get('superset') == group
        seconds += (count if continues else count - 1) * rest + transition
        seconds += count * (item.get('intraSetRestInSeconds') or 0)
    return seconds


def weekly_timers(days):
    timers = [session_recovery_seconds(day) for day in days]
    if not timers or None in timers:
        return None
    return max(timers), sum(value * day.get('timesCompletedInAWeek', 1) for value, day in zip(timers, days))


def movement_multiplier(item):
    """Alternating reps per side double movement count, not sets or rests."""
    return 2 if item.get('intraSetRestInSeconds') is not None or item.get('repCountingMode') == 'PER_SIDE' else 1


def session_work(day):
    """Report execution volume separately from physical sets and measured elapsed time."""
    low = high = paired = untimed = 0
    seconds_low = seconds_high = 0
    for item in day['exercises']:
        sets = item['numWorkSets']
        sides = movement_multiplier(item)
        paired += sets if item.get('intraSetRestInSeconds') is not None else 0
        if item.get('durationSeconds'):
            duration = sets * sides * item['durationSeconds']
            seconds_low += duration
            seconds_high += duration
            continue
        targets = item.get('targetSetPrescriptions')
        template = item.get('workSetTemplate')
        if targets:
            minimum = maximum = sum(entry['reps'] for entry in targets)
        elif template:
            minimum = maximum = sets * template['reps']
        elif item.get('minReps') and item.get('maxReps'):
            minimum, maximum = sets * item['minReps'], sets * item['maxReps']
        else:
            untimed += sets
            continue
        low += sides * minimum
        high += sides * maximum
        if item.get('repDurationSeconds'):
            seconds_low += minimum * sides * item['repDurationSeconds']
            seconds_high += maximum * sides * item['repDurationSeconds']
        else:
            untimed += sets
    return {'pairedSets': paired, 'repRangeIncludingBothSides': [low, high],
        'prescribedActiveSecondsRange': None if untimed or day.get('supersetModes') else [seconds_low, seconds_high],
        'setsWithoutExplicitTiming': untimed,
        'rampUpExerciseCount': sum(bool(item.get('generateWarmUpSets')) for item in day['exercises'])}


def prescribed_time_bounds(days):
    """Main work plus recovery only; no guessed tempo, setup or ramp-up times."""
    bounds = []
    for day in days:
        rest = session_recovery_seconds(day)
        active = session_work(day)['prescribedActiveSecondsRange']
        if rest is None or active is None:
            return None
        bounds.append([rest + value for value in active])
    return bounds


def repeat_gaps(days):
    """Shortest calendar gap in days for each repeated exercise, including Sunday to Monday."""
    schedule = defaultdict(set)
    for day in days:
        dates = day.get('trainingDays') or []
        if (len(set(dates)) != day.get('timesCompletedInAWeek', 1)
                or any(type(date) is not int or not 0 <= date < 7 for date in dates)):
            return {}
        for item in day['exercises']:
            schedule[item['definition_id']].update(dates)
    result = {}
    for reference, dates in schedule.items():
        if len(dates) > 1:
            ordered = sorted(dates)
            result[reference] = min(b - a for a, b in zip(ordered, ordered[1:] + [ordered[0] + 7]))
    return result


def _moves(days, reports, needed, definitions, requirements):
    """Reuse complete prescriptions; allow one intermediate move across the week."""
    slots, donors, recipients = {}, set(), []
    counts = Counter(item['definition_id'] for day in days for item in day['exercises'])
    for i, (day, report) in enumerate(zip(days, reports)):
        for j, (item, contribution) in enumerate(zip(day['exercises'], report.get('contributions', []))):
            if item.get('superset') is not None or item.get('targetSetPrescriptions') or item.get('setTextOverrides'):
                continue
            slots[i, j] = item
            if counts[item['definition_id']] > 1:
                donors.add((i, j))
            if any(contribution['credits'].get(key, {}).get('direct', 0) > 0 for key in needed):
                recipients.append((i, j))

    def allows(item, count):
        bounds = approved_work_set_bounds(item, definitions.get(item['definition_id'], {}), requirements)
        declared = item.get('allocationBounds') or bounds
        return max(bounds['minimum'], declared['minimum']) <= count <= min(bounds['maximum'], declared['maximum'])

    for first, second in combinations(slots, 2):
        if (first[0] != second[0] and days[first[0]].get('timesCompletedInAWeek', 1)
                == days[second[0]].get('timesCompletedInAWeek', 1)
                and slots[first]['definition_id'] != slots[second]['definition_id']):
            yield 'exchange', {first: slots[second], second: slots[first]}

    for source in recipients:
        recipe = slots[source]
        for donor in slots:
            old = slots[donor]
            if old['definition_id'] == recipe['definition_id']:
                continue
            if allows(old, old['numWorkSets'] - 1) and allows(recipe, recipe['numWorkSets'] + 1):
                yield 'set_transfer', {donor: dict(old, numWorkSets=old['numWorkSets'] - 1),
                    source: dict(recipe, numWorkSets=recipe['numWorkSets'] + 1)}
            if donor not in donors:
                continue
            count = min(old['numWorkSets'], recipe['numWorkSets'])
            if not allows(recipe, count):
                continue
            added = dict(recipe, numWorkSets=count)
            yield 'replacement', {donor: added}
            for bridge, moved in slots.items():
                if bridge[0] != donor[0] and moved['definition_id'] not in (
                        old['definition_id'], recipe['definition_id']):
                    yield 'cross_session', {donor: moved, bridge: added}
            # Exchange the original recipient with another occurrence of the donor.
            # This can separate direct exposures without changing the new weekly dose.
            for other in sorted(donors):
                if other != donor and slots[other]['definition_id'] == old['definition_id']:
                    yield 'rotation', {donor: added, source: slots[other], other: recipe}


def _changed_days(days, changes, mandatory):
    changed = {}
    for i, _ in changes:
        if i not in changed:
            changed[i] = dict(days[i], exercises=list(days[i]['exercises']))
    for (i, j), item in changes.items():
        changed[i]['exercises'][j] = item
    for day in changed.values():
        items = day['exercises']
        if len({item['definition_id'] for item in items}) != len(items):
            return None
        roles = {role for item in items for role in item.get('satisfiesCoverage', [])}
        if not mandatory <= roles:
            return None
    return changed


def _work(days):
    return sum(day.get('timesCompletedInAWeek', 1) * sum(item['numWorkSets'] for item in day['exercises'])
        for day in days)


def _estimated_gaps(baseline, changes, credits):
    """Order search only. Recompute all credits on the final prescription before admission."""
    audit = baseline['audit']
    delta = Counter()
    for (i, j), new in changes.items():
        day = baseline['submittedDraft']['workouts'][i]
        for item, sign in ((day['exercises'][j], -1), (new, 1)):
            count = sign * item['numWorkSets'] * day.get('timesCompletedInAWeek', 1)
            for target, credit in credits[item['definition_id']].items():
                delta[target] += count * credit
    losses = 0
    for row in audit.get('volumePreferenceEvidence', {}).get('weekly', []):
        if row['actual'] is None:
            continue
        value = row['actual'] + delta[row['muscle']]
        if (value < row['preferredMinimum'] - row['shortfall']
                or (row['preferredMaximum'] is not None and value > row['preferredMaximum'] + row['excess'])):
            losses += 1
    return losses


def weekly_shortlist(baseline, policy, equipment, stats):
    """Diversify by move type before the expensive native checks; never infer audit success."""
    draft = baseline['submittedDraft']
    days = draft['workouts']
    timers = weekly_timers(days)
    needed = {entry['muscle'] for entry in baseline['audit'].get('volumePreferenceEvidence', {}).get('weekly', [])
        if entry['status'] == 'below_preferred'}
    if not timers:
        return
    bounds = prescribed_time_bounds(days)
    gaps = repeat_gaps(days)
    definitions = library_definitions_by_reference(equipment)
    credits = {}
    for day, report in zip(days, baseline['audit']['workouts']):
        for item, contribution in zip(day['exercises'], report.get('contributions', [])):
            credits[item['definition_id']] = {
                key: (value['direct'] + value['indirect']) / item['numWorkSets']
                for key, value in contribution['credits'].items()}
    mandatory = {rule['key'] for rule in policy.get('requiredCoverage', []) if rule['scope'] == 'eachSession'}
    workload = _work(days)
    buckets = defaultdict(list)
    moves = _moves(days, baseline['audit']['workouts'], needed, definitions, policy)
    for kind, changes in islice(moves, MAX_MOVES):
        stats['movesExamined'] += 1
        changed = _changed_days(days, changes, mandatory)
        if not changed:
            continue
        proposed = [changed.get(i, day) for i, day in enumerate(days)]
        if _work(proposed) > workload:
            continue
        # The raw timers here only prioritize search. Ordering can change block transitions.
        if kind == 'exchange':
            revised = repeat_gaps(proposed)
            if any(revised.get(key, 0) < gap for key, gap in gaps.items()):
                continue
        priority = (_estimated_gaps(baseline, changes, credits), weekly_timers(proposed))
        buckets[kind].append((priority, changed))
    for bucket in buckets.values():
        bucket.sort(key=lambda pair: pair[0])
    seen = set()
    for rank in range(max(map(len, buckets.values()), default=0)):
        for kind, bucket in buckets.items():
            if rank >= len(bucket):
                continue
            if stats['ordersChecked'] >= MAX_ORDERS or stats['auditsAttempted'] >= MAX_AUDITS:
                return
            changed = bucket[rank][1]
            stats['ordersChecked'] += 1
            ordered = canonical_execution_order_draft({'workouts': list(changed.values())}, policy, equipment)
            if ordered is None:
                continue
            updated = dict(zip(changed, ordered['workouts']))
            proposal = [updated.get(i, day) for i, day in enumerate(days)]
            key = json.dumps(proposal, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            peak, total = weekly_timers(proposal)
            if peak > timers[0] or total > timers[1]:
                continue
            if bounds:
                updated_bounds = prescribed_time_bounds(proposal)
                if not updated_bounds or max(high for _, high in updated_bounds) > max(high for _, high in bounds):
                    continue
            if kind == 'exchange' and (peak, total) == timers and repeat_gaps(proposal) == gaps:
                continue
            stats['auditsAttempted'] += 1
            yield kind, dict(draft, workouts=proposal)


def select_weekly_tradeoff(choices, requirements, stats):
    """Choose what to show, not what to authorize. Never score a changed dose by a
    post-workload arrangement tier or give an unknown objective a zero cost.
    """
    from .joint_planning import _ordered_joint_objective_names

    costs = [choice['jointCandidateComparison'].get('objectiveCosts', {}).get('candidate', {})
        for _, choice in choices]
    available = {key: all(type(row.get(key)) in (int, float) for row in costs)
        for key in set().union(*costs)}
    order = _ordered_joint_objective_names(requirements, available)
    if 'workload_economy' in order and any(kind != 'exchange' for kind, _ in choices):
        order = order[:order.index('workload_economy') + 1]
    rows = []
    for (kind, choice), cost in zip(choices, costs):
        days = choice['submittedDraft']['workouts']
        peak, total = weekly_timers(days)
        gaps = repeat_gaps(days)
        rows.append({'move': kind, 'objectives': [cost[key] for key in order],
            'peakRecoverySeconds': peak, 'weeklyRecoverySeconds': total,
            'repeatGapsDays': gaps})
    # Spacing is a tie-break only for the same repeated identities. Avoid rewarding
    # a missing calendar or comparing the gaps of different exercises.
    def rank(index):
        row = rows[index]
        return row['objectives'], row['peakRecoverySeconds'], row['weeklyRecoverySeconds']

    best = min(map(rank, range(len(rows))))
    tied = [index for index in range(len(rows)) if rank(index) == best]
    common = set.intersection(*(set(rows[index]['repeatGapsDays']) for index in tied))
    selected = max(tied, key=lambda index: sorted(rows[index]['repeatGapsDays'][ref] for ref in common))
    result = choices[selected][1]
    result['weeklyRefinement'] = {**stats, 'eligibleCount': len(rows), 'selectedMove': rows[selected]['move'],
        'objectiveOrder': order, 'selectedIndex': selected, 'alternatives': rows,
        'scope': 'Bounded same-menu proposals, not a global optimum. Compare common dose and work objectives, '
            'then peak and weekly recovery timers and shared repeat spacing. No approval or measured duration implied.'}
    return result
