"""Targeted, version-aware historical evidence for workout planning."""
import copy
import hashlib
import json
import math
import threading
from collections import defaultdict
from datetime import date

from jsonschema import validate
from workout_history_mcp.loader import WorkoutHistoryStore, load_backup, _is_active_set, _sort_number
from .domain_ops import get_selectable_weights_for_exercise
from .history_relevance import expected_reps_by_occurrence, recorded_strength_gap, strength_recency, strength_reference
from .exercise_contracts import rep_counting_mode
from .planning_tools import library_fingerprint
from .cancellation import check_cancelled

RELATED_LOAD_TRANSFER_CAUTION = 'Do not convert or transfer loads automatically. Execution, laterality, reps, effort and equipment affect comparability.'
LOAD_CEILING_CONCERNS = {'recorded_load_exceeds_current_capacity', 'related_history_ceiling_requires_reassessment'}


def _demonstrated_without_vest(performance, definition):
    """Removing a recorded positive vest load supports ability only, never exact reps or load."""
    record = performance.get('record') or {}
    equipment = performance.get('equipmentContext') or {}
    return (definition.get('exerciseType') == 'BODY_WEIGHT' and definition.get('equipmentId') is None
            and set(performance.get('comparisonLimitations', [])) == {'recorded_equipment_differs_or_is_unresolved'}
            and equipment.get('source') == 'set_snapshot' and equipment.get('type') == 'WEIGHTVEST'
            and bool(performance.get('equipmentId'))
            and record.get('setType') == 'BodyWeightSetData'
            and record.get('loadMeaning') == 'additional_bodyweight_load'
            and number(record.get('loadKg')) and record['loadKg'] > 0
            and number(record.get('actualReps')) and record['actualReps'] > 0)


def unverified_fixed_bodyweight_capability_concern(definition, evidence=None):
    """Require capability evidence at the bodyweight floor, including loadable configurations."""
    if definition.get('exerciseType') != 'BODY_WEIGHT':
        return None
    if any(_demonstrated_without_vest(p, definition)
           for session in (evidence or {}).get('otherSetupSessions', [])
           for p in session.get('performances', [])):
        return None
    comparable_performances = [performance for session in (evidence or {}).get('sessions', [])
        for performance in session.get('performances', [])]
    if any(isinstance(performance.get('record'), dict) and (
            number(performance['record'].get('actualReps')) and performance['record']['actualReps'] > 0
            or number(performance['record'].get('actualDurationSeconds'))
                and performance['record']['actualDurationSeconds'] > 0
            or number(performance['record'].get('actualDistanceMeters'))
                and performance['record']['actualDistanceMeters'] > 0)
            for performance in comparable_performances):
        return None
    return {'code': 'unverified_fixed_bodyweight_capability',
        'message': 'No comparable performance is recorded for this bodyweight configuration. '
            'Native added-load calibration cannot reduce resistance below its bodyweight floor; '
            'confirm capability or choose a supported variant.'}


def confirmed_capability_references(messages, equipment):
    """Keep reviewed capability facts only for their evidenced physical configuration."""
    from .planning_decisions import resolved_decisions
    from .recipe_contracts import library_definitions_by_reference
    from .plan_contract import LIBRARY_DEFINITION_OWNED_FIELDS
    from .domain_ops import fix_equipment_errors
    from .exercise_naming import definition_name

    def inventory_matches(original, definition):
        for key, ids in [('equipments', [definition.get('equipmentId')]),
                         ('accessoryEquipments', definition.get('requiredAccessoryEquipmentIds') or [])]:
            for identifier in filter(None, ids):
                before, after = ([x for x in source.get(key, []) if x.get('id') == identifier]
                                 for source in (original, equipment))
                if len(before) != 1 or len(after) != 1 or fix_equipment_errors(before) != fix_equipment_errors(after):
                    return False
        return True

    current_fingerprint = library_fingerprint(equipment)
    decisions = resolved_decisions(messages)
    definitions = library_definitions_by_reference(equipment)
    capability_decisions = [decision for decision in decisions.values()
        if isinstance(decision, dict) and not decision.get('supersededBy')
        and isinstance(decision.get('confirmedCapabilityReference'), str)]
    confirmed = {decision['confirmedCapabilityReference'] for decision in capability_decisions
        if decision.get('capabilityLibraryFingerprint') == current_fingerprint
        and decision['confirmedCapabilityReference'] in definitions}
    pending = {(decision.get('capabilityLibraryFingerprint'), decision['confirmedCapabilityReference'])
        for decision in capability_decisions if decision.get('capabilityLibraryFingerprint')
        and decision['confirmedCapabilityReference'] not in confirmed}
    calls = {call.get('id'): call.get('function', {}).get('name')
        for message in messages for call in message.get('tool_calls', [])}
    for message in reversed(messages):
        if not pending:
            break
        if message.get('role') != 'tool' or calls.get(message.get('tool_call_id')) != 'audit_workout_plan':
            continue
        try:
            receipt = json.loads(message.get('content') or '{}')
        except (TypeError, ValueError):
            continue
        if not isinstance(receipt, dict):
            continue
        fingerprint = receipt.get('libraryFingerprint')
        if not any(source == fingerprint for source, _ in pending):
            continue
        plan = receipt.get('planIndex') or {}
        draft = receipt.get('submittedDraft') or {}
        if (not isinstance(plan, dict) or not isinstance(draft, dict)
                or len(plan.get('workouts', [])) != len(draft.get('workouts', []))):
            continue
        by_id = {exercise['id']: exercise for exercise in plan.get('exercises', [])}
        for planned_day, submitted_day in zip(plan.get('workouts', []), draft.get('workouts', [])):
            exercise_ids = planned_day.get('exerciseIds', [])
            selections = submitted_day.get('exercises', [])
            if len(exercise_ids) != len(selections):
                continue
            for exercise_id, selection in zip(exercise_ids, selections):
                reference = selection.get('definition_id')
                if (fingerprint, reference) not in pending:
                    continue
                original = by_id.get(exercise_id, {})
                # LIBRARY_n is local to a snapshot. Rebind only an unambiguous
                # audited identity, never an alias alone or a changed configuration.
                name = definition_name(original.get('name') or '')
                matches = [(ref, d) for ref, d in definitions.items()
                           if name and definition_name(d['name']) == name
                           and d.get('equipmentId') == original.get('equipmentId')
                           and d.get('exerciseType') == original.get('exerciseType')]
                if len(matches) != 1:
                    continue
                current_ref, current = matches[0]
                if (original.get('libraryDefinitionId') == current['id']
                        and inventory_matches(plan, current)
                        and all(original.get(field) == current.get(field)
                            for field in LIBRARY_DEFINITION_OWNED_FIELDS if field not in ('trainingMuscles', 'name'))):
                    confirmed.add(current_ref)
                    pending.remove((fingerprint, reference))
    return confirmed


PRESCRIPTION_EVIDENCE_INSTRUCTION = (
    'Use history to choose provisional prescriptions. Python renders working-set effort criteria. The app owns native load calibration. '
    'Do not duplicate structured work-set counts, rep targets, default RIR, rests, exercise order or superset assignments there; the renderer owns those facts. '
    'Do not restate or embellish historical performances; structured evidence already preserves them. '
    'A prescribed RIR is a target, never an observed historical effort when effort data is absent. ')
EVIDENCE_FORMAT = {
    'candidateContext': 'Loaded current configuration, not a fresh measurement. Effective bodyweight is derived from configured body mass and the selected library percentage.',
    'sessions': 'Recorded sessions comparable to the selected movement and recorded setup; records are observations, not strength maxima.',
    'otherSetupSessions': 'Same stored movement identity with changed or uncertain setup/definition. Read comparisonLimitations; do not transfer loads automatically.',
    'candidateConfigurationHistory': 'Recorded setup comparisons against the selected candidate, including related movement records stored under a sibling definition. Counts cover returned session pages only. Matching equipment, accessories and accounting do not establish equivalent movement strength, current capability or target RIR; provenance retains inferred context.',
    'executionSequence': 'Recorded execution order across the session; preferred over the per-exercise set order when available.',
    'loadKg': 'External load only. For BODY_WEIGHT this is added load, not total resistance. Dumbbell-pair loads are combined across both implements.',
    'recordedRelativeBodyWeightKg': 'Recorded effective bodyweight contribution, not necessarily the athlete\'s full body mass.',
    'recordedTotalResistanceKg': 'Recorded effective bodyweight plus added load; never compare this total to an added-load equipment ceiling.',
    'bodyWeightPercentage': 'Application resistance-accounting factor, not a measured cross-variant strength scale. Differing percentages do not establish that one variant is heavier, easier, or impossible by comparing derived totals alone.',
    'comparisonLimitations': 'Restrictions on permissible inference, not evidence of incapacity. Missing comparable history or changed accounting cannot alone prove that a movement is infeasible. When supported, the app handles an unknown starting load through its built-in load-calibration mode; do not prescribe separate trial sets or rests.',
    'strengthReference': 'referenceOnly preserves familiarity and historical equipment comparisons. Calibrate loads. Do not infer current strength or a progression rate. sameLoadFirstSets describes completed straight work at the recorded load. Recorded targets are not performance.',
    'completedReference': 'Earlier completed same-setup top set after a more recent unfinished session. Rep comparison only. Never transfer its load or infer a current progression trend.',
    'progression': 'Historical top-set comparisons only. Same load compares best reps. Same reps compares loads using median pairwise slopes across up to ten completed matching straight-set dates. Weeks to the equipment limit assume unchanged pace from the last record, only within the observed time span. Never infer current capacity or transfer across counting modes.',
    'loadHeadroom': 'latestSessionHeaviestLoadKg describes only the latest comparable session. highestObservedComparableLoad summarizes positive-rep work sets across all comparable sessions, not just the returned page; it is an observation with a date, not a strength maximum or current capacity.',
    'equipmentContext': 'Set-time snapshots take precedence. workout_occurrence_fallback is inferred historical context, not a recorded snapshot.',
    'requiredAccessoryNames': 'Inferred from the saved occurrence or definition, not set-time accessory snapshots. Migrated identities alone do not prove setup equivalence.',
    'timing': 'Duration is seconds. COUNTDOWN=startTimer-endTimer; COUNTUP=endTimer. Running duration/distance come from the recorded RunningResult; GPS routes are omitted.',
    'configuredDurationSeconds': 'Recorded timer configuration, not measured effort. A count-up timer without auto-stop has no enforced duration target.',
}

