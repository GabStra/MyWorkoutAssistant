"""Advisory search features. Never qualify roles or transfer loads between variants."""
from collections import Counter

from .muscle_roles import REGIONAL_MUSCLE_PARENT
from .programming_demands import definition_demand_facts


def hints(definition):
    profile = definition.get('planningProfile') or {}
    return profile.get('inferred', {}) if profile.get('review') == 'independent_pass' else {}


def _primary(definition):
    return {REGIONAL_MUSCLE_PARENT.get(k, k)
            for k in (definition.get('trainingMuscles') or {}).get('primary', [])}


def _patterns(row):
    return set(row.get('patterns', [])) - {'other', 'isolation'}


def _family(row):
    return (row.get('family') or '').replace('_', ' ').strip().casefold()


def _supported(row):
    return row.get('support') in {'bench', 'floor', 'machine'}


def signals(definition):
    """Report only positive hints. Explicit sourced absence overrides inference."""
    row = hints(definition)
    known = definition_demand_facts(definition)
    return ({key for key in row.get('demands', []) if known.get(key, {}).get('status') != 'absent'}
            | set(row.get('stabilizers', [])))


def related_action(source, other):
    """Shortlist only. Shared action is not proof of load or prescription equivalence."""
    a, b = hints(source), hints(other)
    if not a or not b or not (_primary(source) & _primary(other)):
        return False
    if not source.get('exerciseType') or source['exerciseType'] != other.get('exerciseType'):
        return False
    categories = {source.get('exerciseCategory'), other.get('exerciseCategory')}
    if None in categories:
        return False
    if len(categories) > 1 or _primary(source) != _primary(other):
        # Broader matches require an explicit compound pattern, not just
        # shared muscles, an isolation label or a similar-sounding family.
        if not categories <= {'HEAVY_COMPOUND', 'MODERATE_COMPOUND'} or not _patterns(a) or not _patterns(b):
            return False
    left, right = _patterns(a), _patterns(b)
    if left and right:
        if left != right:
            return False
    elif not _family(a) or _family(a) in {'isolation', 'other'} or _family(a) != _family(b):
        return False
    for field in ('planes', 'focus'):
        if a.get(field) and b.get(field) and set(a[field]).isdisjoint(b[field]):
            return False
    return True


def compatible(source, other):
    if not related_action(source, other):
        return False

    def side(d):
        return (d.get('reviewedExecution') or {}).get('limbMode') or hints(d).get('laterality')
    return bool(side(source) and side(source) == side(other))


def alternatives(selected, eligible, definitions, policy, required, history):
    """Route comparable alternatives to normal independent qualification."""
    from .progression_runway import progression_evidence
    targets = {k for k, bounds in policy.get('auditTargets', {}).get('weeklyEffectiveSets', {}).items()
               if bounds.get('preferredMinimum')}
    evidence = {row['reference']: progression_evidence(row, {}) for row in history}
    from .joint_planning import _candidate_setup_transition_evidence, _setup_evidence_losses
    setups = {}

    def setup(ref):
        if ref not in setups:
            movement = dict(definition_id=ref, numWorkSets=1)
            setups[ref] = _candidate_setup_transition_evidence(
                {'exercises': [movement]}, definitions, policy)
        return setups[ref]

    pairs = []
    def secondary(d):
        return set(d['trainingMuscles'].get('secondary', [])) & targets
    # Protect complementary work across the whole menu, not just each pair.
    def roles(d):
        return _primary(d) | {REGIONAL_MUSCLE_PARENT.get(k, k)
                              for k in (d.get('trainingMuscles') or {}).get('secondary', [])}

    carriers = Counter(k for ref in selected for k in roles(definitions[ref]))
    existing_gear = {definitions[ref].get('equipmentId') for ref in selected}
    available = sorted(set(eligible) - set(selected))
    for src in selected:
        source = definitions[src]
        a = hints(source)
        if not a or source['id'] in required:
            continue
        for ref in available:
            other = definitions[ref]
            if (_primary(source) & targets) - _primary(other):
                continue
            if not compatible(source, other):
                continue
            b = hints(other)
            if (set(a.get('progression', [])) & {'load', 'reps'}) - set(b.get('progression', [])):
                continue
            support = (not _supported(a) and _supported(b) and bool(signals(source))
                       and a.get('support') in {'standing_supported', 'unsupported'})
            familiar = evidence.get(ref, {}).get('comparableDates', 0) > 0
            before, after = evidence.get(src, {}), evidence.get(ref, {})
            # Don't trade demonstrated load capacity for an untested support
            # change. No comparable records is not a zero starting weight.
            if before.get('runway') == 'available' and after.get('runway', 'unknown') != 'available':
                continue
            runway = (after.get('runway') == 'available' and after['cost'] < before.get('cost', 4))
            # Changing categories requires positive progression evidence;
            # never substitute solely because the new profile lacks support tags.
            if not runway and (not support or source['exerciseCategory'] != other['exerciseCategory']):
                continue
            if not runway and after.get('relatedCeilingRisk'):
                continue
            # Use the final comparison's evidence rule before bundling swaps.
            # The full prescription and retained resources are rechecked later.
            if _setup_evidence_losses([setup(src)], [setup(ref)]):
                continue
            loading = (other['planningProfile'].get('derived') or {}).get('selectableLoad') or {}
            # Never compare kg across movements. Count options only as a last tie-break.
            lost = roles(source) - roles(other)
            unique = {key for key in lost if carriers[key] == 1}
            added_support = signals(other) - signals(source)
            rank = (len(unique & targets), len(_primary(source) - _primary(other)),
                    len(secondary(source) - secondary(other)), not runway, len(unique),
                    len(added_support), other.get('equipmentId') not in existing_gear,
                    after.get('confidenceCost', 3), after.get('cost', 4), not support, not familiar,
                    -len(signals(source)), -loading.get('selectableCount', 0), src, ref)
            pairs.append((rank, src, ref))
    chosen = {}
    shared = Counter(definitions[ref].get('equipmentId') for _, _, ref in pairs)
    def order(pair):
        rank, _, ref = pair
        return (*rank[:-2], -shared[definitions[ref].get('equipmentId')], *rank[-2:])
    for _, src, ref in sorted(pairs, key=order):
        if src not in chosen and ref not in chosen.values():
            lost = roles(definitions[src]) - roles(definitions[ref])
            if any(carriers[k] <= 1 for k in lost & targets):
                continue
            carriers.subtract(roles(definitions[src]))
            carriers.update(roles(definitions[ref]))
            chosen[src] = ref
    return chosen


