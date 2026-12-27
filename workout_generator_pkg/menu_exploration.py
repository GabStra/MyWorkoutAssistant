"""Compare complementary accessories and follow up on recorded straight-set work."""
from collections import Counter
import re
import time

from .exercise_library_tools import definition_available
from .menu_screening import _familiar, _hints, summarize_doses
from .menu_stimulus import covered, stimulus_groups
from .recipe_contracts import progression_capability


def _compatible(row, definition, equipment):
    evidence = row.get('trainingEvidence') or {}
    context = evidence.get('candidateContext') or {}
    headroom = evidence.get('loadHeadroom') or {}
    if (definition.get('exerciseType') != 'WEIGHT' or definition.get('exerciseCategory') != 'ISOLATION'
            or not definition.get('equipmentId') or context.get('equipmentId') != definition['equipmentId']
            or not definition_available(definition, equipment, {}) or not _hints(row)
            or evidence.get('loadSuitabilityConcerns') or evidence.get('relatedCeilingRisk')
            or headroom.get('latestObservedLoadsNotSelectableNow')):
        return False
    # Some cable profiles mention an attachment missing from the structured definition.
    cue = (_hints(row).get('setupCue') or '').lower()
    if re.search(r'\brope\b', cue) and not any(
            re.search(r'\brope\b', item.get('name', ''), re.I) for item in equipment.get('accessoryEquipments', [])):
        return False
    return progression_capability(definition, equipment, evidence)['supportsLoadProgression']


def _calibratable(row, definition, equipment):
    evidence = row.get('trainingEvidence') or {}
    return (evidence.get('status') == 'no_comparable_records' and evidence.get('totalSessions') == 0
            and evidence.get('otherSetupSessionCount') == 0
            and (evidence.get('loadHeadroom') or {}).get('latestSessionHeaviestLoadKg') is None
            and _compatible(row, definition, equipment))


def _same_swap(base, option, old, new, n):
    def visits(menu, restore=False):
        return sorted(sorted((old if restore and r == new else r, sets) for r, sets in day)
                      for day in menu['schedule']['days'])
    proposed = [sets for day in option['schedule']['days'] for r, sets in day if r == new]
    return (new not in base['definition_ids'] and proposed == [n] and 1 <= n <= 2
            and visits(base) == visits(option, restore=True))


def trial_sets(base, option):
    """Only exempt the verified swap itself from the two history-count comparisons."""
    trial = option.get('accessoryTrial')
    if not trial:
        return 0
    old, new = trial['retained'], trial['introduced']

    if old in option['definition_ids'] and _same_swap(base, option, old, new, trial['sets']):
        return trial['sets']
    return 0


def replacement_gain(base, option, pool):
    swap = option.get('accessoryReplacement')
    if not swap:
        return False
    old, new = swap['replaced'], swap['introduced']
    return (accessory_response(pool[old]) == 'compare_replacement'
            and accessory_response(pool[new]) in ('retain', 'progress_reps')
            and _same_swap(base, option, old, new, swap['sets']))


