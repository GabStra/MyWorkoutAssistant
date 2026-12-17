"""Source adapter for weekly SETT columns following each lettered training block."""
import re
from collections import defaultdict
from pathlib import Path

from .exercise_naming import alias_matches, prescription_fields, resolve_prescribed_matches
from .exercise_contracts import prescribed_counting

from .plan_contract import hydrate_plan_index_from_exercise_library, validate_plan_index_contract
from .prescribed_recurrence import normalize_recurring_prescription_fields, scope_generated_program
from .prescribed_source import PrescribedSourceError, _PER_SIDE, _norm_name, _parse_rest, _validation_library

_SESSION = re.compile(r'^SETTIMANA\s+1\s*[-–]\s*ALLENAMENTO\s+(.+)$', re.I | re.M)
_BLOCK = re.compile(r'^([A-Z])\)\s+(.+)$', re.M)
_CELL = re.compile(rf'(\d+)\s*[x×]\s*(\d+)(?:[-–](\d+))?([’″"]{{1,2}})?\s*({_PER_SIDE})?\s*(?:@RPE\s*(\d+(?:[-–]\d+)?))?', re.I)
_MEMBER = re.compile(rf'^(\d+(?:[-–]\d+)?(?:\s*{_PER_SIDE})?)\s+(.+?)\s+(@RPE\s*\d+(?:[-–]\d+)?)(.*)$', re.I)
_HEADER = re.compile(r'^(?:ESERCIZIO\s+)?(SETT\s+\d+(?:\s+SETT\s+\d+)*)$', re.I | re.M)


def _require(condition, detail):
    if not condition:
        raise PrescribedSourceError('Weekly PDF: ' + detail)


def _dose(match):
    sets, low, high, timed, side, rpe = match.groups()
    _require(int(sets) > 0 and 0 < int(low) <= int(high or low), 'invalid dose ' + match[0])
    if rpe:
        values = [int(value) for value in re.split('[-–]', rpe)]
        _require(0 < values[0] <= values[-1] <= 10, 'invalid effort: ' + match[0])
    return dict(sets=int(sets), low=int(low), high=int(high or low), timed=bool(timed),
                side=bool(side), rpe=rpe)


def _members(title, body):
    rounds = re.fullmatch(r'SUPERSERIE\s*[-–]\s*(\d+)\s+ROUNDS?:?', title, re.I)
    if not rounds:
        dose = _CELL.search(title)
        _require(dose and not title[dose.end():].strip(), 'unsupported exercise: ' + title)
        _require(not re.search(r'@RPE|\d+\s*x\s*\d+\s*@', body, re.I), 'extra prescription in ' + title)
        return [dict(name=title[:dose.start()].strip(), doses=[_dose(dose)], cue=body)]
    members = []
    for line in body.splitlines():
        match = _MEMBER.fullmatch(line)
        if match:
            reps, name, effort, cue = match.groups()
            dose = _CELL.fullmatch(f'{rounds[1]} x {reps} {effort}')
            _require(dose, 'invalid superset entry ' + line)
            members.append(dict(name=name, doses=[_dose(dose)], cue=cue.strip()))
        else:
            _require(members and not re.search(r'^\d|@RPE', line, re.I), 'unrecognized member ' + line)
            members[-1]['cue'] += ' ' + line
    _require(len(members) >= 2, 'missing superset members')
    return members


