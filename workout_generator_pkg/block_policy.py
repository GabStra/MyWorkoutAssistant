"""Per-turn soft priorities. Never modify approved requirements or credit sport as sets."""
from contextvars import ContextVar

current = ContextVar('block_policy', default=None)


def efficient():
    return (current.get() or {}).get('workload_priority') == 'time_efficiency'


def outside_load(days, exposures):
    """Integer overlap heuristic shared by the solver and final scores, not measured fatigue."""
    from .muscle_roles import REGIONAL_MUSCLE_PARENT
    block = current.get() or {}
    links = []
    for index, event in enumerate(block.get('external_sessions', [])):
        raw = {s.strip().casefold().replace(' ', '_') for s in event.get('demands', []) if s.strip()}
        targets = {REGIONAL_MUSCLE_PARENT.get(k, k) for k in raw}
        level = event.get('intensity', 'variable')
        strength = {'easy': 1, 'moderate': 2, 'variable': 2, 'hard': 3}[level]
        strength += int(block.get('external_load') == 'elevated')
        for i, day in enumerate(days):
            slots = day.get('trainingDays') or []
            if not slots:
                continue
            for slot in slots:
                weekday = event.get('weekday')
                # Unknown weekday: use the same discounted allowance on each day,
                # not an invented calendar placement.
                gap = abs(slot + 1 - weekday) if weekday else None
                if gap is not None:
                    gap = min(gap, 7-gap)
                factor = strength * (1 if gap is None else max(0, 3-gap))
                if not factor:
                    continue
                keys = sorted(targets) if targets else sorted(exposures[i])
                links.append(dict(session=index, day=i, daysApart=gap, factor=factor,
                                  variable=level == 'variable', general=not targets, tissues=keys,
                                  pressure=factor * sum(exposures[i].get(k, 0) for k in keys)))
    return links


def compare_sessions(baseline, policy, definitions, history, audit_candidate):
    """Bounded proposals for simple programs without explicit optimization tiers."""
    from copy import deepcopy
    from itertools import combinations, islice
    from .session_budget import within_budget
    from .session_estimates import assess, fits_time
    from .week_quality import _shorter_weeks

    source = baseline['submittedDraft']
    days = source['workouts']
    if (not within_budget(days, days) or any(d.get('timesCompletedInAWeek') != 1 for d in days)
            or any(x.get('setTextOverrides') for d in days for x in d['exercises'])):
        return None, None
    original = assess(days, definitions, history, policy)
    if not all(original['timing']):
        return None, None
    best, budget = baseline, 12
    evidence = {row['reference']: row for row in history}

    def audited(trial):
        nonlocal budget
        budget -= 1
        if not within_budget(days, trial['workouts']):
            return None
        load = assess(trial['workouts'], definitions, history, policy)
        if not fits_time(original['timing'], load['timing']):
            return None
        result = audit_candidate(trial, policy)
        if not result or result['audit'].get('errors'):
            return None
        before = baseline['audit'].get('volumePreferenceEvidence', {}).get('weekly', [])
        after = result['audit'].get('volumePreferenceEvidence', {}).get('weekly', [])
        gaps = {r['muscle']: r['shortfall'] for r in after if r.get('actual') is not None}
        if any(r['muscle'] not in gaps or gaps[r['muscle']] > r['shortfall'] for r in before):
            return None
        return result

    # Without a volume target retain all exercise visits and their allocation minima.
    if efficient():
        while budget:
            for trial in islice(_shorter_weeks(best['submittedDraft'], definitions, evidence), budget):
                if any(len(a['exercises']) != len(b['exercises']) for a, b in zip(days, trial['workouts'])):
                    continue
                candidate = audited(trial)
                if candidate:
                    best = candidate
                    break
            else:
                break
    compact = best['submittedDraft']
    measured = assess(compact['workouts'], definitions, history, policy)
    if measured['externalPressure']:
        slots = [(i, j, x) for i, d in enumerate(compact['workouts']) for j, x in enumerate(d['exercises'])]
        proposals = []
        for (i, j, x), (k, l, y) in islice(combinations(slots, 2), 160):
            if (i == k or x['definition_id'] == y['definition_id'] or j != l
                    or x['restAfterExerciseSeconds'] != y['restAfterExerciseSeconds']
                    or definitions[x['definition_id']]['exerciseCategory'] != definitions[y['definition_id']]['exerciseCategory']):
                continue
            trial = deepcopy(compact)
            trial['workouts'][i]['exercises'][j] = deepcopy(y)
            trial['workouts'][k]['exercises'][l] = deepcopy(x)
            metrics = assess(trial['workouts'], definitions, history, policy)
            if (metrics['carryover'] < measured['carryover'] and metrics['peak'] <= measured['peak']
                    and metrics['late'] + metrics['adjacent'] <= measured['late'] + measured['adjacent']):
                proposals.append((metrics['carryover'], trial))
        budget = 4
        for _, trial in sorted(proposals, key=lambda pair: pair[0])[:budget]:
            candidate = audited(trial)
            if candidate:
                best = candidate
                break
    if best is baseline:
        return None, None
    final = assess(best['submittedDraft']['workouts'], definitions, history, policy)
    best['blockEstimates'] = dict(before=original, after=final)
    def minutes(load):
        return round(sum(t['highSeconds'] for t in load['timing']) / 60, 1)
    return best, (f"Estimated weekly upper time {minutes(original)} to {minutes(final)} min; "
                  f"modeled overlap {original['carryover']} to {final['carryover']}. "
                  "Review dose and placement; these are estimates, not measured fatigue.")


def comparison_table(messages, question):
    """Render the artifacts in the exact order of the pending choices."""
    from .planning_tools import _latest_result
    _, result = max((_latest_result(messages, name) for name in ('draft_workout_sessions', 'audit_workout_plan')),
                    key=lambda pair: pair[0])
    choices = list(result.get('programmingDecisionChoices', {}).values())
    if not choices or question.get('options') != [c['label'] for c in choices]:
        return None
    artifacts = result['jointCandidateComparison']['programmingArtifacts']
    lines = ['| Option | Session | Order | Exercise | Sets | Reps | Rest (s) |',
             '|---|---|---:|---|---:|---|---:|']
    for number, choice in enumerate(choices, 1):
        artifact = artifacts[choice['selection']]
        names = artifact.get('comparisonNames', {})
        for day in artifact['submittedDraft']['workouts']:
            for position, row in enumerate(day['exercises'], 1):
                name = names.get(row['definition_id'], row['definition_id'])
                reps = (f"{row['minReps']}–{row['maxReps']}" if row.get('minReps')
                        else f"{row['durationSeconds']} s" if row.get('durationSeconds') else '—')
                fields = [number, day['name'], position, name, row['numWorkSets'], reps,
                          row.get('restBetweenSetsSeconds')]
                lines.append('| ' + ' | '.join(str(v).replace('|', r'\|').replace('\n', ' ')
                                               for v in fields) + ' |')
    return '\n'.join(lines)
