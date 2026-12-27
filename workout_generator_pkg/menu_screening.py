"""Advisory weekly movement comparison before the model commits a menu."""

from collections import Counter

from .allocation import allocate_prepared_sets
from .muscle_roles import REGIONAL_MUSCLE_PARENT, direct_coverage_rank, shared_primary_contribution
from .programming_guidelines import approved_work_set_bounds
from .programming_policy import SESSION_BALANCE_METRICS


def _hints(entry):
    profile = entry.get('planningProfile') or {}
    return profile.get('inferredOnly', {}) if profile.get('review') == 'independent_pass' else {}


def _familiar(entry):
    history = entry.get('trainingEvidence') or {}
    return (history.get('status') == 'comparable_records'
            and not history.get('loadSuitabilityConcerns')
            and not (history.get('loadHeadroom') or {}).get('observedAtCurrentEquipmentMaximum'))


def _distinct_movements(pool, muscles, *, by_primary=False):
    # Compare one representative of each reviewed action. The AI still sees
    # every variant and can choose a different setup or combine variants.
    representatives = {}
    for ref, entry in pool.items():
        hints = _hints(entry)
        patterns = tuple(sorted(set(hints.get('patterns', [])) - {'isolation', 'other'}))
        primary = tuple(sorted(m for m in muscles
                               if entry['creditsPerWorkingSet'].get(m, {}).get('direct')))
        key = (patterns, primary) if patterns else ref
        if by_primary and primary:
            key = primary
        history = entry.get('trainingEvidence') or {}
        rank = (not _familiar(entry), hints.get('support') == 'unsupported',
                -(history.get('totalSessions') or 0), ref)
        if key not in representatives or rank < representatives[key]:
            representatives[key] = rank
    return {rank[-1]: pool[rank[-1]] for rank in representatives.values()}


def _probe_sessions(pool, policy):
    exercises = []
    for ref, entry in pool.items():
        item = {'definition_id': ref, 'superset': None, 'satisfiesCoverage': []}
        bounds = approved_work_set_bounds(item, entry, policy)
        exercises.append({**item, 'allocationBounds': bounds, 'numWorkSets': bounds['minimum']})
    sessions = [{'timesCompletedInAWeek': 1, 'exercises': [dict(item) for item in exercises]}
                for _ in range(policy['sessionsPerWeek'])]
    return sessions


def _probe(pool, policy, *, require_members=False):
    sessions = _probe_sessions(pool, policy)
    result = allocate_prepared_sets(sessions, pool, policy, select_movements=True,
        menu_probe_familiar={ref for ref, entry in pool.items() if _familiar(entry)},
        menu_probe_required=sorted(pool) if require_members else ())
    if not result.get('feasible'):
        return None
    days = result['sessions']
    refs = sorted({item['definition_id'] for day in days for item in day['exercises']})
    from .session_drafting import PREPARE_WORKOUT_SESSIONS_TOOL
    limit = PREPARE_WORKOUT_SESSIONS_TOOL['function']['parameters']['properties']['definition_ids']['maxItems']
    if len(refs) > limit or any(len(day['exercises']) > rule['maximumExercises'] for day in days
                                for rule in policy.get('executionRules', [])
                                if rule['kind'] == 'sessionStructure' and rule.get('maximumExercises')):
        return None
    items = [item for day in days for item in day['exercises']]
    weekly = policy['auditTargets']['weeklyEffectiveSets']
    doses = Counter()
    for item in items:
        doses[item['definition_id']] += item['numWorkSets']
    return summarize_doses(pool, weekly, doses)


def summarize_doses(pool, weekly, doses):
    """Project the same credit evidence for a screened or realized weekly dose."""
    refs = sorted(ref for ref, count in doses.items() if count > 0)
    direct = dict.fromkeys(weekly, 0)
    indirect = Counter()
    regions = Counter()
    shared = {}
    for ref in refs:
        credits = pool[ref]['creditsPerWorkingSet']
        sets = doses[ref]
        contribution = shared_primary_contribution(credits, weekly, sets)
        for muscle in weekly:
            credit = credits.get(muscle, {})
            direct[muscle] += sets * credit.get('direct', 0)
            if credit.get('indirect'):
                indirect[muscle] += sets * credit['indirect']
        if contribution:
            shared[ref] = contribution
        if 'shoulders' in weekly:
            for region, parent in REGIONAL_MUSCLE_PARENT.items():
                if parent == 'shoulders' and credits.get(region, {}).get('direct'):
                    regions[region] += sets * credits[region]['direct']
    option = {'definition_ids': refs, 'workingSets': sum(doses[ref] for ref in refs),
              'directSets': direct, 'familiar': [ref for ref in refs if _familiar(pool[ref])]}
    if indirect:
        option['indirectSets'] = dict(indirect)
    if shared:
        option['sharedDirectSets'] = shared
    if regions:
        option['directDeltSets'] = dict(regions)
    return option


