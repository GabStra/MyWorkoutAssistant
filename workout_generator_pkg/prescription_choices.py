"""Batch only the missing prescriptions; Python binds every prepared occurrence."""

import copy
import json

from jsonschema import Draft7Validator, validate


_OCCURRENCE_FIELDS = {'numWorkSets', 'allocationBounds'}


def unique_recipe_request(selections, completed, failed, exercise_schema):
    """Keep different source prescriptions distinct even for the same definition."""
    recipes, identities, bindings, reusable = {}, {}, {}, {}
    for index, selection in enumerate(selections):
        bindings[str(index)] = []
        saved = completed.get(str(index), {}).get('exercises', [])
        seen = {}
        for source in selection['exercises']:
            context = {key: value for key, value in source.items() if key not in _OCCURRENCE_FIELDS}
            identity = json.dumps(context, sort_keys=True, separators=(',', ':'))
            reference = identities.setdefault(identity, f'RECIPE_{len(identities)}')
            recipes.setdefault(reference, copy.deepcopy(context))
            bindings[str(index)].append(reference)
            definition = source['definition_id']
            occurrence = seen.get(definition, 0)
            seen[definition] = occurrence + 1
            matches = [item for item in saved if item.get('definition_id') == definition]
            if occurrence < len(matches):
                reusable.setdefault(reference, copy.deepcopy(matches[occurrence]))

    needed = {reference for index, refs in bindings.items()
              if failed.get(index, {}).get('proposal') is None
              for reference in refs} - reusable.keys()
    properties = {}
    for reference in sorted(needed):
        schema = copy.deepcopy(exercise_schema)
        for field in recipes[reference]:
            schema['properties'].pop(field, None)
            schema['required'] = [key for key in schema['required'] if key != field]
        if schema['required']:
            properties[reference] = schema
        else:
            reusable[reference] = copy.deepcopy(recipes[reference])
    schema = {'type': 'object', 'properties': properties, 'required': list(properties),
              'additionalProperties': False}
    return ({reference: recipes[reference] for reference in properties}, schema,
            bindings, reusable)


def expand_recipe_choices(selections, bindings, reusable, choices, response_schema):
    """Reject missing/foreign recipe keys, then restore exact source fields in code."""
    validate(choices, response_schema)
    recipes = {**reusable, **choices}
    sessions = {}
    for index, selection in enumerate(selections):
        references = bindings[str(index)]
        if not all(reference in recipes for reference in references):
            continue  # Saved failed proposals retain their existing local repair path.
        session = copy.deepcopy(selection)
        session['exercises'] = [{**copy.deepcopy(recipes[reference]), **copy.deepcopy(source)}
            for reference, source in zip(references, selection['exercises'])]
        sessions[str(index)] = session
    return sessions


def numeric_straight_choices(schema, payload, limits):
    """Project ordinary loaded straight sets to the four unresolved numeric decisions."""
    from .plan_contract import _exercise_requires_unilateral_rest

    if not limits or not payload.get('history') or payload['requirements'].get('exerciseSelection'):
        return None
    low, high = limits['rest']
    if low is None or high is None or low > high:
        return None
    result = copy.deepcopy(schema)
    for key, source in payload['recipes'].items():
        ref = source['definition_id']
        candidate = payload['candidates'][ref]
        history = payload['history'].get(ref) or {}
        profile = candidate.get('planningProfile') or {}
        hints = profile.get('inferredOnly') or {}
        if (source.keys() - {'definition_id', 'superset', 'satisfiesCoverage', 'repCountingMode'}
                or source.get('repCountingMode', 'TOTAL') != 'TOTAL'
                or _exercise_requires_unilateral_rest(candidate)
                or candidate.get('exerciseCategory') not in ('HEAVY_COMPOUND', 'MODERATE_COMPOUND', 'ISOLATION')
                or profile.get('review') != 'independent_pass' or not hints.get('patterns')
                or (hints.get('laterality') != 'bilateral' and 'repCountingMode' not in source)
                or set(hints.get('progression') or []) & {'distance', 'duration', 'time', 'calories'}
                or not set(hints['patterns']) <= {'isolation', 'flexion', 'extension', 'rotation',
                    'horizontal_press', 'vertical_press', 'straight_arm_pull', 'vertical_pull', 'row',
                    'squat', 'hinge', 'lunge'}
                or history.get('status') not in ('comparable_records', 'no_comparable_records')
                or history.get('relatedCeilingRisk')
                or (history.get('loadHeadroom') or {}).get('observedAtCurrentEquipmentMaximum')
                or any(c.get('code') != 'related_history_only' for c in history.get('loadSuitabilityConcerns', []))):
            return None
        row = result['properties'][key]
        fields = row['properties']
        decisions = ['minReps', 'maxReps', 'restBetweenSetsSeconds', 'restAfterExerciseSeconds']
        if set(row['required']) != {*decisions, 'durationSeconds', 'restAfterSupersetExerciseSeconds'}:
            return None
        row['properties'] = {field: fields[field] for field in decisions}
        row['required'] = decisions
        for field in ('minReps', 'maxReps'):
            fields[field]['type'] = 'integer'
        rest = fields['restBetweenSetsSeconds']
        rest.update(minimum=max(low, rest['minimum']), maximum=min(high, rest['maximum']))
        if rest['minimum'] > rest['maximum']:
            return None
    return result