def _block(title, text, weeks):
    before, *table = _HEADER.split(text)
    rest = [line for line in before.splitlines() if re.match(r'^REST\b', line, re.I)]
    _require(len(rest) == 1, 'expected one rest for ' + title)
    seconds, issue = _parse_rest(rest[0].replace('”', '″'), title)
    _require(not issue, 'invalid rest: ' + rest[0])
    members = _members(title, before.replace(rest[0], '').strip())
    if table:
        _require(len(table) == 2 and list(map(int, re.findall(r'\d+', table[0]))) == list(range(2, weeks+1)),
                 'inconsistent weekly columns for ' + title)
        rows = table[1].strip().splitlines()
        _require(len(rows) == len(members), 'missing or extra progression row for ' + title)
        for row, member in zip(rows, members, strict=True):
            cells = list(_CELL.finditer(row))
            _require(len(cells) == weeks-1 and not _CELL.sub('', row[cells[0].start():]).strip(),
                     'incomplete weekly doses: ' + row)
            label = row[:cells[0].start()].strip()
            if len(members) > 1:
                tokens = re.findall(r'\w+', label.casefold())
                matches = [m for m in members if all(t in m['name'].casefold() for t in tokens)]
                _require(tokens and matches == [member], 'ambiguous progression row: ' + row)
            for cell in cells:
                dose = _dose(cell)
                _require(all(dose[k] == member['doses'][0][k] for k in ('side', 'timed')),
                         'counting mode changed: ' + row)
                member['doses'].append(dose)
    else:
        _require(not re.search(r'SETT\b|@RPE|\d+\s*x\s*\d+', members[0]['cue'], re.I)
                 and len(members) == 1 and members[0]['doses'][0]['timed'],
                 'missing progression table for ' + title)
    return dict(members=members, rest=seconds, restText=rest[0])


def weekly_tables(text):
    """Recognize the layout, not the athlete or particular exercise names."""
    text = '\n'.join(' '.join(line.strip(' \t\uf0b7\uf0e8').replace('\uf0e0', '').split())
                     for line in text.splitlines() if line.strip())
    header = _HEADER.search(text)
    if not header or not _SESSION.search(text):
        return None
    weeks = max(map(int, re.findall(r'\d+', header[1])))
    _require(1 < weeks <= len(header[1].split()), 'invalid weekly header')
    intro, *parts = _SESSION.split(text)
    guidance = {int(n): line for n, line in re.findall(r'^SETTIMANA (\d+):\s*(.+)$', intro, re.M | re.I)}
    sessions = {}
    for key, body in zip(parts[::2], parts[1::2], strict=True):
        lead, *chunks = _BLOCK.split(body)
        _require(not lead.strip() and chunks and key not in sessions, 'unexpected session ' + key)
        blocks = []
        for label, title, content in zip(chunks[::3], chunks[1::3], chunks[2::3], strict=True):
            _require(label == chr(ord('A') + len(blocks)), 'missing or duplicate block before ' + label)
            blocks.append(_block(title, content.strip(), weeks))
        sessions[key] = blocks
    return dict(weeks=weeks, guidance={str(k): v for k, v in guidance.items()}, sessions=sessions)


_NUMBER = r'\d+(?:[.,]\d+)?'
_INITIAL_LOAD = re.compile(
    rf'(?:(?:carico iniziale|starting (?:load|weight)|initial (?:load|weight))\s*[:=]?)?\s*'
    rf'(?:(\d+)\s*[x×]\s*)?({_NUMBER})(?:\s*[-–—]\s*({_NUMBER}))?\s*kg[.!]?', re.I)


def starting_load_kg(cue, equipment, name):
    """Select a starting load, not a fixed progression. Pair equipment stores the total."""
    if not re.search(r'carico iniziale|(?:initial|starting) (?:load|weight)|\d\s*(?:kg|lbs?)\b', cue, re.I):
        return None
    match = _INITIAL_LOAD.fullmatch(cue.strip())
    _require(match, f'confirm starting load for {name}: {cue}')
    count, low, high = match.groups()
    pair = equipment.get('type') == 'DUMBBELLS'
    _require(not count or int(count) == (2 if pair else 1), f'load count does not match equipment for {name}')
    factor = int(count or 1)
    lower = float(low.replace(',', '.')) * factor
    upper = float((high or low).replace(',', '.')) * factor
    _require(0 < lower <= upper, f'invalid starting load for {name}: {cue}')
    from .domain_ops import get_selectable_weights_for_exercise
    selectable = get_selectable_weights_for_exercise('WEIGHT', equipment)
    choices = [value for value in selectable if lower <= value <= upper]
    _require(choices, f'no selectable starting load for {name}: {cue}')
    return min(choices)