def screen_menus(state):
    """Compare optional pools only for a fresh, open, economy-first week."""
    policy = state.get('requirements') or {}
    targets = policy.get('auditTargets') or {}
    weekly = targets.get('weeklyEffectiveSets') or {}
    if (not state.get('requirementsApproved') or not state.get('candidateRetrieval') or state.get('currentDraft')
            or state.get('preparationRepairTask') or state.get('currentDraftId') or state.get('planningDecisionNeeded')
            or (state.get('constructionTask') or {}).get('stage') != 'choose_movements'
            or (policy.get('objectiveOrder') or [])[:1] != ['workload_economy']
            or set(policy['objectiveOrder']) - {'workload_economy', 'setup_economy', *SESSION_BALANCE_METRICS}
            or policy.get('exerciseSelection') or policy.get('preferenceResolution')
            or not 2 <= (policy.get('sessionsPerWeek') or 0) <= 7
            or any(rule['kind'] not in ('workSets', 'rest', 'sessionStructure') or rule.get('coverageKey')
                   for rule in policy.get('executionRules', []))):
        return []
    muscles = {key for key, bounds in weekly.items() if (bounds.get('minimum') or 0) > 0}
    # Only direct muscle roles are known before semantic qualification. Never
    # infer an extra direct floor from an effective-set target or a role label.
    if policy.get('requiredCoverage'):
        from .recipe_contracts import CODE_OWNED_DIRECT_COVERAGE_ROLES
        direct_roles = {key.replace('lowerBack', 'lower_back') for key in muscles} & CODE_OWNED_DIRECT_COVERAGE_ROLES
        if any(rule.get('key') not in direct_roles or rule.get('scope') not in ('weekly', 'eachSession')
               or rule.get('intent', 'inclusion') != 'inclusion'
               or rule.get('minimumSessions', 1) not in (1, policy['sessionsPerWeek'])
               for rule in policy['requiredCoverage']):
            return []
    admitted = set(state['preparationSelectionOptions']['admissibleDefinitionIds'])
    candidates = {ref: row for ref, row in state['exerciseCandidates'].items()
                  if ref in admitted and muscles.intersection(row.get('creditsPerWorkingSet', {}))}
    if not candidates:
        return []
    familiar = {ref: entry for ref, entry in candidates.items() if _familiar(entry)}
    # Multi-pattern complexes can earn several credits despite sharing one
    # limiting load. Use simpler movements for the starting menus only.
    simple = {ref: row for ref, row in candidates.items()
              if (not row.get('planningProfile') or _hints(row).get('patterns'))
              and len(_hints(row).get('patterns', [])) <= 2}
    supported = {ref: row for ref, row in simple.items()
                 if _hints(row).get('support') != 'unsupported'
                 and not any(row.get('programmingDemandFacts', {}).get(key, {}).get('status') == 'present'
                             or key in _hints(row).get('demands', [])
                             for key in ('unsupported_trunk', 'axial_loading'))}
    menus = []
    seen = set()
    loaded = {ref: row for ref, row in familiar.items() if row.get('exerciseType') == 'WEIGHT'}
    for source, by_primary in ((loaded, True), (loaded, False), (familiar, False),
                               (supported, False), (simple, False)):
        pool = _distinct_movements(source, muscles, by_primary=by_primary)
        key = frozenset(pool)
        if not pool or key in seen:
            continue
        seen.add(key)
        if not all(any(e['creditsPerWorkingSet'].get(m, {}).get('direct')
                       for e in pool.values()) for m in muscles):
            continue
        menu = _probe(pool, policy)
        if menu and menu not in menus:
            menus.append(menu)
    if not any(len(m['familiar']) == len(m['definition_ids']) for m in menus):
        _compare_compact_pools(menus, simple, familiar, muscles, policy)
    _compare_substitutions(menus, simple, muscles, policy)
    # A shorter screen can double up on a familiar action through an untried
    # compound. Keep the movement selectable, without promoting that shortcut.
    if any(len(m['familiar']) == len(m['definition_ids']) for m in menus):
        # Do not recommend replacing several established movements just to
        # collect multiple primary credits from an unfamiliar compound.
        # All eligible exercises remain selectable in a custom menu.
        def shared_untried_targets(menu):
            untried = set(menu['definition_ids']) - set(menu['familiar'])
            return len(untried) > 1 and any(
                sum(bool(candidates[ref]['creditsPerWorkingSet'].get(m, {}).get('direct')) for m in muscles) > 1
                for ref in untried)

        menus = [m for m in menus if not _duplicates_familiar_action(m, candidates)
                 and not shared_untried_targets(m)]
    if 'back' in muscles and 'setup_economy' not in policy['objectiveOrder']:
        _compare_pull_patterns(menus, candidates, policy)
    if 'shoulders' in muscles and 'setup_economy' not in policy['objectiveOrder']:
        _compare_delt_coverage(menus, simple, muscles, policy)
    return menus