# Ordered programming defaults for the unqualified, numeric straight-set path.
# These are choices of rep targets, never estimates of current strength.
_REP_BANDS = {
    'HEAVY_COMPOUND': ((6, 10), (8, 12)),
    'MODERATE_COMPOUND': ((8, 12), (10, 15), (6, 10)),
    'ISOLATION': ((10, 15), (12, 20), (8, 12)),
}


def _recent_median(headroom):
    reference = headroom.get('strengthReference') or {}
    if reference.get('referenceOnly'):
        return None
    trend = headroom.get('progression') or {}
    matched = reference.get('sameLoadFirstSets') or {}
    typical = matched.get('recentMedianReps')
    if (type(typical) in (float, int) and typical > 0 and int(typical) == typical
            and matched.get('recentSnapshotDates', 0) >= 2
            and matched.get('loadKg') == headroom.get('latestSessionHeaviestLoadKg')
            and trend.get('latestEndReason') == 'COMPLETED'):
        return int(typical)
    return None


def bind_rep_ranges(numeric, payload):
    """Ask only for rests when every range fits the original recipe schema."""
    from .progression_runway import prescription_history_match

    wire = copy.deepcopy(numeric)
    ranges = {}
    for key, source in payload['recipes'].items():
        ref = source['definition_id']
        history = payload['history'][ref]
        category = payload['candidates'][ref]['exerciseCategory']
        schema = wire['properties'][key]
        fields = schema['properties']
        options = [dict(minReps=low, maxReps=high) for low, high in _REP_BANDS[category]
                   if Draft7Validator(fields['minReps']).is_valid(low)
                   and Draft7Validator(fields['maxReps']).is_valid(high)]
        if not options:
            return numeric, {}
        # A completed reference can establish comparability after an early stop.
        # It cannot establish current capacity, a load, or a progression trend.
        chosen = options[0]
        if history['status'] == 'comparable_records':
            matches = [option for option in options
                       if prescription_history_match(history, {**source, **option})['status'] == 'matched']
            if matches:
                typical = _recent_median(history['loadHeadroom'])
                chosen = next((opt for opt in matches if typical is not None
                               and opt['minReps'] <= typical <= opt['maxReps']), matches[0])
        ranges[key] = chosen
        for field in chosen:
            fields.pop(field)
            schema['required'].remove(field)
    return wire, ranges


# Starting defaults for unqualified straight sets, subordinate to approved rules.
_REST_SECONDS = {'HEAVY_COMPOUND': 180, 'MODERATE_COMPOUND': 120, 'ISOLATION': 90}


