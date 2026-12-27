"""Code-owned subjects and factual premises for qualitative review choices."""
import re


CONCERNS = {
    'source_compliance': 'Source compliance',
    'movement_coverage': 'Movement-role suitability',
    'equipment_setup': 'Equipment and setup',
    'load_suitability': 'Loading suitability',
    'fatigue_recovery': 'Fatigue and recovery',
    'practical_execution': 'Practical execution',
    'guidance_consistency': 'Guidance consistency',
    'review_error': 'Correction of a prior review',
}
JUDGMENTS = {
    'source_conflict': 'The reviewer judges that the selected subjects conflict with the cited requirement.',
    'role_mismatch': 'The reviewer judges that the selected movements do not support the cited role.',
    'setup_uncertainty': 'Execution with the selected setup requires clarification.',
    'setup_floor_clearance_uncertainty': 'Missing setup fact: can the selected exercises use clear floor space while the other equipment remains positioned?',
    'setup_simultaneous_access_uncertainty': 'Missing setup fact: can the selected equipment be accessed safely without moving the other equipment between superset members?',
    'setup_changeover_time_uncertainty': 'Physical changeover time is unmeasured and separate from prescribed recovery.',
    'capacity_uncertainty': 'Personal capacity for the selected prescription is not established.',
    'recovery_uncertainty': 'Recovery tolerance for the selected exposure is not established.',
    'concentration_tradeoff': 'The reviewer identifies a concentration tradeoff in the selected exposure.',
    'overlap_tradeoff': 'The reviewer identifies overlapping work in the selected exposure.',
    'emphasis_tradeoff': 'The reviewer identifies a movement-emphasis tradeoff.',
    'execution_conflict': 'The reviewer judges that the selected execution conflicts with the cited requirement.',
    'unsupported_behavior': 'The requested execution behavior is not represented by the supported fields.',
    'unsupported_requirement': 'The prior objection requires an unapproved requirement.',
    'contradicted_by_current_data': 'The current code-owned facts contradict the prior objection.',
}
WITHDRAWAL_JUDGMENTS = {'unsupported_requirement', 'contradicted_by_current_data'}
CONFLICT_JUDGMENTS = {
    'source_conflict': 'The reviewer raises a source-compliance concern for consideration.',
    'role_mismatch': 'The reviewer raises a movement-role suitability concern for consideration.',
    'execution_conflict': 'The reviewer raises a practical-execution concern for consideration.',
}
# Missing timing or recovery measurements alone do not establish execution violations.
ADVISORY_JUDGMENTS = {'setup_changeover_time_uncertainty', 'recovery_uncertainty'}
ACCESS_JUDGMENTS = {'setup_floor_clearance_uncertainty', 'setup_simultaneous_access_uncertainty'}
# Retain the old category for reading receipts; new findings must identify the missing fact.
LIVE_JUDGMENTS = {key: value for key, value in JUDGMENTS.items() if key != 'setup_uncertainty'}
QUALITATIVE_JUDGMENTS = {'source_conflict', 'setup_uncertainty', 'setup_floor_clearance_uncertainty',
    'setup_simultaneous_access_uncertainty', 'setup_changeover_time_uncertainty', 'capacity_uncertainty', 'recovery_uncertainty',
    'concentration_tradeoff', 'overlap_tradeoff', 'emphasis_tradeoff', 'execution_conflict'}