def _compare_delt_coverage(menus, candidates, muscles, policy):
    """Compare direct regional work without converting it into a required floor."""
    def direct(ref, key):
        return candidates[ref]['creditsPerWorkingSet'].get(key, {}).get('direct', 0)

    def covers_both(menu):
        return {'deltoid_lateral', 'deltoid_posterior'} <= menu.get('directDeltSets', {}).keys()

    if not menus or any(covers_both(m) for m in menus):
        return
    region_refs = set()
    for region in ('deltoid_lateral', 'deltoid_posterior'):
        eligible = [ref for ref, row in candidates.items() if direct(ref, region) and _familiar(row)]
        if not eligible:
            return
        region_refs.add(min(eligible, key=lambda ref: (
            candidates[ref].get('exerciseCategory') != 'ISOLATION',
            -(candidates[ref]['trainingEvidence'].get('totalSessions') or 0), ref)))

    # Retain complementary pulls and familiar work for the other targets.
    bases = [m for m in menus if set(m['definition_ids']) <= candidates.keys()
             and (m.get('complementaryPullPatterns') or len(m['familiar']) == len(m['definition_ids']))]
    if not bases:
        return
    base = min(bases, key=lambda m: (not m.get('complementaryPullPatterns'), m['workingSets']))
    refs = region_refs | {r for r in base['definition_ids'] if not direct(r, 'shoulders')
                          or any(direct(r, key) for key in muscles - {'shoulders'})}

    # When pressing and pulling already exhaust the shoulder cap, compare
    # a different action that still trains a requested target without adding
    # further shoulder credit. Keep all other movement types in the screen.
    alternatives = []
    for ref, row in candidates.items():
        history = row.get('trainingEvidence') or {}
        if (ref in refs or row.get('exerciseType') != 'WEIGHT' or row.get('exerciseCategory') == 'HEAVY_COMPOUND'
                or 'shoulders' in row['creditsPerWorkingSet']
                or not (_familiar(row) or (history.get('status') == 'no_comparable_records'
                        and not history.get('loadSuitabilityConcerns') and not history.get('relatedCeilingRisk')))):
            continue
        targets = {key for key in muscles if direct(ref, key) and any(
            direct(r, key) and 'shoulders' in candidates[r]['creditsPerWorkingSet'] for r in refs)}
        if targets:
            alternatives.append((not _familiar(row), -len(targets), ref))

    def probe(ids):
        return _probe({ref: candidates[ref] for ref in sorted(ids)}, policy, require_members=True)

    option = probe(refs)
    if not option:
        options = [probe(refs | {ref}) for _, _, ref in sorted(alternatives)[:2]]
        # Keep a less dependent alternative from the same bounded probes
        # when the smallest menu relies on shared primary credit.
        def shared_sets(menu):
            return sum(row['sets'] for row in menu.get('sharedDirectSets', {}).values())

        ranked = sorted((m for m in options if m and covers_both(m)),
                        key=lambda m: (m['workingSets'], shared_sets(m)))
        options = [m for i, m in enumerate(ranked) if not i or shared_sets(m) < shared_sets(ranked[0])]
    else:
        options = [option] if covers_both(option) else []
    for option in options:
        option['regionalComparison'] = {'workingSetDelta': option['workingSets'] - base['workingSets'],
                                        'retainsBothPullPatterns': bool(base.get('complementaryPullPatterns'))}
        menus.append(option)


def _pull_pattern(row):
    if row['creditsPerWorkingSet'].get('back', {}).get('direct'):
        patterns = _hints(row).get('patterns', [])
        if len(patterns) == 1 and patterns[0] in ('row', 'vertical_pull'):
            return patterns[0]


def _compare_pull_patterns(menus, candidates, policy):
    """Offer one matched-workload option for complementary back training."""
    def pattern(ref):
        return _pull_pattern(candidates[ref])

    options = []
    for menu in menus:
        refs = menu['definition_ids']
        if len(menu['familiar']) != len(refs):
            continue
        present = {pattern(ref) for ref in refs} - {None}
        if len(present) == 2:
            return
        if not present:
            continue
        for ref, row in candidates.items():
            history = row.get('trainingEvidence') or {}
            if (not pattern(ref) or pattern(ref) in present or row.get('exerciseType') != 'WEIGHT'
                    or not (_familiar(row) or (history.get('status') == 'no_comparable_records'
                        and not history.get('loadSuitabilityConcerns') and not history.get('relatedCeilingRisk')))):
                continue
            pool = {key: candidates[key] for key in [*refs, ref]}
            facts = _comparison_facts(pool.values())
            rank = (menu['workingSets'], not _familiar(row), _burden(facts),
                    facts['distinctEquipmentSetups'], ref)
            options.append((rank, pool, menu))
    for _, pool, base in sorted(options, key=lambda x: x[0])[:2]:
        option = _probe(pool, policy, require_members=True)
        if (option and option['workingSets'] == base['workingSets']
                and option['directSets'] == base['directSets']
                and not _duplicates_familiar_action(option, candidates)):
            option['complementaryPullPatterns'] = True
            menus.append(option)
            return