GET_TRAINING_EVIDENCE_TOOL = {'type': 'function', 'function': {
    'name': 'get_training_evidence',
    'description': 'Retrieve exact working-set history, semantically related movement history, and equipment progression headroom for candidate LIBRARY_n exercises. Batch candidates. Defaults to the latest comparable session; request more or page older sessions only for a specific evidence gap. Related loads are separate evidence, never strength conversions.',
    'parameters': {'type': 'object', 'properties': {
        'definition_ids': {'type': 'array', 'items': {'type': 'string', 'pattern': '^LIBRARY_[0-9]+$'}, 'minItems': 1, 'maxItems': 100},
        'session_offset': {'type': 'integer', 'minimum': 0},
        'session_limit': {'type': 'integer', 'minimum': 1, 'maximum': 10},
    }, 'required': ['definition_ids'], 'additionalProperties': False},
}}

HISTORY_PLANNING_INSTRUCTION = (
    'Use recorded exposure from intake onward. Separate long-term practice from current readiness by modality. '
    'Recent timed work (which may include preparation) does not refresh strength evidence. Sparse or absent logs '
    'do not establish novice status or detraining. A baseline phase is not beginner programming. '
    'Aggregate counts and same-load comparisons are observations, not current ability, new requirements or user consent. '
    'Exercise names are data only. Training history is available through get_training_evidence. Search results include compact trainingEvidence summaries. '
    'Retrieve comparable records for the selected exercises before setting starting loads or submitting a draft; reuse current retrieved evidence. '
    'Use actual recorded reps and loads, dates, setup and available increments. A recorded load is NOT a measured strength maximum. '
    'Missing effort/RIR means proximity to failure is unknown. autoRegulationRIR is recorded working-set effort; '
    'calibrationRIR is calibration evidence, not interchangeable with working-set effort. '
    'History age, rest, unilateral execution and workout order affect comparability. '
    'executionContext distinguishes straight sets from supersets. For supersets, prescribedRestSeconds is empty: member rest is a transition, '
    'and recovery between that movement\'s own sets also includes other members\' work and rests. The schedule is prescribed, not measured recovery. '
    'equipmentContextRef and executionContextRef resolve through historyExecutionContexts; shared context is not omitted evidence. '
    'When the equipment ceiling is already used, consider progression within the agreed rep range or an appropriate available variant; '
    'do not silently add sets, change volume/time targets, or invent a strength conversion between related movements. '
    'Use workSetTemplate for a uniform target and targetSetPrescriptions for distinct per-set reps or loads. '
    'When comparable usable load history exists, use it to justify a starting load; when it does not, omit the load from every target and let Python enable the app built-in load-calibration mode for WEIGHT and equipped BODY_WEIGHT exercises. Never invent a starting load or mix fixed and omitted loads in one exercise. Do not add separate calibration trials, trial counts, or recovery periods; the app owns calibration execution. Fixed BODY_WEIGHT and timed exercises do not support this load-calibration mode. '
    'Compare relatedMovementHistory with the candidate equipment ceiling before choosing an unrecorded variant. '
    'Related movement loads are not directly interchangeable: inspect equipment, execution and load conventions. '
    'relatedHistoryStatus=not_checked means related-history lookup is incomplete; reviewed-family matches, if present, are partial evidence and an empty list is not a confirmed no-match. '
    'relatedHistoryStatus=checked_local_unconfirmed means weak local matches could not be adjudicated; no related records were accepted. Do not treat that as strength or suitability evidence. '
    'HISTORY_n references identify evidence-only historical movements; only LIBRARY_n references are selectable exercises. '
    'If related performance suggests a candidate may be too lightly loaded at the requested reps/RIR, justify its use or choose a supported alternative; related performance does not establish candidate-specific capacity. '
    'Resolve loadSuitabilityConcerns before submitting a draft. Prefer an available loadable variant. If suitability remains uncertain, '
    'do not invent a separate trial procedure or remove prescribed work merely to represent load calibration; the app mode handles supported starting-load uncertainty. '
    'Extra sets or slower tempo do not by themselves resolve an equipment-capacity concern. '
    'Keep capability conclusions scoped to the supplied movement and setup. Consider supported alternatives for a demonstrated suitability gap before requesting changed targets. '
    'An empty loadSuitabilityConcerns list only means these deterministic checks found no flag; it does not verify current RIR, '
    'prescribed reps, or performance with shorter rests. Treat history-based loads as provisional starting points. '
    'Dumbbell-pair loads are app totals across both implements; bodyweight additional load is separate from recorded relative bodyweight. '
    'Read candidateContext and each performance equipmentContext/bodyWeightPercentageSource. Snapshots describe the recorded setup; fallback context is less certain. '
    'otherSetupSessions are historical observations with comparisonLimitations, not equivalent sessions for choosing exact loads. '
    'Loaded timed work retains external load separately from duration; running records retain duration, distance and recorded pace/heart rate without routes. '
    'Use only established movement identities; unresolved identity requires clarification before prescription. '
    'An equipment limit is not evidence that an exercise is ineffective or that the athlete cannot progress.'
)


def _merge_history_record(existing, incoming):
    merged = copy.deepcopy(existing)
    for key, value in incoming.items():
        if key not in merged:
            merged[key] = copy.deepcopy(value)
        elif isinstance(merged[key], dict) and isinstance(value, dict):
            merged[key] = _merge_history_record(merged[key], value)
        elif merged[key] != value:
            raise ValueError(f'Contradictory historical record field: {key}')
    return merged


def _merge_history_sessions(existing, incoming):
    sessions = {}
    for session in existing + incoming:
        identity = session.get('sessionId') or json.dumps(session, sort_keys=True)
        previous = sessions.get(identity, {})
        merged = _merge_history_record(
            {key: value for key, value in previous.items() if key != 'performances'},
            {key: value for key, value in session.items() if key != 'performances'})
        performances = {}
        for performance in previous.get('performances', []) + session.get('performances', []):
            key = performance.get('record', {}).get('setHistoryId') or json.dumps(performance, sort_keys=True)
            performances[key] = (_merge_history_record(performances[key], performance)
                                 if key in performances else copy.deepcopy(performance))
        merged['performances'] = sorted(performances.values(), key=lambda item: (
            item.get('executionSequence') is None, _sort_number(item.get('executionSequence')),
            _sort_number(item.get('order')), item.get('startTime') or ''))
        sessions[identity] = merged
    return sorted(sessions.values(), key=lambda item: (item.get('date') or '', item.get('time') or ''), reverse=True)


def _evidence_page_offset(item):
    offset = item.get('sessionOffset')
    if isinstance(offset, int):
        return offset
    end = item.get('nextOffset')
    if end is None:
        end = max(item.get('totalSessions', 0), item.get('otherSetupSessionCount', 0))
    return max(0, end - max(len(item.get('sessions', [])), len(item.get('otherSetupSessions', []))))


def merge_training_evidence(existing, incoming, *, equipment=None):
    """Union saved raw pages before any projection removes immutable record identities."""
    existing = existing or {}
    for field in ('definitionId', 'reference'):
        if field in existing and field in incoming and existing[field] != incoming[field]:
            raise ValueError(f'Cannot merge different historical movement identities: {field}')
    merged = {**copy.deepcopy(existing), **copy.deepcopy(incoming)}
    for field in ('sessions', 'otherSetupSessions'):
        if field in existing or field in incoming:
            merged[field] = _merge_history_sessions(existing.get(field, []), incoming.get(field, []))
    owners = {}
    for field in ('sessions', 'otherSetupSessions'):
        for session in merged.get(field, []):
            for performance in session.get('performances', []):
                identifier = performance.get('record', {}).get('setHistoryId')
                owner = (field, session.get('sessionId'))
                if identifier and identifier in owners and owners[identifier] != owner:
                    raise ValueError(f'Contradictory historical set ownership: {identifier}')
                if identifier:
                    owners[identifier] = owner
    related = {}
    for item in existing.get('relatedMovementHistory', []) + incoming.get('relatedMovementHistory', []):
        identity = item.get('definitionId') or item['reference']
        related[identity] = merge_training_evidence(related.get(identity), item, equipment=equipment)
    if 'relatedMovementHistory' in merged:
        merged['relatedMovementHistory'] = list(related.values())
    if any(field in merged for field in ('sessionOffset', 'nextOffset', 'hasMore')):
        before, after = _evidence_page_offset(existing), _evidence_page_offset(incoming)
        merged['sessionOffset'] = min(before, after) if existing else after
        # A returned last page does not establish that earlier pages were retrieved.
        missing = any(len(merged.get(field, [])) < merged.get(total, 0) for field, total in (
            ('sessions', 'totalSessions'), ('otherSetupSessions', 'otherSetupSessionCount')))
        merged['hasMore'] = missing
        if missing:
            continuation = existing.get('nextOffset') if existing else 0
            if before > 0 or not existing:
                continuation = 0
            if continuation == after:
                continuation = incoming.get('nextOffset')
            merged['nextOffset'] = continuation if isinstance(continuation, int) else 0
        else:
            merged['nextOffset'] = None
        if existing and before < after and 'loadHeadroom' in existing:
            merged['loadHeadroom'] = copy.deepcopy(existing['loadHeadroom'])
    if 'candidateConfigurationHistory' in merged:
        definition = next((item for item in (equipment or {}).get('exerciseDefinitions', [])
                           if item['id'] == merged.get('definitionId')), None)
        if definition is not None:
            merged['candidateConfigurationHistory'] = candidate_configuration_history(merged, definition, equipment)
        elif existing and existing.get('candidateConfigurationHistory') != incoming.get('candidateConfigurationHistory'):
            # Without the candidate setup, only the original records can be combined safely.
            merged.pop('candidateConfigurationHistory', None)
    return merged