def superset_access_facts(context):
    """Join exact emitted groups to the same immutable-identity access check as the solver."""
    from itertools import combinations
    from .programming_guidelines import superset_setup_compatibility

    exercises = context.get('draft', {}).get('exercises', [])
    by_id = {item['id']: (f'EXERCISE_{index}', item['libraryDefinitionId'])
        for index, item in enumerate(exercises)}
    definitions = context.get('draft', {}).get('libraryDefinitions', {})
    requirements = context.get('requirements', {})
    authority = [f'/requirements/executionRules/{index}'
        for index, rule in enumerate(requirements.get('executionRules', []))
        if rule.get('kind') == 'supersetNoReconfiguration']
    facts = []
    for day_index, day in enumerate(context.get('finalArtifact', {}).get('workouts', [])):
        for index, component in enumerate(day.get('components', [])):
            if component.get('type') != 'Superset':
                continue
            members = [by_id.get(item.get('id')) for item in component.get('exercises', [])]
            relations = []
            if len(members) > 1 and all(member and definitions.get(member[1], {}).get('id') for member in members):
                for first, second in combinations(members, 2):
                    relations.append(superset_setup_compatibility(definitions[first[1]], definitions[second[1]],
                        requirements, context.get('coverageAssignments', {}).get(first[0], []),
                        context.get('coverageAssignments', {}).get(second[0], []))['status'])
            status = ('incompatible' if 'incompatible' in relations else 'compatible'
                if relations and all(value == 'compatible' for value in relations) else 'unknown')
            identities = {definitions[member[1]].get('id') for member in members if member
                and member[1] in definitions}
            bindings = [(binding_index, binding) for binding_index, binding
                in enumerate(context.get('setupAccessBindings', []))
                if len(set(binding['pair'])) == 2 and set(binding['pair']) <= identities]
            facts.append({'exerciseRefs': [member[0] for member in members if member],
                'status': status, 'changeoverTimeVerified': False, 'authorityPaths': authority,
                'sourceReferences': sorted({reference for _, binding in bindings
                    for reference in binding['sourceReferences']}),
                'bindingPaths': [f'/setupAccessBindings/{binding_index}' for binding_index, _ in bindings],
                'path': f'/finalArtifact/workouts/{day_index}/components/{index}'})
    return facts


def requires_straight_clearance(previous, current):
    """Reuse of a shared accessory across different implements and station footprints."""
    before = set(previous.get('requiredAccessoryEquipmentIds') or ())
    after = set(current.get('requiredAccessoryEquipmentIds') or ())
    return bool(previous.get('equipmentId') and current.get('equipmentId')
                and previous['equipmentId'] != current['equipmentId']
                and before & after and before != after)


def _straight_occurrences(context):
    """Retain the immediate predecessor and last use of each accessory in the emitted workout."""
    draft = context.get('draft', {})
    definitions = draft.get('libraryDefinitions', {})
    by_id = {item['id']: (f'EXERCISE_{i}', definitions.get(item['libraryDefinitionId'], {}))
             for i, item in enumerate(draft.get('exercises', []))}
    for day_index, day in enumerate(context.get('finalArtifact', {}).get('workouts', [])):
        last_use = {}
        previous = None
        for index, component in enumerate(day.get('components', [])):
            if component.get('type') == 'Rest':
                continue
            if component.get('type') != 'Exercise' or component.get('id') not in by_id:
                # A non-straight predecessor is not a session opening.
                previous = False
                last_use.clear()
                continue
            ref, definition = by_id[component['id']]
            resources = sorted(set(definition.get('requiredAccessoryEquipmentIds') or ()))
            prior_uses = dict.fromkeys(last_use[key] for key in resources if key in last_use)
            changes = [by_id[prior] for prior in prior_uses
                       if requires_straight_clearance(by_id[prior][1], definition)]
            path = f'/finalArtifact/workouts/{day_index}/components/{index}'
            yield ref, definition, previous, changes, path
            previous = (ref, definition)
            for key in resources:
                last_use[key] = component['id']


def _straight_binding_paths(context, definition, previous, changes):
    """A later unrelated exercise cannot certify clearance for the shared station."""
    bindings = context.get('straightSetupBindings', [])
    if not bindings or previous is False:
        return []
    predecessors = [previous[1]['id'] if previous else None, *(before['id'] for _, before in changes)]
    paths = []
    for identifier in dict.fromkeys(predecessors):
        match = next((i for i, row in enumerate(bindings)
            if row['sourceReferences'] and row['definitionId'] == definition['id']
            and row['afterDefinitionId'] == identifier), None)
        if match is None:
            return []
        paths.append(f'/straightSetupBindings/{match}')
    return paths