def _compare_compact_pools(menus, simple, familiar, muscles, policy):
    """Compare a multi-target lift with familiar work for the remaining floors."""
    def direct(row):
        return {m for m in muscles if row['creditsPerWorkingSet'].get(m, {}).get('direct')}

    # Do not let variants or unrelated secondary credits crowd out a compact
    # solution when multiple direct targets share a tight per-session cap.
    familiar_targets = {ref: direct(row) for ref, row in familiar.items()}
    available = set().union(*familiar_targets.values())
    ranked = []
    for ref, row in simple.items():
        history = row.get('trainingEvidence') or {}
        covered = direct(row)
        if (len(covered) < 2 or ref in familiar or row.get('exerciseType') != 'WEIGHT'
                or history.get('status') != 'no_comparable_records'
                or history.get('loadSuitabilityConcerns') or history.get('relatedCeilingRisk')):
            continue
        if muscles - covered <= available:
            ranked.append((-len(covered), len(row['creditsPerWorkingSet']), ref))
    for _, _, ref in sorted(ranked)[:2]:
        remaining = muscles - direct(simple[ref])
        rest = {key: familiar[key] for key, targets in familiar_targets.items() if targets & remaining}
        option = _probe({ref: simple[ref], **rest}, policy)
        if option and option not in menus:
            menus.append(option)


def _duplicates_familiar_action(menu, candidates):
    def patterns(ref):
        return set(_hints(candidates[ref]).get('patterns', [])) - {'isolation', 'other'}

    familiar = set(menu['familiar'])
    known = set().union(*(patterns(ref) for ref in familiar))
    return any(candidates[ref].get('exerciseCategory') == 'HEAVY_COMPOUND' and patterns(ref) & known
               for ref in set(menu['definition_ids']) - familiar)


def _comparison_facts(rows):
    hints = Counter()
    support = Counter()
    demands = Counter()
    setups = {}
    for row in rows:
        profile = _hints(row)
        hints.update(set(profile.get('patterns', [])) | set(profile.get('demands', []))
                     | set(profile.get('stabilizers', [])))
        support.update(set((row.get('reviewedExecution') or {}).get('supportingMuscles', [])))
        # Count a demand once per movement. Explicit evidence overrides a profile hint.
        signals = set(profile.get('demands', []))
        for key, fact in row.get('programmingDemandFacts', {}).items():
            if fact.get('status') == 'present':
                signals.add(key)
            elif fact.get('status') == 'absent':
                signals.discard(key)
        demands.update(signals)
        if row.get('equipmentName'):
            setups.setdefault(row['equipmentName'], set()).add(tuple(sorted(row.get('accessoryNames') or [])))
    return {'repeatedProfileHints': sorted(key for key, count in hints.items() if count > 1),
            'distinctEquipmentSetups': sum(map(len, setups.values())),
            'repeatedReviewedSupport': {key: n for key, n in sorted(support.items()) if n > 1},
            'repeatedDemands': {key: n for key, n in sorted(demands.items()) if n > 1},
            'differentAccessorySetups': {name: len(configs) for name, configs in setups.items()
                                         if len(configs) > 1}}


def _burden(facts):
    # Weekly overlap indicators, not a physiological fatigue estimate.
    return sum(n - 1 for key in ('differentAccessorySetups', 'repeatedDemands', 'repeatedReviewedSupport')
               for n in facts[key].values())


def _compare_substitutions(menus, candidates, muscles, policy):
    """Check one-movement neighbors without expanding the model-call budget."""
    def direct(row):
        return frozenset(m for m in muscles if row['creditsPerWorkingSet'].get(m, {}).get('direct'))

    variants = {}
    for ref, row in candidates.items():
        history = row.get('trainingEvidence') or {}
        if (row.get('exerciseType') == 'WEIGHT' and _hints(row)
                and (_familiar(row) or (history.get('status') == 'no_comparable_records'
                     and not history.get('loadSuitabilityConcerns') and not history.get('relatedCeilingRisk')))):
            variants.setdefault(direct(row), []).append(ref)

    seen = {tuple(menu['definition_ids']) for menu in menus}
    neighbors = {}
    for menu in menus:
        refs = set(menu['definition_ids'])
        if refs != set(menu['familiar']) or not refs <= candidates.keys():
            continue
        baseline = _burden(_comparison_facts(candidates[r] for r in refs))
        for old in sorted(refs):
            targets = direct(candidates[old])
            if not targets:
                continue
            for new in variants.get(targets, []):
                if new in refs:
                    continue
                replacement = tuple(sorted(refs - {old} | {new}))
                if replacement in seen:
                    continue
                facts = _comparison_facts(candidates[r] for r in replacement)
                benefit = baseline - _burden(facts)
                if benefit > 0:
                    rank = (not _familiar(candidates[new]), -benefit, _burden(facts),
                            len(facts['repeatedProfileHints']))
                    neighbors[replacement] = min(rank, neighbors.get(replacement, rank))
    # Bound local solver work even on large catalogs. Reserve a comparison for
    # a promising untried variant instead of sorting it behind every familiar one.
    for untried, limit in ((False, 2), (True, 1)):
        ranked = sorted((rank, refs) for refs, rank in neighbors.items() if rank[0] == untried)
        for _, refs in ranked[:limit]:
            alternative = _probe({ref: candidates[ref] for ref in refs}, policy)
            if alternative and tuple(alternative['definition_ids']) == refs:
                alternative['lowerOverlapAlternative'] = True
                menus.append(alternative)


