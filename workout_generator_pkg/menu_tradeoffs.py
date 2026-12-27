"""Verify claimed preselection benefits against the recommended scheduled week."""
import time

from .muscle_roles import direct_coverage_rank, split_direct_totals
from .progression_runway import scarce_headroom
from .training_anatomy import retains_regions

_LOWER = ('loadConcernSets', 'nearLimitSets', 'scarceHeadroomSets', 'oversizedStepSets',
          'sharedAccessoryChangeDays', 'peakSupportingSetsOnIsolationDay',
          'repeatedMuscleInvolvements', 'unsupportedTrunkSets', 'setupChanges',
          'unverifiedProgressionSets', 'workingSets', 'setSpread', 'exerciseSpread')
_HIGHER = ('directMuscleDays', 'mainMovementDays', 'minimumKnownRoomPct', 'minimumProgressionSteps')
BENEFITS = ('recommended', 'directCoverage', *_LOWER, *_HIGHER)


def assess(base, alternative, policy):
    """Return real improvements and losses. Never value missing load data as extra capacity."""
    weekly = policy['auditTargets']['weeklyEffectiveSets']
    def coverage(menu):
        return direct_coverage_rank(menu['directSets'], menu.get('sharedDirectSets', {}), weekly)

    before, after = ({**m['schedule'], 'workingSets': m['workingSets']} for m in (base, alternative))
    changes = {k: after[k] - before[k] for k in (*_LOWER, *_HIGHER)
               if before.get(k) is not None and after.get(k) is not None and before[k] != after[k]}
    gains = [k for k, delta in changes.items() if (delta > 0) == (k in _HIGHER)]
    if coverage(alternative) < coverage(base):
        gains.append('directCoverage')
    if changes.get('unverifiedProgressionSets', 0) > 0:
        gains = [k for k in gains if k not in ('minimumKnownRoomPct', 'minimumProgressionSteps',
                                               'scarceHeadroomSets', 'nearLimitSets', 'oversizedStepSets', 'setupChanges')]
    # Lower static trunk exposure or fewer switches alone cannot offset
    # a new bottleneck. Retain the option for stronger, measured benefits.
    less_room = (changes.get('minimumKnownRoomPct', 0) < 0 and
                 scarce_headroom(after['minimumKnownRoomPct'] / 100, None))
    if less_room or any(changes.get(k, 0) > 0 for k in ('scarceHeadroomSets', 'nearLimitSets', 'oversizedStepSets')):
        gains = [k for k in gains if k in ('directCoverage', 'loadConcernSets',
                 'sharedAccessoryChangeDays', 'peakSupportingSetsOnIsolationDay')]
    if (any(changes.get(k, 0) < 0 for k in ('directMuscleDays', 'mainMovementDays'))
            or after.get('directPeakExcess', 0) > before.get('directPeakExcess', 0)):
        gains = [k for k in gains if k not in ('setupChanges', 'unsupportedTrunkSets')]
    original, proposed = (split_direct_totals(m['directSets'], m.get('sharedDirectSets', {}), weekly)
                          for m in (base, alternative))
    loses_direct_work = any(proposed[m] < min(amount, weekly[m]['minimum']) for m, amount in original.items())
    if (loses_direct_work or changes.get('sharedAccessoryChangeDays', 0) > 0
            or changes.get('loadConcernSets', 0) > 0 or coverage(alternative) > coverage(base)
            or not set(base.get('directPullPatterns', [])) <= set(alternative.get('directPullPatterns', []))
            or not retains_regions(base, alternative, weekly)):
        gains = []
    return {'verifiedBenefits': gains, 'deltas': changes}


def selection_review(comparison, state):
    preferred = comparison.get('recommendedMenuId')
    menus = {m['menuId']: m for m in comparison.get('options', [])}
    if (not comparison.get('completeCatalog') or not comparison.get('scheduleComparison')
            or preferred not in menus or not all('schedule' in m for m in menus.values())
            or state.get('resolvedDecisions') or state.get('requirements', {}).get('notes')
            or state.get('requirements', {}).get('exerciseSelection')
            or state.get('requirements', {}).get('preferenceResolution')):
        return None
    base = menus[preferred]
    return {'recommended': preferred, 'menus': menus,
            'alternatives': {key: assess(base, menu, state['requirements'])
                             for key, menu in menus.items() if key != preferred}}


def _custom_week(refs, state, equipment):
    from .menu_screening import _probe, _rank_direct_coverage
    from .menu_scheduling import _schedule
    from .planning_tools import library_fingerprint
    from .recipe_contracts import library_definitions_by_reference
    from .muscle_roles import muscle_credits_per_set

    if not equipment or state.get('libraryFingerprint') != library_fingerprint(equipment):
        return None
    definitions = library_definitions_by_reference(equipment)
    rows = state['exerciseCandidates']
    if any(r not in rows or r not in definitions
           or rows[r].get('creditsPerWorkingSet') != muscle_credits_per_set(definitions[r]) for r in refs):
        return None
    pool = {r: rows[r] for r in sorted(refs)}
    policy = state['requirements']
    option = _probe(pool, policy, require_members=True)
    if option and set(option['definition_ids']) == set(refs):
        _schedule(option, pool, policy, definitions, time.monotonic() + 1)
        if option.get('schedule'):
            _rank_direct_coverage([option], pool, policy['auditTargets']['weeklyEffectiveSets'])
            return option


def resolve_choice(refs, benefit, review, state, equipment):
    """Labels and explicit ID lists for the same membership receive the same decision."""
    preferred = review['recommended']
    base = review['menus'][preferred]
    selected = next((key for key, m in review['menus'].items() if set(m['definition_ids']) == set(refs)), None)
    if selected == preferred:
        evidence = {'verifiedBenefits': ['recommended'], 'deltas': {}}
    elif selected:
        evidence = review['alternatives'][selected]
    else:
        alternative = _custom_week(refs, state, equipment)
        evidence = (assess(base, alternative, state['requirements']) if alternative else
                    {'verifiedBenefits': [], 'deltas': {}, 'screenUnavailable': True})
    accepted = selected == preferred or benefit in evidence['verifiedBenefits']
    reason = ('recommended' if selected == preferred else
              'verifiedBenefit' if accepted else 'unverifiedDeparture')
    receipt = {'proposed': selected or 'custom', 'benefit': benefit, 'reason': reason, **evidence,
               'chosen': (selected or 'custom') if accepted else preferred}
    chosen = refs if accepted else base['definition_ids']
    # Menu labels are local to a single solve. Keep the actual comparison out of the model context.
    metrics = ('minimumKnownRoomPct', 'minimumProgressionSteps', 'scarceHeadroomSets',
               'directMuscleDays', 'setupChanges', 'placementStatus', 'peakSupportingSetsOnIsolationDay')
    receipt.update(recommended=preferred, proposedDefinitionIds=list(refs), chosenDefinitionIds=list(chosen),
                   screened={key: dict(definitionIds=list(menu['definition_ids']),
                                       **{k: menu['schedule'].get(k) for k in metrics})
                             for key, menu in review['menus'].items()})
    return chosen, receipt