def unresolved_straight_transitions(context, findings):
    covered = [set(item.get('subjectExerciseRefs', [])) for item in findings
               if item.get('reviewJudgment') == 'setup_floor_clearance_uncertainty'
               and item.get('severity') == 'blocking' and item.get('action') == 'clarify']
    for ref, definition, previous, changes, _ in _straight_occurrences(context):
        if not changes or _straight_binding_paths(context, definition, previous, changes):
            continue
        for prior, _ in changes:
            if not any({prior, ref} <= group for group in covered):
                yield list(dict.fromkeys([prior, previous[0], ref]))


def session_layout_only(context, exercise_refs, evidence_paths, *, changeover=False):
    """Distinguish a missing room map from a specific clearance requirement."""
    if (not context.get('layoutReview') or len(set(exercise_refs)) < 2
            or context.get('resolvedDecisions') or context.get('straightSetupBindings')
            or any(context.get('restrictionPolicy', {}).values())):
        return False
    selected = set(exercise_refs)
    by_id = {item['id']: f'EXERCISE_{i}' for i, item in enumerate(context['draft']['exercises'])}
    sessions = context.get('programmingSummary', {}).get('sessions', [])
    for index, day in enumerate(context.get('finalArtifact', {}).get('workouts', [])):
        blocks = [c for c in day.get('components', []) if c.get('type') != 'Rest']
        if not selected <= {by_id.get(c.get('id')) for c in blocks}:
            continue
        if index >= len(sessions) or any(c.get('type') != 'Exercise' or c.get('exerciseType') != 'WEIGHT'
                or not c.get('equipmentId') for c in blocks):
            return False
        setup = sessions[index].get('setupEvidence', {})
        if (setup.get('resourceIdentityComplete') is not True or setup.get('physicalRequiredChanges') != 0
                or setup.get('sharedResourceRoleRestores') != 0 or setup.get('supersetGroupCount') != 0
                or setup.get('resourceReferenceReturnCount') != 0):
            return False
        if any(set(pair) & selected for pair in unresolved_straight_transitions(context, [])):
            return False
        # A specific movement, setup, source or decision citation must retain
        # its own review. Broad inventory and session summaries cannot show
        # that the implements must stay in place between straight sets.
        session_paths = {f'/finalArtifact/workouts/{index}', f'/programmingSummary/sessions/{index}'}
        paths = set(evidence_paths)
        general = session_paths | {'/equipment', '/restrictionPolicy'}
        if paths.intersection(session_paths) and paths <= general:
            return True
        # A proposed efficiency edit may cite both endpoints of a sequential
        # changeover. Only classify the pair when no individual setup,
        # accessory, source or material safety concern is being adjudicated.
        if not changeover or len(selected) != 2 or not paths.intersection(session_paths):
            return False
        from .programming_guidelines import superset_resource_relation
        equipment = {e['id']: e for e in context.get('equipment', {}).get('equipments', [])}
        for before, after in zip(blocks, blocks[1:]):
            if {by_id.get(b['id']) for b in (before, after)} != selected:
                continue
            endpoints = {f'/finalArtifact/workouts/{index}/components/{i}'
                         for i, block in enumerate(day['components']) if block is before or block is after}
            if paths - general != endpoints or any(b.get('requiredAccessoryEquipmentIds') != []
                                                  for b in (before, after)):
                return False
            # Single and paired inventory records may share implements.
            # Sequential use does not require independent retained sets.
            return (superset_resource_relation(before, after, equipment) == 'potentially_shared_family'
                    and equipment[before['equipmentId']]['type'] != equipment[after['equipmentId']]['type'])
        return False
    return False


def confirmed_straight_clearance(context, exercise_refs):
    """Match every cited occurrence against its predecessor and changed accessory setups."""
    if not context.get('straightSetupBindings') or not exercise_refs:
        return []
    selected = set(exercise_refs)
    paths = []
    for ref, definition, previous, changes, path in _straight_occurrences(context):
        if ref in selected:
            evidence = _straight_binding_paths(context, definition, previous, changes)
            if not evidence:
                return []
            selected.remove(ref)
            paths.extend([path, *evidence])
    return [] if selected else paths