def _rank_direct_coverage(menus, candidates, weekly):
    """Compare direct coverage independently of weighted audit credit.

    Minimize the largest fraction of a requested floor that depends on
    secondary or shared work, then the next largest. Surplus direct work cannot offset
    another muscle's shortfall. Stable ties keep the existing equipment,
    familiarity and workload ordering.
    """
    floors = {m: bounds['minimum'] for m, bounds in weekly.items() if (bounds.get('minimum') or 0) > 0}
    cheapest = min(m['workingSets'] for m in menus)

    def rank(menu):
        gaps = {m: floor - menu['directSets'].get(m, 0) for m, floor in floors.items()
                if menu['directSets'].get(m, 0) < floor}
        pulls = ({_pull_pattern(candidates[ref]) for ref in menu['definition_ids']} - {None}
                 if 'back' in floors else set())
        regions = ({key for key in ('deltoid_lateral', 'deltoid_posterior')
                    if menu.get('directDeltSets', {}).get(key, 0) > 0} if 'shoulders' in floors else set())
        menu['indirectCreditNeeded'] = gaps
        menu['extraWorkingSets'] = menu['workingSets'] - cheapest
        if pulls:
            menu['directPullPatterns'] = sorted(pulls)
        reliance = direct_coverage_rank(menu['directSets'], menu.get('sharedDirectSets', {}), weekly)
        return reliance, -len(regions), -len(pulls)

    menus.sort(key=rank)


def _compare_direct_alternative(menus, candidates, policy):
    """Offer complementary actions that reduce reliance on secondary credits.

    A row or press can fill an arm floor indirectly before the movement
    selector sees any alternative. Compare displacing some of those sets
    with a different movement for the same prime mover, retaining the
    original movements and solving all approved bounds again.
    """
    weekly = policy['auditTargets']['weeklyEffectiveSets']

    def rank(menu):
        return direct_coverage_rank(menu['directSets'], menu.get('sharedDirectSets', {}), weekly)

    base = min(menus, key=lambda menu: (rank(menu), menu['workingSets']))
    gaps = {m for m, bounds in weekly.items() if (bounds.get('minimum') or 0) > base['directSets'].get(m, 0)
            and base.get('indirectSets', {}).get(m)}
    if not gaps:
        return

    def muscles(ref, kind):
        return {m for m, c in candidates[ref]['creditsPerWorkingSet'].items()
                if m in weekly and (weekly[m].get('minimum') or 0) > 0 and c.get(kind)}

    refs = set(base['definition_ids'])
    alternatives = {}
    for ref, row in candidates.items():
        history = row.get('trainingEvidence') or {}
        patterns = set(_hints(row).get('patterns', []))
        if (ref in refs or not row.get('creditsPerWorkingSet') or row.get('exerciseType') != 'WEIGHT'
                or not 1 <= len(patterns) <= 2
                or row.get('exerciseCategory') not in ('ISOLATION', 'MODERATE_COMPOUND')
                or not (_familiar(row) or (history.get('status') == 'no_comparable_records'
                         and not history.get('loadSuitabilityConcerns') and not history.get('relatedCeilingRisk')))):
            continue
        direct = muscles(ref, 'direct')
        indirect = muscles(ref, 'indirect')
        for old in refs:
            carriers = muscles(old, 'direct')
            saved = (muscles(old, 'indirect') - indirect) & gaps
            if (not saved or not carriers <= direct or not carriers or indirect - muscles(old, 'indirect')
                    or patterns == set(_hints(candidates[old]).get('patterns', []))):
                continue
            key = tuple(sorted(carriers))
            value = (-len(saved), -len(direct & gaps), not _familiar(row), ref)
            alternatives[key] = min(value, alternatives.get(key, value))

    additions = list(dict.fromkeys(v[-1] for v in sorted(alternatives.values())))[:2]
    if not additions:
        return
    # Bound the comparison to one pair and its individual substitutions.
    trials = [additions] + ([[ref] for ref in additions] if len(additions) > 1 else [])
    for extra in trials:
        ids = sorted(refs.union(extra))
        if any(m['definition_ids'] == ids for m in menus):
            continue
        option = _probe({ref: candidates[ref] for ref in ids}, policy, require_members=True)
        if (option and rank(option) < rank(base)
                and all(option['directSets'][m] >= base['directSets'][m] for m in gaps)
                and not _duplicates_familiar_action(option, candidates)):
            option['directAlternative'] = True
            menus.insert(0, option)
            return