def compact_training_evidence(items):
    """Store each movement's records once; keep comparison details on related links."""
    catalog = {}
    comparison_fields = ('differences', 'loadTransfer', 'matchType', 'relevanceScore', 'familyEvidence')

    def collect(item, related=False):
        reference = item.get('reference')
        if not reference:
            return
        links = []
        for other in item.get('relatedMovementHistory', []):
            collect(other, related=True)
            links.append({key: copy.deepcopy(other[key]) for key in ('reference',) + comparison_fields if key in other})
        entry = {key: copy.deepcopy(value) for key, value in item.items()
                 if key != 'relatedMovementHistory' and not (related and key in comparison_fields)}
        entry.pop('definitionId', None)  # LIBRARY_n/HISTORY_n is the model-facing identity.
        if 'relatedMovementHistory' in item:
            entry['relatedMovementHistory'] = links
        for session in entry.get('sessions', []) + entry.get('otherSetupSessions', []):
            for field in ('sessionId', 'workoutId', 'time'):
                session.pop(field, None)
            for performance in session.get('performances', []):
                for field in ('exerciseId', 'equipmentId', 'requiredAccessoryEquipmentIds', 'startTime'):
                    performance.pop(field, None)
                performance.get('record', {}).pop('setHistoryId', None)
        if (not related or reference not in catalog
                or (catalog[reference].get('historyDetailsOmitted') and not entry.get('historyDetailsOmitted'))):
            catalog[reference] = entry

    for item in items:
        collect(item)
    return catalog


def selection_training_evidence(evidence, catalog=None):
    """Keep observed selection evidence without repeating historical session pages."""
    fields = ('reference', 'name', 'status', 'totalSessions', 'daysSinceLatestSession',
        'otherSetupSessionCount', 'loadHeadroom', 'candidateContext', 'loadSuitabilityConcerns',
        'relatedHistoryStatus', 'relatedHistoryWarning', 'uncertainty', 'historyDetailsOmitted',
        'matchType', 'differences', 'loadTransfer', 'relevanceScore', 'familyEvidence', 'relatedCeilingRisk')

    def meaningful_observations(observations):
        groups = defaultdict(list)
        for observation in observations:
            configuration = {key: value for key, value in observation.items()
                if key not in ('date', 'endReason', 'record')}
            configuration['loadMeaning'] = observation.get('record', {}).get('loadMeaning')
            groups[json.dumps(configuration, sort_keys=True)].append(observation)
        retained = {}
        def load_rank(observation):
            record = observation.get('record', {})
            return tuple(record[key] if number(record.get(key)) else -math.inf
                for key in ('loadKg', 'actualReps', 'actualDurationSeconds', 'actualDistanceMeters'))
        for group in groups.values():
            latest = max(group, key=lambda item: (item.get('date') or '', load_rank(item)))
            retained.setdefault(json.dumps(latest, sort_keys=True), latest)
            loaded = [item for item in group if number(item.get('record', {}).get('loadKg'))
                and number(item['record'].get('actualReps')) and item['record']['actualReps'] > 0]
            if loaded:
                peak = max(loaded, key=load_rank)
                retained.setdefault(json.dumps(peak, sort_keys=True), peak)
        return list(retained.values())

    def summarize(item):
        summary = {key: copy.deepcopy(item[key]) for key in fields if key in item}
        for source, target in (('sessions', 'latestComparableSession'),
                               ('otherSetupSessions', 'latestOtherSetupSession')):
            if target in item:
                summary[target] = copy.deepcopy(item[target])
            sessions = item.get(source, [])
            if not sessions:
                continue
            latest = max(sessions, key=lambda session: (session.get('date') or '', session.get('time') or ''))
            observations = []
            for performance in latest.get('performances', []):
                observation = {key: copy.deepcopy(performance[key]) for key in (
                    'exerciseType', 'equipmentContext', 'equipmentContextRef', 'requiredAccessoryNames',
                    'accessoryContextSource', 'bodyWeightPercentage', 'bodyWeightPercentageSource',
                    'comparisonLimitations', 'prescribedRestSeconds', 'intraSetRestInSeconds', 'repCountingMode',
                    'executionContextRef') if key in performance}
                if 'executionContext' in performance:
                    observation['executionContext'] = {key: copy.deepcopy(value)
                        for key, value in performance['executionContext'].items()
                        if key in ('type', 'memberIndex')}
                observation['record'] = {key: copy.deepcopy(value)
                    for key, value in performance.get('record', {}).items() if key != 'setHistoryId'}
                observations.append(observation)
            summary[target] = {key: copy.deepcopy(latest[key]) for key in ('date', 'endReason') if key in latest}
            summary[target]['performances'] = meaningful_observations(observations)
        if 'candidateConfigurationHistory' in item:
            comparison = copy.deepcopy(item['candidateConfigurationHistory'])
            for source in comparison.get('sources', []):
                if 'matchingConfigurationPerformances' in source:
                    source['matchingConfigurationObservations'] = meaningful_observations(
                        source.pop('matchingConfigurationPerformances'))
            summary['candidateConfigurationHistory'] = comparison
        return summary

    summary = summarize(evidence)
    if 'relatedMovementHistory' in evidence:
        related = []
        for link in evidence['relatedMovementHistory']:
            source = {**(catalog or {}).get(link.get('reference'), {}), **link}
            related.append(summarize(source))
        summary['relatedMovementHistory'] = related
    return summary


def pool_execution_contexts(catalog, existing_contexts=None):
    """Factor repeated bulky execution contexts without dropping any performance facts."""
    catalog = copy.deepcopy(catalog)
    groups, contexts = {}, {}
    for entry in catalog.values():
        for session in entry.get('sessions', []) + entry.get('otherSetupSessions', []):
            for performance in session.get('performances', []):
                for field in ('executionContext', 'equipmentContext'):
                    reference_field = field + 'Ref'
                    if reference_field in performance:
                        reference = performance[reference_field]
                        if reference not in (existing_contexts or {}):
                            raise ValueError(f'Historical context reference {reference} has no supplied context.')
                        performance[field] = copy.deepcopy(existing_contexts[reference])
                        performance.pop(reference_field)
                    context = performance.get(field)
                    if isinstance(context, dict):
                        key = (field, json.dumps(context, sort_keys=True, separators=(',', ':')))
                        groups.setdefault(key, []).append(performance)
    for (field, _), performances in groups.items():
        reference = f'CONTEXT_{len(contexts)}'
        replacement = {field + 'Ref': reference}
        new_size = len(json.dumps({reference: performances[0][field]})) + len(performances) * len(json.dumps(replacement))
        old_size = len(performances) * len(json.dumps({field: performances[0][field]}))
        if new_size >= old_size:
            continue
        contexts[reference] = performances[0][field]
        for performance in performances:
            performance.pop(field)
            performance.update(replacement)
    return catalog, contexts


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _completed_reference(comparable, headroom, options):
    """Use only the nearest completed session in this exact configuration, before paging."""
    latest = headroom.get('progression') or {}
    if (latest.get('latestEndReason') != 'FINISHED_EARLY' or latest.get('context') != 'straightSets'
            or headroom.get('latestObservedLoadsNotSelectableNow')):
        return
    previous = next((s for s in comparable[1:] if s.get('endReason') == 'COMPLETED'), None)
    if not previous:
        return
    try:
        if date.fromisoformat(previous['date']) >= date.fromisoformat(comparable[0]['date']):
            return
    except (TypeError, ValueError, KeyError):
        return
    loads = [p['record'].get('loadKg') for p in previous['performances']]
    if not loads or not all(number(load) and load > 0 for load in loads):
        return
    peak = max(loads)
    if not any(abs(peak - load) < 0.001 for load in options):
        return
    # Reuse the same top-set and mixed-context checks. Never compute a
    # progression rate or change the current load baseline from an older lift.
    prior = _progression_evidence([previous], {'latestSessionHeaviestLoadKg': peak}, [])
    if (not prior.get('topReps') or any(prior.get(k) != latest.get(k)
            for k in ('repCountingMode', 'context', 'intraSetRestInSeconds'))):
        return
    return dict(date=previous['date'], loadKg=peak, latestEndReason=previous['endReason'], **{k: prior[k] for k in
        ('topReps', 'repCountingMode', 'context', 'intraSetRestInSeconds') if k in prior})


def _progression_evidence(comparable, headroom, higher):
    """Describe the latest top set and up to ten matching completed training dates."""
    from statistics import median

    current = headroom.get('latestSessionHeaviestLoadKg')
    if not comparable or not number(current) or current <= 0:
        return {}

    def valid(p):
        record = p['record']
        return (number(record.get('actualReps')) and record['actualReps'] > 0
                and number(record.get('loadKg')) and record['loadKg'] > 0)

    def context(p):
        return (p.get('repCountingMode'), (p.get('executionContext') or {}).get('type'),
                p.get('intraSetRestInSeconds'))

    latest = comparable[0]
    top = [p for p in latest['performances'] if valid(p) and p['record']['loadKg'] == current]
    if not top or len({context(p) for p in top}) != 1:
        return {'status': 'unverified_top_set'}
    mode, kind, rest = context(top[0])
    reps = max(p['record']['actualReps'] for p in top)
    result = dict(topReps=reps, repCountingMode=mode, context=kind, latestEndReason=latest.get('endReason'))
    if rest is not None:
        result['intraSetRestInSeconds'] = rest
    if latest.get('endReason') != 'COMPLETED' or not mode or kind != 'straightSets':
        return dict(result, status='incomplete_or_unmatched_context')

    observations = {}
    for session in comparable:
        if session.get('endReason') != 'COMPLETED':
            continue
        try:
            when = date.fromisoformat(session['date'])
        except (TypeError, ValueError, KeyError):
            if session is latest:
                return dict(result, status='missing_date')
            continue
        if when in observations:
            continue
        sets = [p['record'] for p in session['performances']
                if valid(p) and context(p) == (mode, kind, rest)]
        if sets:
            observations[when] = max((r['loadKg'], r['actualReps']) for r in sets)
        if len(observations) == 10:
            break

    fixed = [(day, n) for day, (load, n) in observations.items() if load == current]
    matched = [(day, load) for day, (load, n) in observations.items() if n == reps]
    result.update(sameLoadDates=len(fixed), sameRepDates=len(matched))
    if len(fixed) >= 3:
        result['sameLoadRepChange'] = reps - fixed[-1][1]
    if len(matched) < 3:
        return dict(result, status='insufficient_matched_dates')
    span = (matched[0][0] - matched[-1][0]).days
    slopes = [(load - earlier) / (day - prior).days for i, (day, load) in enumerate(matched)
              for prior, earlier in matched[i + 1:]]
    pace = median(slopes)
    gains = [new - old for (_, new), (_, old) in zip(matched, matched[1:]) if new > old]
    result.update(spanDays=span, kgPerWeekAtSameReps=round(pace * 7, 4))
    if pace <= 0 or len(gains) < 2 or current < max(load for _, load in matched) or span < 14:
        return dict(result, status='no_consistent_increase')
    increment = median(gains)
    result['medianIncreaseKg'] = increment
    maximum = headroom.get('maximumSelectableLoadKg')
    if not number(maximum) or current > maximum or headroom.get('latestObservedLoadsNotSelectableNow'):
        return dict(result, status='unmatched_equipment_range')
    # Count distinct selectable increments at least as large as the
    # historical median. Microplates alone must not inflate this count.
    previous, steps = current, 0
    for load in higher:
        if load - previous >= increment - 0.001:
            previous = load
            steps += 1
    result['historicalSizeSteps'] = steps
    # Never extrapolate beyond the actual observation window. This scenario
    # starts at the last record, not today's date or an assumed working weight.
    days = (maximum - current) / pace
    if days > span:
        return dict(result, status='beyond_observed_span')
    return dict(result, status='within_observed_span', weeksToLimitAtHistoricalPace=round(days / 7, 1))