def confirmed_superset_access(context, exercise_refs, *, simultaneous_only=False):
    selected = set(exercise_refs)
    facts = [fact for fact in superset_access_facts(context) if selected.intersection(fact['exerciseRefs'])]
    covered = {ref for fact in facts for ref in fact['exerciseRefs']}
    if simultaneous_only:
        # Definition subjects also expand to straight-set occurrences, which do not need simultaneous access.
        selected.intersection_update(covered)
    return facts if selected and selected <= covered and all(fact['status'] == 'compatible' for fact in facts) else []


def superset_access_applies(context, exercise_refs):
    return any(set(exercise_refs).intersection(fact['exerciseRefs']) for fact in superset_access_facts(context))


def review_subject_catalog(context):
    """Select canonical definitions, occurrences or sessions independently of citations."""
    exercises = context.get('draft', {}).get('exercises', [])
    by_id = {item['id']: f'EXERCISE_{index}' for index, item in enumerate(exercises)}
    catalog = {}
    for index, item in enumerate(exercises):
        occurrence = f'EXERCISE_{index}'
        catalog[occurrence] = {'exerciseRefs': [occurrence], 'workoutRefs': [],
            'path': f'/draft/exercises/{index}'}
        definition = item['libraryDefinitionId']
        catalog.setdefault(definition, {'exerciseRefs': [], 'workoutRefs': [],
            'path': '/draft/libraryDefinitions/' + definition.replace('~', '~0').replace('/', '~1')})['exerciseRefs'].append(occurrence)
    for index, day in enumerate(context.get('draft', {}).get('workouts', [])):
        catalog[f'WORKOUT_{index}'] = {'exerciseRefs': [by_id[identifier] for identifier in day['exerciseIds']],
            'workoutRefs': [f'WORKOUT_{index}'], 'path': f'/draft/workouts/{index}'}
    return catalog


def bind_review_subject_references(references, catalog, facts, context):
    """Bind only exact indexed aliases; unknown references still need correction."""
    from .plan_review import _pointer
    if len(references) != len(set(references)):
        return references
    bound = []
    by_id = {item['id']: f'EXERCISE_{index}'
        for index, item in enumerate(context.get('draft', {}).get('exercises', []))}
    for reference in references:
        if reference in catalog:
            selected = [reference]
        else:
            path = facts.get(reference, '')
            definition = re.fullmatch(r'/(?:programmingSummary/exposures|draft/libraryDefinitions|history|progressionCapabilities)/([^/]+)', path)
            occurrence = re.fullmatch(r'/draft/exercises/(\d+)', path)
            session = re.fullmatch(r'/(?:finalArtifact/workouts|programmingSummary/sessions)/(\d+)', path)
            if definition and definition[1] in catalog:
                selected = [definition[1]]
            elif occurrence and f'EXERCISE_{occurrence[1]}' in catalog:
                selected = [f'EXERCISE_{occurrence[1]}']
            elif session and f'WORKOUT_{session[1]}' in catalog:
                selected = [f'WORKOUT_{session[1]}']
            elif path == '/finalArtifact':
                selected = [key for key in catalog if key.startswith('WORKOUT_')]
            elif re.fullmatch(r'/finalArtifact/workouts/\d+/components/\d+(?:/exercises/\d+)?', path):
                component = _pointer(context, path)
                members = component.get('exercises', []) if component.get('type') == 'Superset' else [component]
                selected = [by_id[item['id']] for item in members if item.get('id') in by_id]
            else:
                selected = []
            selected = selected or [reference]
        bound.extend(selected)
    return list(dict.fromkeys(bound))