def bind_straight_rests(wire, payload, ranges):
    """Bind interset rests before resolving transitions against their separate schema."""
    result = copy.deepcopy(wire)
    fixed = copy.deepcopy(ranges)
    for key, source in payload['recipes'].items():
        category = payload['candidates'][source['definition_id']]['exerciseCategory']
        schema = result['properties'][key]
        field = schema['properties']['restBetweenSetsSeconds']
        seconds = min(field['maximum'], max(field['minimum'], _REST_SECONDS[category]))
        if not Draft7Validator(field).is_valid(seconds):
            return wire, ranges
        fixed[key]['restBetweenSetsSeconds'] = seconds
        schema['properties'].pop('restBetweenSetsSeconds')
        schema['required'].remove('restBetweenSetsSeconds')
    return result, fixed


def bind_mixed_ranges(schema, payload, limits):
    """Keep nonstandard exercises on the full wire without discarding other rows' evidence."""
    if not limits or not payload.get('history'):
        return schema, {}
    wire = copy.deepcopy(schema)
    fixed = {}
    for key, source in payload['recipes'].items():
        ref = source['definition_id']
        if payload['candidates'][ref].get('exerciseType') != 'WEIGHT':
            continue
        single = dict(payload, recipes={key: source})
        row = dict(schema, properties={key: schema['properties'][key]}, required=[key])
        numeric = numeric_straight_choices(row, single, limits)
        if not numeric:
            continue
        projected, ranges = bind_rep_ranges(numeric, single)
        if ranges:
            projected, ranges = bind_straight_rests(projected, single, ranges)
            wire['properties'][key] = projected['properties'][key]
            fixed.update(ranges)
    return wire, fixed


def straight_effort(candidate, effort, item=None):
    """Technical cues supplement the approved effort range without replacing either endpoint."""
    if (candidate.get('planningProfile') or {}).get('review') != 'independent_pass':
        return None
    category = candidate.get('exerciseCategory')
    if category == 'HEAVY_COMPOUND':
        accept = 'Keep a stable brace and a controlled load path.'
        stop = 'Stop if you lose your brace or control of the load.'
    elif category == 'MODERATE_COMPOUND':
        accept = 'Keep the same controlled range on each rep.'
        stop = 'Stop if the range shortens or you need momentum.'
    elif category == 'ISOLATION':
        from .menu_exploration import accessory_response
        from .progression_runway import prescription_progression
        accept = 'Keep the movement strict.'
        evidence = candidate.get('trainingEvidence') or {}
        if (item and not item.get('workSetTemplate') and not item.get('targetSetPrescriptions')
                and accessory_response(candidate) == 'progress_reps'
                and prescription_progression(evidence, item)['status'] == 'matched'):
            if evidence['loadHeadroom']['progression']['topReps'] < item['maxReps']:
                accept += ' Build reps within the range only while maintaining the prescribed effort.'
            else:
                accept += ' Repeat the top of the range with control before increasing load.'
        stop = 'Stop if other muscles take over or you need to swing.'
    else:
        return None
    if effort['maximum'] > effort['minimum']:
        target = f"{effort['maximum']:g} RIR"
        accept = (f'Favor {target}. ' if category == 'HEAVY_COMPOUND' else f'Start at {target}. ') + accept
    return dict(kind='rir_range', minimumRIR=effort['minimum'], maximumRIR=effort['maximum'],
                acceptanceCriterion=accept, terminationCriterion=stop)


