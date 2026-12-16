"""Bind only explicit, unambiguous user revisions; never promote an assistant draft to consent."""
import copy
import re
from collections import defaultdict

from .recipe_contracts import library_definitions_by_reference

DAYS = 'monday tuesday wednesday thursday friday saturday sunday'.split()
DAY = re.compile(r'\b(' + '|'.join(DAYS) + r')\s*:', re.I)
ROW = re.compile(r'(.+?)\s+(\d+)\s*[x×]\s*(\d+)(?:\s*[-–]\s*(\d+))?'
                 r'(?: per side(?: with (\d+) seconds between sides)?)?', re.I)
SWAP = re.compile(r'Replace (.+?) with (.+?) on (' + '|'.join(DAYS) + r')\.?', re.I)


def exact_week(text, by_name, policy, definitions=None):
    heads = list(DAY.finditer(text))
    if not heads or not re.search(r'(?:^|[.!]\s+)use (?:[^.!?]* as (?:the |my )?)?(?:the )?exact weekly schedule\b',
                                  text[:heads[0].start()], re.I):
        return None
    rests = {}
    for value, category in re.findall(r'\b(\d+)\s*(?:s|seconds?) for (heavy compound|moderate compound|isolation)s?\b',
                                      text.casefold()):
        key = category.upper().replace(' ', '_')
        if key in rests and rests[key] != int(value):
            return None
        rests[key] = int(value)
    week = {}
    for i, head in enumerate(heads):
        day = DAYS.index(head[1].lower())
        if day in week:
            return None
        chunk = text[head.end():heads[i+1].start() if i+1 < len(heads) else None].strip()
        rows = week[day] = []
        if i+1 < len(heads) and '. ' in chunk:
            return None
        for raw in chunk.split('. ', 1)[0].rstrip('.').split(';'):
            match = ROW.fullmatch(raw.strip())
            if not match:
                return None
            name, sets, lo, hi, rest = match.groups()
            refs = by_name.get(name.casefold(), [])
            if len(refs) != 1 or not 0 < int(lo) <= int(hi or lo) or not int(sets):
                return None
            row = dict(definition_id=refs[0], numWorkSets=int(sets), minReps=int(lo), maxReps=int(hi or lo))
            category = (definitions or {}).get(refs[0], {}).get('exerciseCategory')
            if category in rests:
                row['restBetweenSetsSeconds'] = rests[category]
            if rest:
                row['intraSetRestInSeconds'] = int(rest)
            rows.append(row)
    total = re.search(r'(\d+) weekly working sets\b', text, re.I)
    if total and int(total[1]) != sum(x['numWorkSets'] for rows in week.values() for x in rows):
        return None
    if len(week) == policy.get('sessionsPerWeek') and set(week) == set(policy.get('trainingDays') or []):
        return week


def revision(messages, equipment, receipt):
    from .session_drafting import _retained_tool_results
    from .planning_tools import active_requirement_result
    start, _ = active_requirement_result(messages)
    for index in range(len(messages)-1, start, -1):
        message = messages[index]
        content = message.get('content')
        text = content.strip() if message.get('role') == 'user' and isinstance(content, str) else ''
        if not text or text in ('/continue', 'CONFIRM REQUIREMENTS', 'CONFIRM GENERATE', '1'):
            continue
        swap = SWAP.fullmatch(text)
        if not swap and 'exact weekly schedule' not in text.casefold():
            return None
        definitions = library_definitions_by_reference(equipment)
        names = defaultdict(list)
        for ref, definition in definitions.items():
            names[definition['name'].casefold()].append(ref)
        if not swap:
            week = exact_week(text, names, receipt['requirements'], definitions)
            return (index, week, None) if week else None
        before, after, weekday = (v.casefold() for v in swap.groups())
        if len(names[before]) != 1 or len(names[after]) != 1:
            return None
        prior = [a for _, a in _retained_tool_results(messages[:index], 'audit_workout_plan')
                 if a.get('submittedDraft') and a.get('requirementsId') == receipt['requirementsId']]
        if not prior:
            return None
        draft = copy.deepcopy(prior[-1]['submittedDraft'])
        days = draft['workouts']
        if any(len(d.get('trainingDays') or []) != 1 for d in days):
            return None
        week = {d['trainingDays'][0]: d['exercises'] for d in days}
        targets = [x for x in week.get(DAYS.index(weekday), []) if x['definition_id'] == names[before][0]]
        if (len(targets) != 1 or len(week) != len(days)
                or any(d.get('timesCompletedInAWeek') != 1 for d in days)):
            return None
        item = targets[0]
        if (item.get('superset') or item.get('workSetTemplate') or item.get('targetWeight') is not None
                or item.get('durationSeconds') or item.get('targetSetPrescriptions') or item.get('setTextOverrides')
                or definitions[names[before][0]]['exerciseType'] != definitions[names[after][0]]['exerciseType']):
            return None
        item['definition_id'] = names[after][0]
        item.pop('placementNotes', None)
        profile = definitions[item['definition_id']].get('planningProfile') or {}
        cue = profile.get('inferred', {}).get('executionCue') if profile.get('review') == 'independent_pass' else None
        item['shortCue'] = cue or ''
        slots = {k: [{field: x[field] for field in ('definition_id', 'numWorkSets', 'minReps', 'maxReps')
                      if field in x} for x in rows] for k, rows in week.items()}
        return index, slots, draft


def matches(draft, week):
    days = draft.get('workouts', [])
    return len(days) == len(week) and all(
        d.get('trainingDays') == [weekday] and d.get('timesCompletedInAWeek') == 1
        and len(d['exercises']) == len(rows) and all(
            all(x.get(k) == v for k, v in row.items()) for x, row in zip(d['exercises'], rows))
        for d, (weekday, rows) in zip(days, week.items()))


def direct_submission(messages, equipment):
    """Reuse an exact saved prescription after menu rejection, or patch one slot, once."""
    from .planning_tools import active_requirement_result
    from .session_drafting import _retained_tool_results
    _, receipt = active_requirement_result(messages)
    change = revision(messages, equipment, receipt) if receipt.get('requirements') else None
    if not change:
        return None
    index, week, draft = change
    attempts = [a for i, a in _retained_tool_results(messages, 'audit_workout_plan') if i > index]
    if not attempts:
        return draft
    # A rejected tool envelope has no draft. Revalidate the last actual
    # submission instead of asking the model for another no-op patch.
    while attempts and not attempts[-1].get('submittedDraft') and {
            e.get('code') for e in attempts[-1].get('errors', [])} == {'invalid_arguments'}:
        attempts.pop()
    if not attempts:
        return draft
    last = attempts[-1]
    candidate = last.get('submittedDraft')
    if (candidate and candidate.get('requirementsId') == receipt['requirementsId']
            and ({e['code'] for e in last.get('errors', [])} == {'semantic_menu_changed'}
                 or (last.get('passed') and last.get('review') and last.get('preview')
                     and not any(m.get('canonicalDraftPreview') == last.get('draftId')
                                 for m in messages[index+1:])))
            and matches(candidate, week)):
        return copy.deepcopy(candidate)


def missing_evidence(draft, equipment, history, messages):
    definitions = library_definitions_by_reference(equipment)
    refs = {item['definition_id'] for day in draft['workouts'] for item in day['exercises']}
    plan = {'exercises': [{'libraryDefinitionId': definitions[ref]['id']} for ref in sorted(refs) if ref in definitions]}
    return history.unreviewed(plan, messages, equipment)
