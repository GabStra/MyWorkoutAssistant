"""Policy-relative stress tests, not alternative physiological volume accounting."""
from collections import Counter
from math import ceil

from .programming_policy import coverage_balance_cost, expand_goal_tiers, goal_programming_costs


def volume_targets(policy):
    limits = policy.get('auditTargets', {}).get('weeklyEffectiveSets', {})
    targets = {}
    for tier in policy.get('objectiveTiers', []):
        for goal in tier:
            kind, _, key = goal['metric'].partition(':')
            minimum = limits.get(key, {}).get('preferredMinimum')
            if kind == 'weekly_volume' and goal['target'] == 0 and minimum:
                targets[key] = minimum
    return targets


def conservative_units(credits, targets):
    """Half-set units: drop indirect credit, stress shared primary work at half credit.

    Only compare overlap between requested targets. Do not penalize a definition
    for extra anatomical labels or change the authoritative native audit.
    """
    primary = {key for key in targets if credits.get(key) == 1}
    return dict.fromkeys(primary, 1 if len(primary) > 1 else 2)


def stress_test(days, audit, policy):
    from .weekly_frontier import _recipes
    targets = volume_targets(policy)
    _, credits = _recipes(days, audit) if len(audit.get('workouts', [])) == len(days) else ({}, {})
    if not credits:
        return None
    direct, shared = Counter(), Counter()
    for day in days:
        for item in day['exercises']:
            n = item['numWorkSets'] * day.get('timesCompletedInAWeek', 1)
            for key, units in conservative_units(credits[item['definition_id']], targets).items():
                (direct if units == 2 else shared)[key] += n
    return {key: dict(focused=direct[key], shared=shared[key],
                      conservative=direct[key] + shared[key] / 2,
                      shortfall=max(0, target - direct[key] - shared[key] / 2))
            for key, target in targets.items()}


def probe_stages(policy):
    """Solve only a contiguous, modelled prefix of the requested priorities."""
    stages = []
    for stage in expand_goal_tiers(policy, policy.get('objectiveOrder', [])):
        if stage not in {'goal_tier_0_total', 'goal_tier_0_worst', 'workload_economy', 'source_balance'}:
            break
        stages.append(stage)
    return stages if 'goal_tier_0_total' in stages else []


def preference_prefix(policy, audit, review):
    """Only rank stages this probe can evaluate. Never leapfrog an unknown priority."""
    values = {'weekly_volume:' + k: v for k, v in review['muscleGaps'].items()}
    values.update({'weekly_effective_sets:' + k: -v['effective']
                   for k, v in audit.get('weeklyVolume', {}).items() if v.get('effective') is not None})
    stages = goal_programming_costs(policy, values, audit.get('weeklyCoverageSets', {}))
    stages['workload_economy'] = audit.get('weeklyWorkingSets')
    stages['source_balance'] = coverage_balance_cost(policy, audit)
    result = []
    for name in probe_stages(policy):
        if stages.get(name) is None:
            break
        result.append(stages[name])
    return result


def support_overlap(day, definitions):
    from .week_quality import demands
    totals, largest = Counter(), Counter()
    for item in day['exercises']:
        for key in demands(definitions[item['definition_id']]):
            totals[key] += item['numWorkSets']
            largest[key] = max(largest[key], item['numWorkSets'])
    return sum((totals - largest).values())


def resilience_goals(model, days, items, counts, weekly, policy, credits, definitions, evidence):
    """Compare equal-dose proposals by stress-test gaps, support overlap and load runway."""
    from .week_quality import demands, progression_evidence
    targets = volume_targets(policy)
    units = {ref: conservative_units(row, targets) for ref, row in credits.items()}
    risk = []
    for key, target in targets.items():
        required = ceil(2 * target)
        gap = model.new_int_var(0, required, '')
        model.add_max_equality(gap, [0, required - sum(
            weekly[ref] * row.get(key, 0) for ref, row in units.items())])
        risk.append(gap)
    support = {ref: demands(definitions[ref]) for ref in weekly}
    overlap, progression = [], []
    for i, day in enumerate(days):
        cap = sum(x['numWorkSets'] for x in day['exercises'])
        for key in sorted(set().union(*support.values())):
            loads = [counts[i, ref] for ref in weekly if key in support[ref]]
            if len(loads) > 1:
                largest = model.new_int_var(0, cap, '')
                model.add_max_equality(largest, loads)
                overlap.append(sum(loads) - largest)
        for ref in weekly:
            profile = progression_evidence(evidence.get(ref, {}), items[i, ref])
            unfamiliar_support = bool(support[ref]) and not profile['comparableDates']
            progression.append(counts[i, ref] * (profile['cost'] + int(unfamiliar_support)))
    return sum(risk), sum(overlap), sum(progression)