def fixed_slot_progression(baseline, alternate, definitions, policy, history):
    """Isolate a progression gain without changing order, dose or other recipes."""
    from copy import deepcopy
    from .progression_runway import progression_evidence

    days = baseline['workouts']
    refs = list(dict.fromkeys(x['definition_id'] for d in days for x in d['exercises']))
    recipes = {}
    for day in alternate['workouts']:
        for item in day['exercises']:
            recipes.setdefault(item['definition_id'], []).append(item)
    # Only use replacements from the qualified alternative. Required
    # identities retained there cannot be removed by this probe.
    removed = [ref for ref in refs if ref not in recipes]
    added = sorted(recipes.keys() - set(refs))
    if not removed or not added:
        return None
    swaps = alternatives(removed, added, definitions, policy, set(), history)
    evidence = {row['reference']: row for row in history}
    draft = deepcopy(baseline)
    changed = False
    for src, dst in swaps.items():
        slots = [(day, i) for day in draft['workouts']
                 for i, x in enumerate(day['exercises']) if x['definition_id'] == src]
        if len(slots) != len(recipes[dst]):
            continue
        def improves(old, new):
            before = progression_evidence(evidence.get(src, {}), old)
            after = progression_evidence(evidence.get(dst, {}), new)
            return (old['numWorkSets'] == new['numWorkSets']
                    and set(old['satisfiesCoverage']) <= set(new['satisfiesCoverage'])
                    and after['runway'] == 'available' and after['cost'] < before['cost'])
        if all(improves(day['exercises'][i], item) for (day, i), item in zip(slots, recipes[dst])):
            for (day, i), item in zip(slots, recipes[dst]):
                day['exercises'][i] = deepcopy(item)
            changed = True
    if not changed:
        return None
    from .session_budget import fit_transitions
    for old, new in zip(days, draft['workouts']):
        if not fit_transitions(old, new, policy, definitions):
            return None
    return draft


def profile_review(days, definitions):
    result = []
    for day in days:
        exposures, patterns, supported = Counter(), Counter(), []
        for x in day['exercises']:
            d = definitions[x['definition_id']]
            row = hints(d)
            if _supported(row):
                supported.append(x['definition_id'])
            for key in signals(d):
                exposures[key] += x['numWorkSets']
            for key in _patterns(row):
                patterns[key] += x['numWorkSets']
        result.append(dict(supported=supported, advisoryExposures=dict(exposures),
                           advisoryPatterns=dict(patterns)))
    return result


def substitution_goals(model, days, templates, weekly, counts, definitions, policy, required, history):
    """Offer a non-regressing contrast, not a new global priority or eligibility rule."""
    source = list(dict.fromkeys(x['definition_id'] for d in days for x in d['exercises']))
    swaps = alternatives(source, templates, definitions, policy, required, history)
    if not swaps:
        return None
    # Only independently qualified substitutes may enter this probe. Preserve
    # existing movement work and compare concentration rather than missing tags.
    for ref in templates.keys() - set(source) - set(swaps.values()):
        model.add(weekly[ref] == 0)
    for rule in policy['requiredCoverage']:
        if rule.get('intent') != 'development':
            continue
        role = rule['key']
        previous = sum(x['numWorkSets'] for d in days for x in d['exercises']
                       if role in x['satisfiesCoverage'])
        model.add(sum(weekly[ref] for ref, item in templates.items()
                      if role in item['satisfiesCoverage']) >= previous)
    model.add(sum(weekly[ref] for ref in swaps.values()) > 0)
    concentration = []
    for src, dst in swaps.items():
        # Keep each role in a single variant for comparable progression.
        use_new = model.new_bool_var('')
        model.add(weekly[src] == 0).only_enforce_if(use_new)
        model.add(weekly[dst] == 0).only_enforce_if(use_new.Not())
        model.add(weekly[src] + weekly[dst] > 0)
        if _supported(hints(definitions[src])) or not _supported(hints(definitions[dst])):
            continue
        for i in range(len(days)):
            other = [ref for ref in templates if ref not in (src, dst)
                     and signals(definitions[ref]) & signals(definitions[src])]
            if other:
                overlap = model.new_int_var(0, sum(x['numWorkSets'] for x in days[i]['exercises']), '')
                model.add_min_equality(overlap, [counts[i, src], sum(counts[i, ref] for ref in other)])
                concentration.append(overlap)
    return sum(concentration)