def _entry(member, definition, block, week, identifier, slot, units, guidance, equipment, approved=None, *, ends_block=True):
    name = member['name']
    dose = member['doses'][week-1 if len(member['doses']) > 1 else 0]
    kind = definition['exerciseType']
    _require(kind in (('COUNTDOWN',) if dose['timed'] else ('WEIGHT', 'BODY_WEIGHT')),
             'incompatible definition for ' + name)
    cue = member['cue']
    if approved:
        _require(approved == definition['id'], 'equipment choice changed: ' + name)
        cue = ''
        name = definition['name']
    elif name in units:
        _require(units[name] == 'kg' and re.search(r'(?<=\d)\s*g\b', cue), 'invalid unit correction: ' + name)
        cue = re.sub(r'(?<=\d)\s*g\b', ' kg', cue)
    _require(not re.search(r'(?<=\d)\s*g\b', cue), 'confirm suggested load unit for ' + name)
    load = starting_load_kg(cue, equipment, name)
    notes = []
    if dose['rpe']:
        notes.append('RPE ' + dose['rpe'])
    # A set stores one value, not the source's range. The starting window
    # applies only to the initial session; subsequent loads follow history.
    if load is None or (week == 1 and _INITIAL_LOAD.fullmatch(cue.strip())[3]):
        notes.append(cue)
    if ends_block:
        rest_range = re.search(r'(\d+)\s*[-–]\s*(\d+)\s*(min|s|[’”″"])', block['restText'], re.I)
        if rest_range:
            unit = 'min' if rest_range[3].lower() == 'min' else 's'
            notes.append(f'Recupero {rest_range[1]}–{rest_range[2]} {unit}')
    low, high = dose['low'], dose['high']
    counting = prescribed_counting(definition, name, dose['side'])
    entry = dict(**prescription_fields(definition, name), id=identifier, libraryDefinitionId=definition['id'], name=definition['name'],
                 exerciseType=kind, recurringExerciseKey=slot, numWorkSets=dose['sets'],
                 generateWarmUpSets=False, **counting,
                 restBetweenSetsSeconds=block['rest'], placementNotes='\n'.join(filter(None, notes)))
    if dose['timed']:
        _require(load is None, 'timed load needs clarification for ' + name)
        _require(dose['low'] == dose['high'], 'duration range needs clarification')
        # A continuous alternating timer still covers both sides.
        alternating_timer = dose['side'] and counting['intraSetRestInSeconds'] is None
        entry['timeInMillis'] = low * 1000 * (2 if alternating_timer else 1)
    else:
        entry.update(minReps=low, maxReps=high)
        if load is not None:
            field = 'weight' if kind == 'WEIGHT' else 'additionalWeight'
            entry['targetSetPrescriptions'] = [
                {'workSetIndex': index, 'reps': low, field: load}
                for index in range(dose['sets'])
            ]
            entry['requiresLoadCalibration'] = False
            if week > 1:
                entry['loadHistoryPolicy'] = 'LAST_WORKING_LOAD'
        elif kind == 'WEIGHT':
            entry['requiresLoadCalibration'] = True
            if week > 1 and re.search(r'stesso carico|carico invariato', guidance, re.I):
                entry['loadHistoryPolicy'] = 'LAST_WORKING_LOAD'
    return entry