def project_menu_comparison(state, equipment=None):
    """Keep the whole eligible catalog addressable, with detail on comparison candidates."""
    menus = screen_menus(state)
    if not menus:
        return
    candidates = state['exerciseCandidates']
    from .plan_contract import generated_counting
    for row in candidates.values():
        if counting := generated_counting(row):
            row['plannedCounting'] = counting
    if equipment:
        from .menu_scheduling import schedule_menus
        policy = state['requirements']
        if not (policy.get('objectiveTiers') or policy.get('orderingPreferences')
                or set(policy['objectiveOrder']) - {'workload_economy', 'session_set_balance', 'session_exercise_balance'}):
            eligible = state['preparationSelectionOptions']['admissibleDefinitionIds']
            _compare_direct_alternative(menus, {r: candidates[r] for r in eligible if r in candidates}, policy)
        schedule_menus(menus, state, equipment)
        menus = [m for m in menus if not m.get('directAlternative') or m.get('schedule')]
    for menu in menus:
        menu.update(_comparison_facts(candidates[ref] for ref in menu['definition_ids']))
    # A new movement needs more than a marginal saving to displace known progression.
    setup = 'setup_economy' in state['requirements']['objectiveOrder']
    menus.sort(key=lambda option: (_burden(option) + 2 * (len(option['definition_ids']) - len(option['familiar']))
                                   + (option['distinctEquipmentSetups'] if setup else 0),
                                   len(option['definition_ids']) - len(option['familiar']),
                                   option['workingSets'], len(option['repeatedProfileHints'])))
    if not setup:
        # Break direct-coverage ties on complete schedules. A shorter
        # station sequence alone cannot displace established progression.
        if all('schedule' in menu for menu in menus):
            from .menu_scheduling import _progression_rank

            def week_rank(menu):
                week = menu['schedule']
                return (week['sharedAccessoryChangeDays'], _progression_rank(week, include_overlap=True),
                        week['untestedSets'], week['unknownMovementSets'], week['unsupportedTrunkSets'],
                        week['peakLowerBackCompoundSetsOnHeavyBracingDay'],
                        -len(week.get('projectedAdditions', ())), week['sequenceCost'],
                        week['setupChanges'] if week['setupChanges'] is not None else float('inf'))

            menus.sort(key=week_rank)
        _rank_direct_coverage(menus, candidates, state['requirements']['auditTargets']['weeklyEffectiveSets'])
    for index, menu in enumerate(menus):
        menu['menuId'] = f'MENU_{index}'
    state['menuComparison'] = {
        'options': menus,
        'instruction': 'Choose ONE coherent weekly menu, each ID once. Do not combine options or repeat by day. '
            'These are optional count screens with direct work for each positive weekly floor. '
            'Compare history, loading room, direct stimulus, setup, overlap and recovery first. '
            'sharedDirectSets counts physical sets credited directly to multiple weekly targets, already in '
            'directSets. '
            'indirectSets are weighted credits. directDeltSets shows documented regions only, included in '
            'shoulder totals. Compare lateral and posterior work for broad development. '
            'Prefer regionalComparison when suitable for balanced coverage and movement variety. Its delta is '
            'relative to the screened baseline. Respect approved priorities and compare workload, load calibration '
            'and setup. Avoid relying on one press in every session when a suitable alternative exists. '
            'When suitable, prefer complementaryPullPatterns for a targeted back: it combines a row and vertical '
            'pull. Check loading and access. '
            'For broad upper-body goals prefer direct shoulder and arm work alongside presses and pulls. '
            'Do not assume regional coverage from aggregate shoulder credit. '
            'Prefer comparable progression with fewer repeated demands, supporting muscles and accessory changes. '
            'Prefer lowerOverlapAlternative when suitable: it reduces repeated demands, support or setup changes '
            'versus a familiar menu by changing one movement with the same direct targets. Check actual set counts. '
            'Consider an untried substitution for a clear reduction in overlap or setup burden. '
            'Repeated demands count movements with reviewed or inferred signals. Missing data is unknown. '
            'Distinct equipment setups count known implement/accessory combinations across the week. '
            'These counts describe the menu, not session order, station availability or measured fatigue. '
            'Do not rely on stabilizer credits as equivalent stimulus. '
            'Avoid redundant variants and exploiting incidental credits from complex or technical movements. '
            'Prefer fewer sets among suitable choices. Substitute or choose independently as needed. '
            'Familiar means comparable records without flagged load concerns or a recorded ceiling, not proof of ability. '
            'Profile hints are inferred, missing evidence is unknown. All choices still require preparation and review.'}
    if not setup:
        comparison = state['menuComparison']
        comparison['recommendedMenuId'] = menus[0]['menuId']
        comparison['instruction'] = (
            'Start with recommendedMenuId unless user priorities, suitability, history, safety or equipment favor '
            'another choice. For ranking only, split each shared set equally across its listed primary targets. '
            'Audit credits stay unchanged. Rank by highest proportional direct coverage of the weakest weekly '
            'floor first, then the next weakest, then documented lateral/posterior coverage and distinct direct '
            'pull directions. indirectCreditNeeded is the gap between each weekly minimum and direct sets alone. '
            'Secondary work contributes partial audit credit only. Never treat it as equivalent direct stimulus. '
            'extraWorkingSets is the cost over the shortest screen. Compare workload among suitable menus. '
            + comparison['instruction'])
    if any('schedule' in menu for menu in menus):
        from .menu_frontier import compare_schedules
        comparison = state['menuComparison']
        from .menu_catalog import direct_peak_excess, prefer_distribution
        weekly = state['requirements']['auditTargets']['weeklyEffectiveSets']
        for menu in menus:
            if menu.get('schedule', {}).get('days'):
                menu['schedule']['directPeakExcess'] = direct_peak_excess(menu, candidates, weekly)
        from .menu_stimulus import covered, stimulus_groups
        groups = stimulus_groups(candidates, weekly)
        stimulus = {m['menuId']: covered(m, groups) for m in menus if m.get('schedule', {}).get('days')}
        frontier = compare_schedules(menus, state['requirements'],
                                     stimulus=stimulus if len(stimulus) == len(menus) else None)
        if frontier:
            comparison['scheduleComparison'] = frontier
            if len(menus) == sum('schedule' in menu for menu in menus):
                comparison['recommendedMenuId'] = prefer_distribution(menus, frontier, candidates, weekly)
        comparison['instruction'] = (
            'directPeakExcess sums each target’s peak daily direct sets above its evenly spread rounded-up share. '
            'Preserve recovery and progression. Stimulus comparisons use direct regions and inferred position '
            'pairs only as preferences, never extra sets. An accessoryTrial retains the familiar lift and uses native '
            'calibration for one complementary visit. Its personal load headroom is unknown. '
            'projectedAdditions lists optional [zero-based day, movement, muscle] single sets beyond days. '
            'sequenceCost includes those projections. Lower is better for prior direct/support exposure before '
            'heavy then main work, adjacent direct/support overlap, then consecutive grip-hint sets. '
            'Final doses and order require validation. Compare whole weeks. setupAlternative is optional. Equal credits do not establish equal mechanics. '
            'Check grip, joint action, laterality, load and station access. Prefer more progressive overload room '
            'among suitable options. progressionAlternative may change support or loading demands. Check trunk '
            'fatigue and avoid assuming mechanical equivalence. minimumKnownRoomPct is the smallest percent from '
            'latest comparable load to equipment maximum. minimumHigherLoadOptions is the fewest higher choices. '
            'Both use evidenced movements only, zero if none. Compare largestNextStepPct and minimumProgressionSteps '
            '(selectable steps at least the median observed increase where supported, otherwise raw options). '
            'nearLimitSets would reach the ceiling within the historical observation span at the same pace. '
            'scarceHeadroomSets have under 15% room or at most two higher load settings. '
            'oversizedStepSets need a larger next jump than observed median. repProgressSets reflect more reps '
            'at fixed load. These are historical signals only. Respect dates, rep counting and unfinished sessions. '
            'Avoid documented load concerns, near limits and oversized steps before preferring familiarity. '
            'unverifiedProgressionSets indicate uncertainty. Check plannedCounting before comparing history. '
            'catalogSearch is an advisory joint membership screen preserving split coverage, '
            'not proof of overall optimality. '
            'untestedSets lack clean comparable records. unknownMovementSets lack action and family evidence. '
            'Never transfer load between variants. peakSupportingSetsOnIsolationDay counts '
            'the worst daily supporting workload on muscles also isolated that day. A directAlternative keeps the '
            'base movements and tests complementary actions for less reliance on secondary credit. Compare '
            'the actual split coverage, new loads, overlap and workload cost. Prefer fewer sharedAccessoryChangeDays '
            'when possible because changing a shared station footprint can require clearance. Days contain ordered '
            '[exercise ID, sets] pairs. Prefer non-dominated choices among suitable menus. Respect '
            'approved priorities and explicit limits. Scheduled counts, setup changes and documented overlap '
            'are preliminary. They do not verify physical clearance, recovery or prescriptions. '
            + comparison['instruction'])
    retrieval = state['candidateRetrieval']
    if (retrieval.get('equipmentAndRestrictions') == 'passed'
            and set(state['preparationSelectionOptions']['admissibleDefinitionIds']) == candidates.keys()):
        retrieval['instruction'] = ('All admissible movements are present. Choose directly or ask about a material '
                                    'unknown. Unresolved configurations remain ineligible.')
        state['menuComparison']['completeCatalog'] = True
    detailed = {ref for menu in menus for ref in menu['definition_ids']}
    # Keep full evidence for every experienced exercise and any flagged setup.
    for ref, row in candidates.items():
        history = row.get('trainingEvidence') or {}
        if (ref in detailed or history.get('totalSessions') or history.get('otherSetupSessionCount')
                or history.get('loadSuitabilityConcerns') or history.get('relatedMovementHistory')):
            continue
        if history.get('status') == 'no_comparable_records':
            row['trainingEvidence'] = {key: history[key] for key in
                ('status', 'relatedHistoryStatus', 'relatedCeilingRisk', 'loadHeadroom') if key in history}
        hints = _hints(row)
        if hints:
            row['planningProfile'] = {'inferredOnly': {key: value for key, value in hints.items()
                if key not in ('setupCue', 'executionCue', 'commonMistake', 'jointAction')},
                'review': row['planningProfile']['review']}
    state['menuComparison']['scope'] = (
        'Untried alternatives summarize setup and history. Unchecked related history is incomplete. '
        'No historical effort or capacity may be inferred. Exact records are retrieved after selection.')