def compile_review_subjects(subject_refs, catalog, context):
    """Compute selected and whole-plan exposure from the reviewed occurrence identities."""
    if not subject_refs or len(subject_refs) != len(set(subject_refs)):
        raise ValueError('A review finding needs distinct code-provided subjects.')
    unknown = set(subject_refs) - catalog.keys()
    if unknown:
        raise ValueError('Unknown review subjects: ' + ', '.join(sorted(unknown)))
    # Sessions accompanying exact subjects are context, not additional targets.
    targets = [ref for ref in subject_refs if not ref.startswith('WORKOUT_')] or subject_refs
    selected = set().union(*(set(catalog[ref]['exerciseRefs']) for ref in targets))
    exercises = context['draft']['exercises']
    by_id = {item['id']: (index, item) for index, item in enumerate(exercises)}
    definitions = context['draft'].get('libraryDefinitions', {})
    subjects = {}
    for day in context['draft']['workouts']:
        for identifier in day['exerciseIds']:
            index, item = by_id[identifier]
            definition_ref = item['libraryDefinitionId']
            if f'EXERCISE_{index}' not in selected:
                continue
            subjects.setdefault(definition_ref, {'definitionRef': definition_ref,
                'name': item.get('name') or definitions.get(definition_ref, {}).get('name', definition_ref),
                'selectedWeeklyWorkingSets': 0, 'weeklyWorkingSets': 0,
                'sessionWorkingSets': [], 'exerciseRefs': []})
    for day in context['draft']['workouts']:
        daily = dict.fromkeys(subjects, 0)
        for identifier in day['exerciseIds']:
            index, item = by_id[identifier]
            reference = item['libraryDefinitionId']
            if reference not in subjects:
                continue
            count = item['numWorkSets']
            frequency = day.get('timesCompletedInAWeek', 1)
            subjects[reference]['weeklyWorkingSets'] += count * frequency
            daily[reference] += count
            if f'EXERCISE_{index}' in selected:
                subjects[reference]['selectedWeeklyWorkingSets'] += count * frequency
                subjects[reference]['exerciseRefs'].append(f'EXERCISE_{index}')
        for reference, count in daily.items():
            subjects[reference]['sessionWorkingSets'].append({'session': day['name'], 'sets': count,
                'sessionsPerWeek': day.get('timesCompletedInAWeek', 1)})
    return sorted(selected, key=lambda ref: int(ref.rsplit('_', 1)[1])), list(subjects.values())