def compare_accessory(menus, base, pool, policy, definitions, equipment, deadline, report=None):
    from .menu_catalog import _distribution_gain
    from .menu_scheduling import _schedule
    from .session_drafting import PREPARE_WORKOUT_SESSIONS_TOOL

    limit = PREPARE_WORKOUT_SESSIONS_TOOL['function']['parameters']['properties']['definition_ids']['maxItems']
    if (base['schedule'].get('projectedAdditions')
            or any(policy.get(k) for k in ('exerciseSelection', 'notes', 'requiredCoverage', 'preferenceResolution'))):
        return
    weekly = policy['auditTargets']['weeklyEffectiveSets']
    groups = stimulus_groups(pool, weekly)
    current = covered(base, groups)
    visits = [(r, n) for day in base['schedule']['days'] for r, n in day]
    counts = Counter(r for r, _ in visits)
    doses = Counter()
    for r, n in visits:
        doses[r] += n
    responses = {r: accessory_response(row) for r, row in pool.items()}
    choices = {}
    for key, parts in groups.items():
        if len(parts) != 2:
            continue
        for donors, alternatives in (parts, parts[::-1]):
            for old, n in visits:
                if old not in donors or n > 2:
                    continue
                replace = responses[old] == 'compare_replacement'
                if replace:
                    # Only substitute the same position, leaving the complementary lift in place.
                    if counts[old] != 1 or key not in current:
                        continue
                    candidates = donors - counts.keys()
                else:
                    if (key in current or counts[old] < 2 or not _familiar(pool[old])
                            or len(counts) >= limit):
                        continue
                    candidates = alternatives - counts.keys()
                for new in candidates:
                    response = responses[new]
                    if response == 'compare_replacement' or (replace and not response):
                        continue
                    priority = (0 if replace else 1, {'progress_reps': 0, 'retain': 1, None: 2}[response])
                    choices.setdefault((priority, old, new, n), set()).add(key)
    def priority_key(k):
        return k[0], -len(choices[k]), k[3]

    accepted_priority = None
    for choice in sorted(choices, key=lambda k: (priority_key(k), k)):
        # Evaluate ties, stopping only when every remaining choice ranks lower.
        if accepted_priority is not None and priority_key(choice) > accepted_priority:
            break
        if time.monotonic() >= deadline:
            return
        _, old, new, n = choice
        check = _compatible if responses[new] else _calibratable
        if not check(pool[new], definitions[new], equipment):
            continue
        if report is not None:
            report['accessoryProbes'] = report.get('accessoryProbes', 0) + 1
        proposed = doses.copy()
        proposed[old] -= n
        proposed[new] = n
        if not proposed[old]:
            del proposed[old]
        existing = next((m for m in menus if set(m['definition_ids']) == proposed.keys()), None)
        if existing:
            if not existing.get('schedule'):
                continue
            option = dict(existing)
        else:
            option = summarize_doses(pool, weekly, proposed)
            status = _schedule(option, {r: pool[r] for r in sorted(proposed)}, policy, definitions, deadline)
            if not option.get('schedule'):
                if status != 'infeasible' and report is not None and 'accessory' not in report['unresolved']:
                    report['unresolved'].append('accessory')
                continue
        if not _same_swap(base, option, old, new, n):
            continue
        if responses[old] == 'compare_replacement':
            option['accessoryReplacement'] = dict(replaced=old, introduced=new, sets=n)
        elif not responses[new]:
            option['accessoryTrial'] = dict(retained=old, introduced=new, sets=n,
                                            positionPairs=sorted(choices[choice]), nativeCalibration=True)
        if _distribution_gain(base, option, pool, weekly):
            if existing:
                existing.update(option)
            else:
                menus.append(option)
            accepted_priority = priority_key(choice)


def accessory_response(row):
    """Rank observed work, without treating a change in reps as measured recovery."""
    from .menu_scheduling import _headroom

    evidence = row.get('trainingEvidence') or {}
    h = evidence.get('loadHeadroom') or {}
    ref = h.get('strengthReference') or {}
    visits = ref.get('recentVisits') or {}
    reps = visits.get('totalRepsLatestFirst') or []
    if (row.get('exerciseCategory') != 'ISOLATION' or row.get('exerciseType') != 'WEIGHT'
            or evidence.get('status') != 'comparable_records' or ref.get('referenceOnly') is not False
            or ref.get('recordedStrengthGapDays') or not reps
            or visits.get('loadKg') != h.get('latestSessionHeaviestLoadKg')
            or h.get('latestObservedLoadsNotSelectableNow')):
        return
    if h.get('observedAtCurrentEquipmentMaximum') and len(reps) >= 2:
        return 'compare_replacement'
    if not _headroom(row):
        return
    if len(reps) == 3:
        if reps[0] < reps[1] < reps[2]:
            return 'compare_replacement'
        if reps[0] > reps[1] > reps[2]:
            return 'progress_reps'
    return 'retain'