def map_weekly_tables(tables, source, library, options):
    names = defaultdict(list)
    for definition in library['exerciseDefinitions']:
        names[_norm_name(definition['name'])].append(definition)
    mappings, units = options.get('mappings', {}), options.get('units', {})
    raw_names = {m['name'] for blocks in tables['sessions'].values() for b in blocks for m in b['members']}
    unknown = (set(mappings) | set(units)) - raw_names
    _require(not unknown, 'unknown source names: ' + ', '.join(sorted(unknown)))
    matches, unresolved = {}, []
    for name in sorted(raw_names):
        target = mappings.get(name, name)
        matches[name] = names[_norm_name(target)] or alias_matches(
            target, library['exerciseDefinitions'], library.get('equipments', []), source=name)
        if name not in options.get('approved', {}):
            matches[name], variant = resolve_prescribed_matches(name, matches[name], library['exerciseDefinitions'])
        else:
            variant = None
        if len(matches[name]) != 1:
            unresolved.append({'sourceRawName': name,
                               **({'requiredDefinitionName': variant} if variant else {}),
                               'reason': 'library_definition_ambiguous' if matches[name] else 'library_definition_missing'})
    if unresolved:
        return dict(planIndex=None, source=source, unresolved=unresolved)
    plan = dict(planName=options.get('name') or Path(source['path']).stem,
                recurringProgramKey=source['sha256'], workouts=[], exercises=[],
                auditTargets={'weeklyEffectiveSets': {}, 'perSessionEffectiveSets': {}})
    equipment_by_id = {item['id']: item for item in library.get('equipments', [])}
    for week in range(1, tables['weeks']+1):
        for key, blocks in tables['sessions'].items():
            ids, groups = [], []
            guidance = tables['guidance'].get(str(week), '')
            for i, block in enumerate(blocks):
                group = []
                for j, member in enumerate(block['members']):
                    identifier = f"EXERCISE_{len(plan['exercises'])}"
                    definition = matches[member['name']][0]
                    entry = _entry(member, definition, block, week, identifier, f'{i}:{j}', units, guidance,
                                   equipment_by_id.get(definition.get('equipmentId'), {}),
                                   options.get('approved', {}).get(member['name']),
                                   ends_block=j == len(block['members']) - 1)
                    plan['exercises'].append(entry)
                    ids.append(identifier)
                    group.append(identifier)
                if len(group) > 1:
                    _require(len({item['numWorkSets'] for item in plan['exercises'][-len(group):]}) == 1,
                             f'inconsistent superset rounds: {key}, week {week}')
                    groups.append(dict(exerciseIds=group, restSecondsByExercise={
                        ref: block['rest'] if ref == group[-1] else 0 for ref in group}))
            label = f'Settimana {week}'
            # Keep guidance at session level. Abbreviate only if the
            # description would exceed the package's 50-character limit.
            summary = guidance
            if len(summary) > 50:
                summary = re.sub(r'\b(?:le )?ripetizioni\b', 'rep', summary, flags=re.I)
                summary = re.sub(r'\bsenza superare\s+RPE\s*', 'RPE ≤ ', summary, flags=re.I)
                summary = re.sub(r'\bcercando di aumentare\b', 'aumentando', summary, flags=re.I)
                summary = re.sub(r'\btornando alle rep\b', 'rep', summary, flags=re.I)
            if len(summary) > 50:
                first = plan['exercises'][-len(ids)]
                first['placementNotes'] = '\n'.join(filter(None, [first['placementNotes'], 'Sessione: ' + guidance]))
                summary = ''
            plan['workouts'].append(dict(id=f"WORKOUT_{len(plan['workouts'])}", name=f'{label} · Allenamento {key}',
                description=summary, exerciseIds=ids,
                recurringSessionKey=key, prescriptionOrdinal=week, prescriptionLabel=label,
                hasSupersets=bool(groups), supersetGroups=groups, hasRestComponents=False,
                restToNextSeconds=[0]*len(ids)))
    # Keep the saved PlanIndex independently loadable by the JSON compiler too.
    maps = []
    for collection, prefix in [('equipments', 'EQUIPMENT'), ('accessoryEquipments', 'ACCESSORY')]:
        records = library.get(collection, [])
        mapping = {item['id']: f'{prefix}_{i}' for i, item in enumerate(records)}
        maps.append(mapping)
        plan[collection] = [dict(id=mapping[item['id']], name=item['name'], type=item['type']) for item in records]
    projected = _validation_library(plan, library, *maps)
    hydrate_plan_index_from_exercise_library(plan, projected['exerciseDefinitions'])
    scope_generated_program(plan, options.get('programInstance'))
    issues = normalize_recurring_prescription_fields(plan)
    if issues:
        return dict(planIndex=None, source=source, unresolved=[vars(issue) for issue in issues])
    validate_plan_index_contract(plan, projected)
    return dict(planIndex=plan, source=source, unresolved=[])