def compile_review_execution_facts(exercise_refs, context, *, for_request=False):
    """Describe emitted sessions without equating exercises with physical configurations."""
    selected = {context['draft']['exercises'][int(ref.rsplit('_', 1)[1])]['id'] for ref in exercise_refs}
    definitions = context['draft'].get('libraryDefinitions', {})
    by_id = {item['id']: {**definitions.get(item['libraryDefinitionId'], {}), **item}
        for item in context['draft']['exercises']}
    equipment = {item['id']: item for item in context.get('equipment', {}).get('equipments', [])}
    facts = []
    for index, day in enumerate(context.get('finalArtifact', {}).get('workouts', [])):
        blocks = [block for block in day.get('components', []) if block.get('type') in ('Exercise', 'Superset')]
        members = [item for block in blocks for item in
            (block.get('exercises', []) if block['type'] == 'Superset' else [block])
            if item.get('id') in by_id]
        if not any(item.get('id') in selected for item in members):
            continue
        equipment_ids = sorted({by_id[item['id']].get('equipmentId') for item in members
            if item.get('id') in by_id} - {None})
        working_order = []
        sessions = context.get('programmingSummary', {}).get('sessions', [])
        session = sessions[index] if index < len(sessions) else {}
        interference = {tuple(b['exerciseRefs']): b for b in session.get('interferenceEvidence', {}).get('blocks', [])
                        if b.get('exerciseRefs')} if for_request else {}
        for block in blocks:
            ordered_members = []
            for item in block.get('exercises', []) if block['type'] == 'Superset' else [block]:
                if item.get('id') not in by_id:
                    continue
                exercise = by_id[item['id']]
                row = {'name': exercise.get('name', item['id']),
                    'executionCategory': review_execution_category(exercise, context.get('requirements'))}
                if for_request:
                    # Join by occurrence, not definition. Two sessions may prescribe
                    # the same movement with different setups and rep ranges.
                    row['id'] = item['id']
                    row['blockType'] = block['type']
                    resource = item.get('equipmentId', exercise.get('equipmentId'))
                    if resource:
                        row['implement'] = equipment.get(resource, {}).get('name', resource)
                    record = context.get('history', {}).get(exercise['libraryDefinitionId']) or {}
                    if 'status' in record:
                        row['configurationHistory'] = record['status']
                    if exercise.get('progressionHistoryMatch'):
                        row['prescriptionMatch'] = exercise['progressionHistoryMatch']['status']
                    if 'requiresLoadCalibration' in exercise:
                        row['loadCalibration'] = exercise['requiresLoadCalibration']
                    prior = interference.get((item['id'],)) if block['type'] == 'Exercise' else None
                    if prior is not None and 'precedingOverlap' in prior:
                        row['priorOverlapMuscles'] = sorted(prior['precedingOverlap'])
                ordered_members.append(row)
            if ordered_members:
                working_order.append(ordered_members)
        facts.append({'session': day.get('name', context['draft']['workouts'][index]['name']),
            'exerciseOccurrences': len(members),
            'straightSetExercises': sum(block['type'] == 'Exercise' and block.get('id') in by_id for block in blocks),
            'supersetGroups': sum(block['type'] == 'Superset' and any(item.get('id') in by_id
                for item in block.get('exercises', [])) for block in blocks),
            'workingOrder': working_order,
            'primaryEquipment': [{'id': identifier, 'name': equipment.get(identifier, {}).get('name', identifier),
                'type': equipment.get(identifier, {}).get('type')} for identifier in equipment_ids]})
    return facts


def review_execution_category(exercise, requirements=None):
    """Use the audited sequence policy, including core and explosive phases."""
    from .programming_guidelines import execution_block_priority
    from .programming_policy import EXECUTION_CATEGORIES

    priority = execution_block_priority([exercise], requirements)
    return 'EXPLOSIVE' if priority == -1 else EXECUTION_CATEGORIES[priority]


def render_review_judgment(concern, judgment, subjects, execution_facts=None, *, basis=None,
                          legacy_working_order=False):
    """Only code renders identities and quantities entering a repair obligation."""
    label, assessment = CONCERNS[concern], JUDGMENTS[judgment]
    if basis != 'established_violation':
        assessment = CONFLICT_JUDGMENTS.get(judgment, assessment)
    rows = [f"{item['name']}: {item['weeklyWorkingSets']} weekly sets; "
        + ', '.join(f"{day['session']} {day['sets']}" for day in item['sessionWorkingSets'])
        for item in subjects[:3]]
    if len(subjects) > 3:
        rows.append('Additional subjects are listed in the structured subject facts.')
    names = ', '.join(item['name'] for item in subjects[:3])
    message = label + ' — ' + names + '. ' + assessment
    # Free-form rationale remains reviewer evidence; it cannot supply authoritative factual prose.
    if execution_facts:
        rows_execution = [f"{day['session']}: {day['exerciseOccurrences']} exercise occurrences, "
            f"{day['straightSetExercises']} straight-set exercises, {day['supersetGroups']} superset groups; "
            + 'primary equipment: ' + (', '.join(item['name'] + ' (' + (item['type'] or 'unknown type') + ')'
                for item in day['primaryEquipment']) or 'none declared') for day in execution_facts]
        message += ' Code-owned whole-session execution: ' + '; '.join(rows_execution) + '.'
        message += (' Code-owned working order: ' if legacy_working_order else ' Working order. ')
        message += ('; ' if legacy_working_order else '. ').join(
            day['session'] + (': ' if legacy_working_order else ' follows ') + ' > '.join(
            ' + '.join(item['name'] + ' (' + item['executionCategory'] + ')' for item in block)
            for block in day['workingOrder']) for day in execution_facts) + '.'
    return message, message + ' Code-owned exposure: ' + '; '.join(rows)