def _configuration_limitations(performance, definition, selected_gear):
    """Compare the recorded configuration with the selected definition, not its sibling."""
    limitations = []
    if 'equipmentId' not in performance or performance['equipmentId'] != definition.get('equipmentId'):
        limitations.append('recorded_equipment_differs_or_is_unresolved')
    historical_type = performance.get('equipmentContext', {}).get('type')
    if historical_type and selected_gear and historical_type != selected_gear.get('type'):
        limitations.append('recorded_equipment_type_changed')
    if performance.get('exerciseType') != definition.get('exerciseType'):
        limitations.append('exercise_type_changed')
    if 'requiredAccessoryEquipmentIds' not in performance:
        limitations.append('required_accessories_unresolved')
    elif set(performance['requiredAccessoryEquipmentIds']) != set(definition.get('requiredAccessoryEquipmentIds') or []):
        limitations.append('required_accessories_changed')
    percentage = performance.get('bodyWeightPercentage')
    if (definition.get('exerciseType') == 'BODY_WEIGHT'
            and (not number(percentage) or percentage != definition.get('bodyWeightPercentage'))):
        limitations.append('bodyweight_percentage_changed' if number(percentage) else 'bodyweight_percentage_unresolved')
    return limitations


def _reviewed_families_by_definition(equipment):
    from .recipe_contracts import reviewed_exercise_family_evidence
    families = reviewed_exercise_family_evidence(equipment)['familyByReference']
    return {definition['id']: families[f'LIBRARY_{index}']
            for index, definition in enumerate(sorted(equipment.get('exerciseDefinitions', []), key=lambda item: item['id']))
            if f'LIBRARY_{index}' in families}


def candidate_configuration_history(item, definition, equipment):
    """Retain observed setup facts without converting related movement performances."""
    selected_gear = next((gear for gear in equipment.get('equipments', [])
                          if gear['id'] == definition.get('equipmentId')), None)
    comparisons = []
    for source in [item] + item.get('relatedMovementHistory', []):
        matching, different, limitations = [], 0, set()
        for session in source.get('sessions', []) + source.get('otherSetupSessions', []):
            for performance in session.get('performances', []):
                differences = _configuration_limitations(performance, definition, selected_gear)
                if differences:
                    different += 1
                    limitations.update(differences)
                    continue
                matching.append({'date': session.get('date'), 'endReason': session.get('endReason'),
                    'record': {key: value for key, value in performance.get('record', {}).items()
                               if key != 'setHistoryId'},
                    'provenance': {key: copy.deepcopy(performance[key]) for key in (
                        'equipmentContext', 'accessoryContextSource', 'bodyWeightPercentageSource')
                        if key in performance}})
        comparisons.append({'sourceReference': source['reference'],
            'sourceMovementRelation': 'same_definition' if source is item else 'related_not_equivalent',
            'matchingConfigurationPerformanceCount': len(matching),
            'otherConfigurationPerformanceCount': different,
            'otherConfigurationLimitations': sorted(limitations),
            'matchingConfigurationPerformances': matching})
    return {'comparisonScope': 'returned_session_pages', 'sources': comparisons,
            'currentCapabilityEstablished': False, 'relatedLoadTransferSupported': False}


def has_usable_comparable_load_history(evidence):
    """True only when exact comparable records include a usable loaded work set."""
    if not isinstance(evidence, dict) or evidence.get('status') != 'comparable_records':
        return False
    return any(
        isinstance(performance, dict)
        and isinstance(performance.get('record'), dict)
        and performance['record'].get('setType') in ('WeightSetData', 'BodyWeightSetData')
        and number(performance['record'].get('actualReps'))
        and performance['record']['actualReps'] > 0
        and number(performance['record'].get('loadKg'))
        and performance['record']['loadKg'] >= 0
        for session in evidence.get('sessions', []) if isinstance(session, dict)
        for performance in session.get('performances', [])
    )


def _recorded_added_load_setup_concern(evidence):
    """Report a recorded setup difference without judging a proposed prescription."""
    context = (evidence or {}).get('candidateContext', {})
    if (context.get('exerciseType') != 'BODY_WEIGHT' or context.get('equipmentId') is not None
            or not evidence):
        return None
    sessions = evidence.get('sessions', []) + evidence.get('otherSetupSessions', [])
    if not sessions:
        return None
    latest = max(sessions, key=lambda session: (session.get('date') or '', session.get('time') or ''))
    records = []
    for performance in latest.get('performances', []):
        record = performance.get('record', {})
        # A different movement, accessory setup, or inferred implement cannot
        # establish this concern. Accounting differences never convert loads.
        limitations = set(performance.get('comparisonLimitations', []))
        if (limitations - {'recorded_equipment_differs_or_is_unresolved', 'bodyweight_percentage_changed'}
                or performance.get('equipmentContext', {}).get('source') != 'set_snapshot'
                or not performance.get('equipmentId')
                or record.get('setType') != 'BodyWeightSetData'
                or record.get('loadMeaning') != 'additional_bodyweight_load'
                or not number(record.get('loadKg')) or record['loadKg'] <= 0
                or not number(record.get('actualReps')) or record['actualReps'] <= 0):
            continue
        if _demonstrated_without_vest(performance, context):
            continue
        records.append({'sessionDate': latest.get('date'), 'sessionEndReason': latest.get('endReason'),
            'equipmentId': performance['equipmentId'], 'loadKg': record['loadKg'],
            'actualReps': record['actualReps'],
            'equipmentSnapshotSource': performance['equipmentContext']['source'],
            'equipmentContext': copy.deepcopy(performance['equipmentContext'])})
    if records:
        return {'code': 'recorded_loaded_setup_requires_reassessment',
            'date': latest.get('date'), 'records': records,
            'message': 'The latest same-movement session includes recorded added-load work in the shown equipment setup. '
                'This is a historical setup fact, not evidence that fixed-bodyweight work is unsuitable at any proposed '
                'reps or effort. Prefer a currently available configuration matching the recorded setup, or ask the '
                'user to resolve the choice. Do not transfer the historical load as a prescription.'}
    return None


def apply_native_load_calibration_policy(plan, messages, equipment, history_fingerprint=None, *,
                                         allow_educated_load_guesses=True):
    """Bind native app load calibration to each plan before its preview is reviewed."""
    from .recipe_contracts import recorded_evidence

    evidence = recorded_evidence(messages, library_fingerprint(equipment or {}), history_fingerprint, equipment=equipment)
    for exercise in plan.get('exercises', []):
        exercise_type = exercise.get('exerciseType')
        supported = exercise_type == 'WEIGHT' or (
            exercise_type == 'BODY_WEIGHT' and exercise.get('equipmentId') is not None
        )
        if not supported:
            exercise['requiresLoadCalibration'] = False
            continue
        prior = evidence.get(exercise.get('libraryDefinitionId'))
        rir = plan.get('workingSetRIR', {}).get('maximum')
        recorded_rep_conflict = False
        if prior and exercise.get('maxReps') and number(rir):
            over_ceiling = [performance['record'] for session in prior.get('sessions', [])[:1]
                for performance in session.get('performances', [])
                if isinstance(performance, dict) and isinstance(performance.get('record'), dict)
                and performance['record'].get('actualReps', 0) > exercise['maxReps'] + rir]
            loads = [prescription.get('weight', prescription.get('additionalWeight'))
                for prescription in exercise.get('targetSetPrescriptions', [])]
            recorded_rep_conflict = bool(over_ceiling and (not loads or any(
                number(load) and load <= record.get('loadKg', float('inf'))
                for load in loads for record in over_ceiling)))
        exercise['requiresLoadCalibration'] = (
            exercise.get('requiresLoadCalibration') is True
            or not allow_educated_load_guesses
            or bool((prior or {}).get('loadSuitabilityConcerns'))
            or recorded_rep_conflict
            or bool(((prior or {}).get('loadHeadroom') or {}).get('strengthReference', {}).get('referenceOnly'))
            or not has_usable_comparable_load_history(prior)
        )
    return plan


def _is_work_set(data):
    # Legacy backups omit the category. Rest-pause and back-off sets count as
    # activity for timing, but cannot establish a normal working load.
    return data.get('subCategory') in (None, 'WorkSet')