def menu_choice_tools(tools, comparison, *, review=None):
    """Offer request-local labels alongside the complete custom selection schema."""
    choices = {option['menuId']: option['definition_ids'] for option in comparison.get('options', [])}
    if not choices:
        return tools, {}
    projected = list(tools)
    for index, tool in enumerate(tools):
        function = tool.get('function', {})
        if function.get('name') != 'prepare_workout_sessions':
            continue
        schema = function['parameters']
        fields = schema['properties']
        if set(fields) != {'definition_ids', 'selectionMode'}:
            continue
        allowed = set(fields['definition_ids']['items'].get('enum', []))
        if not all(set(refs) <= allowed for refs in choices.values()):
            continue
        selection = {'anyOf': [{'type': 'string', 'enum': list(choices)}, fields['definition_ids']],
                     'description': 'Use the menuId string for one suitable comparison option. '
                                    'Only for a custom menu, list the distinct exercise IDs once.'}
        preferred = comparison.get('recommendedMenuId')
        if preferred in choices:
            selection['description'] = (f'Prefer {preferred} for direct target coverage when suitable. '
                                        + selection['description'])
        parameters = {**schema, 'properties': {**fields, 'definition_ids': selection}}
        if review:
            from .menu_tradeoffs import BENEFITS
            gains = {key: item['verifiedBenefits'] for key, item in review['alternatives'].items()
                     if item['verifiedBenefits']}
            parameters['properties']['selectionBenefit'] = {'type': 'string', 'enum': list(BENEFITS),
                'description': f'Use recommended with {preferred}. Otherwise name one verified improvement over '
                    f'{preferred}. Allowed departures by menu: {gains}. Custom lists are screened by the same '
                    'rules. Unverified departures resolve to the recommendation before preparation. '
                    'Ask about unresolved safety or suitability instead of selecting an unsuitable menu.'}
            parameters['required'] = [*schema['required'], 'selectionBenefit']
        projected[index] = {**tool, 'function': {**function, 'parameters': parameters}}
        if comparison.get('completeCatalog'):
            projected = [t for t in projected if t['function']['name'] not in (
                'search_exercise_library', 'get_exercise_candidates')]
        return projected, choices
    return tools, {}