def _include_nearby_top_set(row, history, schema):
    """Keep the proposed range and extend only a nearby endpoint on comparable straight sets."""
    from .progression_runway import prescription_progression

    headroom = history.get('loadHeadroom') or {}
    trend = headroom.get('progression') or {}
    reference = headroom.get('strengthReference') or {}
    if reference.get('referenceOnly'):
        return
    reps = trend.get('topReps')
    reps = _recent_median(headroom) or reps
    low, high = row['minReps'], row['maxReps']
    if (history.get('status') != 'comparable_records' or type(reps) is not int or reps <= 0
            or headroom.get('latestObservedLoadsNotSelectableNow') or high <= low
            or low <= reps <= high or max(low - reps, reps - high) > high - low):
        return
    change = {'minReps': reps} if reps < low else {'maxReps': reps}
    proposed = {**row, **change}
    # Validate execution and the original top set too. The median cannot
    # establish a trend or make an incompatible top set count as matched.
    match = prescription_progression(history, proposed)
    if match['status'] != 'matched':
        # Repeated work below the proposed minimum can justify a lower floor.
        # Never raise expectations or infer progression from an unfinished session.
        sessions = history.get('sessions') or []
        load = headroom.get('latestSessionHeaviestLoadKg')
        if (match['reasons'] != ['incomplete_session'] or trend.get('latestEndReason') != 'FINISHED_EARLY'
                or reps >= low or not sessions or sessions[0].get('endReason') != 'FINISHED_EARLY'
                or not load):
            return
        records = [p.get('record', {}) for p in sessions[0].get('performances', [])]
        observed = [r['actualReps'] for r in records if r.get('loadKg') == load
                    and type(r.get('actualReps')) is int and r['actualReps'] > 0]
        if len(observed) < 2 or max(observed) != reps:
            return
    if Draft7Validator(schema).is_valid(proposed):
        row.update(change)


def restore_straight_choices(choices, schema, *, payload=None, ranges=None):
    """Restore canonical non-applicable fields before checkpointing or expansion."""
    restored = copy.deepcopy(choices)
    for key, row in restored.items():
        if ranges and key not in ranges:
            continue  # Full-schema choice in a mixed batch.
        row.update(durationSeconds=None, restAfterSupersetExerciseSeconds=0,
                   targetCalories=None, targetDistanceMeters=None, targetWeight=None)
        if 'repCountingMode' in schema['properties'][key]['properties']:
            row['repCountingMode'] = 'TOTAL'
        if ranges:
            row.update(ranges[key])
        elif payload is not None:
            ref = payload['recipes'][key]['definition_id']
            _include_nearby_top_set(row, payload['history'][ref], schema['properties'][key])
    validate(restored, schema)
    return restored


def transition_choices(wire, payload, ranges):
    """Complete an ordinary straight-set batch only when transitions are the sole decision."""
    field = 'restAfterExerciseSeconds'
    if not ranges or set(ranges) != set(payload['recipes']):
        return None
    choices = {}
    for key, source in payload['recipes'].items():
        if (source.get('superset') is not None or field in source
                or 'restBetweenSetsSeconds' not in ranges[key]
                or wire['properties'][key]['required'] != [field]):
            return None
        category = payload['candidates'][source['definition_id']]['exerciseCategory']
        choices[key] = {field: max(_REST_SECONDS[category], ranges[key]['restBetweenSetsSeconds'])}
    return choices if Draft7Validator(wire).is_valid(choices) else None


def apply_transition_recovery(items, definitions, requirements):
    """Increase generated breaks for overlapping straight blocks in their actual execution order."""
    from .programming_guidelines import execution_interference_profile

    if (len(items) < 2 or any(item.get('superset') is not None for item in items)
            or any(rule.get('context') == 'exerciseTransition' for rule in requirements.get('executionRules', []))):
        return
    profiles = [execution_interference_profile([definitions[item['definition_id']]],
                [item['numWorkSets']], [], requirements) for item in items]
    heavy_exposure = set()
    for item, before, after in zip(items[:-1], profiles[:-1], profiles[1:], strict=True):
        heavy_exposure.update(before['heavy_primary'])
        heavy_exposure.update(before['heavy_supporting'])
        direct = before['primary'].keys() & after['primary'].keys()
        supporting = (before['supporting'].keys() & after['primary'].keys()
                      or before['primary'].keys() & after['supporting'].keys())
        # Reuse the existing rest bands. A grip cue is advisory, never direct muscle credit.
        if direct:
            floor = _REST_SECONDS['HEAVY_COMPOUND']
        elif (supporting or heavy_exposure.intersection(after['primary'])
              or (before['gripHintSets'] and after['gripHintSets'])):
            floor = _REST_SECONDS['MODERATE_COMPOUND']
        else:
            continue
        item['restAfterExerciseSeconds'] = max(item['restAfterExerciseSeconds'], floor)