def material_recovery_tradeoff(finding):
    return (finding.get('basis') == 'material_uncertainty'
            and finding.get('reviewConcern') == 'fatigue_recovery'
            and finding.get('reviewJudgment') in ('concentration_tradeoff', 'overlap_tradeoff'))


def validate_review_judgments(review):
    """Apply the same disposition semantics to live, cached and planner-consumed reviews."""
    groups = {index: group for group in review.get('assessment', {}).get('groups', [])
        for index in group.get('findingIndexes', [])}
    for index, finding in enumerate(review.get('findings', [])):
        disposition = groups.get(index, {}).get('disposition')
        judgment = finding.get('reviewJudgment')
        if judgment in ADVISORY_JUDGMENTS and disposition != 'advisory':
            raise ValueError('Timing and recovery uncertainty are advisory; a blocker needs a distinct demonstrated conflict.')
        if (judgment in CONFLICT_JUDGMENTS and disposition in ('repair', 'unresolved_capability')
                and finding.get('basis') != 'established_violation'):
            raise ValueError('A conflict judgment can block only an established violation of an approved requirement.')
        if judgment and disposition and ((judgment in WITHDRAWAL_JUDGMENTS)
                != (disposition == 'withdrawn_review_error')):
            raise ValueError('Withdrawal judgments cannot authorize candidate repairs or approval.')
        if (disposition == 'repair' and judgment in QUALITATIVE_JUDGMENTS
                and not groups[index].get('repairObjectives')):
            raise ValueError('A qualitative repair needs an executable outcome or human adjudication.')


def advisory_evidence(finding, context):
    """Compile factual advisory prose from emitted blocks and audited muscle credits."""
    judgment = finding.get('reviewJudgment')
    if finding.get('action') != 'advisory' or judgment not in (
            'concentration_tradeoff', 'overlap_tradeoff', 'setup_floor_clearance_uncertainty',
            'setup_simultaneous_access_uncertainty'):
        return None
    draft = context['draft']
    definitions = draft.get('libraryDefinitions', {})
    by_id = {e['id']: {**definitions.get(e['libraryDefinitionId'], {}), **e} for e in draft['exercises']}
    selected = {draft['exercises'][int(ref.split('_')[-1])]['id'] for ref in finding['subjectExerciseRefs']}
    audit = context.get('audit', {})
    targets = context.get('requirements', {}).get('auditTargets', {}).get('weeklyEffectiveSets', {})
    muscles = {m for day in audit.get('workouts', []) for c in day.get('contributions', [])
               if c.get('exerciseId') in selected for m, credit in c.get('credits', {}).items()
               if credit.get('direct') and m in targets}
    facts = [JUDGMENTS[judgment]]
    if judgment == 'setup_floor_clearance_uncertainty' and '/layoutReview' in finding.get('evidencePaths', []):
        facts = ['These straight sets allow repositioning between exercises. '
                 'Room clearance and changeover time remain unverified.']
    if judgment in ('concentration_tradeoff', 'overlap_tradeoff'):
        for muscle in sorted(muscles):
            distribution = [day.get('volume', {}).get(muscle, {}).get('direct') for day in audit['workouts']]
            if distribution and None not in distribution:
                facts.append(f"{muscle.capitalize()} direct sets in session order are "
                             + ', '.join(map(str, distribution)) + '.')
    for day in context['finalArtifact']['workouts']:
        previous = None
        for block in day.get('components', []):
            if block.get('type') not in ('Exercise', 'Superset'):
                continue
            grouped = block['type'] == 'Superset'
            members = block['exercises'] if grouped else [block]
            names = [by_id[m['id']].get('name', m['id']) for m in members if m.get('id') in by_id]
            if not names:
                continue
            label = ' + '.join(names)
            if any(m.get('id') in selected for m in members):
                position = 'opens the session' if previous is None else 'follows ' + previous
                facts.append(f"In {day['name']}, {label} {position}.")
            previous = label
    if judgment.startswith('setup_'):
        for day in finding['executionFacts']:
            gear = [e['name'] for e in day['primaryEquipment']]
            if gear:
                facts.append(f"{day['session']} uses " + ', '.join(gear) + '.')
    return ' '.join(facts)