def expand_menu_choices(calls, choices, *, review=None, state=None, equipment=None, logger=None):
    """Resolve labels before persistence so retries and validation use exact membership."""
    import json
    for call in calls or []:
        if call.function.name != 'prepare_workout_sessions':
            continue
        try:
            arguments = json.loads(call.function.arguments)
        except (ValueError, TypeError):
            continue  # Preserve ordinary malformed-call handling.
        key = arguments.get('definition_ids') if isinstance(arguments, dict) else None
        refs = choices.get(key) if isinstance(key, str) else key
        if review and isinstance(arguments, dict):
            from .menu_tradeoffs import resolve_choice
            from .session_drafting import PREPARE_WORKOUT_SESSIONS_TOOL
            benefit = arguments.pop('selectionBenefit', None)
            allowed = set(state['preparationSelectionOptions']['admissibleDefinitionIds'])
            limit = PREPARE_WORKOUT_SESSIONS_TOOL['function']['parameters']['properties']['definition_ids']['maxItems']
            if (isinstance(refs, list) and 0 < len(refs) <= limit
                    and all(isinstance(r, str) and r in allowed for r in refs) and len(set(refs)) == len(refs)
                    and arguments.get('selectionMode') == 'selected_menu'):
                refs, receipt = resolve_choice(refs, benefit, review, state, equipment)
                if logger:
                    logger.log('Weekly menu comparison: ' + json.dumps(receipt, separators=(',', ':')))
            call.function.arguments = json.dumps(arguments)
        if isinstance(refs, list):
            call.function.arguments = json.dumps({**arguments, 'definition_ids': refs})