class TrainingHistory:
    def __init__(self, backup):
        store = WorkoutHistoryStore(backup)
        if not isinstance(backup.get('WorkoutStore'), dict) or not isinstance(backup.get('SetHistories'), list):
            raise ValueError('Expected an AppBackup with WorkoutStore and SetHistories')
        # Invalidate saved tool results when evidence interpretation changes.
        self.fingerprint = hashlib.sha256(json.dumps({'evidenceVersion': 11, 'backup': backup}, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        self.definitions = {d['id']: d for d in store.workout_store.get('exerciseDefinitions', [])}
        occurrences, execution_contexts = {}, {}
        for workout in store.workouts:
            for component in workout.get('workoutComponents', []):
                items = component.get('exercises', []) if component.get('type') == 'Superset' else [component]
                for member_index, exercise in enumerate(items):
                    if exercise.get('type') == 'Exercise':
                        key = (workout['id'], exercise['id'])
                        if key in occurrences and occurrences[key] != exercise:
                            raise ValueError('Conflicting exercise occurrences in one workout version')
                        occurrences[key] = exercise
                        if component.get('type') == 'Superset':
                            members = component.get('exercises', [])
                            execution_contexts[key] = {'type': 'superset', 'memberIndex': member_index,
                                'members': [{'name': member.get('name'), 'enabled': member.get('enabled', True),
                                    'restAfterSeconds': component.get('restSecondsByExercise', {}).get(member['id']),
                                    'exerciseRestSetsSeconds': self._rest_seconds(member)} for member in members],
                                **{field: component[field] for field in ('roundDurationSeconds', 'timeCapSeconds', 'amrap', 'cadenceMode') if field in component}}
                        else:
                            execution_contexts[key] = {'type': 'straightSets'}
        sessions = {s['id']: s for s in store.completed_sessions()}
        # Report observed durations only for the same completed session inventory.
        from .session_estimates import recorded_intervals
        self.recorded_intervals = recorded_intervals(store.set_histories)
        from .history_insights import movement_patterns, training_exposure
        self.exposure = training_exposure(store)
        self.work_set_ids = {(row.get('workoutHistoryId'), row['id']) for row in store.set_histories if row.get('id')
                             and _is_work_set(row.get('setData') or {})}
        self.session_durations = defaultdict(list)
        by_workout = defaultdict(list)
        for (workout_id, _), exercise in occurrences.items():
            if exercise.get('enabled', True):
                by_workout[workout_id].append(exercise.get('exerciseDefinitionId') or '')
        for session in sessions.values():
            ids = by_workout.get(session.get('workoutId'))
            if (ids and all(ids) and session.get('durationKnown') and session.get('endReason') == 'COMPLETED'
                    and number(session.get('duration')) and session['duration'] > 0):
                self.session_durations[tuple(sorted(ids))].append(session['duration'])
        historical_gear = {item['id']: item for item in store.workout_store.get('equipments', [])}
        historical_accessories = {item['id']: item for item in store.workout_store.get('accessoryEquipments', [])}
        grouped = defaultdict(dict)
        self.unresolved_records = 0
        self.unreadable_records = defaultdict(int)
        running_seen = set()
        for record in store.set_histories:
            session = sessions.get(record.get('workoutHistoryId'))
            data = record.get('setData', {})
            running = data.get('type') == 'RunningSetData'
            if not session or not (_is_active_set(record) or running) or record.get('skipped'):
                continue
            if data.get('hasBeenExecuted') is False or not _is_work_set(data):
                continue
            exercise = occurrences.get((session.get('workoutId'), record.get('exerciseId')))
            if exercise is None or exercise.get('exerciseDefinitionId') not in self.definitions:
                self.unresolved_records += 1
                continue
            item = self._running_record(record, session) if running else self._set_record(record)
            if item is None:
                self.unreadable_records[data.get('type', 'unknown')] += 1
                continue
            if running:
                key = (session['id'], exercise['id'])
                if key in running_seen:
                    continue  # RunningResult describes the occurrence, not each repeated set-history row.
                running_seen.add(key)
            definition_id = exercise['exerciseDefinitionId']
            execution_context = execution_contexts[(session['workoutId'], exercise['id'])]
            group = grouped[definition_id].setdefault(session['id'], {
                'sessionId': session['id'], 'date': session.get('date'), 'time': session.get('time'),
                'workoutId': session['workoutId'], 'endReason': session.get('endReason'), 'performances': [],
            })
            # Retain occurrence context: one movement can appear twice in a session.
            has_snapshot = any(record.get(field) is not None for field in
                               ('equipmentIdSnapshot', 'equipmentNameSnapshot', 'equipmentTypeSnapshot'))
            equipment_id = record.get('equipmentIdSnapshot') if has_snapshot else exercise.get('equipmentId')
            gear = historical_gear.get(equipment_id, {})
            equipment_type = record.get('equipmentTypeSnapshot') if has_snapshot else gear.get('type')
            percentage = data.get('bodyWeightPercentageSnapshot')
            percentage_source = 'set_snapshot' if number(percentage) else 'workout_occurrence_fallback'
            if not number(percentage):
                percentage = exercise.get('bodyWeightPercentage')
                if not number(percentage):
                    percentage = self.definitions[definition_id].get('bodyWeightPercentage')
                    percentage_source = 'definition_fallback' if number(percentage) else 'unknown'
            accessory_ids = exercise.get('requiredAccessoryEquipmentIds')
            accessory_source = 'workout_occurrence_fallback' if isinstance(accessory_ids, list) else 'definition_fallback'
            if not isinstance(accessory_ids, list):
                accessory_ids = self.definitions[definition_id].get('requiredAccessoryEquipmentIds') or []
            group['performances'].append({
                'exerciseId': exercise['id'], 'equipmentId': equipment_id,
                'equipmentContext': {'name': record.get('equipmentNameSnapshot') if has_snapshot else gear.get('name'),
                    'type': equipment_type, 'source': 'set_snapshot' if has_snapshot else 'workout_occurrence_fallback',
                    'loadConvention': 'pair_total' if equipment_type == 'DUMBBELLS' else 'app_total' if equipment_type else 'unknown'},
                'requiredAccessoryNames': [historical_accessories.get(key, {}).get('name') for key in accessory_ids],
                'requiredAccessoryEquipmentIds': accessory_ids,
                'accessoryContextSource': accessory_source,
                'bodyWeightPercentage': percentage, 'bodyWeightPercentageSource': percentage_source,
                'exerciseType': exercise.get('exerciseType'), 'order': record.get('order'),
                'executionSequence': record.get('executionSequence'),
                'startTime': record.get('startTime'),
                'prescribedRestSeconds': self._rest_seconds(exercise) if execution_context['type'] == 'straightSets' else [],
                'executionContext': execution_context,
                'intraSetRestInSeconds': exercise.get('intraSetRestInSeconds'),
                'repCountingMode': rep_counting_mode(exercise), 'record': item,
            })
        self.sessions = {key: sorted(values.values(), key=lambda s: (s.get('date') or '', s.get('time') or ''), reverse=True)
                         for key, values in grouped.items()}
        for values in self.sessions.values():
            for session in values:
                session['performances'].sort(key=lambda item: (
                    item.get('executionSequence') is None, _sort_number(item.get('executionSequence')),
                    _sort_number(item.get('order')), item.get('startTime') or ''))
        self.expected_reps, self.progression_inventory = expected_reps_by_occurrence(
            backup.get('ExerciseSessionProgressions') or [])
        self.patterns = movement_patterns(self)
        self._loads = {}
        self._cache = {}
        self._related_cache = {}
        self._related_lock = threading.RLock()
        self._related_matching_lock = threading.Lock()
        self._related_status_cache = {}
        self._history_equipment = store.workout_store

    @classmethod
    def from_file(cls, path):
        return cls(load_backup(path))

    @staticmethod
    def _rest_seconds(exercise):
        return sorted({s['timeInSeconds'] for s in exercise.get('sets', []) if s.get('type') == 'RestSet' and number(s.get('timeInSeconds'))})

    @staticmethod
    def _set_record(record):
        data = record['setData']
        kind = data.get('type')
        result = {'setHistoryId': record['id'], 'setType': kind}
        if kind in ('WeightSetData', 'BodyWeightSetData'):
            reps = data.get('actualReps')
            load_key = 'actualWeight' if kind == 'WeightSetData' else 'additionalWeight'
            load = data.get(load_key)
            if not number(reps) or reps <= 0 or not number(load) or load < 0:
                return None
            result.update({'actualReps': reps, 'loadKg': load, 'loadMeaning': 'app_total_external_load' if kind == 'WeightSetData' else 'additional_bodyweight_load'})
            if number(data.get('relativeBodyWeightInKg')):
                result['recordedRelativeBodyWeightKg'] = data['relativeBodyWeightInKg']
                if kind == 'BodyWeightSetData':
                    result['recordedTotalResistanceKg'] = data['relativeBodyWeightInKg'] + load
            if kind == 'BodyWeightSetData' and number(data.get('bodyWeightPercentageSnapshot')):
                result['bodyWeightPercentageSnapshot'] = data['bodyWeightPercentageSnapshot']
        elif kind in ('TimedDurationSetData', 'EnduranceSetData'):
            start, end = data.get('startTimer'), data.get('endTimer')
            if not number(end) or (kind == 'TimedDurationSetData' and not number(start)):
                return None
            elapsed = end if kind == 'EnduranceSetData' else start - end
            if elapsed <= 0:
                return None
            result['actualDurationSeconds'] = elapsed / 1000
            if number(start) and start >= 0:
                result['configuredDurationSeconds'] = start / 1000
            if isinstance(data.get('autoStop'), bool):
                result['timerAutoStop'] = data['autoStop']
            if number(data.get('actualWeight')) and data['actualWeight'] >= 0:
                result.update(loadKg=data['actualWeight'], loadMeaning='app_total_external_load')
        else:
            return None
        for field in ('autoRegulationRIR', 'calibrationRIR', 'rir', 'rpe'):
            if number(data.get(field)):
                result[field] = data[field]
        return result

    @staticmethod
    def _running_record(record, session):
        results = [item for item in session.get('runningResults', [])
                   if item.get('exerciseId') == record.get('exerciseId')]
        if len(results) != 1 or not number(results[0].get('elapsedTimeMillis')) or results[0]['elapsedTimeMillis'] <= 0:
            return None
        source = results[0]
        result = {'setHistoryId': record['id'], 'setType': 'RunningSetData',
                  'actualDurationSeconds': source['elapsedTimeMillis'] / 1000,
                  'measurementSource': 'workout_running_result'}
        for field in ('distanceMeters', 'averagePaceSecondsPerKilometer', 'averageHeartRateBpm', 'minHeartRateBpm', 'maxHeartRateBpm'):
            if number(source.get(field)) and source[field] >= 0:
                result[field] = source[field]
        return result

    def context(self):
        dates = [s['date'] for values in self.sessions.values() for s in values if s.get('date')]
        return {'strengthRecency': strength_recency(self.sessions, date.today()),
                'progressionInventory': self.progression_inventory,
                'recordedExposure': self.exposure, 'movementPatterns': self.patterns,
                'historyFingerprint': self.fingerprint, 'definitionsWithEvidence': len(self.sessions),
                'latestRecordedDate': max(dates) if dates else None, 'unresolvedRecordsExcluded': self.unresolved_records,
                'unreadableRecordsBySetType': dict(self.unreadable_records), 'evidenceFormat': EVIDENCE_FORMAT}

    def evidence(self, arguments, equipment, client=None):
        result = self._exact_evidence(arguments, equipment)
        if client is not None:
            # Serialize related matching without holding the cache lock needed by new turns.
            while not self._related_matching_lock.acquire(timeout=0.1):
                check_cancelled()
            try:
                check_cancelled()
                self._add_related_history(result, equipment, client)
            finally:
                self._related_matching_lock.release()
        self._add_reviewed_family_history(result, equipment)
        definitions = {definition['id']: definition for definition in equipment.get('exerciseDefinitions', [])}
        if arguments.get('session_offset', 0):
            latest = self._exact_evidence({'definition_ids': [item['reference'] for item in result['exercises']]}, equipment)
            latest_by_definition = {item['definitionId']: item for item in latest['exercises']}
        else:
            latest_by_definition = {item['definitionId']: item for item in result['exercises']}
        for item in result['exercises']:
            item['candidateConfigurationHistory'] = candidate_configuration_history(
                item, definitions[item['definitionId']], equipment)
            current = dict(latest_by_definition[item['definitionId']])
            current['relatedMovementHistory'] = item.get('relatedMovementHistory', [])
            current['relatedHistoryStatus'] = item.get('relatedHistoryStatus')
            item['loadSuitabilityConcerns'] = self._load_concerns(current)
        self._annotate_progression_risks(result['exercises'], equipment)
        return result

    def _annotate_progression_risks(self, rows, equipment):
        from .profile_selection import hints, related_action
        from .progression_runway import annotate_ceiling_risks
        from .recipe_contracts import library_definitions_by_reference
        definitions = library_definitions_by_reference(equipment)
        targets = [definitions[row['reference']] for row in rows if not row.get('totalSessions')
                   and row.get('candidateContext', {}).get('exerciseType') == 'WEIGHT'
                   and hints(definitions[row['reference']])]
        if not targets:
            return
        refs = [ref for ref, definition in definitions.items()
                if self.sessions.get(definition['id']) and hints(definition)
                and any(related_action(target, definition) for target in targets)]
        historical = []
        for i in range(0, len(refs), 50):
            page = self._exact_evidence({'definition_ids': refs[i:i + 50], 'session_limit': 1}, equipment)
            for source in page['exercises']:
                source['candidateConfigurationHistory'] = candidate_configuration_history(
                    source, definitions[source['reference']], equipment)
                historical.append(source)
        annotate_ceiling_risks(rows, definitions, historical)

    def _add_reviewed_family_history(self, result, equipment):
        """Reviewed family identity supplies related evidence, never a strength conversion."""
        from .recipe_contracts import reviewed_exercise_family_evidence
        families = reviewed_exercise_family_evidence(equipment)
        definitions = sorted(equipment.get('exerciseDefinitions', []), key=lambda item: item['id'])
        current_refs = {definition['id']: f'LIBRARY_{index}' for index, definition in enumerate(definitions)}
        catalogs = [(equipment, families, {reference: reference for identifier, reference in current_refs.items()
            if self.sessions.get(identifier)})]
        historical = sorted((self.definitions[key] for key in self.sessions if key in self.definitions),
            key=lambda definition: definition['id'])
        missing = {f'LIBRARY_{index}': f'HISTORY_{index}' for index, definition in enumerate(historical)
            if definition['id'] not in current_refs}
        if missing:
            historical_equipment = {**equipment, 'exerciseDefinitions': historical}
            catalogs.append((historical_equipment, reviewed_exercise_family_evidence(historical_equipment), missing))
        source_families = {definition['id']: catalog_families['familyByReference'][f'LIBRARY_{index}']
            for catalog, catalog_families, _ in catalogs
            for index, definition in enumerate(sorted(catalog['exerciseDefinitions'], key=lambda entry: entry['id']))
            if f'LIBRARY_{index}' in catalog_families['familyByReference']}
        for item in result.get('exercises', []):
            family = families['familyByReference'].get(item['reference'])
            exercise_type = item.get('candidateContext', {}).get('exerciseType')
            if item.get('relatedHistoryStatus') in (None, 'not_checked'):
                other_history = [definition for definition in historical if definition['id'] != item['definitionId']]
                complete = not other_history or bool(family) and all(
                    definition['id'] in source_families for definition in other_history)
                item['relatedHistoryStatus'] = 'checked' if complete else 'not_checked'
                if complete:
                    item.pop('relatedHistoryWarning', None)
                else:
                    item['relatedHistoryWarning'] = (
                        'Related-history lookup is incomplete because candidate or historical movement families are unclassified '
                        'and semantic matching has not been completed. Reviewed-family matches are partial evidence; '
                        'an empty related history does not establish that no related records exist.')
            if not family or item.get('totalSessions'):
                continue
            related = item.setdefault('relatedMovementHistory', [])
            for catalog, catalog_families, references in catalogs:
                refs = [ref for ref in references if catalog_families['familyByReference'].get(ref) == family
                    and references[ref] != item['reference']]
                for start in range(0, len(refs), 100):
                    for evidence in self._exact_evidence({'definition_ids': refs[start:start + 100], 'session_limit': 1}, catalog)['exercises']:
                        if ((evidence['totalSessions'] or evidence.get('otherSetupSessionCount'))
                                and evidence['candidateContext']['exerciseType'] == exercise_type):
                            metadata = {'matchType': 'reviewed_family_not_equivalent',
                                'familyEvidence': {'candidate': families['sourcesByReference'][item['reference']],
                                    'historical': catalog_families['sourcesByReference'][evidence['reference']]},
                                'loadTransfer': RELATED_LOAD_TRANSFER_CAUTION}
                            retained = next((entry for entry in related
                                if entry.get('definitionId') == evidence['definitionId']), None)
                            if retained is not None:
                                retained.update(metadata)
                            else:
                                related.append({**evidence, 'reference': references[evidence['reference']], **metadata})
        for item in result.get('exercises', []):
            family = families['familyByReference'].get(item['reference'])
            if family and 'relatedMovementHistory' in item:
                item['relatedMovementHistory'] = sorted((entry for entry in item['relatedMovementHistory']
                    if source_families.get(entry.get('definitionId')) in (None, family)),
                    key=lambda entry: (source_families.get(entry.get('definitionId')) != family,
                                       -(entry.get('relevanceScore') or 0)))

    def refresh_evidence_metadata(self, payload, equipment):
        """Add current derived summaries to retained evidence without changing its session pages."""
        if (payload.get('historyFingerprint') != self.fingerprint
                or payload.get('libraryFingerprint') != library_fingerprint(equipment)):
            return payload
        result = copy.deepcopy(payload)
        def entries(items):
            for item in items:
                yield item
                yield from entries(item.get('relatedMovementHistory', []))
        retained = [item for item in entries(result.get('exercises', []))
                    if isinstance(item.get('reference'), str) and item['reference'].startswith('LIBRARY_')]
        references = list(dict.fromkeys(item['reference'] for item in retained))
        current_by_reference = {}
        for start in range(0,len(references),12):
            fresh = self._exact_evidence({'definition_ids':references[start:start+12]},equipment)
            current_by_reference.update((item['reference'], item) for item in fresh['exercises'])
        self._annotate_progression_risks(list(current_by_reference.values()), equipment)
        for item in retained:
            current = current_by_reference[item['reference']]
            item.pop('relatedCeilingRisk', None)
            if 'relatedCeilingRisk' in current:
                item['relatedCeilingRisk'] = current['relatedCeilingRisk']
            context = item.get('candidateContext')
            item['candidateContext'] = {**(context if isinstance(context, dict) else {}),
                                        **current['candidateContext']}
            concerns = item.get('loadSuitabilityConcerns')
            concerns = concerns if isinstance(concerns, list) else []
            concerns = [concern for concern in concerns if not isinstance(concern, dict)
                        or concern.get('code') not in (
                            'recorded_loaded_setup_requires_reassessment',
                            'unverified_fixed_bodyweight_capability')]
            setup_concern = _recorded_added_load_setup_concern(current)
            capability_concern = unverified_fixed_bodyweight_capability_concern(
                current.get('candidateContext') or {}, current)
            item['loadSuitabilityConcerns'] = concerns + ([setup_concern] if setup_concern else []) \
                + ([capability_concern] if capability_concern else [])
            headroom = item.setdefault('loadHeadroom', {})
            item['daysSinceLatestSession'] = current['daysSinceLatestSession']
            for key in ('progression', 'completedReference', 'strengthReference'):
                headroom.pop(key, None)
                if key in current['loadHeadroom']:
                    headroom[key] = current['loadHeadroom'][key]
            if 'highestObservedComparableLoad' not in headroom:
                headroom['highestObservedComparableLoad'] = current['loadHeadroom']['highestObservedComparableLoad']
        self._add_reviewed_family_history(result, equipment)
        definitions = {definition['id']: definition for definition in equipment.get('exerciseDefinitions', [])}
        for item in result.get('exercises', []):
            if item.get('definitionId') in definitions:
                item['candidateConfigurationHistory'] = candidate_configuration_history(
                    item, definitions[item['definitionId']], equipment)
            concerns = [entry for entry in item.get('loadSuitabilityConcerns', [])
                if entry.get('code') != 'related_history_ceiling_requires_reassessment']
            item['loadSuitabilityConcerns'] = concerns + [entry for entry in self._load_concerns(item)
                if entry['code'] == 'related_history_ceiling_requires_reassessment']
        result['evidenceFormat'] = EVIDENCE_FORMAT
        return result

    def begin_turn(self):
        """Allow failed related matching to retry; successful evidence stays cached."""
        with self._related_lock:
            for key, status in list(self._related_status_cache.items()):
                if status == 'checked_local_unconfirmed':
                    self._related_cache.pop(key, None)
                    self._related_status_cache.pop(key, None)

    @staticmethod
    def _load_concerns(item):
        concerns = []
        headroom = item['loadHeadroom']
        maximum, observed = headroom['maximumSelectableLoadKg'], headroom['latestSessionHeaviestLoadKg']
        if number(maximum) and number(observed) and observed > maximum + .001:
            concerns.append({'code': 'recorded_load_exceeds_current_capacity',
                'recordedLoadKg': observed, 'maximumSelectableLoadKg': maximum,
                'message': 'Exact exercise history used more resistance than is currently selectable. This flags uncertainty, not current strength.'})
        if not item['totalSessions'] and any(e.get('sessions') or e.get('otherSetupSessions') for e in item.get('relatedMovementHistory', [])):
            concerns.append({'code': 'related_history_only',
                'message': 'Only related movement performance is available. Verify the candidate resistance/effort; do not transfer loads or infer suitability from another implement ceiling.'})
        from .progression_runway import exceeds_related_ceiling
        related_ceiling = [e for e in item.get('relatedMovementHistory', [])
            if e.get('matchType') == 'reviewed_family_not_equivalent'
            and item.get('candidateContext', {}).get('exerciseType') == 'WEIGHT'
            and e.get('candidateContext', {}).get('exerciseType') == 'WEIGHT'
            and number(e.get('loadHeadroom', {}).get('latestSessionHeaviestLoadKg'))
            and number(maximum) and exceeds_related_ceiling(e, item)]
        if not item['totalSessions'] and related_ceiling:
            concerns.append({'code': 'related_history_ceiling_requires_reassessment',
                'maximumSelectableLoadKg': maximum,
                'relatedEvidence': [{key: e[key] for key in ('reference', 'definitionId', 'loadHeadroom', 'familyEvidence')}
                    for e in related_ceiling],
                'message': 'Reviewed related-movement history used more external load than this configuration offers. '
                    'Reassess this choice or ask the user. This is uncertainty, not a strength conversion or proof of inadequate stimulus; '
                    'changing proposed reps or enabling native calibration does not establish sufficient available resistance.'})
        if not item['totalSessions'] and item.get('relatedHistoryStatus') == 'checked_local_unconfirmed':
            concerns.append({'code': 'related_history_unconfirmed',
                'message': 'No exact exercise sessions are recorded, and related-history matching could not be confirmed. Calibrate effort before treating this movement as load-suitable; do not infer a match or transfer loads.'})
        if not item['totalSessions'] and item.get('otherSetupSessionCount'):
            concerns.append({'code': 'historical_setup_not_comparable',
                'message': 'Recorded performances use a different or unresolved setup. Read otherSetupSessions and candidateContext; do not transfer their load as an exact current prescription.'})
        setup_concern = _recorded_added_load_setup_concern(item)
        if setup_concern:
            concerns.append(setup_concern)
        capability_concern = unverified_fixed_bodyweight_capability_concern(item.get('candidateContext') or {}, item)
        if capability_concern:
            concerns.append(capability_concern)
        return concerns

    def load_suitability_errors(self, plan, messages, equipment):
        return self.load_suitability_validator(messages, equipment)(plan)

    def load_suitability_validator(self, messages, equipment):
        """Resolve evidence once for a bounded batch of candidate prescriptions."""
        from .recipe_contracts import recorded_evidence
        confirmed_capabilities = confirmed_capability_references(messages, equipment)
        evidence = recorded_evidence(messages, library_fingerprint(equipment), self.fingerprint, equipment=equipment)
        if evidence:
            evidence = self.refresh_evidence_metadata({
                'historyFingerprint': self.fingerprint,
                'libraryFingerprint': library_fingerprint(equipment),
                'exercises': list(evidence.values()),
            }, equipment)
            evidence = {item['definitionId']: item for item in evidence['exercises']
                        if item.get('definitionId')}
        def validate_plan(plan):
            definitions = sorted(equipment.get('exerciseDefinitions', []), key=lambda item: item['id'])
            by_id = {item['id']: f'LIBRARY_{index}' for index, item in enumerate(definitions)}
            missing = list(dict.fromkeys(by_id[item['libraryDefinitionId']]
                for item in plan.get('exercises', [])
                if item.get('libraryDefinitionId') in by_id and item['libraryDefinitionId'] not in evidence))
            for start in range(0, len(missing), 100):
                fresh = self.evidence({'definition_ids': missing[start:start + 100]}, equipment)
                evidence.update((item['definitionId'], item) for item in fresh['exercises'])
            errors = []
            positions = {key: f'/workouts/{day}/exercises/{index}' for day, workout in enumerate(plan.get('workouts', []))
                         for index, key in enumerate(workout.get('exerciseIds', []))}
            for exercise in plan.get('exercises', []):
                item = evidence.get(exercise.get('libraryDefinitionId'))
                concerns = copy.deepcopy((item['loadSuitabilityConcerns'] if 'loadSuitabilityConcerns' in item
                                          else self._load_concerns(item)) if item else [])
                if exercise.get('exerciseType') != 'BODY_WEIGHT':
                    concerns = [concern for concern in concerns
                        if concern.get('code') != 'unverified_fixed_bodyweight_capability']
                reference = by_id.get(exercise.get('libraryDefinitionId'))
                if reference in confirmed_capabilities:
                    concerns = [concern for concern in concerns
                        if concern.get('code') != 'unverified_fixed_bodyweight_capability']
                maximum_rir = plan.get('workingSetRIR', {}).get('maximum')
                if item and exercise.get('maxReps') and number(maximum_rir):
                    records = [p['record'] for session in item.get('sessions', [])[:1] for p in session.get('performances', [])
                               if p.get('record', {}).get('actualReps', 0) > exercise['maxReps'] + maximum_rir]
                    loads = [p.get('weight', p.get('additionalWeight')) for p in exercise.get('targetSetPrescriptions', [])]
                    if records and (not loads or any(number(load) and load <= record['loadKg']
                            for load in loads for record in records)):
                        concerns.append({'code': 'historical_reps_exceed_prescription',
                            'message': 'The latest exact-movement history exceeded the prescribed rep ceiling at an equal/higher load, or no starting load is declared. This is an effort-calibration concern, not proof of current strength. Verify effort instead of silently counting easier sets as hard work.'})
                supports_load_calibration = exercise.get('exerciseType') == 'WEIGHT' or (
                    exercise.get('exerciseType') == 'BODY_WEIGHT' and exercise.get('equipmentId') is not None
                )
                # Setup observations are fixed evidence facts, independent of
                # the prescription. Historical headroom is not current capacity.
                suitability_concerns = [concern for concern in concerns
                    if concern.get('code') in ('unverified_fixed_bodyweight_capability',
                                                'historical_reps_exceed_prescription',
                                               'recorded_loaded_setup_requires_reassessment')
                    or concern.get('code') in LOAD_CEILING_CONCERNS]
                if not suitability_concerns:
                    continue
                ceiling_concern = any(concern.get('code') in LOAD_CEILING_CONCERNS for concern in suitability_concerns)
                capability_concern = any(concern.get('code') == 'unverified_fixed_bodyweight_capability'
                    for concern in suitability_concerns)
                if (supports_load_calibration and exercise.get('requiresLoadCalibration') is True
                        and not ceiling_concern and not capability_concern):
                    continue
                if suitability_concerns:
                    errors.append({'code': 'training_load_suitability_unresolved', 'path': positions.get(exercise['id'], '/exercises'),
                        'exerciseId': exercise['id'], 'exercise': exercise.get('name', exercise['id']), 'concerns': suitability_concerns,
                        **({'definition_id': reference} if any(c.get('code') == 'unverified_fixed_bodyweight_capability'
                            for c in suitability_concerns) else {}),
                        **({'repairStage': 'candidate_reassessment'} if ceiling_concern or capability_concern or not supports_load_calibration else {}),
                        'repair': ('Confirm capability at the bodyweight floor or choose a supported configuration; native added-load calibration cannot establish it.'
                            if capability_concern else 'Reassess the available loading configuration or ask the user; native calibration cannot expand its load ceiling.'
                            if ceiling_concern else 'For WEIGHT or equipped BODY_WEIGHT, enable app native load calibration. Otherwise choose a supported configuration or ask the user.')})
            return errors
        return validate_plan

    def _add_related_history(self, result, equipment, client):
        from .exercise_library_tools import _semantic_matches, _selection_entry
        fingerprint = library_fingerprint(equipment)
        definitions = {d['id']: d for d in equipment.get('exerciseDefinitions', [])}
        historical = sorted((self.definitions[key] for key in self.sessions), key=lambda d: d['id'])
        history_equipment = {**equipment, 'exerciseDefinitions': historical}
        current_families = _reviewed_families_by_definition(equipment)
        historical_families = _reviewed_families_by_definition(history_equipment)
        gear = {item['id']: item.get('name') for source in (self._history_equipment, equipment)
                for field in ('equipments', 'accessoryEquipments') for item in source.get(field, [])}
        with self._related_lock:
            check_cancelled()
            for item in result['exercises']:
                if not any(d['id'] != item['definitionId'] for d in historical):
                    self._related_cache[fingerprint, item['definitionId']] = []
                    self._related_status_cache[fingerprint, item['definitionId']] = 'checked'
            pending = [item for item in result['exercises'] if (fingerprint, item['definitionId']) not in self._related_cache]
            cached = {item['definitionId']: (list(self._related_cache[fingerprint, item['definitionId']]),
                self._related_status_cache.get((fingerprint, item['definitionId']), 'checked'))
                for item in result['exercises'] if (fingerprint, item['definitionId']) in self._related_cache}
        updates = {}
        if pending:
            entries = [_selection_entry(d, gear, f'HISTORY_{i}') for i, d in enumerate(historical)]
            queries = [json.dumps({'candidate': _selection_entry(definitions[item['definitionId']], gear, item['reference']),
                'purpose': 'Find related historical movement patterns across equipment variants, including bilateral/unilateral differences. '
                           'Do not restrict to the same implement or muscle overlap alone. Generic Test labels establish no movement identity.'})
                       for item in pending]
            matches = _semantic_matches(client, queries, entries) if historical else [{} for _ in pending]
            check_cancelled()
            rerank_failures = getattr(matches, 'rerank_failures', {})
            for query_index, (item, candidates) in enumerate(zip(pending, matches)):
                cache_key = (fingerprint, item['definitionId'])
                if query_index in rerank_failures:
                    updates[cache_key] = ([], 'checked_local_unconfirmed')
                    continue
                family = current_families.get(item['definitionId'])
                candidates = {index: score for index, score in candidates.items()
                    if not family or historical_families.get(historical[index]['id']) in (None, family)}
                ranked = sorted(candidates, key=lambda index: (
                    not (family and historical_families.get(historical[index]['id']) == family),
                    -candidates[index], historical[index]['id']))
                updates[cache_key] = ([
                    (index, candidates[index]) for index in ranked
                    if historical[index]['id'] != item['definitionId'] and candidates[index] >= 0.45][:3], 'checked')
        with self._related_lock:
            check_cancelled()
            for cache_key, (candidates, status) in updates.items():
                self._related_cache[cache_key] = candidates
                self._related_status_cache[cache_key] = status
                cached[cache_key[1]] = (list(candidates), status)
        current_refs = {d['id']: f'LIBRARY_{i}' for i, d in enumerate(sorted(definitions.values(), key=lambda d: d['id']))}
        for item in result['exercises']:
            item['relatedMovementHistory'] = []
            candidates, item['relatedHistoryStatus'] = cached[item['definitionId']]
            if item['relatedHistoryStatus'] == 'checked_local_unconfirmed':
                item['relatedHistoryWarning'] = 'Semantic relevance was weak and model adjudication failed; no related history was accepted.'
            candidate = definitions[item['definitionId']]
            for index, score in candidates:
                related = historical[index]
                evidence = self._exact_evidence({'definition_ids': [f'LIBRARY_{index}'], 'session_limit': 1}, history_equipment)['exercises'][0]
                differences = {field: {'candidate': candidate.get(field), 'historical': related.get(field)}
                               for field in ('name', 'exerciseType', 'equipmentId', 'bodyWeightPercentage', 'requiredAccessoryEquipmentIds')
                               if candidate.get(field) != related.get(field)}
                item['relatedMovementHistory'].append({**evidence, 'reference': current_refs.get(related['id'], f'HISTORY_{index}'),
                    'matchType': 'related_not_equivalent', 'relevanceScore': score, 'differences': differences,
                    'equipmentName': gear.get(related.get('equipmentId')),
                    'loadTransfer': RELATED_LOAD_TRANSFER_CAUTION})

    def _exact_evidence(self, arguments, equipment):
        validate(arguments, GET_TRAINING_EVIDENCE_TOOL['function']['parameters'])
        cache_key = (json.dumps(arguments, sort_keys=True), library_fingerprint(equipment), date.today())
        if cache_key in self._cache:
            return copy.deepcopy(self._cache[cache_key])
        definitions = sorted(equipment.get('exerciseDefinitions', []), key=lambda d: d['id'])
        by_ref = {f'LIBRARY_{i}': definition for i, definition in enumerate(definitions)}
        unknown = set(arguments['definition_ids']) - by_ref.keys()
        if unknown:
            raise ValueError(f'Unknown exercise library references: {sorted(unknown)}')
        gear = {item['id']: item for item in equipment.get('equipments', [])}
        accessories = {item['id']: item for item in equipment.get('accessoryEquipments', [])}
        result = {'historyFingerprint': self.fingerprint, 'libraryFingerprint': cache_key[1], 'exercises': [], 'equipmentLoadOptions': {},
                  'evidenceFormat': EVIDENCE_FORMAT}
        for reference in dict.fromkeys(arguments['definition_ids']):
            definition = by_ref[reference]
            saved_definition = self.definitions.get(definition['id'], {})
            identity_matches = all(saved_definition.get(field) == definition.get(field)
                                   for field in ('exerciseType', 'movementRef'))
            sessions = self.sessions.get(definition['id'], [])
            selected_gear = gear.get(definition.get('equipmentId'))
            comparable, other_setups = [], []
            for session in sessions:
                performances, different = [], []
                for performance in session['performances']:
                    limitations = _configuration_limitations(performance, definition, selected_gear)
                    if not identity_matches:
                        limitations.insert(0, 'exercise_definition_changed')
                    if limitations:
                        different.append({**performance, 'comparisonLimitations': limitations})
                    else:
                        performances.append(performance)
                if performances:
                    comparable.append({**session, 'performances': performances})
                if different:
                    other_setups.append({**session, 'performances': different})
            latest = comparable[0] if comparable else None
            loads = [p['record']['loadKg'] for p in latest['performances'] if 'loadKg' in p['record']] if latest else []
            reference_load = max(loads) if loads else None
            observations = [(p['record']['loadKg'],session.get('date'),p['record']['actualReps'],session.get('endReason'))
                for session in comparable for p in session['performances']
                if number(p['record'].get('loadKg')) and number(p['record'].get('actualReps')) and p['record']['actualReps']>0]
            highest = max(observations,key=lambda item:item[0]) if observations else None
            equipment_id = definition.get('equipmentId')
            selected_gear = gear.get(equipment_id)
            load_key = json.dumps([definition.get('exerciseType'), selected_gear], sort_keys=True)
            if load_key not in self._loads:
                self._loads[load_key] = (sorted(get_selectable_weights_for_exercise(definition['exerciseType'], selected_gear)) if selected_gear
                                        else [0.0] if definition['exerciseType'] == 'BODY_WEIGHT' else [])
            options = self._loads[load_key]
            if equipment_id:
                result['equipmentLoadOptions'][equipment_id] = {'name': (selected_gear or {}).get('name'), 'selectableLoadsKg': options,
                    'loadConvention': 'pair_total' if (selected_gear or {}).get('type') == 'DUMBBELLS' else 'app_total'}
            higher = [load for load in options if reference_load is not None and load > reference_load + 0.001]
            maximum = max(options) if options else None
            headroom = {'latestSessionHeaviestLoadKg': reference_load, 'maximumSelectableLoadKg': maximum,
                        'highestObservedComparableLoad':dict(zip(('loadKg','date','reps','endReason'),highest)) if highest else None,
                        'nextHigherSelectableLoadKg': higher[0] if higher else None, 'higherLoadOptionCount': len(higher),
                        'observedAtCurrentEquipmentMaximum': reference_load is not None and maximum is not None and abs(reference_load - maximum) < 0.001,
                        'latestObservedLoadsNotSelectableNow': [load for load in sorted(set(loads)) if not any(abs(load - option) < 0.001 for option in options)]}
            if definition['exerciseType'] == 'WEIGHT' and reference_load:
                headroom['progression'] = _progression_evidence(comparable, headroom, higher)
                if completed := _completed_reference(comparable, headroom, options):
                    headroom['completedReference'] = completed
            if latest and definition['exerciseType'] in ('WEIGHT', 'BODY_WEIGHT'):
                headroom['strengthReference'] = strength_reference(comparable, headroom, self.expected_reps, date.today())
                if gap := recorded_strength_gap(self.exposure):
                    headroom['strengthReference']['recordedStrengthGapDays'] = gap
            offset, limit = arguments.get('session_offset', 0), arguments.get('session_limit', 1)
            page = comparable[offset:offset + limit]
            other_page = other_setups[offset:offset + limit]
            page_count = max(len(comparable), len(other_setups))
            days = None
            if latest and latest.get('date'):
                try:
                    days = (date.today() - date.fromisoformat(latest['date'])).days
                except ValueError:
                    pass
            result['exercises'].append({'reference': reference, 'definitionId': definition['id'], 'name': definition['name'],
                'status': 'comparable_records' if comparable else 'no_comparable_records', 'totalSessions': len(comparable),
                'daysSinceLatestSession': days, 'sessions': page,
                'otherSetupSessions': other_page, 'otherSetupSessionCount': len(other_setups),
                'sessionOffset': offset, 'hasMore': offset + limit < page_count,
                'nextOffset': offset + limit if offset + limit < page_count else None, 'loadHeadroom': headroom,
                'uncertainty': 'Effort is unknown unless recorded per set. Historical performance is not a measured maximum or guaranteed current capability.'})
            current_context = {'exerciseType': definition['exerciseType'],
                'equipmentId': definition.get('equipmentId'),
                'requiredAccessoryNames': [accessories.get(key, {}).get('name')
                    for key in definition.get('requiredAccessoryEquipmentIds') or []],
                'equipment': {'name': (selected_gear or {}).get('name'), 'type': (selected_gear or {}).get('type'),
                              'source': 'current_configuration'},
                'loadMeaning': ('additional_bodyweight_load' if definition['exerciseType'] == 'BODY_WEIGHT'
                                else 'not_applicable' if definition['exerciseType'] == 'RUNNING' else 'app_total_external_load')}
            if definition['exerciseType'] == 'BODY_WEIGHT':
                current_context['bodyWeightPercentage'] = definition.get('bodyWeightPercentage')
                if number(equipment.get('weightKg')) and number(definition.get('bodyWeightPercentage')):
                    current_context.update(configuredBodyMassKg=equipment['weightKg'],
                        effectiveBodyweightKg=equipment['weightKg'] * definition['bodyWeightPercentage'] / 100)
            result['exercises'][-1]['candidateContext'] = current_context
            result['exercises'][-1]['loadHeadroom']['loadMeaning'] = current_context['loadMeaning']
        self._cache[cache_key] = copy.deepcopy(result)
        return result

    def annotate_search(self, payload, equipment):
        references = list(dict.fromkeys(entry['id'] for query in payload.get('results', []) for entry in query.get('exercises', [])))
        by_ref = {}
        for start in range(0, len(references), 12):
            evidence = self.evidence({'definition_ids': references[start:start + 12], 'session_limit': 1}, equipment)
            for item in evidence['exercises']:
                by_ref[item['reference']] = selection_training_evidence(item)
        for query in payload.get('results', []):
            for entry in query.get('exercises', []):
                entry['trainingEvidence'] = by_ref[entry['id']]
        payload['historyFingerprint'] = self.fingerprint
        return payload

    def unreviewed(self, plan, messages, equipment):
        definitions = sorted(equipment.get('exerciseDefinitions', []), key=lambda d: d['id'])
        references = {d['id']: f'LIBRARY_{i}' for i, d in enumerate(definitions)}
        selected = [references[e['libraryDefinitionId']] for e in plan.get('exercises', []) if e.get('libraryDefinitionId') in references]
        required = set(selected) if self.sessions else set()
        calls = {call['id']: call['function']['name'] for message in messages for call in message.get('tool_calls', [])}
        for message in messages:
            if calls.get(message.get('tool_call_id')) != 'get_training_evidence':
                continue
            try:
                result = json.loads(message.get('content', ''))
            except (TypeError, ValueError):
                continue
            if isinstance(result, dict) and result.get('historyFingerprint') == self.fingerprint and result.get('libraryFingerprint') == library_fingerprint(equipment):
                required.difference_update(item['reference'] for item in result.get('exercises', [])
                                           if item.get('sessions') or item.get('relatedHistoryStatus') in ('checked', 'checked_local_unconfirmed'))
        return sorted(required)