def ground_advisories(review, context):
    """Keep verbatim reviewer observations separate from actionable facts and repair decisions."""
    comments = []
    for index, finding in enumerate(review['findings']):
        rationale = advisory_evidence(finding, context)
        if rationale is not None:
            comments.append(dict(findingIndex=index, text=finding['qualitativeRationale']))
            finding['qualitativeRationale'] = rationale
    if comments:
        review['unverifiedReviewerComments'] = comments


def validate_review_subjects(review, context):
    """Recheck cached/exported finding premises against the current reviewed artifact."""
    validate_review_judgments(review)
    if any(unresolved_straight_transitions(context, review.get('findings', []))):
        raise ValueError('Missing clearance review for an unconfirmed shared accessory transition.')
    if not review.get('findings'):
        return
    catalog = review_subject_catalog(context)
    for finding in review.get('findings', []):
        refs, subjects = compile_review_subjects(finding.get('subjectRefs'), catalog, context)
        if (finding.get('reviewJudgment') == 'setup_simultaneous_access_uncertainty'
                and not superset_access_applies(context, refs)):
            raise ValueError('Simultaneous access uncertainty requires a subject in an emitted superset.')
        if (finding.get('reviewJudgment') == 'setup_floor_clearance_uncertainty'
                and confirmed_straight_clearance(context, refs)):
            raise ValueError('Confirmed straight-set clearance cannot be reopened as a missing floor fact.')
        if finding.get('reviewJudgment') in ACCESS_JUDGMENTS and confirmed_superset_access(context, refs,
                simultaneous_only=finding['reviewJudgment'] == 'setup_simultaneous_access_uncertainty'):
            raise ValueError('Confirmed simultaneous access cannot be reopened as a missing setup fact.')
        workouts = sorted({ref for subject in finding['subjectRefs'] for ref in catalog[subject]['workoutRefs']})
        if (finding.get('subjectExerciseRefs') != refs or finding.get('subjectFacts') != subjects
                or finding.get('subjectWorkoutRefs') != workouts
                or finding.get('reviewConcern') not in CONCERNS or finding.get('reviewJudgment') not in JUDGMENTS):
            raise ValueError('Review subject facts do not match the current artifact.')
        rationale = finding.get('qualitativeRationale')
        if not isinstance(rationale, str) or not rationale.strip():
            raise ValueError('A live or cached review finding must preserve its reviewer rationale.')
        execution_facts = compile_review_execution_facts(refs, context)
        if finding.get('executionFacts') != execution_facts:
            raise ValueError('Review execution facts do not match the current artifact.')
        if review.get('version', 0) >= 78:
            expected = advisory_evidence(finding, context)
            if expected is not None and rationale != expected:
                raise ValueError('Review rationale does not match the audited volume, order and equipment.')
        message, reason = render_review_judgment(
            finding['reviewConcern'], finding['reviewJudgment'], subjects, execution_facts,
            basis=finding.get('basis'))
        rendered = [(message, reason)]
        rendered.append(render_review_judgment(finding['reviewConcern'], finding['reviewJudgment'],
            subjects, execution_facts, basis=finding.get('basis'), legacy_working_order=True))
        if finding.get('action') == 'advisory' and finding['reviewJudgment'] in CONFLICT_JUDGMENTS:
            # Keep retained receipts readable; preview rendering always uses the current neutral wording.
            rendered.append(render_review_judgment(finding['reviewConcern'], finding['reviewJudgment'],
                subjects, execution_facts, basis='established_violation', legacy_working_order=True))
        if not any(finding.get('message') == message and finding.get('repair', '').endswith(reason)
                for message, reason in rendered):
            raise ValueError('Review factual premises must be rendered from code-owned subjects.')
