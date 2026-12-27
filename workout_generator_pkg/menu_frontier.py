"""Advisory comparisons of screened schedules, before exercise selection."""

from .muscle_roles import direct_coverage_rank
from .training_anatomy import REGIONAL_MUSCLE_PARENT, regional_rank


_APPROVED = {'workload_economy': 'workingSets', 'session_set_balance': 'setSpread',
             'session_exercise_balance': 'exerciseSpread'}
_MAXIMIZE = ('mainMovementDays', 'directMuscleDays')
_COUNTS = (*_MAXIMIZE, 'setSpread', 'exerciseSpread', 'peakIsolationSets',
           'supportingSetsOnIsolationDays', 'repeatedMuscleInvolvements', 'sharedPrimarySets')


def compare_schedules(menus, policy, *, stimulus=None):
    """Report observed tradeoffs independently of the approved lexicographic order."""
    order = policy.get('objectiveOrder') or []
    if not order or policy.get('objectiveTiers') or set(order) - _APPROVED.keys():
        return {}
    targets = policy.get('auditTargets', {}).get('weeklyEffectiveSets', {})
    scheduled = [m for m in menus if m.get('schedule')]
    if len(scheduled) < 2:
        return {}

    # Compare like evidence only. A missing transition count is not a free setup.
    known = all(m['schedule'].get('setupChanges') is not None for m in scheduled)
    metrics = (*_COUNTS, 'setupChanges') if known else _COUNTS
    for metric in ('sharedMajorityExcess', 'unmatchedBandSets', 'directPeakExcess', 'peakLowerBackCompoundSetsOnHeavyBracingDay', 'sharedAccessoryChangeDays', 'peakSupportingSetsOnIsolationDay',
                   'nearLimitSets', 'oversizedStepSets', 'loadConcernSets', 'untestedSets', 'unverifiedProgressionSets', 'unknownMovementSets'):
        if all(metric in m['schedule'] for m in scheduled):
            metrics += (metric,)
    if all('unsupportedTrunkSets' in m['schedule'] for m in scheduled):
        metrics += ('unsupportedTrunkSets',)
    maximize = set(_MAXIMIZE)
    if all('repProgressSets' in m['schedule'] for m in scheduled):
        maximize.add('repProgressSets')
        metrics += ('repProgressSets',)
    if all(m['schedule'].get('largestNextStepPct', 0) > 0 for m in scheduled):
        metrics += ('largestNextStepPct',)
    for metric in ('minimumKnownRoomPct', 'minimumHigherLoadOptions', 'minimumProgressionSteps'):
        if all(m['schedule'].get(metric, 0) > 0 for m in scheduled):
            maximize.add(metric)
            metrics += (metric,)
    facts, coverage, missing = {}, {}, {}
    compare_order = all('sequenceCost' in m['schedule'] for m in scheduled)
    for menu in scheduled:
        key = menu['menuId']
        if key in facts or any(menu['schedule'].get(k) is None for k in metrics):
            return {}
        facts[key] = {k: menu['schedule'][k] for k in metrics}
        if compare_order:
            facts[key].update(zip(('priorHeavyDirect', 'priorHeavySupport', 'priorMainDirect',
                'priorMainSupport', 'adjacentDirect', 'adjacentSupport', 'consecutiveGripHintSets'),
                menu['schedule']['sequenceCost'], strict=True))
        facts[key].update(workingSets=menu['workingSets'],
                          unfamiliar=len(set(menu['definition_ids']) - set(menu['familiar'])))
        missing[key] = frozenset(
            ({'row', 'vertical_pull'} - set(menu.get('directPullPatterns', [])) if 'back' in targets else set())
            | {r for r, parent in REGIONAL_MUSCLE_PARENT.items() if targets.get(parent, {}).get('minimum')
               and not menu.get('directRegionalSets', menu.get('directDeltSets', {})).get(r)})
        coverage[key] = direct_coverage_rank(menu['directSets'], menu.get('sharedDirectSets', {}), targets)

    balance = {m['menuId']: regional_rank(m.get('directRegionalSets', m.get('directDeltSets', {})), targets)
               for m in scheduled}
    approved = {key: tuple(row[_APPROVED[goal]] for goal in order) for key, row in facts.items()}
    best = min(approved.values())
    leaders = [key for key, value in approved.items() if value == best]
    # Keep equal alternatives. No exchange rate between an extra set, an
    # equipment switch and a lost muscle exposure is implied by these axes.
    costs = {key: tuple(-v if k in maximize else v for k, v in row.items()) + (coverage[key], missing[key], balance[key])
             for key, row in facts.items()}
    frontier = [key for key, current in costs.items()
                if not any(other != current and all(a <= b for a, b in zip(other, current, strict=True))
                           and (not stimulus or stimulus[key] <= stimulus[other_key])
                           for other_key, other in costs.items())]
    baseline = next(key for key in leaders if key in frontier)
    deltas = {}
    for key in frontier:
        if key == baseline:
            continue
        deltas[key] = {k: v - facts[baseline][k] for k, v in facts[key].items() if v != facts[baseline][k]}
        if missing[key] != missing[baseline]:
            deltas[key]['coverageAdded'] = sorted(missing[baseline] - missing[key])
            deltas[key]['coverageLost'] = sorted(missing[key] - missing[baseline])
        if stimulus and stimulus[key] != stimulus[baseline]:
            deltas[key]['stimulusAdded'] = sorted(stimulus[key] - stimulus[baseline])
            deltas[key]['stimulusLost'] = sorted(stimulus[baseline] - stimulus[key])
        if coverage[key] != coverage[baseline]:
            deltas[key]['splitDirectCoverage'] = 'better' if coverage[key] < coverage[baseline] else 'worse'
    return {'approvedOrder': list(order), 'approvedBestIds': leaders, 'nonDominatedIds': frontier,
            'baselineId': baseline, 'deltas': deltas,
            'scope': 'Screened schedules only. Deltas are option minus baseline. More mainMovementDays and '
                     'directMuscleDays, higher minimums, more repProgressSets and smaller remaining metrics are preferred. Tradeoffs do not override approved '
                     'priorities or verify equipment access.' + ('' if known else ' Unknown setup counts excluded.')}
