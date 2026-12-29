"""Interactive CLI shell handlers."""

from __future__ import annotations

import argparse
import atexit
import copy
import json
import os
import re
import sys
import uuid
import time
from datetime import datetime
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from .constants import EXACT_GENERATION_CONFIRMATION
from .llm_config import llm_session_headers, require_api_key, resolve_llm_endpoint
from .planning_tools import (
    SET_WORKOUT_REQUIREMENTS_TOOL, AUDIT_WORKOUT_PLAN_TOOL, REPAIR_WORKOUT_PLAN_TOOL,
    workout_requirements_tool, construction_workout_tool,
    set_workout_requirements, audit_workout_plan, confirmed_draft,
    planning_tool_failure, requirements_approved, require_approved_requirements, PlanningInputError,
    _latest_result, requirement_sources,
    latest_draft_submission, latest_draft_audit, _resolve_draft_submission,
    GET_WORKOUT_DRAFT_TOOL, get_workout_draft,
    prepare_workout_session,
    validate_repair_scope, uses_menu_selection,
)
from .session_drafting import PREPARATION_PATCH_TOOL, preparation_patch_tool, prepare_workout_session_tool, prepare_workout_sessions_tool, prepare_workout_sessions, draft_workout_sessions, revalidate_saved_preparation
from .conversation_store import normalize_conversation_messages
from .logging_ui import LoadingIndicator, print_markdown, print_question, format_question
from .usage_reporting import report_usage
from .user_interaction import ASK_USER_TOOL, clarification_question, pending_question, answer_question, answered_execution_decision, answered_programming_decision, execution_preparation_arguments, PROPOSE_WORKOUT_ALTERNATIVES_TOOL, ACCEPT_WORKOUT_ALTERNATIVE_TOOL, repair_workout_alternative_tool
from .image_attachments import save_image, image_message
from .training_history import TrainingHistory, GET_TRAINING_EVIDENCE_TOOL, HISTORY_PLANNING_INSTRUCTION, PRESCRIPTION_EVIDENCE_INSTRUCTION
from .plan_review import review_draft, review_followup_instructions, review_requirements, record_planning_decisions, pending_review_checkpoint
from .planning_decisions import record_planning_decisions_tool, render_decisions
from .generation_audit import audit_policy, available_muscle_targets
from .planner_context import compact_planner_request, focus_planner_context, focus_alternative_repair_request, request_planning_state, pending_reaudit, planner_response_profile, pending_evidence, discovery_tool_failure, construction_tool_failure, current_unresolved_joint_candidate, _sanitize_stale_history_receipts, _retrieved_replacement_definition_references, submitted_unretrieved_replacement_references
from .lookup_batch import execute_lookup_batch, LOOKUP_TOOLS
from .allocation import ALLOCATE_WORKOUT_SETS_TOOL, allocate_workout_sets, auto_allocate_workout
from .requirement_accounting import MINIMUM_TARGET_POLICY, REQUIREMENT_INTAKE_POLICY
from .planning_tools import planning_failure_signature, metadata_patch_tool, is_metadata_error
from .api_metrics import api_metrics_scope, start_planning_budget, record_submission_rejection, record_tool_rejections
from jsonschema import ValidationError, validate
from .exercise_library_tools import (
    SEARCH_EXERCISE_LIBRARY_TOOL, exercise_library_search_tool, execute_library_tool, execute_library_searches,
    GET_EXERCISE_CANDIDATES_TOOL, get_exercise_candidates,
)

CANONICAL_PLANNING_INSTRUCTION = (
    "You are a workout assistant using a strict exercise library, the sole allowed movement source. "
    "Preserve supplied movement identities, equipment data and muscle roles; choose another library entry rather than reclassifying one. "
    "Follow the current backend work order and supplied constructionTask, repairTask and discoveryPaused instructions. Tool schemas define the permitted arguments. "
    "Record source-backed requirements before planning. Preserve quantities, units, scope, exceptions and qualifiers; never relax them to pass validation. "
    + MINIMUM_TARGET_POLICY + ' '
    + REQUIREMENT_INTAKE_POLICY + ' '
    "Before recording requirements, cross-check every explicit source category and qualifier together: targets, movement/muscle coverage and scope, restrictions/exceptions, order, rest, effort, warm-up and recovery. Do not defer independent omissions to later submissions. "
    "Use resolvedDecisions and existing delegation. Ask only about material ambiguity or a concrete new conflict, using ask_user and waiting for an answer. "
    "Record requirement interpretations with planningDecisions in set_workout_requirements, or record_planning_decisions when they must be resolved first. "
    "Ordinary exercise choices and prescriptions within approved requirements go directly through the draft audit. "
    "Reuse current candidates, completed searches and retrieved evidence. Batch independent lookups and search only for missing information needed by the current task. "
    "When two or more sessions remain, use prepare_workout_sessions for the complete remaining week. Python allocates counts and reviews the design before independent session prescriptions. "
    "Apply auditPolicy and programmingGuidelines; Python owns arithmetic, selectable loads and validation. Use the audit and allocation tools instead of solving totals in reasoning. "
    "Submit the weekly structure promptly; do not draft detailed sessions before its allocation and design checks. A single remaining session uses the normal bounded audit path. "
    "For saved-draft repairs and edits, use the current tool's choices or stable-reference edit schema; never calculate or invent array indexes. "
    "Metadata-only repairs use their explicitly scoped metadata edit schema. JSON Patch is for initial construction and internal revalidation only. "
    "Mobility and ramp-up instructions belong in notes and warm-up flags, not invented movements. "
    "Treat unresolved findings as open until rechecked. Never fabricate evidence, alter library data or resubmit unchanged failures to obtain a different verdict. "
    "Questions do not mutate the draft; audit actual edits before claiming they were applied. "
    "Python displays reviewed requirements, passing previews and separate approval questions. Do not reproduce previews, request approval through ask_user, or invent consent. "
    "Export requires fresh confirmation and uses the exact approved draft. "
    "The command /continue resumes saved work and pending feedback without changing requirements or restarting discovery. "
    "Report execution failures; do not hide them with draft changes or repeat failed expensive requests without an explicit retry. "
    + PRESCRIPTION_EVIDENCE_INSTRUCTION
)


def _resolve_api_key() -> str:
    """Resolve API key for the configured LLM endpoint, loading .env when present."""
    return require_api_key(resolve_llm_endpoint())



def _bind_planning_intent(messages, incumbent=None):
    """Bind only an explicit replacement request; resuming retains its own intent."""
    owner = next((message for message in messages if message.get('role') == 'system'), None)
    if owner is None:
        return
    if incumbent is not None:
        from .repair_execution import bind_incumbent_reference
        bind_incumbent_reference(messages, incumbent)
    owner['planningIntent'] = ('edit' if owner.get('incumbentPlan')
        or owner.get('planningIntent') == 'edit' else 'fresh')



def _solver_menu_decline_question(result):
    if (result.get('userQuestionRequired') or any(error.get('code') == 'solver_menu_declined'
            for error in result.get('errors', []) if isinstance(error, dict))):
        result.setdefault('userQuestion', {
            'question': 'The available compiled repair was declined. How should this repair proceed?',
            'reason': 'The saved candidate and approved requirements remain unchanged.',
            'options': ['Keep the saved candidate and stop this repair.',
                        'Provide a different repair direction within the approved requirements.']})


def _timestamp_now() -> str:
    return datetime.now().astimezone().isoformat()


def _weekly_menu_retry(state, messages, tools, equipment, history, screens):
    """Retry a numerical rejection through the regular preparation patch contract."""
    task = state.get('preparationRepairTask') or {}
    args = task.get('arguments') or {}
    errors = task.get('errors') or []
    if (not state.get('requirementsApproved') or not errors
            or args.get('selectionMode') != 'selected_menu' or args.get('baseDraftId') is not None
            or 'alternative_definition_ids' in args or 'sessions' in args
            or task.get('permittedPaths') != ['/definition_ids']
            or [t['function']['name'] for t in tools] != ['prepare_workout_sessions']
            or any(e.get('code') != 'infeasible_set_allocation' for e in errors)
            or not isinstance(args.get('definition_ids'), list)
            or not all(isinstance(ref, str) for ref in args['definition_ids'])):
        return None, None

    # A rejected patch can retain an earlier menu. Compare membership, not the
    # order of IDs or the changing PREPARATION_n reference.
    receipt_index, receipt = _latest_result(messages, 'set_workout_requirements')
    authority = args.get('requirementsId')
    if not authority or authority != receipt.get('requirementsId'):
        return None, None
    rejected = {frozenset(args['definition_ids'])}
    first = None
    model_repair_failed = False
    for i in range(receipt_index + 1, len(messages)):
        message = messages[i]
        if message.get('role') == 'user':
            model_repair_failed = False
        for call in message.get('tool_calls', []):
            function = call.get('function', {})
            if function.get('name') != 'prepare_workout_sessions':
                continue
            if first is not None and not call.get('id', '').startswith('screened_menu_'):
                model_repair_failed = True
            try:
                submitted = json.loads(function.get('arguments'))
            except (TypeError, ValueError):
                continue
            refs = submitted.get('definition_ids') if isinstance(submitted, dict) else None
            if not isinstance(refs, list) or not all(isinstance(r, str) for r in refs):
                continue
            if first is None and 'basePreparationId' not in submitted:
                first = i
            rejected.add(frozenset(refs))

    if first is None:
        return None, None
    if authority not in screens:
        # Resume from the original selection state, with current evidence.
        original = _messages_for_api(messages[:first], True, history, equipment)
        initial = request_planning_state(compact_planner_request(original, equipment))
        if initial.get('requirementsId') != authority:
            return None, None
        screens[authority] = initial.get('menuComparison', {}).get('options', [])
    current = (state.get('preparationSelectionOptions') or {}).get('admissibleDefinitionIds', [])
    allowed = set(task.get('allowedDefinitionIds', [])) & set(current)
    for option in screens[authority]:
        refs = option['definition_ids']
        if frozenset(refs) not in rejected and set(refs) <= allowed:
            return {'basePreparationId': task['basePreparationId'], 'selectionMode': 'selected_menu',
                    'definition_ids': refs}, None
    if model_repair_failed:
        return None, ('Weekly selection remains infeasible after a correction. No untried screened menu '
                      'remains for the current requirements. The rejected choices and allocation details are saved.')
    return None, None


def _preparation_repair_tools(task, messages=None, equipment=None):
    """Keep free-form questions out of candidate-owned repairs unless evidence needs the user."""
    errors = task.get('errors') or []
    candidate_error_codes = {
        'infeasible_set_allocation', 'required_coverage_missing', 'unknown_coverage_key',
        'prepared_library_reference', 'invalid_session_group', 'invalid_arguments',
        'export_description_too_long', 'prepared_design_finding',
    }
    candidate_owned = bool(errors) and all(
        error.get('owner') == 'candidate' or error.get('code') in candidate_error_codes
        for error in errors if isinstance(error, dict))
    if not all(isinstance(error, dict) for error in errors):
        candidate_owned = False
    user_evidence_needed = any(
        error.get('action') == 'clarify'
        or error.get('basis') in ('uncertainty', 'ambiguous', 'personal')
        or error.get('code') in ('training_evidence_required', 'training_load_suitability_unresolved')
        or error.get('sourceCode') in ('training_evidence_required', 'training_load_suitability_unresolved')
        for error in errors if isinstance(error, dict))
    patch_tool = preparation_patch_tool(task)
    if patch_tool is None:
        return [ASK_USER_TOOL]
    tools = [patch_tool]
    if not candidate_owned or user_evidence_needed:
        tools.append(ASK_USER_TOOL)
    if user_evidence_needed and messages is not None:
        decision_tool = record_planning_decisions_tool(messages, equipment)
        decision = decision_tool['function']['parameters']['properties']['decisions']['items']
        if 'confirmedCapabilityReference' in decision['properties']:
            decision['required'].append('confirmedCapabilityReference')
            tools.append(decision_tool)
    return tools


def _message(role: str, **fields: Any) -> Dict[str, Any]:
    payload = {"role": role, "timestamp": _timestamp_now()}
    payload.update(fields)
    return payload


def _structured_requirements_amendment(messages):
    """Route a newer authoritative document through intake without model reconstruction."""
    from .planning_tools import (_structured_requirement_source, requirement_sources,
                                 latest_requirement_candidate)
    authority = _structured_requirement_source(requirement_sources(messages))
    _, base = latest_requirement_candidate(messages)
    if (authority and base.get('requirementsId') and authority['sourceMessageIndex'] > max(
            (source['messageIndex'] for source in base.get('sourceMessages', [])), default=-1)):
        return {'updates': {}}
    return None


def _volume_intake_tools(tools):
    """Offer a small, lossless subset alongside full intake for ordinary volume requests."""
    full = next((t['function'] for t in tools if t['function']['name'] == 'set_workout_requirements'), None)
    if not full:
        return tools
    schema = full['parameters']
    fields = schema.get('properties', {})
    keys = ('sessionsPerWeek', 'trainingDays', 'minimumRestDaysBetweenSessions', 'workingSetRIR',
            'auditTargets', 'exerciseRestrictions', 'objectiveOrder', 'directWorkAllowance', 'executionRules')
    if not all(key in fields for key in keys) or schema.get('required'):
        return tools  # Never project a scoped update or source-owned submission.
    properties = {key: copy.deepcopy(fields[key]) for key in keys}
    targets = properties['auditTargets']['properties']
    for scope in ('weeklyEffectiveSets', 'perSessionEffectiveSets'):
        for bounds in targets[scope]['properties'].values():
            for field in bounds['properties'].values():
                field.pop('description', None)
    rules = properties['executionRules']
    rules['items']['oneOf'] = [rule for rule in rules['items']['oneOf']
        if rule['properties']['kind'].get('const') in ('workSets', 'rest')]
    rules['description'] = ('Use one workSets rule for a common range per exercise, one rest rule for '
                            'a common rest range. Set coverageKey to null for general rules.')
    compact = {'type': 'function', 'function': {
        'name': 'set_volume_requirements',
        'description': 'Prefer this for a new plan with effective-set targets, schedule, RIR, work sets, rest, '
            'exercise exclusions and objectives. Include only requested targets. For additional constraints, '
            'direct coverage, named selections or decisions, use set_workout_requirements instead.',
        'parameters': {**schema, 'properties': properties, 'required': ['auditTargets']}}}
    return [compact, *tools]


def _initial_structured_intake(messages):
    """Only a standalone policy has no additional intent for the model to extract."""
    from .planning_tools import standalone_structured_policy
    sources = requirement_sources(messages)
    if not standalone_structured_policy(sources) or sources[0]['messageIndex'] != len(messages) - 1:
        return None
    # set_workout_requirements seeds the exact numbers. The normal source review
    # and user confirmation still apply before any preparation can run.
    return {}


def _required_menu(state, equipment, tools):
    """Skip selection only when the approved names exhaust the eligible library."""
    from .programming_policy import resolve_exercise_choices
    from .recipe_contracts import library_definitions_by_reference

    task = state.get('constructionTask') or {}
    options = state.get('preparationSelectionOptions') or {}
    requirements = state.get('requirements') or {}
    if (not state.get('requirementsApproved') or not state.get('requirementsId')
            or task.get('stage') != 'choose_movements' or task.get('action') != 'create_first_session'
            or state.get('currentDraftId') or state.get('preparationRepairTask')
            or state.get('planningDecisionNeeded') or state.get('newInstructionPending')
            or options.get('unresolvedConfigurations') or not task.get('remainingWeeklySessions')
            or not (requirements.get('exerciseSelection') or {}).get('requiredNames')):
        return None
    weekly = task['remainingWeeklySessions'] >= 2
    name = 'prepare_workout_sessions' if weekly else 'prepare_workout_session'
    schema = next((t['function']['parameters'] for t in tools if t['function']['name'] == name), None)
    if not schema:
        return None
    definitions = library_definitions_by_reference(equipment)
    if not definitions or set(definitions) != set(options.get('admissibleDefinitionIds') or []):
        return None
    try:
        required = resolve_exercise_choices(requirements, equipment)['required']
    except PlanningInputError:
        return None
    if len(required) != len(definitions) or required != {d['id'] for d in definitions.values()}:
        return None
    args = {'definition_ids': list(definitions)}
    if weekly:
        args['selectionMode'] = 'selected_menu'
    else:
        args.update(requirementsId=state['requirementsId'], baseDraftId=None)
    try:
        validate(args, schema)
    except ValidationError:
        return None
    return name, args


def _requirements_review_retry_arguments(messages, user_input, equipment=None):
    """Retry the last real source-review candidate, skipping later rejected tool forms."""
    if user_input.strip().lower() != '/continue':
        return None
    from .planning_tools import latest_requirement_candidate
    index, candidate = latest_requirement_candidate(messages)
    source_review = candidate.get('sourceReview', {})
    execution_failure = (source_review.get('failure') and any(
        error.get('code') == 'requirements_review_failed' for error in candidate.get('errors', [])))
    memory_restatement_failure = (candidate.get('proposedDecisions') and candidate.get('errors')
        and all(error.get('code') == 'decision_source_finding' for error in candidate['errors']))
    if not (source_review.get('passed') is False and (execution_failure or memory_restatement_failure)):
        return None
    calls = {call.get('id'): call.get('function', {})
        for message in messages for call in message.get('tool_calls', [])}
    later_user = False
    for message in messages[index + 1:]:
        if message.get('role') == 'user':
            later_user = True
            continue
        if message.get('role') != 'tool':
            continue
        try:
            result = json.loads(message.get('content') or '{}')
        except (TypeError, ValueError):
            return None
        if not isinstance(result, dict):
            return None
        name = calls.get(message.get('tool_call_id'), {}).get('name')
        if name == 'record_planning_decisions' and result.get('passed'):
            return None
        if name == 'set_workout_requirements' and not (
                result.get('passed') is False and result.get('errors') and not result.get('requirements')):
            return None
    if not later_user:
        return None
    retry = {'updates': {}}
    if candidate.get('proposedDecisions'):
        try:
            original = json.loads(calls.get(messages[index].get('tool_call_id'), {}).get('arguments') or '{}')
        except (TypeError, ValueError):
            return None
        if not isinstance(original, dict) or not original.get('planningDecisions'):
            return None
        if not execution_failure:
            from .planning_decisions import propose_decisions
            try:
                proposal = propose_decisions(original['planningDecisions'], messages, equipment)
            except (PlanningInputError, ValidationError, ValueError, KeyError, TypeError):
                return None
            if (proposal['newDecisionIds'] or proposal.get('reusedMemorySetupCount', 0)
                    != len(original['planningDecisions']['decisions'])):
                return None
        retry['planningDecisions'] = original['planningDecisions']
    elif not execution_failure:
        return None
    return retry


def _recompile_requirements_review_candidate(messages, equipment, client=None, progress=None):
    from .planning_tools import latest_requirement_candidate, _structured_requirement_source, requirement_sources
    _, saved = latest_requirement_candidate(messages)
    if not saved.get('requirementsId'):
        raise PlanningInputError('requirements_review_base_missing',
            'The saved source-review candidate is unavailable.', '/',
            'Restore the failed requirements result before retrying its review.')
    authority = _structured_requirement_source(requirement_sources(messages))
    if authority and authority['sourceMessageIndex'] > max(
            (source['messageIndex'] for source in saved.get('sourceMessages', [])), default=-1):
        raise PlanningInputError('requirements_review_source_amended',
            'A newer structured user source requires the normal requirements amendment path.', '/sourceMessages',
            'Apply the marked source through set_workout_requirements updates before reviewing it.')
    candidate = set_workout_requirements({'baseRequirementsId': saved['requirementsId'], 'updates': {}},
        messages, equipment or {}, client, progress)
    if candidate['requirements'] != saved['requirements']:
        raise PlanningInputError('requirements_review_policy_changed',
            'Recompiling the source-review candidate changed its policy.', '/requirements',
            'Review the changed policy through the normal requirements update path; do not relabel the old receipt.')
    return candidate


def _merge_completed_tool_checkpoint(failure: Dict[str, Any], checkpoint: Dict[str, Any]) -> Dict[str, Any]:
    """Retain completed stage evidence while keeping the terminal failure authoritative."""
    terminal_fields = {'passed', 'errors', 'instruction', 'preview', 'planIndex', 'cached', 'planningOutcome'}
    for key, value in checkpoint.items():
        if key not in terminal_fields:
            failure[key] = copy.deepcopy(value)
    failure.update(passed=False, checkpointPreserved=True)
    failure.pop('preview', None)
    failure.pop('planIndex', None)
    return failure


def _bind_current_draft_id(tool: Dict[str, Any], current_draft_id: Optional[str]) -> Dict[str, Any]:
    """Advertise the exact current base ID on every available draft-bound tool."""
    bound = copy.deepcopy(tool)
    function = bound.get('function', {})
    parameters = function.get('parameters', {})
    changed = False

    def visit(schema):
        nonlocal changed
        if not isinstance(schema, dict):
            return
        for name, property_schema in schema.get('properties', {}).items():
            if name == 'baseDraftId' and isinstance(property_schema, dict):
                field_types = property_schema.get('type', [])
                if isinstance(field_types, str):
                    field_types = [field_types]
                if current_draft_id is not None or 'null' in field_types:
                    property_schema['enum'] = [current_draft_id]
                    state = f'Current value is exactly {current_draft_id}.' if current_draft_id is not None else 'There is no current draft; use null exactly.'
                    property_schema['description'] = (property_schema.get('description', '') + ' ' + state).strip()
                    changed = True
            visit(property_schema)
        if isinstance(schema.get('items'), dict):
            visit(schema['items'])
        for key in ('oneOf', 'anyOf', 'allOf'):
            for item in schema.get(key, []):
                visit(item)

    visit(parameters)
    if changed:
        label = current_draft_id if current_draft_id is not None else 'null (no current draft)'
        function['description'] = (function.get('description', '') + f' For this request, baseDraftId must be exactly {label}.').strip()
    return bound


def _authorized_action_tools(request_tools, messages):
    """Advertise approval actions only when the existing exact-text gates can pass."""
    latest = next((message for message in reversed(messages) if message.get('role') == 'user'), {})
    generation_allowed = (not latest.get('imageAttachments')
        and (latest.get('content') or '').strip() == EXACT_GENERATION_CONFIRMATION)
    substantive = next((message for message in reversed(messages)
        if message.get('role') == 'user' and not (
            (message.get('content') or '').strip() == '/continue'
            and not any(message.get(field) for field in ('imageAttachments', 'images', 'attachments')))), {})
    approval = (substantive.get('content') or '').strip()
    alternative_id = (approval.removeprefix('APPROVE ALTERNATIVE ')
        if approval.startswith('APPROVE ALTERNATIVE ')
        and not any(substantive.get(field) for field in ('imageAttachments', 'images', 'attachments')) else '')
    result = []
    for tool in request_tools:
        name = tool.get('function', {}).get('name')
        if name == 'generate_workout' and not generation_allowed:
            continue
        if name == 'accept_workout_alternative':
            if not alternative_id:
                continue
            tool = copy.deepcopy(tool)
            tool['function']['parameters']['properties']['proposalId']['enum'] = [alternative_id]
        result.append(tool)
    return result


def _candidate_menu_expansion_attempt(task):
    if not isinstance(task, dict) or not task.get('sourceProblemFingerprint'):
        return None
    return {
        'version': 1,
        'attempted': True,
        'auditedCandidate': False,
        'sourceBaseDraftId': task.get('sourceBaseDraftId'),
        'sourceProblemFingerprint': task.get('sourceProblemFingerprint'),
        'sourceMenuFingerprint': task.get('sourceMenuFingerprint'),
        'requirementsId': task.get('requirementsId'),
        'libraryFingerprint': task.get('libraryFingerprint'),
        'historyFingerprint': task.get('historyFingerprint'),
        'resolvedDecisions': copy.deepcopy(task.get('resolvedDecisions', {})),
        'blockers': copy.deepcopy(task.get('blockers', [])),
    }


def _candidate_menu_expansion_audit_marker(task, payload, arguments=None):
    if not isinstance(task, dict) or not task.get('sourceProblemFingerprint'):
        return None
    if isinstance(arguments, dict) and not (
            arguments.get('workouts')
            or arguments.get('patch')
            or arguments.get('edits')):
        return None
    submitted = payload.get('submittedDraft') if isinstance(payload, dict) else None
    joint_receipt = (payload.get('coordinatedJointPlanning') or payload.get('automaticAllocation') or {}) if isinstance(payload, dict) else {}
    materialized = (payload.get('currentDraftId') is not None
        and payload.get('currentDraftId') != task.get('sourceBaseDraftId')) if isinstance(payload, dict) else False
    if not (materialized and isinstance(submitted, dict) and isinstance(submitted.get('workouts'), list) and joint_receipt):
        return None
    from .joint_planning import candidate_menu_fingerprint
    return {
        **_candidate_menu_expansion_attempt(task),
        'auditedCandidate': True,
        'resultMenuFingerprint': candidate_menu_fingerprint(submitted['workouts']),
        'resultingProblemFingerprint': joint_receipt.get('problemFingerprint'),
    }


def _candidate_menu_expansion_tools(request_tools, task):
    if not task:
        return request_tools
    if task.get('proofScope') == 'exercise_selection_repair':
        if task.get('stage') == 'discover_candidates':
            allowed = {'search_exercise_library'}
        else:
            allowed = {'audit_workout_plan', 'propose_workout_alternatives'}
            if task.get('missingDraftReferences'):
                allowed.add('get_workout_draft')
        return [tool for tool in request_tools if tool.get('function', {}).get('name') in allowed]
    blocked = {'ask_user', 'propose_workout_alternatives', 'accept_workout_alternative'}
    return [tool for tool in request_tools if tool.get('function', {}).get('name') not in blocked]


def _strict_assessed_menu_repair_tools(request_tools, coordinated_tool, task):
    if (not (task or {}).get('findingsAssessment')
            or not {'sessionBlocks', 'useSolverMenu'} & coordinated_tool['function']['parameters']['properties'].keys()):
        return request_tools, False
    excluded = {'allocate_workout_sets', 'propose_workout_alternatives', 'generate_workout'}
    return ([tool for tool in request_tools if tool.get('function', {}).get('name') not in excluded], True)


def _repair_attempt_counts(messages, attempt_start_index, equipment=None):
    """Count repair tool submissions separately from marked code-owned audit actions."""
    start = max(0, min(int(attempt_start_index or 0), len(messages)))
    calls = {call['id']: (index, call['function'].get('name'), call['function']) for index, message in enumerate(messages)
             for call in message.get('tool_calls', [])
             if call.get('function', {}).get('name') in ('audit_workout_plan', 'repair_workout_alternative')}
    internal_actions = {call_id: action for message in messages
                        for call_id, action in (message.get('_internalAuditActions') or {}).items()}
    prior_draft = None
    counts = {'changed': 0, 'rejected': 0, 'internal': 0}
    seen_tool_call_ids = set()
    alternative_candidates = {}

    def alternative_candidate_state(payload):
        if not isinstance(payload, dict):
            return None
        snapshot = payload.get('candidateSnapshot')
        if not isinstance(snapshot, dict):
            return None
        state = {}
        for field in ('workouts', 'currentDraft'):
            if field in snapshot:
                state[field] = snapshot[field]
        return state or None

    # Seed the comparison with the latest saved snapshot before this repair window.
    for message in messages[:start]:
        tool_call_id = message.get('tool_call_id')
        call = calls.get(tool_call_id)
        if message.get('role') != 'tool' or not call or call[1] != 'repair_workout_alternative':
            continue
        try:
            prior_payload = json.loads(message.get('content') or '{}')
        except (TypeError, ValueError):
            continue
        prior_snapshot = prior_payload.get('candidateSnapshot') if isinstance(prior_payload, dict) else None
        prior_id = prior_snapshot.get('repairCandidateId') if isinstance(prior_snapshot, dict) else None
        prior_state = alternative_candidate_state(prior_payload)
        if isinstance(prior_id, str) and prior_state is not None:
            alternative_candidates[prior_id] = prior_state

    for index, message in enumerate(messages):
        tool_call_id = message.get('tool_call_id')
        if (message.get('role') != 'tool' or tool_call_id not in calls
                or tool_call_id in seen_tool_call_ids):
            continue
        seen_tool_call_ids.add(tool_call_id)
        call_index, function_name, function = calls[tool_call_id]
        try:
            payload = json.loads(message.get('content') or '{}')
        except (TypeError, ValueError):
            if call_index >= start and function_name == 'repair_workout_alternative':
                counts['rejected'] += 1
            continue
        if function_name == 'repair_workout_alternative':
            if call_index < start:
                continue
            try:
                arguments = json.loads(function.get('arguments') or '{}')
            except (TypeError, ValueError):
                arguments = {}
            candidate_id_changed = (isinstance(payload, dict)
                and isinstance(arguments, dict)
                and isinstance(payload.get('repairCandidateId'), str)
                and isinstance(arguments.get('repairCandidateId'), str)
                and payload['repairCandidateId'] != arguments['repairCandidateId'])
            candidate_snapshot = payload.get('candidateSnapshot') if isinstance(payload, dict) else None
            candidate_snapshot_id = (candidate_snapshot.get('repairCandidateId')
                if isinstance(candidate_snapshot, dict) else None)
            candidate_state = alternative_candidate_state(payload)
            previous_state = alternative_candidates.get(arguments.get('repairCandidateId'))
            serialized_candidate_changed = (candidate_state is not None and previous_state is not None
                and candidate_state != previous_state)
            if candidate_id_changed or serialized_candidate_changed:
                counts['changed'] += 1
            else:
                counts['rejected'] += 1
            if isinstance(candidate_snapshot_id, str) and candidate_state is not None:
                alternative_candidates[candidate_snapshot_id] = candidate_state
            continue
        internal_action = internal_actions.get(tool_call_id)
        candidate = payload.get('submittedDraft') if isinstance(payload, dict) else None
        if call_index >= start:
            if internal_action:
                counts['internal'] += 1
                if isinstance(candidate, dict) and isinstance(candidate.get('workouts'), list):
                    prior_draft = copy.deepcopy(candidate)
                continue
            changed = (isinstance(candidate, dict) and isinstance(candidate.get('workouts'), list)
                       and prior_draft is not None and candidate != prior_draft)
            rejected_without_change = (isinstance(payload, dict) and payload.get('passed') is False
                and bool(payload.get('errors')) and not payload.get('executionFailure') and not changed
                )
            if changed:
                counts['changed'] += 1
            elif rejected_without_change:
                counts['rejected'] += 1
        if isinstance(candidate, dict) and isinstance(candidate.get('workouts'), list):
            prior_draft = copy.deepcopy(candidate)
    return counts


def _model_repair_submissions_used(counts):
    return counts.get('changed', 0) + counts.get('rejected', 0)


def _repair_budget_pause(planning_state, messages, attempt_start_index, maximum, equipment=None):
    """Stop before another model proposal once the current repair window is spent."""
    if not (planning_state.get('repairTask') or planning_state.get('alternativeRepairTask')):
        return None
    counts = _repair_attempt_counts(messages, attempt_start_index, equipment)
    used = _model_repair_submissions_used(counts)
    if used < maximum:
        return None
    return (f'This repair attempt used {used} of {maximum} model repair submissions: '
        f'{counts["changed"]} changed the candidate and {counts["rejected"]} were rejected without changing it. '
        f'Code-owned automatic audit actions: {counts["internal"]}. '
        'The current candidate and findings are preserved. Type /continue for a new bounded repair attempt.')


def _repair_requires_coordinated_qualification(edits, current_draft):
    if any(edits.get(field) for field in (
            'exerciseAdditions', 'exerciseRemovals', 'exerciseMoves', 'exerciseOrders')):
        return True
    current_ids = [exercise.get('definition_id') for day in current_draft.get('workouts', [])
                   for exercise in day.get('exercises', [])]
    for update in edits.get('exerciseUpdates', []):
        if (set(update.get('setFields', {})) | set(update.get('removeOptionalFields', []))) & {
                'satisfiesCoverage', 'superset'}:
            return True
        if 'definition_id' not in update.get('setFields', {}):
            continue
        reference = update.get('exerciseRef', '')
        if reference.startswith('EXERCISE_') and reference[9:].isdigit():
            index = int(reference[9:])
            if index >= len(current_ids) or update['setFields']['definition_id'] != current_ids[index]:
                return True
    return False


def _active_draft_edit_route(planning_state, repair_task):
    """Keep a pending repair active when a user answer suppresses a separate edit task."""
    edit_task = planning_state.get('editTask')
    if planning_state.get('newInstructionPending') and not edit_task and repair_task:
        return repair_task, True
    return (edit_task if planning_state.get('newInstructionPending') else repair_task or edit_task), False


def _is_saved_draft_revalidation(arguments, planning_state):
    """A base-only audit reads the current approved candidate; it selects no repair."""
    return (isinstance(arguments, dict)
        and {'requirementsId', 'baseDraftId'} <= set(arguments)
        <= {'requirementsId', 'baseDraftId', 'useSolverMenu'}
        and ('useSolverMenu' not in arguments or arguments['useSolverMenu'] is False)
        and planning_state.get('requirementsApproved') is True
        and bool(planning_state.get('requirementsId'))
        and bool(planning_state.get('currentDraftId'))
        and arguments['requirementsId'] == planning_state['requirementsId']
        and arguments['baseDraftId'] == planning_state['currentDraftId'])


def _current_preview_is_valid(planning_state, current_audit, preview, history_fingerprint):
    return (not planning_state.get('savedDraftReaudit')
        and not planning_state.get('newInstructionPending')
        and not planning_state.get('planningDecisionNeeded')
        and not planning_state.get('decisionReaudit')
        and not planning_state.get('evidenceReaudit')
        and current_audit.get('historyFingerprint') == history_fingerprint
        and not planning_state.get('draftRequiresReaudit')
        and current_audit.get('passed') is True
        and current_audit.get('draftId') == preview.get('draft_id')
        and current_audit.get('preview') == preview.get('draft_preview')
        and current_audit.get('requirementsId') == planning_state.get('requirementsId')
        and (planning_state.get('currentDraftId') is None
             or current_audit.get('currentDraftId') == planning_state.get('currentDraftId')))


def _repair_cap_pause(failures):
    error = next((item for item in failures if isinstance(item, dict)
        and item.get('code') == 'repair_round_cap_reached'), None)
    return ((error.get('repair') or error.get('message') or
             'The candidate-changing repair limit was reached; the current draft and findings remain saved.')
            if error else None)


def _repair_capability_pause(planning_state, user_input=None):
    if user_input is not None:
        saved_reaudit = pending_reaudit(planning_state, user_input)
        if (isinstance(saved_reaudit, dict)
                and saved_reaudit.get('_internalAuditAction') == 'saved_candidate_revalidation'):
            return None
    if (planning_state.get('alternativeRepairTask') or planning_state.get('newInstructionPending')
            or planning_state.get('planningDecisionNeeded')):
        return None
    alternative = planning_state.get('alternativeRepairCapabilityUnresolved')
    draft = planning_state.get('repairCapabilityUnresolved')
    if alternative:
        subject, identity = 'Alternative', alternative.get('repairCandidateId', 'candidate')
        evidence = alternative
    elif draft:
        subject, identity = 'Draft', draft.get('currentDraftId', 'candidate')
        evidence = draft
    else:
        joint = planning_state.get('alternativeJointRepairUnresolved')
        if not joint:
            return None
        return (joint.get('reason', 'The bounded joint repair solve did not establish feasibility or infeasibility.')
            + ' The candidate and solver receipt are saved; no automatic retry was made. Type /continue for one bounded retry with a changed proposal.')
    if evidence.get('reason'):
        return evidence['reason']
    if evidence.get('assessmentUnavailable'):
        return (f'{subject} {identity} has an unresolved review capability result, but its current assessment could not be bound to the saved candidate. '
            'The finding and review error are saved; no repair or impossibility conclusion was made.')
    indexes = ', '.join(str(index) for index in evidence.get('findingIndexes', [])) or 'unknown'
    return (f'{subject} {identity} has review findings {indexes} that the supported repair contract cannot express. '
        'The candidate and review evidence are saved; no repair was attempted, and no impossibility was established.')


def _unchanged_repair_failure_pause(repair_task, feedback, messages, attempt_start_index=0):
    alternative_id = (repair_task or {}).get('repairCandidateId')
    if alternative_id:
        start = max(0, min(int(attempt_start_index or 0), len(messages)))
        feedback_status = feedback.get('attemptStatus')
        if (feedback.get('passed') is not False or feedback.get('repairCandidateId') != alternative_id
                or feedback_status not in ('repair_failed', 'repair_menu_infeasible') or not feedback.get('errors')):
            return None
        calls = {call.get('id'): call for message in messages[start:] if message.get('role') == 'assistant'
            for call in message.get('tool_calls', [])
            if call.get('function', {}).get('name') == 'repair_workout_alternative'}
        failures = 0
        seen_tool_call_ids = set()
        for message in messages[start:]:
            tool_call_id = message.get('tool_call_id')
            if message.get('role') != 'tool' or tool_call_id not in calls or tool_call_id in seen_tool_call_ids:
                continue
            seen_tool_call_ids.add(tool_call_id)
            try:
                arguments = json.loads(calls[tool_call_id].get('function', {}).get('arguments', '{}'))
                result = json.loads(message.get('content', '{}'))
            except (TypeError, ValueError):
                continue
            if (arguments.get('repairCandidateId') == alternative_id
                    and result.get('repairCandidateId') == alternative_id
                    and result.get('passed') is False and result.get('errors')):
                if feedback_status == 'repair_menu_infeasible':
                    current_solve = feedback.get('jointSolve') or {}
                    result_solve = result.get('jointSolve') or {}
                    problem_fingerprint = current_solve.get('problemFingerprint')
                    if (result.get('attemptStatus') == 'repair_menu_infeasible'
                            and problem_fingerprint and result_solve.get('problemFingerprint') == problem_fingerprint):
                        failures += 1
                elif result.get('attemptStatus') == 'repair_failed':
                    failures += 1
        if failures < 3:
            return None
        if feedback_status == 'repair_menu_infeasible':
            return (f'The same alternative exercise menu was proven infeasible three times for {alternative_id}; '
                    'the candidate and solver evidence are saved for a changed-menu retry.')
        return (f'Three alternative repair submissions failed before changing {alternative_id}; '
                'the candidate and findings are saved for a targeted retry.')

    receipt = feedback.get('coordinatedRepairReceipt') or {}
    base_id = (repair_task or {}).get('baseDraftId') or receipt.get('baseDraftId')
    current_id = feedback.get('currentDraftId') or receipt.get('currentDraftId')
    if not base_id or current_id != base_id or not (feedback.get('errors') or []):
        return None
    start = max(0, min(int(attempt_start_index or 0), len(messages)))
    repair_calls = {call.get('id'): call for message in messages[start:] if message.get('role') == 'assistant'
        for call in message.get('tool_calls', [])
        if call.get('function', {}).get('name') == 'audit_workout_plan'}
    failures = 0
    for message in messages[start:]:
        if message.get('role') != 'tool' or message.get('tool_call_id') not in repair_calls:
            continue
        call = repair_calls[message['tool_call_id']]
        try:
            arguments = json.loads(call.get('function', {}).get('arguments', '{}'))
            result = json.loads(message.get('content', '{}'))
        except (TypeError, ValueError):
            continue
        submitted = bool(arguments.get('workouts') or arguments.get('edits') or arguments.get('patch'))
        if (submitted and arguments.get('baseDraftId') == base_id and result.get('passed') is False
                and result.get('currentDraftId') == base_id and result.get('errors')):
            failures += 1
    if failures < 3:
        return None
    return (f'Three coordinated repair submissions failed without changing {base_id}; '
            'the candidate and findings are saved for a targeted retry.')


def _admit_repair_scope(function_args, repair_task, current_draft, messages, attempt_start_index,
                        max_repair_rounds, equipment=None, scope_validator=None, return_context=False,
                        submission_context=None, history_fingerprint=None):
    counts = _repair_attempt_counts(messages, attempt_start_index, equipment)
    attempts = counts['changed'] + counts['rejected']
    if attempts >= max_repair_rounds:
        raise PlanningInputError('repair_round_cap_reached', 'The repair attempt reached its submission limit.', '/edits',
            f'This attempt has used {attempts} of {max_repair_rounds} repair submissions: {counts["changed"]} changed the candidate and {counts["rejected"]} were rejected without changing it. Preserve the candidate and findings; report unresolved issues or propose a validated trade-off instead of repeating review.')
    validator = scope_validator or validate_repair_scope
    if function_args.get('patch') == []:
        raise PlanningInputError('empty_repair_noop', 'An empty edit cannot repair the saved draft.', '/edits',
            'Submit a concrete typed stable-reference edit for the current candidate. Internal revalidation is handled separately.')
    from .planning_tools import coordinated_repair_tool
    validate(function_args, coordinated_repair_tool(
        {**repair_task, 'currentDraft': current_draft})['function']['parameters'])
    selection = ('useSolverMenu' in function_args or (uses_menu_selection(repair_task)
        and 'sessionBlocks' in function_args))
    if 'edits' not in function_args and not selection:
        raise PlanningInputError('repair_edit_contract_required', 'A saved-draft edit requires typed stable references.', '/edits',
            'Submit the intended changes through WORKOUT_n and EXERCISE_n edits. Raw patches are reserved for internal revalidation.')
    from .planning_tools import compile_coordinated_repair, _stable_draft_references, library_fingerprint
    _, approved_record = _latest_result(messages, 'set_workout_requirements')
    compiler_task = {**repair_task, 'requirements': approved_record.get('requirements', {}),
        'equipmentIds': [item.get('id') for item in (equipment or {}).get('equipments', []) if item.get('id')],
        'recipeDefinitions': {f'LIBRARY_{index}': definition for index, definition in enumerate(
            sorted((equipment or {}).get('exerciseDefinitions', []), key=lambda item: item['id']))}}
    compiler_draft = current_draft
    compiled, operation_refs, reference_map = compile_coordinated_repair(
        function_args, compiler_task, compiler_draft, return_reference_map=True,
        proposal_context=submission_context)
    typed_edits = copy.deepcopy(reference_map.get('composedEdits', function_args.get('edits', {})))
    from .repair_contract import (RepairContractError, build_repair_contract,
        carry_repair_contract, pending_redistribution_contract, repair_contract_errors,
        redistribution_recipe_signature, validated_repair_contract)
    redistribution_manifest = copy.deepcopy(reference_map.get('redistributionManifest', []))
    objectives = [objective for group in (repair_task.get('findingsAssessment') or {}).get('groups', [])
        if group.get('disposition') == 'repair'
        for objective in group.get('repairObjectives', [])]
    try:
        repair_contract = build_repair_contract(objectives, compiler_draft,
            approved_record.get('requirements', {}), redistribution_manifest,
            requirements_id=repair_task.get('requirementsId'))
    except RepairContractError as error:
        raise PlanningInputError(error.code, str(error), error.path,
            'Correct the typed repair against the unchanged source candidate and its structured outcome; do not relax approved requirements.') from error
    from .json_patching import apply_json_patch
    proposed_draft = apply_json_patch(compiler_draft, compiled['patch'])
    _, prior_audit = latest_draft_audit(messages, current_draft)
    from .review_assessment import assessment_validation_context, reviewed_candidate_matches
    prior_contract = validated_repair_contract(prior_audit, messages)
    prior_assessment_context = assessment_validation_context(compiler_draft,
        approved_record.get('requirements', {}), equipment or {},
        approved_record.get('restrictionPolicy', {}))
    prior_reviewed = bool(prior_contract and reviewed_candidate_matches(prior_audit, compiler_draft,
        repair_task.get('requirementsId'), prior_assessment_context))
    pending_contract = None
    if not prior_reviewed:
        pending_contract = pending_redistribution_contract(prior_audit, compiler_draft,
            requirements_id=repair_task.get('requirementsId'),
            library_fingerprint=library_fingerprint(equipment or {}),
            history_fingerprint=history_fingerprint,
            source_draft_id=repair_task.get('baseDraftId'))
        if pending_contract:
            prior_contract = pending_contract
            prior_reviewed = False
        else:
            prior_contract = None
    if prior_contract and (prior_reviewed or pending_contract):
        # A new reviewed intent may replace its recipe, not unrelated conserved doses.
        if prior_reviewed:
            before_refs = _stable_draft_references(compiler_draft)[1]
            replaced_recipes = set()
            updates = {item['exerciseRef']: item for item in typed_edits.get('exerciseUpdates', [])}
            for reference in set(updates) | set(typed_edits.get('exerciseRemovals', [])):
                day, index = before_refs[reference]
                before = compiler_draft['workouts'][day]['exercises'][index]
                after = copy.deepcopy(before)
                update = updates.get(reference, {})
                after.update(update.get('setFields', {}))
                for field in update.get('removeOptionalFields', []):
                    after.pop(field, None)
                if (reference in typed_edits.get('exerciseRemovals', [])
                        or redistribution_recipe_signature(before) != redistribution_recipe_signature(after)):
                    replaced_recipes.add((redistribution_recipe_signature(before), day))
            prior_contract = copy.deepcopy(prior_contract)
            prior_contract['redistributions'] = [group for group in prior_contract.get('redistributions', [])
                if not any((group.get('recipeSignature') or redistribution_recipe_signature(group['recipe']), day)
                    in replaced_recipes for day in group['targetWorkoutIndexes'])]
    try:
        repair_contract = carry_repair_contract(prior_contract, repair_contract,
            compiler_draft, proposed_draft, requirements_id=repair_task.get('requirementsId'),
            workout_order=reference_map.get('composedEdits', {}).get('workoutOrder'))
    except RepairContractError as error:
        raise PlanningInputError(error.code, str(error), error.path,
            'Preserve the last validated redistribution outcome, or submit a new explicit typed redistribution for the same source recipe. Do not silently drop an approved repair outcome.') from error
    outcome_errors = repair_contract_errors(repair_contract, proposed_draft)
    if outcome_errors:
        first = outcome_errors[0]
        raise PlanningInputError(first['code'], first['message'], first.get('path', '/workouts'),
            'Revise the proposed structure so it preserves approved session coverage and satisfies every declared repair outcome before numerical solving.',
            errors=outcome_errors)
    scoped_task = copy.deepcopy(repair_task)
    scoped_task['_compiledRepairOperationRefs'] = operation_refs
    if selection and function_args.get('useSolverMenu'):
        # The compiler owns the full saved candidate; selecting it does not reconstruct omitted sessions.
        scoped_task.pop('omittedWorkoutReferences', None)
    admitted = validator(compiled, scoped_task, compiler_draft)
    if return_context:
        from .repair_capabilities import assessment_repairs_dimension
        return admitted, {
            'operationRefs': operation_refs,
            'exerciseRefsByWorkout': reference_map.get('exerciseRefsByWorkout', {}),
            'initialExerciseRefsByWorkout': reference_map.get('initialExerciseRefsByWorkout', {}),
            'workoutRefsByPosition': reference_map.get('workoutRefsByPosition', []),
            'initialDefinitionByExerciseRef': reference_map.get('initialDefinitionByExerciseRef', {}),
            'typedEdits': typed_edits,
            'repairContract': repair_contract,
            'selectionRepairAuthorized': assessment_repairs_dimension(
                repair_task.get('findingsAssessment'), 'exercise_selection'),
            'numericSolverMenuSelected': function_args.get('useSolverMenu') is True,
            'baseDraft': copy.deepcopy(compiler_draft),
        }
    return admitted


def _replacement_definition_types(equipment, planning_state, current_draft):
    definitions = sorted((equipment or {}).get('exerciseDefinitions', []), key=lambda item: item['id'])
    references = set(_retrieved_replacement_definition_references(planning_state))
    references.update(item.get('definition_id') for day in (current_draft or {}).get('workouts', [])
                      for item in day.get('exercises', []) if item.get('definition_id'))
    return {f'LIBRARY_{index}': definition.get('exerciseType') for index, definition in enumerate(definitions)
            if f'LIBRARY_{index}' in references and definition.get('exerciseType')}


def _coordinated_repair_receipt_context(repair_task, baseline_audit):
    repair_task = repair_task or {}
    assessment = repair_task.get('findingsAssessment') or {}
    input_hash = assessment.get('inputHash')
    baseline_audit = baseline_audit or {}
    prior_receipt = baseline_audit.get('coordinatedRepairReceipt')
    findings = repair_task.get('reviewFindings')
    expected_assessment_hash = None
    if input_hash and isinstance(findings, list):
        from .review_assessment import assessment_hash
        expected_assessment_hash = assessment_hash({'inputHash': input_hash, 'findings': findings})
    prior_matches = (isinstance(prior_receipt, dict)
        and prior_receipt.get('status') == 'rejected_before_materialization'
        and prior_receipt.get('requirementsId') == repair_task.get('requirementsId')
        and prior_receipt.get('baseDraftId') == repair_task.get('baseDraftId')
        and prior_receipt.get('currentDraftId') == repair_task.get('baseDraftId')
        and prior_receipt.get('reviewedDraftId') == repair_task.get('baseDraftId')
        and prior_receipt.get('assessmentInputHash') == input_hash
        and (not expected_assessment_hash
             or prior_receipt.get('assessmentHash') == expected_assessment_hash))

    def source_value(key, *fallback_keys):
        value = baseline_audit.get(key)
        if value is not None:
            return value
        review = baseline_audit.get('review')
        if isinstance(review, dict):
            review_key = {'reviewVersion': 'version', 'reviewInputHash': 'inputHash', 'requirementAssessments': 'requirementAssessments'}.get(key)
            if review_key and review.get(review_key) is not None:
                return review[review_key]
        if prior_matches:
            for fallback_key in (key, *fallback_keys):
                value = prior_receipt.get(fallback_key)
                if value is not None:
                    return value
        return None

    identity = {
        'assessmentInputHash': input_hash,
        'assessmentHash': expected_assessment_hash,
        'reviewVersion': source_value('reviewVersion'),
        'auditVersion': source_value('auditVersion'),
        'reviewInputHash': source_value('reviewInputHash'),
        'reviewedDraftId': source_value('assessmentDraftId', 'reviewedDraftId')
            or source_value('currentDraftId'),
        'libraryFingerprint': source_value('libraryFingerprint'),
        'historyFingerprint': source_value('historyFingerprint'),
        'resolvedDecisions': copy.deepcopy(source_value('resolvedDecisions') or {}),
    }
    requirement_assessments = source_value('requirementAssessments')
    if requirement_assessments is not None:
        identity['requirementAssessments'] = copy.deepcopy(requirement_assessments)
    return identity


def _format_timestamp(value: Optional[str]) -> str:
    if not value:
        return "unknown time"
    try:
        return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return value


def _format_json(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, indent=2, ensure_ascii=False)


def _build_initial_messages(
    base_system_prompt: str,
    provided_equipment: Optional[Dict[str, Any]],
    format_equipment_for_conversation,
    exercise_definitions: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    messages = [_message("system", content=base_system_prompt)]
    if provided_equipment:
        messages.append(
            _message(
                "system",
                content=format_equipment_for_conversation(provided_equipment),
            )
        )
    if exercise_definitions:
        messages.append(_message(
            "system",
            content=(
                f"A strict exercise library with {len(exercise_definitions)} definitions is loaded. "
                "It is the sole allowed movement source. Its metadata is available through the planning tools."
            ),
        ))
    return messages


def _library_inventory(payload):
    inventory = {}
    for group in ("equipments", "accessoryEquipments"):
        for item in payload.get(group, []):
            key = item.get("id") if isinstance(item, dict) else None
            if not key or key in inventory:
                raise ValueError(f"Missing or duplicate equipment id in {group}")
            inventory[key] = item
    return inventory


def _load_exercise_library_payload(filepath: str, equipment=None) -> Dict[str, Any]:
    from workout_history_mcp.loader import load_backup
    root = load_backup(filepath)
    payload = root
    if isinstance(root, dict) and isinstance(root.get("WorkoutStore"), dict):
        payload = root["WorkoutStore"]
    definitions = payload.get("exerciseDefinitions") if isinstance(payload, dict) else None
    if not isinstance(definitions, list):
        raise ValueError("expected a schema-v2 store or object containing exerciseDefinitions")
    if any(not isinstance(item, dict) or not item.get("id") for item in definitions):
        raise ValueError("every exercise definition must be an object with an id")
    movements = []
    if isinstance(root, dict):
        movements = root.get("exerciseMovements") or root.get("ExerciseMovements") or []
    from .recipe_contracts import apply_reviewed_exercise_annotations
    source = _library_inventory(payload)
    library = apply_reviewed_exercise_annotations({
        "exerciseDefinitions": definitions,
        "equipments": payload.get("equipments", []) if isinstance(payload, dict) else [],
        "accessoryEquipments": payload.get("accessoryEquipments", []) if isinstance(payload, dict) else [],
        "exerciseMovements": movements,
    })
    if equipment is not None:
        from .library_profiles import compatible
        current = _library_inventory(equipment)
        eligible = [row for row in library["exerciseDefinitions"] if compatible(row, current, source)]
        if not eligible:
            raise ValueError("No exercises remain for this equipment. Check the inventory or provide a broader library.")
        library.update(equipments=equipment.get("equipments", []),
                       accessoryEquipments=equipment.get("accessoryEquipments", []),
                       exerciseDefinitions=eligible)
    return library


def _load_exercise_definitions(filepath: str) -> List[Dict[str, Any]]:
    return _load_exercise_library_payload(filepath)["exerciseDefinitions"]


def _conversation_log_path(script_dir: str, conversation_id: str) -> str:
    short_cid = conversation_id[:8] if len(conversation_id) >= 8 else conversation_id
    return os.path.join(script_dir, "logs", f"conversation_{short_cid}.log")


def _create_logger(ConversationLogger, script_dir: str, conversation_id: str):
    log_path = _conversation_log_path(script_dir, conversation_id)
    log_dir = os.path.dirname(log_path)
    os.makedirs(log_dir, exist_ok=True)
    recover_transcript = os.path.isfile(log_path) and os.path.getsize(log_path) == 0
    logger = ConversationLogger(log_path)
    logger.log(f"Conversation logging started: {conversation_id}")
    if recover_transcript:
        from .conversation_store import load_conversation_record
        record = load_conversation_record(conversation_id, script_dir) or {}
        logger.log('Recovering empty log from saved conversation; original timestamps are included below.')
        for message in record.get('messages', []):
            if message.get('role') != 'system':
                logger.log(json.dumps(message, ensure_ascii=False))
    return logger, log_path


def _metadata_for_generation_result(
    generation_result: Dict[str, Any],
    log_path: Optional[str],
    previous_paths: Optional[List[str]] = None,
) -> Dict[str, Any]:
    filepath = generation_result.get("filepath")
    guidance_filepath = generation_result.get("guidance_filepath")
    generated_paths = list(previous_paths or [])
    for output_path in (filepath, guidance_filepath):
        if output_path and output_path not in generated_paths:
            generated_paths.append(output_path)
    return {
        "last_generation_result": {
            "success": bool(generation_result.get("success")),
            "filepath": filepath,
            "guidance_filepath": guidance_filepath,
            "error": generation_result.get("error"),
            "recorded_at": _timestamp_now(),
        },
        "generated_output_paths": generated_paths,
        "log_filename": os.path.basename(log_path) if log_path else None,
    }


def _render_turns(messages: List[Dict[str, Any]], logger) -> None:
    logger.log_print("")
    logger.log_print("=" * 70)
    logger.log_print("Conversation Turns")
    logger.log_print("=" * 70)

    visible_roles = {"system", "user", "assistant"}
    visible_messages = [
        message for message in messages
        if message.get("role") in visible_roles
        and (
            message.get("role") != "assistant"
            or message.get("content") not in (None, "")
            or message.get("tool_calls")
        )
    ]

    for index, message in enumerate(visible_messages, start=1):
        role = message.get("role", "unknown")
        timestamp = _format_timestamp(message.get("timestamp"))
        logger.log_print(f"[{index}] {role} | {timestamp}")

        content = message.get("content")
        if content is not None:
            if role == "assistant" and isinstance(content, str):
                if message.get('unvalidatedProposal'):
                    logger.log_print('[Unvalidated draft discussion; use the passing preview for actual prescriptions.]')
                print_markdown(content, logger)
            else:
                logger.log_print(_format_json(content))
        if role == "assistant" and message.get("tool_calls"):
            logger.log_print("[Tool call triggered]")
        for attachment in message.get('imageAttachments', []):
            logger.log_print(f'[Attached image: {attachment["name"]}]')

        logger.log_print("-" * 70)


def _ensure_tool_responses(messages: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], bool]:
    repaired = normalize_conversation_messages(messages)
    return repaired, repaired != messages


def _messages_for_api(messages: List[Dict[str, Any]], planning_enabled=False, training_history=None, provided_equipment=None) -> List[Dict[str, Any]]:
    repaired, _ = _ensure_tool_responses(messages)
    result = [{key: value for key, value in message.items() if key not in ("canonicalDraftPreview", "canonicalRequirementsPreview", "unvalidatedProposal", "userInteraction", "candidateMenuExpansionAttempt", "_internalAuditActions", "incumbentPlan", "planningIntent")}
              for message in repaired if message.get("role") != "emitter"]
    tool_names = {call["id"]: call["function"]["name"] for message in result
                  for call in message.get("tool_calls", [])}
    seen_entries = set()
    for message in result:
        name = tool_names.get(message.get("tool_call_id"))
        if training_history and name == "get_training_evidence":
            try:
                evidence = json.loads(message.get('content', ''))
                if evidence.get('historyFingerprint') != training_history.fingerprint:
                    message['content'] = json.dumps({'staleHistory': True, 'instruction': 'Retrieve current training evidence again.'})
                elif provided_equipment and hasattr(training_history,'refresh_evidence_metadata'):
                    message['content'] = json.dumps(training_history.refresh_evidence_metadata(evidence,provided_equipment),separators=(',',':'))
            except (TypeError, ValueError, AttributeError):
                pass
        if name not in ("audit_workout_plan", "search_exercise_library", "propose_workout_alternatives"):
            continue
        try:
            payload = json.loads(message.get("content", ""))
        except (ValueError, TypeError):
            continue
        if not isinstance(payload, dict):
            continue
        submitted_draft = payload.get('submittedDraft') if name == 'audit_workout_plan' else None
        if name == "audit_workout_plan" and "audit" in payload:
            audit = payload["audit"]
            compact = {key: payload[key] for key in ("passed", "requirementsId", "draftId", "currentDraftId", "auditVersion", "instruction", "libraryFingerprint", "historyFingerprint", "allowEducatedLoadGuesses", "resolvedDecisions", "planningOutcome", "automaticAllocation", "coordinatedJointPlanning", "repairContract", "jointPlanningStopped", "coordinatedRepairReceipt", "reviewFindings", "reviewChecklist", "candidateMenuExpansion") if key in payload}
            compact["errors"] = payload.get("errors", [])
            compact['reviewVersion'] = payload.get('review', {}).get('version', payload.get('reviewVersion'))
            compact['reviewInputHash'] = payload.get('review', {}).get('inputHash', payload.get('reviewInputHash'))
            compact['reviewWarnings'] = [f for f in payload.get('review', {}).get('findings', []) if f.get('severity') == 'warning']
            compact['reviewFindings'] = payload.get('review', {}).get('findings', payload.get('reviewFindings', []))
            assessment = payload.get('review', {}).get('assessment') or payload.get('findingsAssessment')
            compact['findingsAssessment'] = assessment
            if isinstance(payload.get('review', {}).get('assessment'), dict):
                compact['review'] = {key: copy.deepcopy(payload['review'][key]) for key in
                    ('version', 'inputHash', 'findings', 'assessment', 'requirementAssessments')
                    if key in payload['review']}
            compact['assessmentDraftId'] = (payload.get('assessmentDraftId') or
                (payload.get('currentDraftId') if assessment else None))
            if isinstance(payload.get('review', {}).get('findings'), list):
                compact['reviewFindings'] = payload['review']['findings']
            if payload.get('review', {}).get('followupReview'):
                compact['followupReview'] = payload['review']['followupReview']
            for key in ('reviewPending', 'previousReviewFindings'):
                if key in payload:
                    compact[key] = payload[key]
            compact["audit"] = {key: audit[key] for key in ("targets", "assumptions", "weeklyVolume") if key in audit}
            compact["audit"]["workouts"] = [
                {key: workout[key] for key in ("name", "volume", "contributions") if key in workout}
                for workout in audit.get("workouts", [])]
            payload = compact
        elif name == "propose_workout_alternatives":
            from .review_assessment import validate_assessment
            for field in ('alternativeRepairCandidates', 'proposals'):
                candidates = payload.get(field)
                if not isinstance(candidates, list):
                    continue
                for candidate in candidates:
                    review = candidate.get('review') if isinstance(candidate, dict) else None
                    if (not isinstance(review, dict)
                            or review.get('failure') or review.get('inProgress')):
                        continue
                    try:
                        assessment = validate_assessment(review)
                    except (KeyError, TypeError, ValueError):
                        continue
                    candidate['findingsAssessment'] = assessment
                    candidate['reviewFindings'] = review['findings']
        elif name == "search_exercise_library" and "results" in payload:
            payload = json.loads(json.dumps(payload))
            for query in payload["results"]:
                for index, exercise in enumerate(query.get("exercises", [])):
                    if training_history and payload.get('historyFingerprint') != training_history.fingerprint:
                        exercise.pop('trainingEvidence', None)
                    identity = (payload.get("libraryFingerprint"), exercise["id"])
                    if identity in seen_entries:
                        query["exercises"][index] = {"id": exercise["id"], "relevanceScore": exercise.get("relevanceScore")}
                    else:
                        seen_entries.add(identity)
        if name == 'audit_workout_plan':
            if isinstance(submitted_draft, dict):
                payload['materializedDraftId'] = payload.get('currentDraftId')
                if isinstance(submitted_draft.get('workouts'), list):
                    from .joint_planning import candidate_menu_fingerprint
                    payload['candidateMenuFingerprint'] = candidate_menu_fingerprint(submitted_draft['workouts'])
            payload.pop('submittedDraft', None)
        message["content"] = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    if planning_enabled:
        # Saved conversations may still contain superseded application prompts.
        result = [message for message in result if not (message.get('role') == 'system'
            and (message.get('content') or '').startswith(('You are a workout assistant.', 'A strict exercise library with ')))]
        result = focus_planner_context(result, repaired, provided_equipment,
            history_enabled=training_history is not None,
            history_fingerprint=getattr(training_history, 'fingerprint', None),
            history_identity_known=training_history is not None,
            training_history=training_history)
        if request_planning_state(result).get('metadataOnlyRepair'):
            return result
        result.append({"role": "system", "content": CANONICAL_PLANNING_INSTRUCTION})
        result.append({'role': 'system', 'content': 'Application auditPolicy (counting conventions and capability limits): '
            + json.dumps(audit_policy(available_muscle_targets(provided_equipment))) + '. Muscle credits use the selected library roles. Omit unspecified muscle targets; 0-0 is a prohibition. '
            'Apply auditPolicy.capabilityLimits when extracting targets or proposing choices.'})
        if not requirements_approved(messages):
            result.append({'role': 'system', 'content': 'Current stage: extract requirements only. Submit set_workout_requirements for independent review; Python displays the approval question. Planning starts after approval.'})
    if training_history:
        result.append({'role': 'system', 'content': HISTORY_PLANNING_INSTRUCTION + '\nCurrent history snapshot: ' + json.dumps(training_history.context())})
    if planning_enabled and any((m.get('content') or '').startswith('Current planning state') for m in result):
        # Keep invariant policy ahead of changing state so provider prefix caches can be reused.
        changing = [m for m in result if (m.get('content') or '').startswith('Current planning state')]
        fixed = [m for m in result if m.get('role') == 'system' and m not in changing]
        result = fixed + changing + [m for m in result if m.get('role') != 'system']
    images = image_message(requirement_sources(messages))
    if images:
        result = [{key: value for key, value in message.items() if key != 'imageAttachments'} for message in result]
        result.extend(images)
    return [{key: value for key, value in message.items() if key != 'userMemory'} for message in result]


def _show_commands(logger) -> None:
    logger.log_print("Commands:")
    logger.log_print("  • Type normal messages to chat with the assistant")
    logger.log_print("  • Type /ml (or /multiline) to enter multi-line mode, finish with a line containing /end")
    logger.log_print("  • Type /generate or /generate <prompt> to generate workout JSON")
    logger.log_print("  • Type /resume to reopen a saved conversation and show all stored turns")
    logger.log_print('  • Type /edit [latest|conversation_id|plan.json|messages.json] to edit a separate copy of a saved plan')
    logger.log_print("  • Type /resume-progress to resume an interrupted generation directly")
    logger.log_print("  • Type /memory to inspect user facts, /memory reload, or /memory forget <fact-id>")
    logger.log_print("  • Type /list-progress to list all saved generation progress")
    logger.log_print("  • Type /list-conversations to list saved conversations")
    logger.log_print("  • Type /resume-conversation <conversation_id> to reopen a conversation and show all stored turns")
    logger.log_print("  • Type /show-turns [conversation_id] to print exact stored turns")
    logger.log_print("  • Type /view to view the latest workout preview in a Markdown pager")
    logger.log_print("  • Type /usage to show cumulative API tokens and estimated model cost for this conversation")
    logger.log_print('  • Type /image <path> (also inside /ml) to attach a JPEG/PNG/GIF/WebP; /image clear to discard queued images')
    logger.log_print("  • Type /continue to resume a paused draft using saved lookups and audit feedback")
    logger.log_print("  • Type /clear-progress <session_id> to delete a progress file")
    logger.log_print("  • Type /exit to quit")
    logger.log_print("  • Type /clear to start a fresh conversation, or /clear keep-requirements to reuse approved requirements")
    logger.log_print("  • Press Ctrl+C during generation to cancel")


def _print_welcome(logger) -> None:
    logger.log_print("=" * 70)
    logger.log_print("Workout Assistant & Generator")
    logger.log_print("=" * 70)
    logger.log_print("")
    logger.log_print("This script is an AI-powered workout assistant that helps you:")
    logger.log_print("  • Chat about workouts, exercises, and fitness goals")
    logger.log_print("  • Generate structured workout JSON files compatible with")
    logger.log_print("    the MyWorkoutAssistant app")
    logger.log_print("")
    logger.log_print("The assistant will ask you about:")
    logger.log_print("  • Your fitness goals and training preferences")
    logger.log_print("  • Available equipment (to suggest compatible exercises)")
    logger.log_print("")
    logger.log_print("The generated JSON includes:")
    logger.log_print("  • Complete workout definitions with exercises, sets, and rest periods")
    logger.log_print("  • Equipment configurations (barbells, dumbbells, machines, etc.)")
    logger.log_print("  • Exercise details (reps, weights, muscle groups, progression settings)")
    logger.log_print("  • Validated against a comprehensive JSON schema")
    logger.log_print("")
    _show_commands(logger)
    logger.log_print("")
    logger.log_print("=" * 70)
    logger.log_print("")


def handle_function_call(
    client,
    messages,
    function_name,
    function_args,
    provided_equipment=None,
    logger=None,
    script_dir=None,
    deps=None,
    force_use_reasoner=None,
    allow_educated_load_guesses=True,
    training_history=None,
    progress=None,
    checkpoint=None,
    coordinated_repair=False,
    alternative_repair_task=None,
    preserve_prior_menu=False,
):
    from .generation_pipeline import execute_workout_generation
    if deps is not None:
        execute_workout_generation = deps.execute_workout_generation
    """
    Handle function call execution.

    Returns:
        dict: Result with keys:
            - result: The function result (formatted for assistant)
            - should_exit: bool indicating if conversation should end
            - generation_result: Optional raw generation result
    """

    def _last_user_message_content():
        for message in reversed(messages):
            if message.get("role") == "user":
                return '' if message.get('imageAttachments') else (message.get("content") or "").strip()
        return ""

    if function_name == 'ask_user':
        question = clarification_question(function_args)
        return {'result': json.dumps({'userQuestion': question}), 'waiting_for_user': True,
                'should_exit': False, 'generation_result': None}

    if function_name == "generate_workout":
        last_user_index = next((i for i in range(len(messages) - 1, -1, -1) if messages[i].get("role") == "user"), -1)
        for message in messages[last_user_index + 1:]:
            if message.get("role") == "tool":
                try:
                    feedback = json.loads(message.get("content") or "{}")
                except (TypeError, ValueError):
                    continue
                if isinstance(feedback, dict) and feedback.get("requires_plan_revision"):
                    return {"result": "Generation blocked: show the revised preview and wait for a fresh CONFIRM GENERATE.",
                            "should_exit": False, "generation_result": None}
        last_user_message = _last_user_message_content()
        if last_user_message != EXACT_GENERATION_CONFIRMATION:
            return {
                "result": (
                    "Workout generation blocked. "
                    f"Wait for the user to reply with exactly {EXACT_GENERATION_CONFIRMATION!r} "
                    "before calling generate_workout."
                ),
                "should_exit": False,
                "generation_result": None,
            }
        library = (provided_equipment or {}).get("exerciseDefinitions")
        if library:
            try:
                snapshot = confirmed_draft(messages, provided_equipment, allow_educated_load_guesses, require_confirmation=True)
                review_followup_instructions(client, snapshot, messages, provided_equipment, training_history, logger)
                if training_history and (snapshot.get('historyFingerprint') != training_history.fingerprint
                    or training_history.unreviewed(snapshot['planIndex'], messages, provided_equipment)
                    or training_history.load_suitability_errors(snapshot['planIndex'], messages, provided_equipment)):
                    raise ValueError('Review current training evidence and re-audit the draft before confirming generation.')
            except ValueError as error:
                feedback = planning_tool_failure("generate_workout", error)
                feedback["requires_plan_revision"] = True
                return {
                    "result": json.dumps(feedback, ensure_ascii=False), "continue_planning": True,
                    "should_exit": False, "generation_result": None,
                }
        custom_prompt = function_args.get("custom_prompt", "")
        generation_result = execute_workout_generation(
            client,
            messages,
            custom_prompt,
            None,
            provided_equipment,
            logger,
            script_dir,
            force_use_reasoner=force_use_reasoner,
            allow_educated_load_guesses=allow_educated_load_guesses,
            training_history=training_history,
        )

        if generation_result["success"]:
            for emitter_turn in generation_result.get("emitter_conversations", []):
                messages.append(
                    _message(
                        "emitter",
                        step=emitter_turn["step"],
                        item_id=emitter_turn["item_id"],
                        request_messages=emitter_turn["request_messages"],
                        response_content=emitter_turn["response_content"],
                    )
                )
            if generation_result["filepath"]:
                result_message = (
                    f"Workout generated successfully and saved to: {generation_result['filepath']}"
                )
                if generation_result.get("guidance_filepath"):
                    result_message += f"\nManual program guidance saved to: {generation_result['guidance_filepath']}"
            else:
                result_message = "Workout generated successfully (but file save failed - check output above)"
        else:
            result_message = f"Workout generation failed: {generation_result.get('error', 'Unknown error')}"
            if generation_result.get("requires_plan_revision"):
                programming_audit = generation_result.get("programming_audit")
                if isinstance(programming_audit, dict):
                    result_message = json.dumps({
                        "requires_plan_revision": True,
                        "instruction": "Revise the plan using this deterministic audit. Keep the user's agreed goals and equipment restrictions. You may change exercises, pairings and prescriptions as needed. Validate library selection, show the entire revised preview, and obtain a NEW CONFIRM GENERATE before regenerating. If goals cannot be met, explain the conflict and ask the user to resolve it; never silently relax them.",
                        "audit": programming_audit,
                    }, ensure_ascii=False)
                else:
                    result_message += (
                        ". No programming audit was produced. Report this internal failure and pause; "
                        "do not revise the approved plan without a deterministic audit."
                    )

        return {
            "result": result_message,
            "should_exit": False,
            "generation_result": generation_result,
        }

    if function_name == 'record_planning_decisions':
        result = record_planning_decisions(client, function_args, messages, logger, progress, equipment=provided_equipment)
        if result.get('passed'):
            from .user_memory_context import persist_reviewed_setup_facts
            persist_reviewed_setup_facts(messages, result, provided_equipment or {})
        return {'result': json.dumps(result, ensure_ascii=False), 'should_exit': False, 'generation_result': None,
                'decision_preview': ('Recorded planning choices:\n' + render_decisions(result['decisions'])) if result['passed'] and not result.get('cached') else None}

    if function_name == "set_workout_requirements":
        arguments = dict(function_args)
        decisions = arguments.pop('planningDecisions', None)
        result = set_workout_requirements(arguments, messages, provided_equipment or {}, client, progress)
        review_options = {'equipment': provided_equipment}
        if decisions is not None:
            review_options['planning_decisions'] = decisions
        result = review_requirements(client, result, messages, logger, progress, **review_options)
        if result.get('passed'):
            from .user_memory_context import persist_reviewed_setup_facts
            persist_reviewed_setup_facts(messages, result, provided_equipment or {})
        if not result['passed']:
            if result.get('requirementsReviewQuestion'):
                result['userQuestion'] = result['requirementsReviewQuestion']
                return {'result': json.dumps(result, ensure_ascii=False), 'waiting_for_user': True,
                        'requirements_review_findings': result.get('errors', []),
                        'should_exit': False, 'generation_result': None}
            return {'result': json.dumps(result, ensure_ascii=False), 'should_exit': False, 'generation_result': None}
        pending = not requirements_approved(messages, result)
        return {"result": json.dumps(result, ensure_ascii=False), "requirements_preview": result["requirementsPreview"] if pending else None,
                "requirements_pending": pending, "requirements_id": result['requirementsId'],
                "should_exit": False, "generation_result": None}

    if function_name == 'propose_workout_alternatives':
        if function_args.get('staleAlternativeAssessment'):
            from .conflict_resolution import CONFLICT_RESOLUTION_VERSION, latest_candidate_diagnosis
            _, previous = latest_candidate_diagnosis(
                messages, function_args.get('requirementsId'), function_args.get('baseDraftId'))
            requested_candidate_id = function_args.get('repairCandidateId')
            candidate = None
            calls = {call.get('id'): call.get('function', {}).get('name')
                for message in messages for call in message.get('tool_calls', [])}
            for message in reversed(messages):
                if (message.get('role') != 'tool' or calls.get(message.get('tool_call_id')) not in
                        ('propose_workout_alternatives', 'repair_workout_alternative')):
                    continue
                try:
                    saved = json.loads(message.get('content') or '{}')
                except (ValueError, TypeError):
                    continue
                if not isinstance(saved, dict):
                    continue
                # Failed admission and infeasible solves retain the rejected
                # proposal for correction, never as the input to review.
                if (calls[message['tool_call_id']] == 'repair_workout_alternative'
                        and saved.get('attemptStatus') not in ('repair_review_failed', 'review_timeout', 'review_pending')):
                    continue
                snapshots = [saved.get('candidateSnapshot'), *saved.get('alternativeRepairCandidates', [])]
                candidate = next((item for item in snapshots if isinstance(item, dict)
                    and item.get('repairCandidateId') == requested_candidate_id), None)
                if candidate is not None:
                    break
            if candidate is None:
                candidate = next((item for item in previous.get('alternativeRepairCandidates', [])
                    if item.get('repairCandidateId') == requested_candidate_id), None)
            if candidate is not None:
                source_candidate_id = candidate.get('diagnosisCandidateId') or requested_candidate_id
                from .alternative_repair import refresh_candidate_assessment
                candidate = copy.deepcopy(candidate)
                # Legacy candidates inherit authority only from their own current diagnosis.
                if (candidate.get('diagnosisVersion') is None
                        and previous.get('diagnosisVersion') == CONFLICT_RESOLUTION_VERSION
                        and previous.get('requirementsId') == function_args.get('requirementsId')
                        and previous.get('baseDraftId') == function_args.get('baseDraftId')
                        and source_candidate_id and any(item.get('repairCandidateId') == source_candidate_id
                            for item in previous.get('alternativeRepairCandidates', []))):
                    candidate['diagnosisVersion'] = previous['diagnosisVersion']
                refreshed = refresh_candidate_assessment(candidate, messages, provided_equipment or {},
                    training_history, allow_educated_load_guesses, client, logger, progress)
                refreshed_candidate = copy.deepcopy(refreshed['candidate'])
                result = copy.deepcopy(previous)
                refreshed_candidate['diagnosisCandidateId'] = (candidate.get('diagnosisCandidateId')
                    or source_candidate_id or candidate['repairCandidateId'])
                result['alternativeRepairCandidates'] = [copy.deepcopy(item)
                    for item in previous.get('alternativeRepairCandidates', [])
                    if item.get('repairCandidateId') not in (requested_candidate_id, source_candidate_id)] + [refreshed_candidate]
                result['assessmentRefresh'] = {'status': refreshed['status'],
                    'repairCandidateId': candidate['repairCandidateId'],
                    **({'reason': refreshed['reason']} if refreshed.get('reason') else {})}
                previews = []
                if refreshed['status'] == 'proposal_ready':
                    proposal = refreshed['proposal']
                    result.update(passed=True, outcome='alternatives_ready', proposals=[proposal], errors=[],
                        instruction='The saved alternative passed the current numerical audit and independent review. Show the exact validated proposal and wait for explicit approval.',
                        reason='The alternative passed full numerical audit and a fresh independent review. It still requires explicit user approval.',
                        jointPlanningStopped=False,
                        originalRequirementsHash=candidate['originalRequirementsHash'],
                        libraryFingerprint=candidate['libraryFingerprint'],
                        trainingHistoryFingerprint=candidate['trainingHistoryFingerprint'],
                        approvalInstruction='No proposal changes the active requirements until its exact proposalId is explicitly approved.')
                    from .conflict_resolution import render_alternative_preview
                    previews = [{'id': proposal['proposalId'], 'text': render_alternative_preview(proposal)}]
                elif refreshed['status'] == 'refreshed':
                    result.update(passed=False, jointPlanningStopped=False,
                        errors=copy.deepcopy(refreshed_candidate.get('reviewErrors', [])),
                        instruction='Repair the saved alternative using its refreshed findings assessment; it remains unapproved.',
                        reason='The saved assessment is current; actionable findings require coordinated candidate repair.')
                elif refreshed['status'] != 'refreshed':
                    result.update(passed=False, outcome='unresolved', reason=refreshed.get('reason',
                        'The saved alternative assessment remains unresolved; its requirements and candidate are unchanged.'))
                return {'result': json.dumps(result, ensure_ascii=False), 'alternative_previews': previews,
                    'should_exit': False, 'generation_result': None}

            raise ValueError('The requested saved candidate is unavailable. Restore its artifact before requesting a new audit and semantic review.')

        from .conflict_resolution import diagnose_conflict_and_propose
        from .conflict_resolution import CONFLICT_RESOLUTION_VERSION
        from .restriction_policy import effective_restrictions
        from .planning_tools import latest_draft_submission as resolve_latest_draft_submission, build_draft_plan, library_fingerprint, _fingerprint, render_draft, AUDIT_VERSION
        require_approved_requirements(messages)
        _, stored = _latest_result(messages, 'set_workout_requirements')
        draft, revision = resolve_latest_draft_submission(messages, provided_equipment)
        if function_args['requirementsId'] != stored['requirementsId'] or function_args['baseDraftId'] != revision:
            raise ValueError('Alternative diagnosis requires the current approved requirements and saved draft revision.')
        comparison_requested = ('comparisonConcernIds' in function_args
            or 'comparisonPriorities' in function_args)
        if comparison_requested and 'repairCandidateId' in function_args:
            raise ValueError('Preference comparison requires the current saved reviewed workout, not a hypothetical repair candidate.')
        candidate_scope = None
        candidate_program_guidance = None
        candidate_proof = None
        source_validation = None
        if 'repairCandidateId' in function_args:
            expected_keys = {'requirementsId', 'baseDraftId', 'repairCandidateId',
                'submittedMenuFingerprint', 'feasibilityDomainFingerprint'}
            if set(function_args) != expected_keys:
                raise ValueError('Candidate-scoped diagnosis accepts only the saved candidate and proof identifiers.')
            from .joint_planning import (_repair_candidate_binding, candidate_menu_fingerprint,
                joint_problem_fingerprint, SELECTION_POLICY_VERSION)
            from .planning_decisions import resolved_decisions
            from .planning_tools import _fingerprint
            from .restriction_policy import effective_restrictions
            candidate = _repair_candidate_binding(messages, function_args['repairCandidateId'])
            if not isinstance(candidate, dict):
                raise ValueError('The saved hypothetical candidate for this conflict proof is unavailable.')
            current_history_fingerprint = getattr(training_history, 'fingerprint', None)
            current_decisions = resolved_decisions(messages)
            source_workouts = (draft or {}).get('workouts') or []
            candidate_binding_matches = (
                candidate.get('repairCandidateId') == function_args['repairCandidateId']
                and candidate.get('originalRequirementsId') == stored['requirementsId']
                and candidate.get('originalRequirementsHash') == _fingerprint(stored['requirements'])
                and candidate.get('sourceDraftId', candidate.get('baseDraftId')) == revision
                and candidate.get('sourceMenuFingerprint') == candidate_menu_fingerprint(source_workouts)
                and candidate.get('libraryFingerprint') == library_fingerprint(provided_equipment)
                and candidate.get('trainingHistoryFingerprint') == current_history_fingerprint
                and candidate.get('restrictionPolicy') == effective_restrictions(stored, provided_equipment)
                and isinstance(candidate.get('requirements'), dict)
                and isinstance(candidate.get('workouts'), list))
            if not candidate_binding_matches:
                raise ValueError('The saved alternative no longer matches the approved requirements, source draft, library, history, or decisions.')

            call_functions = {call.get('id'): call.get('function', {}) for message in messages
                for call in message.get('tool_calls', [])}
            from .json_patching import apply_json_patch
            failed_result = None
            for message in reversed(messages):
                function = call_functions.get(message.get('tool_call_id'), {})
                if message.get('role') != 'tool' or function.get('name') != 'repair_workout_alternative':
                    continue
                try:
                    payload = json.loads(message.get('content') or '{}')
                except (TypeError, ValueError):
                    continue
                if (not isinstance(payload, dict)
                        or payload.get('attemptStatus') != 'repair_menu_infeasible'
                        or payload.get('repairCandidateId') != candidate['repairCandidateId']
                        or payload.get('originalRequirementsId') != stored['requirementsId']
                        or payload.get('requirementsId') != candidate.get('requirementsId')
                        or payload.get('baseDraftId') != revision):
                    continue
                snapshot = payload.get('candidateSnapshot')
                proof = payload.get('jointSolve')
                if (not isinstance(snapshot, dict) or not isinstance(proof, dict)
                        or proof.get('status') != 'infeasible' or proof.get('rejectedOptionExamples')
                        or proof.get('preserveSourceSelection') is not True
                        or proof.get('selectionPolicyVersion') != SELECTION_POLICY_VERSION
                        or proof.get('feasibilityDomainFingerprint') != function_args['feasibilityDomainFingerprint']):
                    continue
                identity_keys = ('repairCandidateId', 'originalRequirementsId', 'originalRequirementsHash',
                    'requirementsId', 'sourceDraftId', 'sourceMenuFingerprint', 'libraryFingerprint',
                    'trainingHistoryFingerprint', 'restrictionPolicy', 'requirements', 'workouts', 'candidateName')
                if any(snapshot.get(key, snapshot.get('baseDraftId') if key == 'sourceDraftId' else None)
                        != candidate.get(key, candidate.get('baseDraftId') if key == 'sourceDraftId' else None)
                        for key in identity_keys):
                    continue
                if snapshot.get('programGuidance', '') != candidate.get('programGuidance', ''):
                    continue
                if snapshot.get('resolvedDecisions', {}) != current_decisions:
                    continue
                failed_workouts = payload.get('workouts')
                if not isinstance(failed_workouts, list):
                    continue
                submitted_fingerprint = candidate_menu_fingerprint(failed_workouts)
                if (payload.get('submittedMenuFingerprint') != function_args['submittedMenuFingerprint']
                        or submitted_fingerprint != function_args['submittedMenuFingerprint']
                        or payload.get('libraryFingerprint') != candidate['libraryFingerprint']
                        or payload.get('trainingHistoryFingerprint') != current_history_fingerprint):
                    continue
                source_submission = {'requirementsId': candidate['requirementsId'],
                    'name': candidate.get('candidateName', 'Workout alternative'),
                    'workouts': copy.deepcopy(candidate['workouts'])}
                if isinstance(candidate.get('programGuidance'), str) and candidate['programGuidance'].strip():
                    source_submission['programGuidance'] = candidate['programGuidance']
                operations = payload.get('repairOperations')
                if not isinstance(operations, list):
                    continue
                try:
                    materialized = apply_json_patch(source_submission, operations)
                except (KeyError, TypeError, ValueError, IndexError):
                    continue
                if not isinstance(materialized, dict) or not isinstance(materialized.get('workouts'), list):
                    continue
                guide = materialized.get('programGuidance', '')
                if not isinstance(guide, str):
                    continue
                expected_problem = joint_problem_fingerprint(failed_workouts, candidate['requirements'],
                    provided_equipment, training_history, messages,
                    restriction_policy=candidate.get('restrictionPolicy', {}),
                    allow_educated_load_guesses=allow_educated_load_guesses,
                    preserve_source_selection=True)
                if proof.get('problemFingerprint') != expected_problem:
                    continue
                failed_result, candidate_proof = payload, proof
                candidate_program_guidance = guide
                break
            if failed_result is None:
                raise ValueError('The persisted infeasibility proof is stale or does not match the exact saved candidate and submitted menu.')
            # A numerical trade-off proof is meaningful only for a structurally complete
            # menu. The solver cannot add a missing movement role, so reject stale/broken
            # menus here before any conflict diagnosis can convert that defect into a
            # requirement relaxation proposal.
            from .repair_contract import build_repair_contract, repair_contract_errors
            try:
                saved_menu_contract = build_repair_contract([], {'workouts': failed_result['workouts']},
                    candidate['requirements'], [])
            except ValueError as error:
                structural_errors = [{'code': getattr(error, 'code', 'repair_contract_invalid'),
                    'path': getattr(error, 'path', '/workouts'), 'owner': 'structural_repair',
                    'message': str(error)}]
            else:
                structural_errors = repair_contract_errors(saved_menu_contract,
                    {'workouts': failed_result['workouts']})
                for error in structural_errors:
                    error['owner'] = 'structural_repair'
            if structural_errors:
                return {'result': json.dumps({
                    'passed': False, 'outcome': 'unresolved',
                    'attemptStatus': 'structural_menu_repair_required',
                    'requirementsId': stored['requirementsId'], 'baseDraftId': revision,
                    'diagnosisVersion': CONFLICT_RESOLUTION_VERSION,
                    'repairCandidateId': candidate['repairCandidateId'],
                    'libraryFingerprint': candidate['libraryFingerprint'],
                    'historyFingerprint': current_history_fingerprint,
                    'resolvedDecisions': copy.deepcopy(current_decisions),
                    'alternativeRepairCandidates': [copy.deepcopy(candidate)],
                    'jointPlanningStopped': False,
                    'submittedMenuFingerprint': function_args['submittedMenuFingerprint'],
                    'feasibilityDomainFingerprint': function_args['feasibilityDomainFingerprint'],
                    'jointSolve': copy.deepcopy(candidate_proof),
                    'errors': structural_errors,
                    'instruction': ('The saved failed menu does not satisfy its candidate session coverage or session-count structure. '
                        'Repair that menu first; this receipt cannot support requirement trade-off diagnosis.'),
                    'reason': ('Structural candidate-menu defects make the saved infeasibility proof unusable for trade-off diagnosis. '
                        'No requirement conflict was established.')}, ensure_ascii=False),
                    'should_exit': False, 'generation_result': None}
            # The source draft can predate newly approved requirements; validate it without committing a revision.
            source_audit = audit_workout_plan({**copy.deepcopy(draft), 'requirementsId': stored['requirementsId']},
                provided_equipment, messages, allow_educated_load_guesses, training_history)
            source_validation = {'sourceDraftId': revision, 'requirementsId': source_audit['requirementsId'],
                'draftId': source_audit['draftId'], 'auditVersion': source_audit['auditVersion'],
                'libraryFingerprint': source_audit['libraryFingerprint'],
                'historyFingerprint': current_history_fingerprint,
                'resolvedDecisions': copy.deepcopy(current_decisions),
                'passed': source_audit['passed'], 'errors': copy.deepcopy(source_audit['errors'])}
            candidate = copy.deepcopy(candidate)
            candidate['resolvedDecisions'] = copy.deepcopy(current_decisions)
            workouts = copy.deepcopy(failed_result['workouts'])
            candidate_scope = {
                'requirementsId': stored['requirementsId'], 'baseDraftId': revision,
                'repairCandidateId': candidate['repairCandidateId'],
                'candidateRequirementsId': candidate['requirementsId'],
                'sourceDraftId': candidate.get('sourceDraftId', candidate.get('baseDraftId')),
                'submittedMenuFingerprint': function_args['submittedMenuFingerprint'],
                'feasibilityDomainFingerprint': function_args['feasibilityDomainFingerprint'],
                'sourceMenuFingerprint': candidate['sourceMenuFingerprint'],
                'originalRequirements': copy.deepcopy(stored['requirements']),
                'originalRequirementsHash': candidate['originalRequirementsHash'],
                'priorChanges': copy.deepcopy(candidate.get('changes', [])),
                'programGuidance': candidate_program_guidance,
            }
            candidate_scope['candidateDiagnosisSource'] = {key: copy.deepcopy(candidate_scope[key])
                for key in ('requirementsId', 'baseDraftId', 'repairCandidateId', 'submittedMenuFingerprint',
                    'feasibilityDomainFingerprint', 'candidateRequirementsId', 'sourceDraftId', 'sourceMenuFingerprint')}
        else:
            workouts = function_args.get('workouts', (draft or {}).get('workouts'))
            if workouts != (draft or {}).get('workouts'):
                raise ValueError('Diagnose the saved candidate; audit substantive menu changes before proposing trade-offs.')
        allocation_conflict = None
        from .allocation import latest_allocation_conflict
        _, saved_allocation = latest_allocation_conflict(messages)
        _, current_audit = _latest_result(messages, 'audit_workout_plan')
        from .planning_decisions import resolved_decisions
        current_resolved_decisions = resolved_decisions(messages)
        unresolved_preferences = None
        preference_baseline = None
        if comparison_requested:
            from .plan_review import (_context as review_context, _review_base_hash,
                _review_checklist, _review_ledger_fingerprint, _review_input_hash,
                validate_review_subjects, _followup_context, _hash)
            from .review_assessment import validate_assessment
            from .user_interaction import preference_comparison_concerns, preference_comparison_priorities

            audit_index, baseline_result = _latest_result(messages, 'audit_workout_plan')
            baseline_review = baseline_result.get('review') if isinstance(baseline_result, dict) else None
            baseline_submission = baseline_result.get('submittedDraft') if isinstance(baseline_result, dict) else None
            baseline_joint = ((baseline_result.get('coordinatedJointPlanning')
                or baseline_result.get('automaticAllocation') or {}) if isinstance(baseline_result, dict) else {})
            if (audit_index < 0 or not isinstance(baseline_submission, dict)
                    or baseline_submission.get('workouts') != workouts
                    or baseline_submission.get('name', 'Workout') != (draft or {}).get('name', 'Workout')
                    or baseline_submission.get('programGuidance', '') != (draft or {}).get('programGuidance', '')
                    or baseline_submission.get('requirementsId') != stored['requirementsId']
                    or baseline_result.get('requirementsId') != stored['requirementsId']
                    or baseline_result.get('currentDraftId') != revision
                    or baseline_result.get('resolvedDecisions', {}) != current_resolved_decisions
                    or baseline_result.get('libraryFingerprint') != library_fingerprint(provided_equipment)
                    or baseline_result.get('historyFingerprint') != getattr(training_history, 'fingerprint', None)
                    or baseline_result.get('auditVersion') != AUDIT_VERSION
                    or type(baseline_result.get('allowEducatedLoadGuesses')) is not bool
                    or baseline_result.get('allowEducatedLoadGuesses') != allow_educated_load_guesses
                    or not isinstance(baseline_result.get('audit'), dict)
                    or baseline_result['audit'].get('errors')
                    or not isinstance(baseline_review, dict)
                    or baseline_review.get('failure') or baseline_review.get('inProgress')):
                raise ValueError('Preference comparison needs the exact current audited workout and its completed review receipt.')
            approved_order = stored['requirements'].get('objectiveOrder')
            if (baseline_joint.get('approvedObjectiveOrder') != approved_order
                    or 'sourceWorkingSetBudget' not in baseline_joint):
                raise ValueError('The current solver receipt does not match the approved priority order or source set budget.')
            from .joint_planning import _attempted_objective_order
            if baseline_joint.get('objectiveOrderUsed') != _attempted_objective_order(
                    approved_order, baseline_joint.get('objectiveProgress', [])):
                raise ValueError('The current solver receipt does not report execution in the approved priority order.')
            from .planning_tools import AUDIT_VERSION, build_draft_plan
            review_snapshot = copy.deepcopy(baseline_result)
            if not isinstance(review_snapshot.get('planIndex'), dict):
                review_snapshot['planIndex'] = build_draft_plan(baseline_submission, provided_equipment,
                    stored['requirements'], effective_restrictions(stored, provided_equipment))
                from .training_history import apply_native_load_calibration_policy
                apply_native_load_calibration_policy(review_snapshot['planIndex'], messages,
                    provided_equipment, getattr(training_history, 'fingerprint', None),
                    allow_educated_load_guesses=allow_educated_load_guesses)
            boundary = baseline_review.get('instructionBoundary')
            if type(boundary) is not int or not 0 <= boundary < len(messages):
                raise ValueError('The current review receipt has no valid source boundary.')
            checklist = _review_checklist(review_snapshot, messages)
            review_context = review_context(review_snapshot, messages, provided_equipment,
                training_history, boundary)
            ledger = {'reviewChecklist': checklist} if checklist else {}
            if (baseline_review.get('reviewBaseHash') != _review_base_hash(review_context)
                    or baseline_review.get('inputHash') != _review_input_hash(review_context, revision)
                    or baseline_review.get('reviewLedgerOutputFingerprint') != _review_ledger_fingerprint(ledger)
                    or baseline_review.get('reviewedArtifact') != review_context.get('finalArtifact')):
                raise ValueError('The current review no longer matches its artifact, source requirements, or finding ledger.')
            validate_assessment(baseline_review, review_context)
            validate_review_subjects(baseline_review, review_context)
            followup = _followup_context(review_snapshot, messages)
            if followup is not None:
                followup_review = baseline_review.get('followupReview', {})
                if (followup_review.get('version') != 1 or followup_review.get('inputHash') != _hash(followup)
                        or followup_review.get('failure') or followup_review.get('readOnly') is not True):
                    raise ValueError('New conversation instructions need a current read-only review before preference comparison.')
            review_payload = copy.deepcopy(baseline_review)
            review_payload['passed'] = baseline_result.get('passed') is True
            if isinstance(baseline_result.get('preview'), str):
                review_payload['preview'] = baseline_result['preview']
            requirements_body = stored['requirements']
            unresolved_preferences = []
            if 'comparisonConcernIds' in function_args:
                unresolved_preferences.extend(preference_comparison_concerns(
                    {'review': baseline_review, 'reviewChecklist': checklist}, requirements_body,
                    function_args['comparisonConcernIds'], review_checklist=checklist))
            if 'comparisonPriorities' in function_args:
                unresolved_preferences.extend(preference_comparison_priorities(
                    baseline_result, requirements_body, function_args['comparisonPriorities']))
            if not unresolved_preferences:
                raise ValueError('Select at least one current unresolved preference concern or approved priority to compare.')
            if not isinstance(baseline_joint.get('priorityExecution'), (dict, list)):
                raise ValueError('The current review receipt has no priority execution evidence for comparison.')
            preference_baseline = {'sessions': copy.deepcopy(baseline_submission['workouts']),
                'audit': copy.deepcopy(baseline_result['audit']), 'review': review_payload,
                'priorityExecution': copy.deepcopy(baseline_joint['priorityExecution']),
                'objectiveProgress': copy.deepcopy(baseline_joint.get('objectiveProgress', [])),
                'exerciseDistribution': copy.deepcopy(baseline_joint.get('exerciseDistribution')),
                'coverageBalance': copy.deepcopy(baseline_joint.get('coverageBalance')),
                'sourceWorkingSetBudget': copy.deepcopy(baseline_joint['sourceWorkingSetBudget'])}
            from .session_drafting import retained_worker_candidate_pool
            candidate_pool = retained_worker_candidate_pool(messages, baseline_submission,
                provided_equipment, getattr(training_history, 'fingerprint', None))
            if candidate_pool is not None:
                preference_baseline['candidatePool'] = candidate_pool
        candidate_conflict = saved_allocation.get('allocationConflict') if isinstance(saved_allocation, dict) else None
        if (isinstance(candidate_conflict, dict) and candidate_conflict.get('status') == 'infeasible'
                and candidate_conflict.get('requirementsId') == stored['requirementsId']
                and candidate_conflict.get('baseDraftId') == revision
                and current_audit.get('requirementsId') == stored['requirementsId']
                and current_audit.get('currentDraftId') == revision
                and candidate_conflict.get('libraryFingerprint') == library_fingerprint(provided_equipment)
                and candidate_conflict.get('historyFingerprint') == current_audit.get('historyFingerprint')
                and candidate_conflict.get('resolvedDecisions', {}) == current_audit.get('resolvedDecisions', {})):
            from .allocation import allocation_input_fingerprint
            current_fingerprint = allocation_input_fingerprint(draft, stored['requirementsId'], provided_equipment,
                history_fingerprint=current_audit.get('historyFingerprint'),
                resolved_decisions=current_audit.get('resolvedDecisions', {}),
                allow_educated_load_guesses=candidate_conflict.get('allowEducatedLoadGuesses', True),
                requirements=stored['requirements'])
            if current_fingerprint == candidate_conflict.get('conflictFingerprint'):
                allocation_conflict = copy.deepcopy(candidate_conflict)
        failed_alternative_candidates = []
        def review_candidate(sessions, variant, joint):
            identifier = 'PROPOSAL_' + _fingerprint(variant)[:20]
            from .requirement_accounting import relaxation_paths, pointer
            from .requirement_accounting import relaxation_rank_by_path
            source_ranks = relaxation_rank_by_path(stored['requirements'])
            changes = [{'path': path, 'from': pointer(stored['requirements'], path), 'to': pointer(variant, path)}
                       for path in relaxation_paths(stored['requirements'])
                       if pointer(stored['requirements'], path) != pointer(variant, path)]
            proposed = {**copy.deepcopy(stored), 'requirements': variant, 'requirementsId': identifier,
                        'proposedAlternative': {'originalRequirementsId': stored['requirementsId'],
                            'changes': changes, 'requiresUserApproval': True}}
            local = messages + [{'role': 'assistant', 'tool_calls': [{'id': 'hypothetical_requirements', 'type': 'function',
                'function': {'name': 'set_workout_requirements', 'arguments': json.dumps(variant)}}]},
                {'role': 'tool', 'tool_call_id': 'hypothetical_requirements', 'content': json.dumps(proposed)}]
            arguments = {'requirementsId': identifier, 'name': (draft or {}).get('name', 'Alternative'), 'workouts': sessions}
            source_program_guidance = (candidate_program_guidance if candidate_scope else
                (current_audit.get('submittedDraft') or {}).get('programGuidance', ''))
            if isinstance(source_program_guidance, str) and source_program_guidance.strip():
                arguments['programGuidance'] = source_program_guidance
            _, previous_proposals = _latest_result(messages, 'propose_workout_alternatives')
            previous_candidate = next((item for item in previous_proposals.get('alternativeRepairCandidates', [])
                if item.get('requirementsId') == identifier and item.get('baseDraftId') == revision
                and item.get('requirements') == variant and item.get('workouts') == sessions
                and item.get('programGuidance', '') == source_program_guidance
                and (not candidate_scope or item.get('candidateDiagnosisSource') == candidate_scope['candidateDiagnosisSource'])
                and item.get('libraryFingerprint') == library_fingerprint(provided_equipment)
                and item.get('trainingHistoryFingerprint') == getattr(training_history, 'fingerprint', None)
                and isinstance(item.get('review'), dict)), None)
            if previous_candidate:
                cached_review_call = 'cached_alternative_review_' + identifier
                local.extend([
                    {'role': 'assistant', 'tool_calls': [{'id': cached_review_call, 'type': 'function',
                        'function': {'name': 'audit_workout_plan', 'arguments': '{}'}}]},
                    {'role': 'tool', 'tool_call_id': cached_review_call, 'content': json.dumps({
                        'passed': False, 'requirementsId': identifier, 'currentDraftId': revision,
                        'submittedDraft': arguments, 'audit': copy.deepcopy(previous_candidate.get('audit', {})),
                        'review': copy.deepcopy(previous_candidate['review'])})},
                ])
            snapshot = {'passed': True, 'requirementsId': identifier, 'draftId': 'PROPOSED_' + _fingerprint(arguments),
                'submittedDraft': arguments, 'currentDraftId': revision, 'audit': joint['audit'], 'errors': [],
                'planIndex': build_draft_plan(arguments, provided_equipment, variant, effective_restrictions(stored, provided_equipment)),
                'coordinatedJointPlanning': {key: copy.deepcopy(value) for key, value in joint.items()
                    if key not in ('sessions', 'audit')},
                'auditVersion': AUDIT_VERSION,
                'libraryFingerprint': library_fingerprint(provided_equipment),
                'historyFingerprint': getattr(training_history, 'fingerprint', None),
                'allowEducatedLoadGuesses': allow_educated_load_guesses,
                'resolvedDecisions': copy.deepcopy(current_resolved_decisions)}
            from .training_history import apply_native_load_calibration_policy
            apply_native_load_calibration_policy(snapshot['planIndex'], local, provided_equipment,
                getattr(training_history, 'fingerprint', None),
                allow_educated_load_guesses=allow_educated_load_guesses)
            snapshot['preview'] = render_draft(snapshot['planIndex'], variant, joint['audit'],
                effective_restrictions(stored, provided_equipment), arguments)
            review = review_draft(client, snapshot, local, provided_equipment, training_history, logger, progress)
            review_receipt = review.get('review', {})
            if (review.get('passed') is not True and review_receipt.get('assessment')
                    and not review_receipt.get('failure') and not review_receipt.get('inProgress')):
                from .joint_planning import candidate_menu_fingerprint
                changes = [{'path': path, 'from': pointer(stored['requirements'], path), 'to': pointer(variant, path)}
                           for path in relaxation_paths(stored['requirements'])
                           if pointer(stored['requirements'], path) != pointer(variant, path)]
                candidate_core = {'requirementsId': identifier, 'baseDraftId': revision,
                    **({'programGuidance': source_program_guidance}
                        if isinstance(source_program_guidance, str) and source_program_guidance.strip() else {}),
                    'diagnosisVersion': CONFLICT_RESOLUTION_VERSION,
                    'reviewVersion': review_receipt.get('version'),
                    'originalRequirementsId': stored['requirementsId'],
                    'requirements': variant, 'workouts': sessions, 'candidateName': (draft or {}).get('name', 'Alternative'),
                    'changes': changes,
                    'restrictionPolicy': effective_restrictions(stored, provided_equipment),
                    **({'relaxationRanks': {change['path']: source_ranks[change['path']] for change in changes
                        if change['path'] in source_ranks}} if any(change['path'] in source_ranks for change in changes) else {}),
                    'audit': joint['audit'], 'review': review_receipt,
                    'originalRequirementsHash': _fingerprint(stored['requirements']),
                    'libraryFingerprint': library_fingerprint(provided_equipment),
                    'trainingHistoryFingerprint': getattr(training_history, 'fingerprint', None),
                    'resolvedDecisions': copy.deepcopy(current_resolved_decisions),
                    'sourceMenuFingerprint': (candidate_scope.get('sourceMenuFingerprint') if candidate_scope
                        else candidate_menu_fingerprint(workouts)),
                    'candidateMenuFingerprint': candidate_menu_fingerprint(sessions),
                    'problemFingerprint': joint.get('problemFingerprint'),
                    **({'sourceDraftId': revision,
                        'candidateDiagnosisSource': copy.deepcopy(candidate_scope['candidateDiagnosisSource']),
                        'parentRepairCandidateId': candidate_scope['repairCandidateId']}
                        if candidate_scope else {})}
                failed_alternative_candidates.append({
                    'repairCandidateId': 'REVISION_' + str(int(_fingerprint(candidate_core)[:12], 16)),
                    **copy.deepcopy(candidate_core), 'reviewErrors': copy.deepcopy(review.get('errors', []))})
            return review
        result = diagnose_conflict_and_propose(requirements_id=stored['requirementsId'], base_draft_id=revision,
            workouts=workouts, requirements=(candidate['requirements'] if candidate_scope else stored['requirements']), equipment=provided_equipment,
            restriction_policy=effective_restrictions(stored, provided_equipment), review_candidate=review_candidate,
            training_history=training_history, messages=messages, allow_educated_load_guesses=allow_educated_load_guesses,
            existing_conflict=(candidate_proof if candidate_scope else
                (_latest_result(messages, 'audit_workout_plan')[1].get('coordinatedJointPlanning')
                    or _latest_result(messages, 'audit_workout_plan')[1].get('automaticAllocation'))),
            allocation_conflict=allocation_conflict, candidate_scope=candidate_scope,
            unresolved_preferences=unresolved_preferences, preference_baseline=preference_baseline)
        result.setdefault('diagnosisVersion', CONFLICT_RESOLUTION_VERSION)
        result.setdefault('historyFingerprint', getattr(training_history, 'fingerprint', None))
        result.setdefault('libraryFingerprint', library_fingerprint(provided_equipment or {}))
        result.setdefault('resolvedDecisions', copy.deepcopy(current_resolved_decisions))
        from .conflict_resolution import render_alternative_preview
        result.setdefault('baseDraftId', revision)
        result.setdefault('requirementsId', stored['requirementsId'])
        if candidate_scope:
            result.setdefault('candidateDiagnosisSource', copy.deepcopy(candidate_scope['candidateDiagnosisSource']))
            result['candidateDiagnosisCandidate'] = copy.deepcopy(candidate)
            result['sourceValidation'] = source_validation
        if failed_alternative_candidates:
            result['alternativeRepairCandidates'] = failed_alternative_candidates[:2]
        if comparison_requested and not result.get('proposals'):
            result.update(passed=baseline_result.get('passed') is True,
                outcome='preference_comparison_unresolved', jointPlanningStopped=False,
                errors=copy.deepcopy(baseline_result.get('errors', [])),
                instruction=('The exact reviewed baseline and its existing review status remain unchanged. The optional comparison did not produce a '
                    'validated improvement; describe its reason without calling the baseline infeasible.'))
        elif not result.get('proposals'):
            from .repair_capabilities import has_unresolved_capabilities
            repairable_candidates = [candidate for candidate in failed_alternative_candidates[:2]
                if not has_unresolved_capabilities(candidate['review'].get('assessment'))
                and any(group.get('disposition') == 'repair'
                    for group in candidate['review'].get('assessment', {}).get('groups', []))]
            result.update(passed=False, jointPlanningStopped=not bool(repairable_candidates),
                instruction=('Continue with coordinated repair of the saved alternative and its current findings; '
                    'do not repeat conflict diagnosis or approve the candidate.' if repairable_candidates else
                    result.get('reason', 'No complete reviewed alternative was established.')),
                errors=([error for candidate in repairable_candidates for error in candidate.get('reviewErrors', [])]
                    if repairable_candidates else [{'code': 'joint_diagnosis_' + result['outcome'],
                        'owner': 'conflict_diagnosis', 'message': result.get('reason', result['outcome'])}]))
        previews = [{'id': proposal['proposalId'], 'text': render_alternative_preview(proposal)}
                    for proposal in result.get('proposals', [])]
        return {'result': json.dumps(result, ensure_ascii=False), 'alternative_previews': previews,
                'should_exit': False, 'generation_result': None,
                'decision_preview': None if previews else result.get('reason', result.get('outcome'))}

    if function_name == 'repair_workout_alternative':
        if not isinstance(alternative_repair_task, dict):
            raise ValueError('There is no current saved hypothetical alternative to repair.')
        from .alternative_repair import execute_repair
        result = execute_repair(function_args, alternative_repair_task, messages, provided_equipment or {},
            training_history, allow_educated_load_guesses, client, logger, progress)
        if isinstance(result, dict) and alternative_repair_task.get('trainingHistoryFingerprint') is not None:
            result['trainingHistoryFingerprint'] = alternative_repair_task['trainingHistoryFingerprint']
        _solver_menu_decline_question(result)
        previews = []
        if result.get('outcome') == 'alternatives_ready' and result.get('repairStatus') == 'repaired_and_reviewed':
            from .conflict_resolution import render_alternative_preview
            previews = [{'id': result['proposal']['proposalId'],
                'text': render_alternative_preview(result['proposal'])}]
        return {'result': json.dumps(result, ensure_ascii=False), 'alternative_previews': previews,
                'waiting_for_user': bool(result.get('userQuestion')),
                'should_exit': False, 'generation_result': None,
                'decision_preview': None if previews else result.get('reason', result.get('outcome'))}

    if function_name == 'accept_workout_alternative':
        from .conflict_resolution import accept_workout_alternative
        from .planning_tools import REQUIREMENTS_VERSION, available_muscle_targets
        _, stored = _latest_result(messages, 'set_workout_requirements')
        repair_index, repaired = _latest_result(messages, 'repair_workout_alternative')
        proposal_index, _ = _latest_result(messages, 'propose_workout_alternatives')
        if (repair_index > proposal_index and isinstance(repaired, dict) and repaired.get('outcome') == 'alternatives_ready'
                and repaired.get('repairStatus') == 'repaired_and_reviewed'
                and repaired.get('passed') is True and isinstance(repaired.get('proposal'), dict)):
            proposal = repaired['proposal']
            if proposal.get('proposalId') != function_args['proposalId']:
                raise ValueError('Only the latest repaired alternative can be approved.')
            proposals = {'outcome': 'alternatives_ready', 'requirementsId': stored['requirementsId'],
                'diagnosisVersion': proposal.get('diagnosisVersion'),
                'reviewVersion': proposal.get('reviewVersion'),
                'baseDraftId': proposal['baseDraftId'], 'originalRequirementsHash': proposal['originalRequirementsHash'],
                'libraryFingerprint': proposal['libraryFingerprint'],
                'trainingHistoryFingerprint': proposal['trainingHistoryFingerprint'], 'proposals': [proposal]}
            approval_messages = messages + [
                {'role': 'assistant', 'tool_calls': [{'id': 'repaired_alternative_acceptance', 'type': 'function',
                    'function': {'name': 'propose_workout_alternatives', 'arguments': '{}'}}]},
                {'role': 'tool', 'tool_call_id': 'repaired_alternative_acceptance', 'content': json.dumps(proposals)},
            ]
        else:
            _, proposals = _latest_result(messages, 'propose_workout_alternatives')
            approval_messages = messages
        accepted = accept_workout_alternative(proposal_id=function_args['proposalId'], proposal_result=proposals,
            messages=approval_messages, current_requirements=stored, equipment=provided_equipment, training_history=training_history)
        candidate = {**copy.deepcopy(stored), **accepted, 'requirementsVersion': REQUIREMENTS_VERSION,
            'sourceMessages': requirement_sources(messages), 'supportedMuscleTargets': available_muscle_targets(provided_equipment),
            'proposedAlternative': {'originalRequirementsId': stored['requirementsId'],
                'approvedAlternativeId': accepted['approvedAlternativeId'],
                'changes': next(p['changes'] for p in proposals['proposals'] if p['proposalId'] == accepted['approvedAlternativeId']),
                'requiresUserApproval': False}}
        candidate.pop('sourceReview', None)
        result = review_requirements(client, candidate, messages, logger, progress)
        return {'result': json.dumps(result, ensure_ascii=False), 'requirements_preview': result.get('requirementsPreview'),
                'requirements_id': result['requirementsId'], 'requirements_pending': False,
                'should_exit': False, 'generation_result': None}

    if function_name == "audit_workout_plan":
        _, stored_requirements = _latest_result(messages, 'set_workout_requirements')
        current_draft_before_audit, current_revision = latest_draft_submission(messages, provided_equipment or {})
        read_only_revalidation = _is_saved_draft_revalidation(function_args, {
            'requirementsApproved': requirements_approved(messages, stored_requirements),
            'requirementsId': stored_requirements.get('requirementsId'), 'currentDraftId': current_revision})
        if read_only_revalidation:
            function_args = {'requirementsId': function_args['requirementsId'],
                'baseDraftId': function_args['baseDraftId'], 'patch': []}
            coordinated_repair = False
        qualification = None
        if coordinated_repair:
            from .allocation import qualify_coordinated_candidate
            function_args, qualification = qualify_coordinated_candidate(client, function_args, provided_equipment or {},
                messages, training_history, logger,
                coordinated_repair_context=coordinated_repair if isinstance(coordinated_repair, dict) else None)
        from .repair_execution import semantic_selection_for_admitted_repair
        semantic_selection = semantic_selection_for_admitted_repair(
            function_args.get('workouts', []), provided_equipment or {}, messages,
            requirements_id=stored_requirements.get('requirementsId'),
            history_fingerprint=getattr(training_history, 'fingerprint', None),
            repair_context=coordinated_repair)
        semantic_selection_options = ({'semantic_selection': semantic_selection}
            if semantic_selection is not None else {})
        _, prior_candidate = _latest_result(messages, 'audit_workout_plan')
        worker_index, workers = _latest_result(messages, 'draft_workout_sessions')
        audit_index, prior_audit = _latest_result(messages, 'audit_workout_plan')
        worker_unresolved = workers.get('jointUnresolvedCandidate') or {}
        audit_unresolved = prior_audit.get('jointUnresolvedCandidate') or {}
        _, contract_owner = latest_draft_audit(messages, current_draft_before_audit)
        try:
            lineage_submission, _ = _resolve_draft_submission(
                function_args, messages, provided_equipment or {})
        except PlanningInputError:
            lineage_submission = None
        candidate_sources = ([('worker', worker_unresolved), ('audit', audit_unresolved)]
            if worker_index > audit_index else [('audit', audit_unresolved), ('worker', worker_unresolved)])
        retained_unresolved = None
        for candidate_source, unresolved_record in candidate_sources:
            if not unresolved_record or lineage_submission is None:
                continue
            unresolved_base_revision = current_revision
            if candidate_source == 'worker' and worker_index >= 0:
                # A failed coordinated solve can materialize the unchanged recipe
                # pool as REVISION_n. Validate it against the draft that existed
                # before recipe qualification, not that failure checkpoint revision.
                _, unresolved_base_revision = latest_draft_submission(
                    messages[:worker_index], provided_equipment or {})
            candidate = current_unresolved_joint_candidate(unresolved_record, stored_requirements,
                provided_equipment or {}, messages, training_history, unresolved_base_revision,
                allow_educated_load_guesses, expected_submission=lineage_submission)
            if (candidate and prior_candidate.get('recipeQualification')
                    and prior_candidate.get('recipeQualification') != candidate.get('recipeQualification')):
                continue
            if candidate:
                retained_unresolved = candidate
                break
        if not qualification and retained_unresolved:
            qualification = copy.deepcopy(retained_unresolved['recipeQualification'])
        if not qualification and prior_candidate.get('coordinatedCandidatePending'):
            qualification = prior_candidate.get('recipeQualification')
        if not coordinated_repair:
            comparison_gate = prior_candidate.get('jointPromotionGate') or {}
            gate_errors = set(comparison_gate.get('baselineAuditErrors', [])) | set(
                comparison_gate.get('candidateAuditErrors', []))
            prior_joint = (prior_candidate.get('coordinatedJointPlanning')
                or prior_candidate.get('automaticAllocation') or {})
            prior_draft = prior_candidate.get('submittedDraft') or {}
            from .joint_planning import prescription_fingerprint
            matched_code_selected_plan = bool(lineage_submission
                and prior_candidate.get('passed') is True
                and isinstance(prior_candidate.get('audit'), dict)
                and isinstance(prior_candidate.get('review'), dict)
                and prior_joint.get('feasible') is True
                and prior_joint.get('status') in ('feasible', 'optimal')
                and isinstance(prior_draft.get('workouts'), list)
                and prescription_fingerprint(prior_draft['workouts']) == prescription_fingerprint(
                    lineage_submission.get('workouts', []))
                and not prior_candidate.get('coordinatedCandidatePending')
                and not prior_candidate.get('jointPlanningStopped'))
            refresh_selected_context = ('exercise_outside_shared_qualification_union' in gate_errors
                or matched_code_selected_plan)
            if (refresh_selected_context and lineage_submission
                    and requirements_approved(messages, stored_requirements)):
                from .allocation import (qualify_coordinated_candidate,
                    recipe_qualification_is_current)
                candidate_qualification = qualification or prior_candidate.get('recipeQualification')
                if recipe_qualification_is_current(candidate_qualification, lineage_submission['workouts'],
                        stored_requirements, provided_equipment or {}, messages, training_history):
                    qualification = candidate_qualification
                else:
                    # A previous comparison can be incomparable only because its
                    # selected recipes were qualified under an older source context.
                    # Requalify this exact saved selection; the normal pending
                    # checkpoint below persists it before any joint solve.
                    function_args, qualification = qualify_coordinated_candidate(client, function_args,
                        provided_equipment or {}, messages, training_history, logger)
        try:
            result = audit_workout_plan(function_args, provided_equipment or {}, messages,
                allow_educated_load_guesses, training_history, **semantic_selection_options)
        except PlanningInputError as error:
            if not qualification:
                raise
            result = planning_tool_failure('audit_workout_plan', error, function_args)
            if not result.get('submittedDraft') and all(is_metadata_error(item) for item in result.get('errors', [])):
                from .planning_tools import latest_draft_submission as resolve_latest_draft_submission, library_fingerprint
                from .json_patching import apply_json_patch
                previous, revision = resolve_latest_draft_submission(messages, provided_equipment or {})
                candidate = (apply_json_patch(previous, function_args['patch']) if 'patch' in function_args else copy.deepcopy(function_args))
                result.update(submittedDraft=candidate, libraryFingerprint=library_fingerprint(provided_equipment or {}),
                    currentDraftId=(revision if candidate == previous else f'REVISION_{int(revision.removeprefix("REVISION_")) + 1}' if revision else 'REVISION_0'))
            from .planning_decisions import resolved_decisions
            from .review_assessment import latest_assessment
            result.update(requirementsId=function_args['requirementsId'],
                historyFingerprint=getattr(training_history, 'fingerprint', None), resolvedDecisions=resolved_decisions(messages),
                recipeQualification=qualification, coordinatedCandidatePending=True)
            result['findingsAssessment'] = latest_assessment(messages, result,
                stored_requirements.get('requirements'), provided_equipment or {})
            return {'result': json.dumps(result, ensure_ascii=False), 'draft_preview': None,
                    'should_exit': False, 'generation_result': None}
        repair_contract = (coordinated_repair.get('repairContract')
            if isinstance(coordinated_repair, dict) else None)
        inherited_contract_error = None
        if not repair_contract:
            from .planning_tools import library_fingerprint
            from .repair_contract import (RepairContractError, build_repair_contract,
                carry_repair_contract, validated_repair_contract)
            current_library_fingerprint = library_fingerprint(provided_equipment or {})
            current_history_fingerprint = getattr(training_history, 'fingerprint', None)
            contract_sources = [
                (contract_owner, contract_owner.get('submittedDraft')),
                (stored_requirements, {'workouts': stored_requirements.get('workouts')}
                    if isinstance(stored_requirements.get('workouts'), list) else None),
            ]
            for owner, before_draft in contract_sources:
                candidate_contract = validated_repair_contract(owner, messages) if isinstance(owner, dict) else None
                if not isinstance(candidate_contract, dict):
                    continue
                owner_requirements_id = owner.get('requirementsId')
                owner_library_fingerprint = owner.get('libraryFingerprint')
                owner_history_fingerprint = owner.get('historyFingerprint', owner.get('trainingHistoryFingerprint'))
                if (owner_requirements_id != result.get('requirementsId')
                        or candidate_contract.get('requirementsId') != result.get('requirementsId')
                        or owner_library_fingerprint != current_library_fingerprint
                        or owner_history_fingerprint != current_history_fingerprint
                        or not isinstance(before_draft, dict)
                        or not isinstance(before_draft.get('workouts'), list)):
                    continue
                try:
                    approved_requirements = (stored_requirements.get('requirements', {})
                        if isinstance(stored_requirements.get('requirements'), dict) else {})
                    fresh_invariants = build_repair_contract([], before_draft,
                        approved_requirements, [], requirements_id=result['requirementsId'])
                    repair_contract = carry_repair_contract(candidate_contract, fresh_invariants, before_draft,
                        result.get('submittedDraft', {}), requirements_id=result['requirementsId'])
                except RepairContractError as error:
                    inherited_contract_error = error
                break
        if repair_contract:
            result['repairContract'] = copy.deepcopy(repair_contract)
        if inherited_contract_error:
            result.update(passed=False, repairContract=copy.deepcopy(repair_contract or candidate_contract),
                errors=[*result.get('errors', []), {'code': inherited_contract_error.code,
                    'path': inherited_contract_error.path, 'owner': 'structural_repair',
                    'message': str(inherited_contract_error)}],
                instruction='The current draft no longer satisfies its previously validated repair outcome. Restore that outcome or submit an explicit replacement redistribution; numerical optimization cannot silently remove it.')
        if repair_contract:
            from .repair_contract import repair_contract_errors
            outcome_errors = repair_contract_errors(repair_contract, result.get('submittedDraft', {}))
            if outcome_errors:
                result.update(passed=False, repairContract=copy.deepcopy(repair_contract),
                    errors=[*result.get('errors', []), *outcome_errors],
                    instruction='The proposed repair failed its explicit outcome or approved structural invariants. Correct that structure before numerical solving or trade-off diagnosis.')
        retained_conflict = workers.get('jointConflictCandidate') or {}
        if retained_conflict:
            import hashlib
            from .joint_planning import prescription_fingerprint, SELECTION_POLICY_VERSION, joint_problem_fingerprint
            from .planning_tools import source_message_context, library_fingerprint
            valid_conflict = (retained_conflict.get('submission') == function_args
                and retained_conflict.get('requirementsId') == result['requirementsId']
                and retained_conflict.get('libraryFingerprint') == library_fingerprint(provided_equipment)
                and retained_conflict.get('historyFingerprint') == getattr(training_history, 'fingerprint', None)
                and retained_conflict.get('solvedPrescriptionHash') == prescription_fingerprint(function_args.get('workouts', []))
                and retained_conflict.get('sourceMessagesHash') == hashlib.sha256(json.dumps(source_message_context(requirement_sources(messages)), sort_keys=True).encode()).hexdigest()
                and retained_conflict.get('jointPlanning', {}).get('selectionPolicyVersion') == SELECTION_POLICY_VERSION
                and retained_conflict['jointPlanning'].get('problemFingerprint') == joint_problem_fingerprint(
                    function_args['workouts'], _latest_result(messages, 'set_workout_requirements')[1]['requirements'], provided_equipment,
                    training_history, messages, restriction_policy=_latest_result(messages, 'set_workout_requirements')[1].get('restrictionPolicy'),
                    allow_educated_load_guesses=allow_educated_load_guesses,
                    preserve_source_selection=True))
        else:
            valid_conflict = False
        from .joint_planning import JOINT_REPAIRABLE_AUDIT_ERRORS
        from .json_patching import collect_changed_json_paths
        changed_paths = collect_changed_json_paths(current_draft_before_audit or {}, result.get('submittedDraft') or {})
        from .allocation import reusable_joint_receipt, reusable_audited_joint_receipt
        from .repair_contract import redistribution_solver_constraints
        from .restriction_policy import effective_restrictions
        _, requirements = _latest_result(messages, 'set_workout_requirements')
        from .session_drafting import source_working_set_budget_for_worker
        worker_budget = source_working_set_budget_for_worker(
            messages, workers, provided_equipment or {}, getattr(training_history, 'fingerprint', None))
        submitted_draft = result.get('submittedDraft')
        reused_audit_proof = None
        if (result.get('passed') and isinstance(submitted_draft, dict)
                and isinstance(submitted_draft.get('workouts'), list)
                and isinstance(requirements, dict)
                and isinstance(requirements.get('requirements'), dict)):
            reused_audit_proof = reusable_audited_joint_receipt(contract_owner,
                result['requirementsId'], submitted_draft['workouts'], requirements['requirements'],
                provided_equipment or {}, messages, training_history,
                effective_restrictions(requirements, provided_equipment or {}),
                allow_educated_load_guesses,
                redistribution_constraints=redistribution_solver_constraints(repair_contract),
                source_working_set_budget=worker_budget)
        same_requirement_owner = (
            contract_owner.get('requirementsId') == result.get('requirementsId')
            and contract_owner.get('resolvedDecisions', {}) == result.get('resolvedDecisions', {}))
        order_only_repair = bool(result.get('passed')
            and isinstance(requirements, dict)
            and isinstance(requirements.get('requirements'), dict)
            and isinstance(current_draft_before_audit, dict)
            and isinstance(submitted_draft, dict)
            and isinstance(provided_equipment, dict)
            and contract_owner.get('libraryFingerprint') == result.get('libraryFingerprint'))
        if order_only_repair:
            from .programming_guidelines import is_canonical_execution_order_change
            order_only_repair = is_canonical_execution_order_change(
                current_draft_before_audit, submitted_draft, requirements['requirements'], provided_equipment)
        label_only_repair = (bool(changed_paths)
            and any(re.fullmatch(r'/workouts/\d+/(?:name|description)', path) for path in changed_paths)
            and all(re.fullmatch(r'/workouts/\d+/(?:name|description)', path) or path == '/requirementsId'
                for path in changed_paths))
        audit_only = (result.get('passed') and contract_owner.get('audit')
            and contract_owner.get('libraryFingerprint') == result.get('libraryFingerprint')
            and contract_owner.get('historyFingerprint') == getattr(training_history, 'fingerprint', None)
            and (same_requirement_owner or reused_audit_proof is not None)
            and not contract_owner.get('coordinatedCandidatePending')
            and not contract_owner.get('jointPlanningStopped')
            and (contract_owner.get('coordinatedJointPlanning') or {}).get('status') != 'unproven'
            and (order_only_repair or (reused_audit_proof is not None and label_only_repair)
                or all((re.fullmatch(r'/workouts/\d+/exercises/\d+/satisfiesCoverage(?:/.*)?', path)
                     or (path == '/requirementsId' and reused_audit_proof is not None))
                    for path in changed_paths)))
        from .repair_capabilities import exercise_selection_changed, preserve_source_selection_for_repair
        selection_repair = (isinstance(coordinated_repair, dict)
            and coordinated_repair.get('selectionRepairAuthorized') is True
            and isinstance(coordinated_repair.get('baseDraft'), dict)
            and exercise_selection_changed(coordinated_repair['baseDraft'].get('workouts', []),
                (result.get('submittedDraft') or {}).get('workouts', [])))
        preserve_selection = preserve_source_selection_for_repair(
            retained_unresolved.get('jointPlanning') if retained_unresolved else None,
            valid_carried_domain=retained_unresolved is not None,
            selection_repair=selection_repair)
        redistribution_requested = bool((repair_contract or {}).get('redistributions'))
        can_joint_solve = bool(qualification) or redistribution_requested
        if valid_conflict:
            result['coordinatedJointPlanning'] = copy.deepcopy(retained_conflict['jointPlanning'])
            result['recipeQualification'] = copy.deepcopy(retained_conflict['recipeQualification'])
            result['jointPlanningStopped'] = True
        elif audit_only:
            # Validating coverage or the same draft must not silently rewrite prescriptions.
            if not changed_paths and contract_owner.get('recipeQualification'):
                qualification = copy.deepcopy(contract_owner['recipeQualification'])
            if reused_audit_proof:
                result['coordinatedJointPlanning'] = {**reused_audit_proof,
                    'reusedForValidatedCandidate': True,
                    'instruction': ('The unchanged candidate passed the production audit and retains its prior '
                        'validated prescription objectives; no new optimization claim was made.')}
        elif can_joint_solve and (result.get('passed') or (
                result.get('errors') and all(error.get('code') in JOINT_REPAIRABLE_AUDIT_ERRORS
                    or error.get('code') == 'execution_rest' for error in result['errors']))):
            _, requirements = _latest_result(messages, 'set_workout_requirements')
            from .allocation import reusable_joint_receipt
            from .repair_contract import redistribution_solver_constraints
            reused = reusable_joint_receipt(contract_owner,
                result['requirementsId'], result['submittedDraft']['workouts'], requirements['requirements'],
                provided_equipment or {}, messages, training_history, requirements.get('restrictionPolicy'),
                allow_educated_load_guesses, preserve_source_selection=preserve_selection,
                redistribution_constraints=redistribution_solver_constraints(repair_contract))
            if reused:
                result['coordinatedJointPlanning'] = {**reused,
                    'reusedForValidatedCandidate': True,
                    'instruction': 'The current candidate passed the production audit and retains the prior validated prescription objectives; no new optimization claim was made.'}
            else:
                from .joint_planning import prescription_fingerprint
                from .repair_execution import solve_repair_candidate
                if checkpoint:
                    pending = pending_review_checkpoint({**result, 'recipeQualification': qualification,
                        'coordinatedCandidatePending': True})
                    pending['errors'] = result.get('errors', []) + [{'code': 'coordinated_joint_pending', 'path': '/',
                        'message': 'Recipe contracts saved; joint planning and semantic review are unfinished.',
                        'repair': 'Resume the saved candidate; do not repeat qualification.'}]
                    checkpoint(pending)
                from .repair_contract import redistribution_solver_constraints
                joint, repair_contract, carry_error, contract_errors = solve_repair_candidate(
                    result['submittedDraft']['workouts'], requirements['requirements'],
                    provided_equipment or {}, requirements.get('restrictionPolicy'),
                    repair_contract=repair_contract, requirements_id=result['requirementsId'],
                    allow_educated_load_guesses=allow_educated_load_guesses,
                    training_history=training_history, messages=messages,
                    preserve_source_selection=preserve_selection,
                    redistribution_constraints=redistribution_solver_constraints(repair_contract), balance=True,
                    **semantic_selection_options)
                if joint['feasible']:
                    if carry_error:
                        result.update(passed=False, repairContract=copy.deepcopy(repair_contract),
                            errors=[*result.get('errors', []), {'code': carry_error.code,
                                'path': carry_error.path, 'owner': 'structural_repair', 'message': str(carry_error)}],
                            instruction='The joint solver output could not be rebound to the validated repair contract. Preserve it for structural correction; do not infer a requirement conflict.')
                    elif contract_errors:
                        result.update(passed=False, repairContract=copy.deepcopy(repair_contract),
                            errors=[*result.get('errors', []), *contract_errors],
                            instruction='The solved candidate violated its explicit repair outcome or approved structural invariants. Preserve it for structural correction; do not infer a requirement conflict.')
                    if not carry_error and not contract_errors:
                        result = audit_workout_plan({'requirementsId': result['requirementsId'],
                            'name': result['submittedDraft']['name'], 'workouts': joint['sessions']},
                            provided_equipment or {}, messages, allow_educated_load_guesses, training_history,
                            **semantic_selection_options)
                        if repair_contract:
                            from .repair_contract import repair_contract_errors
                            outcome_errors = repair_contract_errors(repair_contract, result.get('submittedDraft', {}))
                            if outcome_errors:
                                result.update(passed=False, repairContract=copy.deepcopy(repair_contract),
                                    errors=[*result.get('errors', []), *outcome_errors],
                                    instruction='The solved candidate violated its explicit repair outcome or approved structural invariants. Preserve it for structural correction; do not infer a requirement conflict.')
                elif joint.get('status') == 'infeasible' and (repair_contract or {}).get('redistributions'):
                    result.update(passed=False, repairContract=copy.deepcopy(repair_contract),
                        errors=[*result.get('errors', []), {'code': 'redistribution_solver_infeasible',
                            'message': 'The joint solver could not satisfy the fixed approved constraints while conserving the redistributed source prescription. Revise the exercise structure before considering trade-offs.'}],
                        instruction='The joint solve failed under the explicit redistribution constraints. Revise placements or movements while preserving the repair outcome; no requirement conflict was established.')
                elif not joint.get('feasible'):
                    result.update(passed=False, jointPlanningStopped=True,
                        errors=[*result.get('errors', []), *(joint.get('errors') or [{
                            'code': 'coordinated_joint_unresolved',
                            'message': joint.get('instruction', 'The joint solver did not establish feasibility.'),
                        }])],
                        instruction=joint.get('instruction',
                            'The joint solver did not establish feasibility. Preserve the candidate and constraints; do not export it.'))
                    if retained_unresolved:
                        # Keep the raw recipe pool marked as pending across failure
                        # checkpoints so a later /continue does not pin it as an
                        # already selected workout.
                        result['coordinatedCandidatePending'] = True
                result['coordinatedJointPlanning'] = {key: value for key, value in joint.items() if key not in ('sessions', 'audit')}
                if repair_contract:
                    result['repairContract'] = copy.deepcopy(repair_contract)
                if retained_unresolved and not joint['feasible'] and joint.get('status') == 'unproven':
                    import hashlib
                    from .planning_tools import source_message_context, library_fingerprint, _fingerprint
                    unresolved_submission = result['submittedDraft']
                    result['jointUnresolvedCandidate'] = {
                        'requirementsId': result['requirementsId'],
                        'baseDraftId': result.get('currentDraftId'),
                        'submission': copy.deepcopy(unresolved_submission),
                        'submissionHash': _fingerprint(unresolved_submission),
                        'solvedPrescriptionHash': prescription_fingerprint(unresolved_submission['workouts']),
                        'libraryFingerprint': library_fingerprint(provided_equipment or {}),
                        'historyFingerprint': getattr(training_history, 'fingerprint', None),
                        'sourceMessagesHash': hashlib.sha256(json.dumps(source_message_context(
                            requirement_sources(messages)), sort_keys=True).encode()).hexdigest(),
                        'jointPlanning': copy.deepcopy(result['coordinatedJointPlanning']),
                        'recipeQualification': copy.deepcopy(qualification),
                    }
        elif not qualification and not inherited_contract_error:
            from .session_drafting import accepted_fresh_programming_artifact
            accepted_programming_selection = accepted_fresh_programming_artifact(
                result, provided_equipment or {}, messages, getattr(training_history, 'fingerprint', None))
            if (not accepted_programming_selection
                    and result.get('passed') is True and isinstance(result.get('submittedDraft'), dict)
                    and isinstance(result['submittedDraft'].get('workouts'), list)
                    and not coordinated_repair and not retained_unresolved
                    and not worker_unresolved and not audit_unresolved
                    and not prior_candidate.get('coordinatedCandidatePending')
                    and not prior_candidate.get('jointUnresolvedCandidate')
                    and not workers.get('coordinatedCandidatePending')
                    and not workers.get('jointUnresolvedCandidate')):
                planning_state = request_planning_state(messages)
                pending_menu = any(planning_state.get(key) for key in (
                    'candidateMenuExpansionTask', 'menuExpansionUnresolved', '_unresolvedJointCandidate'))
                prior_qualification = (result.get('recipeQualification')
                    or prior_candidate.get('recipeQualification') or workers.get('recipeQualification'))
                if (not pending_menu and prior_qualification and stored_requirements.get('requirements')
                        and requirements_approved(messages, stored_requirements)):
                    from .allocation import qualify_coordinated_candidate, recipe_qualification_is_current
                    current_submission = result['submittedDraft']
                    current_qualification = prior_qualification
                    try:
                        qualification_current = recipe_qualification_is_current(
                            prior_qualification, current_submission['workouts'], stored_requirements,
                            provided_equipment or {}, messages, training_history)
                    except (ValueError, KeyError, TypeError):
                        qualification_current = False
                    qualified_roles = {item.get('definition_id'): item.get('satisfiesCoverage')
                        for item in prior_qualification.get('contracts', [])
                        if isinstance(item, dict)}
                    claims_match = (len(qualified_roles) == len(prior_qualification.get('contracts', []))
                        and all(item.get('satisfiesCoverage', []) == qualified_roles.get(item.get('definition_id'))
                            for day in current_submission['workouts'] for item in day.get('exercises', [])))
                    qualification_current = qualification_current and claims_match
                    if not qualification_current:
                        qualified_submission, current_qualification = qualify_coordinated_candidate(
                            client, current_submission, provided_equipment or {}, messages,
                            training_history, logger)
                        result = audit_workout_plan(qualified_submission, provided_equipment or {}, messages,
                            allow_educated_load_guesses, training_history, **semantic_selection_options)
                        result['recipeQualification'] = copy.deepcopy(current_qualification)
                        if current_submission.get('repairContract') and not result.get('repairContract'):
                            result['repairContract'] = copy.deepcopy(current_submission['repairContract'])
                        if checkpoint:
                            checkpoint(pending_review_checkpoint(result))
                    elif result.get('recipeQualification') is None:
                        result['recipeQualification'] = copy.deepcopy(current_qualification)
            if not read_only_revalidation:
                result = auto_allocate_workout(result, provided_equipment or {}, messages, allow_educated_load_guesses,
                                                training_history, logger, progress)
        if qualification:
            result['recipeQualification'] = qualification
        if training_history:
            if result.get('historyFingerprint') != training_history.fingerprint:
                result['cached'] = False
            result['historyFingerprint'] = training_history.fingerprint
            if result.get('preview'):
                result['preview'] = result['preview'].split('\n\nTraining history snapshot:', 1)[0]
                result['preview'] += f"\n\nTraining history snapshot: `{training_history.fingerprint[:12]}`. Comparable records reviewed where available; historical loads are not measured strength limits."
        if checkpoint and result.get('passed'):
            checkpoint(pending_review_checkpoint(result))
        result = review_draft(client, result, messages, provided_equipment or {}, training_history, logger, progress,
                              **({'on_checkpoint': checkpoint} if checkpoint else {}))
        if coordinated_repair and result.get('passed') is True:
            joint = result.get('coordinatedJointPlanning') or {}
            source_budget = joint.get('sourceWorkingSetBudget')
            if isinstance(contract_owner, dict):
                from .repair_execution import (compare_reviewed_joint_candidate,
                    apply_repair_promotion_gate)
                review_feedback = None
                if isinstance(qualification, dict):
                    from .allocation import _qualification_review_feedback
                    source_assessment = (contract_owner.get('review') or {}).get('assessment')
                    review_feedback = _qualification_review_feedback(
                        source_assessment, contract_owner)
                comparison = compare_reviewed_joint_candidate(
                    contract_owner, result, requirements=stored_requirements.get('requirements', {}),
                    requirements_id=result.get('requirementsId'), equipment=provided_equipment or {},
                    messages=messages, training_history=training_history,
                    restriction_policy=stored_requirements.get('restrictionPolicy', {}),
                    source_working_set_budget=source_budget, qualification=qualification,
                    review_feedback_by_definition=review_feedback)
                if comparison is not None:
                    result = apply_repair_promotion_gate(result, comparison, messages=messages)
        from .requirement_accounting import outcome
        result['planningOutcome'] = outcome(result)
        for error in result.get('errors', []):
            error.setdefault('owner', 'rendering' if is_metadata_error(error) else 'review' if error.get('code') in ('independent_review_finding', 'review_execution_failed') else 'candidate')
        if not result.get('passed'):
            result.pop('planIndex', None)
            from .user_interaction import review_clarification
            question = review_clarification(result, provided_equipment)
            if question:
                result['userQuestion'] = question
        return {"result": json.dumps(result, ensure_ascii=False), "draft_preview": None if result.get("cached") else result.get("preview"),
                'waiting_for_user': bool(result.get('userQuestion')),
                "draft_id": result.get("draftId", result["requirementsId"]), "should_exit": False, "generation_result": None}

    if function_name == 'get_training_evidence':
        require_approved_requirements(messages)
        if training_history is None:
            raise ValueError('No history backup loaded; start with --history-backup-file')
        result = execute_lookup_batch([('history', function_name, function_args)], provided_equipment or {}, client,
                                      messages, training_history, logger)['history']
        return {'result': json.dumps(result),
                'should_exit': False, 'generation_result': None}

    if function_name == 'prepare_workout_sessions':
        from .session_drafting import normalize_weekly_menu
        function_args = normalize_weekly_menu(function_args)
        active_messages = _sanitize_stale_history_receipts(messages,
            getattr(training_history, 'fingerprint', None), True)
        return {'result': json.dumps(prepare_workout_sessions(function_args, active_messages, provided_equipment or {},
                    getattr(training_history, 'fingerprint', None), preserve_prior_menu,
                    training_history=training_history)),
                'should_exit': False, 'generation_result': None}

    if function_name == 'prepare_workout_session':
        active_messages = _sanitize_stale_history_receipts(messages,
            getattr(training_history, 'fingerprint', None), True)
        return {'result': json.dumps(prepare_workout_session(function_args, active_messages, provided_equipment or {})),
                'should_exit': False, 'generation_result': None}

    if function_name == 'get_workout_draft':
        result = get_workout_draft(function_args, messages, provided_equipment or {})
        return {'result': json.dumps(result), 'should_exit': False, 'generation_result': None}

    if function_name == 'get_exercise_candidates':
        require_approved_requirements(messages)
        return {'result': json.dumps(get_exercise_candidates(function_args, provided_equipment or {}, messages)),
                'should_exit': False, 'generation_result': None}

    if function_name == 'allocate_workout_sets':
        result = allocate_workout_sets(function_args, provided_equipment or {}, messages,
                                      allow_educated_load_guesses=allow_educated_load_guesses, training_history=training_history)
        return {'result': json.dumps(result, ensure_ascii=False), 'should_exit': False, 'generation_result': None}

    if function_name in ("search_exercise_library", "select_exercises"):
        if (provided_equipment or {}).get('exerciseDefinitions'):
            require_approved_requirements(messages)
        return {
            "result": json.dumps(execute_library_tool(function_name, function_args, provided_equipment, client=client, messages=messages, **({'progress': progress} if progress else {})), ensure_ascii=False),
            "should_exit": False, "generation_result": None,
        }

    return {
        "result": f"Unknown function: {function_name}",
        "should_exit": False,
        "generation_result": None,
    }


def main(deps=None, *, turn_reader=None, resume_id=None, session_root=None, confirmed_capabilities=None,
         prescribed_options=None, session_library=None, block_template=None):
    from .cli import _default_script_dir, load_equipment_from_file
    from .constants import BASE_SYSTEM_PROMPT, GENERATE_WORKOUT_TOOL
    from .conversation_store import (load_conversation_record, list_conversations,
        set_active_conversation, resolve_conversation_id, save_conversation)
    from .domain_ops import has_equipment_in_messages, format_equipment_for_conversation
    from .paths import get_log_dir
    from .logging_ui import ConversationLogger
    from .api_client import chat_call_with_loading
    from .generation_pipeline import execute_workout_generation
    from .progress import list_available_progress, delete_progress_file
    from openai import OpenAI
    import httpx

    handle_function_call_dep = handle_function_call
    if deps is not None:
        _default_script_dir = deps.default_script_dir
        load_equipment_from_file = deps.load_equipment_from_file
        load_conversation_record = deps.load_conversation_record
        list_conversations = deps.list_conversations
        set_active_conversation = deps.set_active_conversation
        resolve_conversation_id = deps.resolve_conversation_id
        has_equipment_in_messages = deps.has_equipment_in_messages
        format_equipment_for_conversation = deps.format_equipment_for_conversation
        BASE_SYSTEM_PROMPT = deps.base_system_prompt
        get_log_dir = deps.get_log_dir
        ConversationLogger = deps.ConversationLogger
        chat_call_with_loading = deps.chat_call_with_loading
        GENERATE_WORKOUT_TOOL = deps.generate_workout_tool
        handle_function_call_dep = deps.handle_function_call
        execute_workout_generation = deps.execute_workout_generation
        save_conversation = deps.save_conversation
        list_available_progress = deps.list_available_progress
        delete_progress_file = deps.delete_progress_file
        OpenAI = deps.OpenAI
        httpx = deps.httpx

    parser = argparse.ArgumentParser(description="Workout Assistant & Generator")
    parser.add_argument(
        "--equipment-file",
        type=str,
        help="Path to JSON file containing available equipment (with 'equipments' and optionally 'accessoryEquipments' arrays)",
    )
    parser.add_argument(
        "--exercise-library-file",
        type=str,
        help="Path to a schema-v2 WorkoutStore or JSON object containing exerciseDefinitions",
    )
    parser.add_argument('--history-backup-file', help='AppBackup containing actual workout history; also supplies the exercise library when no --exercise-library-file is given')
    parser.add_argument('--user-profile', help='Persistent user profile UUID; otherwise use MYWORKOUT_PROFILE_ID or an explicitly bound history path')
    plan_source = parser.add_mutually_exclusive_group()
    plan_source.add_argument('--incumbent-conversation',
        help='Explicitly edit/replace the reviewed plan in this saved messages.json; applies to conversations started in this invocation')
    plan_source.add_argument('--edit-plan', nargs='?', const='latest', metavar='PLAN',
        help='Edit a separate copy of a saved plan: latest, conversation ID, messages.json or linked exported JSON')
    plan_source.add_argument('--prescribed-plan-file', metavar='PATH',
        help='Compile a structured PlanIndex JSON or source document directly, without a planning conversation')
    plan_source.add_argument('--block-template-file', metavar='PATH',
        help='Use deterministic session roles and prescriptions after requirements approval')
    parser.add_argument('--prescribed-state-dir', metavar='DIR',
        help='Directory for prescribed source facts, editable plan, diagnostics, and metrics')
    parser.add_argument('--output-file', metavar='PATH',
        help='Write the compiled package to this path')
    parser.add_argument('--max-repair-rounds', type=int, default=3,
        help='Maximum candidate-changing repair submissions in the current attempt (default: 3)')
    parser.add_argument('--repair-attempt-start-index', type=int, default=None,
        help='Message index marking the start of the current repair-budget attempt')
    reasoner_group = parser.add_mutually_exclusive_group()
    reasoner_group.add_argument(
        "--use-reasoner",
        action="store_true",
        help="Retained reasoning-mode compatibility flag; deterministic export makes no model calls",
    )
    reasoner_group.add_argument(
        "--no-reasoner",
        action="store_true",
        help="Retained chat-mode compatibility flag; deterministic export makes no model calls",
    )
    reasoner_group.add_argument(
        "--hybrid-fast",
        action="store_true",
        help="Retained hybrid-mode compatibility flag; deterministic export makes no model calls",
    )
    calibration_group = parser.add_mutually_exclusive_group()
    calibration_group.add_argument(
        "--allow-educated-load-guesses",
        dest="allow_educated_load_guesses",
        action="store_true",
        help="Use emitted starting loads when complete (default; retained for command compatibility)",
    )
    calibration_group.add_argument(
        "--require-load-calibration",
        dest="allow_educated_load_guesses",
        action="store_false",
        help="Require calibration for every weight-loaded exercise",
    )
    parser.set_defaults(allow_educated_load_guesses=True)
    args = parser.parse_args()
    if args.max_repair_rounds < 0 or (args.repair_attempt_start_index is not None and args.repair_attempt_start_index < 0):
        parser.error('--max-repair-rounds and --repair-attempt-start-index must be nonnegative')
    if args.block_template_file:
        from .deterministic_block import BlockTemplate
        try:
            with open(args.block_template_file, encoding='utf-8') as stream:
                block_template = BlockTemplate.model_validate_json(stream.read()).model_dump()
        except (OSError, ValueError) as error:
            parser.error(str(error))
    if (args.prescribed_state_dir or args.output_file) and not args.prescribed_plan_file:
        parser.error('--prescribed-state-dir and --output-file require --prescribed-plan-file')
    try:
        script_dir = _default_script_dir()
    except (NameError, AttributeError):
        script_dir = os.getcwd()
    if session_root:
        script_dir = session_root
    from .plan_editing import select_plan_for_edit, editing_messages
    selected_edit = None
    if args.edit_plan:
        try:
            selected_edit = select_plan_for_edit(args.edit_plan, script_dir)
            for key, value in selected_edit['metadata'].get('input_files', {}).items():
                if key in ('exercise_library_file', 'history_backup_file', 'equipment_file') and not getattr(args, key):
                    setattr(args, key, value)
            source_profile = selected_edit['metadata'].get('userProfileId')
            if args.user_profile and source_profile and args.user_profile != source_profile:
                raise ValueError('This plan belongs to another user profile.')
            args.user_profile = args.user_profile or source_profile
            if not any(flag in sys.argv for flag in ('--allow-educated-load-guesses', '--require-load-calibration')):
                args.allow_educated_load_guesses = selected_edit['snapshot'].get('allowEducatedLoadGuesses', True)
        except (OSError, ValueError, KeyError, TypeError) as error:
            parser.error(f'Cannot open plan for editing: {error}')
    training_history = None
    if args.history_backup_file:
        try:
            with LoadingIndicator('Indexing workout history'):
                training_history = TrainingHistory.from_file(args.history_backup_file)
            print(f"Loaded training history: {training_history.context()['definitionsWithEvidence']} exercise definitions with evidence")
            if not args.exercise_library_file:
                args.exercise_library_file = args.history_backup_file
        except (OSError, ValueError, KeyError, TypeError) as error:
            parser.error(f'Cannot load history backup: {error}')
    force_use_reasoner = (
        "hybrid"
        if args.hybrid_fast
        else (True if args.use_reasoner else (False if args.no_reasoner else None))
    )

    from .conversation_meta import save_incumbent_reference
    from .repair_execution import (bind_incumbent_reference, reviewed_incumbent_reference,
                                   select_incumbent_conversation)
    selected_incumbent = None
    if args.incumbent_conversation:
        try:
            selected_incumbent = select_incumbent_conversation(args.incumbent_conversation)
            save_incumbent_reference(selected_incumbent, script_dir)
        except (OSError, ValueError, KeyError, TypeError) as error:
            parser.error(f'Cannot select incumbent: {error}')

    provided_equipment = None
    if args.equipment_file:
        try:
            provided_equipment = load_equipment_from_file(args.equipment_file)
            print(f"Loaded equipment from: {args.equipment_file}")
            print(f"  - {len(provided_equipment.get('equipments', []))} equipment item(s)")
            print(f"  - {len(provided_equipment.get('accessoryEquipments', []))} accessory item(s)")
            print()
        except Exception as e:
            print(f"Error loading equipment file: {e}", file=sys.stderr)
            sys.exit(1)

    exercise_definitions = None
    if args.exercise_library_file:
        try:
            provided_equipment = _load_exercise_library_payload(args.exercise_library_file, provided_equipment)
            exercise_definitions = provided_equipment["exerciseDefinitions"]
            if turn_reader and not exercise_definitions:
                raise ValueError("Provide a nonempty exercise library to use reviewed generation")
            print(f"Loaded {len(exercise_definitions)} exercise definition(s) from: {args.exercise_library_file}")
        except Exception as e:
            print(f"Error loading exercise library file: {e}", file=sys.stderr)
            sys.exit(1)

    if session_library and provided_equipment and exercise_definitions is not None:
        session_library.bind(provided_equipment, training_history)
        if not exercise_definitions and not args.prescribed_plan_file:
            raise ValueError('No exercises remain for this equipment. Check the inventory or provide a broader library.')
    if args.prescribed_plan_file:
        if not provided_equipment:
            parser.error('--prescribed-plan-file requires --equipment-file and/or --exercise-library-file/--history-backup-file')
        from .prescribed_plan import run_prescribed_plan
        result = run_prescribed_plan(
            args.prescribed_plan_file,
            provided_equipment,
            provided_equipment,
            training_history=training_history,
            allow_educated_load_guesses=args.allow_educated_load_guesses,
            state_dir=args.prescribed_state_dir,
            source_options=prescribed_options,
            session_library=session_library,
            output_dir=script_dir,
            output_file=args.output_file,
            logger=None,
        )
        if prescribed_options is not None:
            return result
        if result.get('success'):
            print(f"Prescribed workout package saved to: {result.get('filepath')}")
            return result
        print(f"Prescribed plan needs attention: {result.get('error')}", file=sys.stderr)
        if result.get('plan_file'):
            print(f"Editable plan or source facts: {result['plan_file']}", file=sys.stderr)
        if result.get('diagnostics_file'):
            print(f"Diagnostics: {result['diagnostics_file']}", file=sys.stderr)
        raise SystemExit(1)

    from workout_user_memory import resolve_profile
    from .user_memory_context import bind_user_memory, memory_context
    try:
        selected_profile_id = resolve_profile(args.user_profile, args.history_backup_file)
    except (OSError, ValueError) as error:
        parser.error(f'Cannot select user profile: {error}')

    try:
        edit_messages = editing_messages(selected_edit, provided_equipment or {}) if selected_edit else None
    except (ValueError, KeyError, TypeError) as error:
        parser.error(f'Cannot open plan for editing: {error}')

    endpoint = resolve_llm_endpoint()
    conversation_id = str(uuid.uuid4())
    timeout = httpx.Timeout(None, connect=60.0)
    http_client = httpx.Client(timeout=timeout)
    client_options = dict(api_key=require_api_key(endpoint), base_url=endpoint.base_url,
        http_client=http_client, max_retries=0)
    headers = llm_session_headers(endpoint, conversation_id)
    if headers:
        client_options['default_headers'] = headers
    client = OpenAI(**client_options)
    print(f"LLM model: {endpoint.model} @ {endpoint.base_url}")
    get_log_dir(script_dir)

    messages = edit_messages if edit_messages is not None else _build_initial_messages(
        BASE_SYSTEM_PROMPT,
        provided_equipment,
        format_equipment_for_conversation,
        exercise_definitions,
    )
    _bind_planning_intent(messages, selected_incumbent)
    if selected_profile_id:
        try:
            bind_user_memory(messages, selected_profile_id, provided_equipment or {})
        except (OSError, ValueError) as error:
            parser.error(f'Cannot load user memory: {error}')
        print(f'User profile: {selected_profile_id}')
    metadata = {}

    logger, log_path = _create_logger(ConversationLogger, script_dir, conversation_id)
    metadata.setdefault("log_filename", os.path.basename(log_path))

    state: Dict[str, Any] = {
        "conversation_id": conversation_id,
        "messages": messages,
        "logger": logger,
        "log_path": log_path,
        'pending_images': [],
        'edit_source': selected_edit['messagesPath'] if selected_edit else None,
    }

    def persist_current(metadata_update: Optional[Dict[str, Any]] = None) -> None:
        if turn_reader and metadata_update and 'last_generation_result' in metadata_update:
            state['turn_result'] = metadata_update['last_generation_result']
        exported_incumbent = None
        if (metadata_update or {}).get('last_generation_result', {}).get('success'):
            _, reviewed = _latest_result(state['messages'], 'audit_workout_plan')
            if reviewed.get('review'):
                exported_incumbent = reviewed_incumbent_reference(
                    os.path.join(script_dir, 'workouts', 'conversation_sessions', state['conversation_id'], 'messages.json'),
                    reviewed)
        # Normalize a saved copy; placeholder responses for pending calls must not enter live state.
        saved_messages, _ = _ensure_tool_responses(state["messages"])
        has_non_system_turns = any(
            message.get("role") != "system" for message in state["messages"]
        )
        if not has_non_system_turns and not metadata_update:
            return
        current_record = load_conversation_record(state["conversation_id"], script_dir) or {}
        existing_metadata = current_record.get("metadata", {})
        merged_metadata = existing_metadata.copy()
        if metadata_update:
            merged_metadata.update(metadata_update)
        if state.get('edit_source'):
            merged_metadata['edit_source'] = state['edit_source']
        input_files = {key: os.path.abspath(getattr(args, key))
            for key in ('exercise_library_file', 'history_backup_file', 'equipment_file') if getattr(args, key)}
        if input_files:
            merged_metadata['input_files'] = {**existing_metadata.get('input_files', {}), **input_files}
        merged_metadata["planningIntent"] = next((m.get("planningIntent", "fresh") for m in state["messages"] if m.get("role") == "system"), "fresh")
        merged_metadata["log_filename"] = os.path.basename(state["log_path"])
        profile = memory_context(state['messages'])
        if profile:
            merged_metadata['userProfileId'] = profile['profileId']
        save_conversation(
            saved_messages,
            conversation_id=state["conversation_id"],
            script_dir=script_dir,
            metadata=merged_metadata,
        )
        if exported_incumbent is not None:
            save_incumbent_reference(exported_incumbent, script_dir)
        if state.get('logger'):
            state['logger'].log(f"Conversation checkpoint saved: {len(saved_messages)} turns.")

    def close_logger() -> None:
        current_logger = state.get("logger")
        if current_logger:
            current_logger.close()
            state["logger"] = None

    def save_and_close() -> None:
        persist_current()
        close_logger()

    atexit.register(save_and_close)

    def switch_conversation(
        next_conversation_id: str,
        next_messages: List[Dict[str, Any]],
        *,
        announce: str,
        persist_previous: bool = True,
    ) -> None:
        nonlocal client
        if persist_previous:
            persist_current()
        next_record = load_conversation_record(next_conversation_id, script_dir) or {}
        next_profile_id = (next_record.get('metadata', {}).get('userProfileId')
                           or (memory_context(next_messages) or {}).get('profileId'))
        current_profile_id = (memory_context(state['messages']) or {}).get('profileId') or selected_profile_id
        if next_profile_id and current_profile_id and next_profile_id != current_profile_id:
            raise ValueError('This conversation belongs to another user profile. Start the shell with that profile to resume it.')
        profile_id = next_profile_id or current_profile_id
        if profile_id:
            profile_id = resolve_profile(profile_id, args.history_backup_file)
            bind_user_memory(next_messages, profile_id, provided_equipment or {})
        next_logger, next_log_path = _create_logger(ConversationLogger, script_dir, next_conversation_id)
        close_logger()
        next_messages, _ = _ensure_tool_responses(next_messages)
        next_owner = next((message for message in next_messages if message.get('role') == 'system'), {})
        _bind_planning_intent(next_messages,
            None if next_owner.get('planningIntent') == 'edit' else selected_incumbent)
        if 'default_headers' in client_options:
            client_options['default_headers'] = llm_session_headers(endpoint, next_conversation_id)
            client = OpenAI(**client_options)
        state["conversation_id"] = next_conversation_id
        state["messages"] = next_messages
        state['pending_images'] = []
        state['edit_source'] = next_record.get('metadata', {}).get('edit_source')
        state["logger"] = next_logger
        state["log_path"] = next_log_path
        state["logger"].log_print(announce)
        state["logger"].log_print("")

    _print_welcome(state["logger"])

    def resume_generation_picker() -> bool:
        logger = state["logger"]
        logger.log("You> /resume-progress")
        if exercise_definitions and not requirements_approved(state['messages']):
            logger.log_print('Generation blocked: review and CONFIRM REQUIREMENTS before resuming library-backed generation.')
            return False
        progress_list = list_available_progress(script_dir)
        incomplete = [item for item in progress_list if item["status"] == "incomplete"]
        if not incomplete:
            logger.log_print("No incomplete generations found.")
            return False

        logger.log_print("")
        logger.log_print("Available incomplete generations:")
        logger.log_print("=" * 70)
        for index, progress in enumerate(incomplete, start=1):
            logger.log_print(
                f"{index}. Session: {progress['short_id']} | Step: {progress['current_step']} | "
                f"{_format_timestamp(progress.get('timestamp'))}"
            )
        logger.log_print("=" * 70)

        try:
            choice = input(f"\nSelect generation to resume (1-{len(incomplete)}) or 'c' to cancel: ").strip()
            logger.log("resume-progress choice: " + choice)
            if choice.lower() == "c":
                return False
            idx = int(choice) - 1
        except (ValueError, KeyboardInterrupt):
            logger.log_print("Cancelled.")
            return False

        if not (0 <= idx < len(incomplete)):
            logger.log_print("Invalid selection.")
            return False

        selected = incomplete[idx]
        logger.log_print(f"\nResuming generation session {selected['short_id']}...")
        result = execute_workout_generation(
            client,
            state["messages"],
            "",
            selected["session_id"],
            provided_equipment,
            logger,
            script_dir,
            force_use_reasoner=force_use_reasoner,
            allow_educated_load_guesses=args.allow_educated_load_guesses,
            training_history=training_history,
        )
        if result["success"]:
            for emitter_turn in result.get("emitter_conversations", []):
                state["messages"].append(
                    _message(
                        "emitter",
                        step=emitter_turn["step"],
                        item_id=emitter_turn["item_id"],
                        request_messages=emitter_turn["request_messages"],
                        response_content=emitter_turn["response_content"],
                    )
                )
            current_record = load_conversation_record(state["conversation_id"], script_dir) or {}
            persist_current(
                _metadata_for_generation_result(
                    result,
                    state["log_path"],
                    current_record.get("metadata", {}).get("generated_output_paths"),
                )
            )
            report_usage(logger)
            return True

        if result.get("error"):
            logger.log_print(f"Resume error: {result['error']}")
            persist_current(
                _metadata_for_generation_result(result, state["log_path"])
            )
            report_usage(logger)
        return False

    def resume_conversation_by_id(identifier: str) -> bool:
        logger = state["logger"]
        resolved_id = resolve_conversation_id(identifier, script_dir)
        if not resolved_id:
            logger.log_print(f"Could not resolve conversation id: {identifier}")
            return False
        record = load_conversation_record(resolved_id, script_dir)
        if not record:
            logger.log_print(f"Conversation not found: {identifier}")
            return False
        try:
            switch_conversation(
                resolved_id,
                list(record["messages"]),
                announce=f"Resumed conversation {resolved_id[:8]}.",
            )
        except (OSError, ValueError) as error:
            logger.log_print(f'Cannot resume conversation: {error}')
            return False
        set_active_conversation(resolved_id, script_dir)
        if not turn_reader:
            _render_turns(state["messages"], state["logger"])
        return True

    def start_plan_edit(target):
        current_record = load_conversation_record(state['conversation_id'], script_dir)
        source = select_plan_for_edit(target, script_dir, current_record)
        next_messages = editing_messages(source, provided_equipment or {})
        current_path = os.path.join(script_dir, 'workouts', 'conversation_sessions', state['conversation_id'], 'messages.json')
        switch_conversation(str(uuid.uuid4()), next_messages,
            announce=f"Opened an editing copy of {source['snapshot']['planIndex']['planName']}. Describe your changes, or use /view.",
            persist_previous=os.path.abspath(current_path) != source['messagesPath'])
        state['edit_source'] = source['messagesPath']
        persist_current()

    if selected_edit:
        state['logger'].log_print(f"Opened an editing copy of {selected_edit['snapshot']['planIndex']['planName']}. Describe your changes, or use /view.")
        persist_current()

    def handle_image_command(text, text_offset=None):
        command = text.lower()
        if command == '/image' or command.startswith('/image '):
            logger = state['logger']
            path = text[len('/image'):].strip()
            if path.casefold() == 'clear':
                state['pending_images'].clear()
                logger.log_print('Queued images cleared.')
            elif not path:
                logger.log_print('Usage: /image "C:\\path to\\image.png". Then type your message, or use /ml.')
            else:
                if len(path) >= 2 and path[0] == path[-1] and path[0] in ('"', "'"):
                    path = path[1:-1]
                try:
                    attachment = save_image(path, script_dir)
                    if text_offset is not None:
                        attachment['textOffset'] = text_offset
                    if not any(image['sha256'] == attachment['sha256'] and image.get('textOffset') == text_offset
                               for image in state['pending_images']):
                        state['pending_images'].append(attachment)
                    logger.log_print(f'Image queued: {attachment["name"]}. Type your message to send it, or /image clear to discard.')
                except (OSError, ValueError) as error:
                    logger.log_print(f'Cannot attach image: {error}')
            return True
        return False

    if resume_id and not resume_conversation_by_id(resume_id):
        raise ValueError("Cannot resume the requested conversation")

    while True:
        try:
            question = pending_question(state['messages']) if not state['pending_images'] else None
            if question:
                print_question(question, state['logger'])
            if turn_reader:
                user_input = turn_reader(
                    state['conversation_id'], state['messages'], question, state.pop('turn_result', None)
                ).strip()
            else:
                user_input = input("You> ").strip()
        except KeyboardInterrupt:
            state["logger"].log_print("\nCancelled. Use /exit to quit.")
            continue
        except EOFError:
            persist_current()
            report_usage(state['logger'])
            break
        if not user_input:
            continue
        command = user_input.lower()
        logger = state["logger"]
        user_interaction = None

        if handle_image_command(user_input):
            continue

        if command == "/exit":
            persist_current()
            report_usage(state['logger'])
            break

        if command == '/edit' or command.startswith('/edit '):
            try:
                start_plan_edit(user_input.split(maxsplit=1)[1] if ' ' in user_input else 'latest')
            except (OSError, ValueError, KeyError, TypeError) as error:
                logger.log_print(f'Cannot open plan for editing: {error}')
            continue

        if command == '/usage':
            report_usage(state['logger'])
            continue

        if command == '/memory' or command.startswith('/memory '):
            profile = memory_context(state['messages'])
            if not profile:
                logger.log_print('No user profile selected. Create one with python -m workout_user_memory create NAME, then launch with --user-profile UUID.')
                continue
            from workout_user_memory import facts_for, forget_fact
            try:
                parts = user_input.split()
                if command == '/memory':
                    logger.log_print(_format_json(facts_for(profile['profileId'], provided_equipment or {})))
                elif command == '/memory reload':
                    bind_user_memory(state['messages'], profile['profileId'], provided_equipment or {})
                    logger.log_print('Reloaded user memory. Existing previews must still pass current source and setup checks.')
                    persist_current()
                elif len(parts) == 3 and parts[1].lower() == 'forget':
                    forget_fact(profile['profileId'], parts[2])
                    bind_user_memory(state['messages'], profile['profileId'], provided_equipment or {})
                    logger.log_print('Removed the fact from active user memory. Historical conversation logs were preserved.')
                    persist_current()
                else:
                    logger.log_print('Usage: /memory, /memory reload, or /memory forget <fact-id>. Use python -m workout_user_memory confirm to correct or add a standing fact.')
            except (OSError, ValueError) as error:
                logger.log_print(f'Cannot update user memory: {error}')
            continue

        if command == "/view":
            previews = [message for message in state["messages"] if message.get("canonicalDraftPreview") and message.get("content")]
            replies = previews or [message for message in state["messages"] if message.get("role") == "assistant" and message.get("content")]
            if replies:
                try:
                    print_markdown(replies[-1]["content"], logger, paged=True)
                except KeyboardInterrupt:
                    logger.log_print("\nClosed Markdown viewer.")
            else:
                logger.log_print("No assistant response or workout preview to view yet.")
            continue

        if command in ("/clear", "/clear keep-requirements"):
            logger.log(f"You> {user_input}")
            next_messages = _build_initial_messages(
                BASE_SYSTEM_PROMPT,
                provided_equipment,
                format_equipment_for_conversation,
                exercise_definitions,
            )
            announce = "Started a fresh conversation. Archived conversations remain available via /list-conversations."
            if command == "/clear keep-requirements":
                from .planning_decisions import seed_approved_policy_context
                profile = memory_context(state['messages'])
                if profile:
                    bind_user_memory(next_messages, profile['profileId'], provided_equipment or {})
                carried = seed_approved_policy_context(state['messages'], next_messages, provided_equipment or {})
                if carried is None:
                    logger.log_print('No currently approved requirements are available to carry. Use /clear for a blank conversation.')
                    continue
                if carried.get('blockedReason'):
                    logger.log_print(carried['blockedReason'])
                    continue
                next_messages = carried['messages']
                if carried['requiresReapproval']:
                    announce = ('Started a fresh conversation with the prior requirements and source text. '
                        'The current library needs a new requirements review and approval before planning.')
                else:
                    announce = ('Started a fresh conversation with the approved requirements and source-backed '
                        'planning choices. Prior workout drafts, menus and candidate-specific decisions were omitted.')
            next_conversation_id = str(uuid.uuid4())
            switch_conversation(
                next_conversation_id,
                next_messages,
                announce=announce,
            )
            continue

        if command in ("/ml", "/multiline"):
            logger.log_print("Entering multi-line mode. Paste your message; type '/end' on a new line to finish.")
            logger.log_print("(Lines are sent as a single message. Use /image <path> to attach an image; /image clear to discard queued images.)")
            lines = []
            initial_images = list(state['pending_images'])
            while True:
                try:
                    line = input("ML> ")
                except KeyboardInterrupt:
                    logger.log_print("\nCancelled multi-line input. Returning to prompt...")
                    lines.clear()
                    state['pending_images'] = initial_images
                    break
                except EOFError:
                    break
                if line.strip() == "/end":
                    break
                if handle_image_command(line.strip(), text_offset=len('\n'.join(lines)) + bool(lines)):
                    continue
                lines.append(line)
            user_input = "\n".join(lines).rstrip("\n")
            state['pending_images'] = [{**image, **({'textOffset': min(image['textOffset'], len(user_input))}
                if 'textOffset' in image else {})} for image in state['pending_images']]
            if not user_input:
                continue
            command = user_input.lower()

        if exercise_definitions and user_input.startswith('/generate '):
            # Export instructions must enter the conversation before any approval gate.
            trimmed = user_input[len('/generate'):].lstrip()
            prefix_length = len(user_input) - len(trimmed)
            user_input = trimmed.rstrip()
            state['pending_images'] = [{**image, **({'textOffset': min(max(0, image['textOffset'] - prefix_length), len(user_input))}
                if 'textOffset' in image else {})} for image in state['pending_images']]
            command = user_input.lower()

        if state['pending_images'] and (user_input in ('CONFIRM REQUIREMENTS', EXACT_GENERATION_CONFIRMATION, '/continue')
                                       or user_input.startswith('/generate')):
            logger.log_print('Images are queued. Send a message about them first, or /image clear before approving a preview.')
            continue

        if question and not user_input.startswith('/') and not state['pending_images']:
            try:
                answer = answer_question(question, user_input)
            except ValueError as error:
                logger.log_print(str(error))
                continue
            user_interaction = {'question': question, 'input': user_input}
            user_input = answer
            command = user_input.lower()

        if turn_reader and user_input.startswith('/') and user_input != '/continue':
            raise ValueError("CLI commands are not supported in remote answers")

        if user_input.startswith("/generate"):
            logger.log("You> " + user_input)
            custom = user_input[len("/generate"):].strip()
            if exercise_definitions and not requirements_approved(state['messages']):
                logger.log_print('Generation blocked: review and CONFIRM REQUIREMENTS before generating.')
                continue
            if exercise_definitions:
                try:
                    snapshot = confirmed_draft(state["messages"], provided_equipment, args.allow_educated_load_guesses, require_confirmation=True)
                    review_followup_instructions(client, snapshot, state['messages'], provided_equipment, training_history, logger)
                    if training_history and (snapshot.get('historyFingerprint') != training_history.fingerprint
                        or training_history.unreviewed(snapshot['planIndex'], state['messages'], provided_equipment)
                        or training_history.load_suitability_errors(snapshot['planIndex'], state['messages'], provided_equipment)):
                        raise ValueError('Review current training evidence and re-audit the preview first')
                except ValueError as error:
                    logger.log_print(f"Generation blocked: {error}")
                    persist_current()
                    continue
            result = execute_workout_generation(
                client,
                state["messages"],
                custom,
                None,
                provided_equipment,
                logger,
                script_dir,
                force_use_reasoner=force_use_reasoner,
                allow_educated_load_guesses=args.allow_educated_load_guesses,
                training_history=training_history,
            )
            if result["success"]:
                for emitter_turn in result.get("emitter_conversations", []):
                    state["messages"].append(
                        _message(
                            "emitter",
                            step=emitter_turn["step"],
                            item_id=emitter_turn["item_id"],
                            request_messages=emitter_turn["request_messages"],
                            response_content=emitter_turn["response_content"],
                        )
                    )
                current_record = load_conversation_record(state["conversation_id"], script_dir) or {}
                persist_current(
                    _metadata_for_generation_result(
                        result,
                        state["log_path"],
                        current_record.get("metadata", {}).get("generated_output_paths"),
                    )
                )
            elif result.get("error"):
                logger.log_print(f"Generation error: {result['error']}")
                persist_current(_metadata_for_generation_result(result, state["log_path"]))
            report_usage(logger)
            continue

        if command == "/resume-progress":
            resume_generation_picker()
            continue

        if command == "/resume":
            logger.log("You> /resume")
            conversations = list_conversations(script_dir)
            if not conversations:
                logger.log_print("No saved conversations found.")
                continue

            logger.log_print("")
            logger.log_print("Saved conversations:")
            logger.log_print("=" * 70)
            for index, conversation in enumerate(conversations, start=1):
                logger.log_print(
                    f"{index}. {conversation['conversation_id'][:8]} | {conversation['status']} | "
                    f"{_format_timestamp(conversation.get('updated_at'))} | "
                    f"{conversation['message_count']} turn(s)"
                )
            logger.log_print("=" * 70)

            try:
                choice = input(f"\nSelect conversation (1-{len(conversations)}) or 'c' to cancel: ").strip().lower()
            except KeyboardInterrupt:
                logger.log_print("\nCancelled. Returning to prompt...")
                continue
            logger.log("resume choice: " + choice)
            if choice == "c":
                continue
            try:
                idx = int(choice) - 1
            except ValueError:
                logger.log_print("Invalid selection.")
                continue
            if not (0 <= idx < len(conversations)):
                logger.log_print("Invalid selection.")
                continue
            selected = conversations[idx]
            resume_conversation_by_id(selected['conversation_id'])
            continue

        if command == "/list-conversations":
            logger.log("You> /list-conversations")
            conversations = list_conversations(script_dir)
            if not conversations:
                logger.log_print("No saved conversations found.")
                continue
            logger.log_print("")
            logger.log_print("Saved conversations:")
            logger.log_print("=" * 70)
            for conversation in conversations:
                logger.log_print(
                    f"{conversation['conversation_id'][:8]} | {conversation['status']} | "
                    f"{_format_timestamp(conversation.get('updated_at'))} | "
                    f"{conversation['message_count']} turn(s)"
                )
            logger.log_print("=" * 70)
            continue

        if command.startswith("/resume-conversation"):
            logger.log("You> " + user_input)
            parts = user_input.split(maxsplit=1)
            if len(parts) < 2:
                logger.log_print("Usage: /resume-conversation <conversation_id>")
                continue
            resume_conversation_by_id(parts[1].strip())
            continue

        if command.startswith("/show-turns"):
            logger.log("You> " + user_input)
            parts = user_input.split(maxsplit=1)
            if len(parts) == 1:
                _render_turns(state["messages"], logger)
                continue
            resolved_id = resolve_conversation_id(parts[1].strip(), script_dir)
            if not resolved_id:
                logger.log_print(f"Could not resolve conversation id: {parts[1].strip()}")
                continue
            record = load_conversation_record(resolved_id, script_dir)
            if not record:
                logger.log_print(f"Conversation not found: {parts[1].strip()}")
                continue
            _render_turns(record["messages"], logger)
            continue

        if command == "/list-progress":
            logger.log("You> /list-progress")
            progress_list = list_available_progress(script_dir)
            if not progress_list:
                logger.log_print("No saved generation progress found.")
                continue
            logger.log_print("")
            logger.log_print("All saved generation progress:")
            logger.log_print("=" * 70)
            for progress in progress_list:
                status_icon = "✓" if progress["status"] == "complete" else "○"
                logger.log_print(
                    f"{status_icon} Session: {progress['short_id']} | Step: {progress['current_step']} | "
                    f"{_format_timestamp(progress.get('timestamp'))} | {progress['status']}"
                )
            logger.log_print("=" * 70)
            continue

        if command.startswith("/clear-progress"):
            logger.log("You> " + user_input)
            parts = user_input.split(maxsplit=1)
            if len(parts) < 2:
                logger.log_print("Usage: /clear-progress <session_id>")
                logger.log_print("Use /list-progress to see available session IDs")
                continue
            session_id = parts[1].strip()
            if delete_progress_file(session_id, script_dir):
                logger.log_print(f"Progress file for session {session_id[:8]} deleted.")
            else:
                logger.log_print(f"Could not find or delete progress file for session {session_id[:8]}")
            continue

        if command == "/clear-all-progress":
            logger.log("You> /clear-all-progress")
            progress_list = list_available_progress(script_dir)
            if not progress_list:
                logger.log_print("No saved generation progress found.")
                continue
            confirm = input(f"Are you sure you want to delete all {len(progress_list)} progress file(s)? (yes/no): ").strip().lower()
            logger.log("clear-all-progress confirm: " + confirm)
            if confirm == "yes":
                deleted_count = 0
                for progress in progress_list:
                    if delete_progress_file(progress["session_id"], script_dir):
                        deleted_count += 1
                logger.log_print(f"Deleted {deleted_count} progress file(s).")
            else:
                logger.log_print("Cancelled.")
            continue

        logger.log("You> " + user_input)
        state["messages"].append(_message("user", content=user_input,
            **({'userInteraction': user_interaction} if user_interaction else {}),
            **({'imageAttachments': list(state['pending_images'])} if state['pending_images'] else {})))
        state['pending_images'].clear()
        try:
            if block_template is not None and user_input in ('CONFIRM REQUIREMENTS', '/continue'):
                from .deterministic_block import review_block_template
                if training_history:
                    training_history.begin_turn()
                persist_current()
                reviewed = review_block_template(block_template, state['messages'], provided_equipment,
                    training_history, client, logger, allow_educated_load_guesses=args.allow_educated_load_guesses)
                state['messages'] = reviewed
                block_template = None
                persist_current()
                print_markdown(reviewed[-1]['content'], logger)
                continue
            if command == '/continue' and provided_equipment:
                refreshed = revalidate_saved_preparation(state['messages'], provided_equipment,
                    getattr(training_history, 'fingerprint', None), training_history=training_history)
                if refreshed:
                    arguments, result = refreshed
                    call_id = 'revalidate_' + uuid.uuid4().hex[:12]
                    state['messages'].append(_message('assistant', content=None, tool_calls=[{
                        'id': call_id, 'type': 'function', 'function': {
                            'name': 'prepare_workout_sessions', 'arguments': json.dumps(arguments)}}]))
                    state['messages'].append(_message('tool', tool_call_id=call_id, content=json.dumps(result)))
                    logger.log_print('Revalidated the saved movement proposal against the current allocator; discovery was reused.')
            if training_history:
                training_history.begin_turn()
            requirements_tool = workout_requirements_tool(provided_equipment, state['messages'])
            if session_library and exercise_definitions:
                requirements_tool['function']['description'] += (
                    ' For explicitly required movements absent from the library, keep the exact user wording '
                    'in exerciseSelection.requiredNames. MCP generates and reviews missing definitions '
                    'before resolution. Do not invent variants or substitute other exercises.')
            search_tool = exercise_library_search_tool(provided_equipment)
            tools = [GENERATE_WORKOUT_TOOL]
            if exercise_definitions:
                tools = [requirements_tool, record_planning_decisions_tool(state['messages'], provided_equipment)]
                if requirements_approved(state['messages']):
                    tools.extend([GENERATE_WORKOUT_TOOL, search_tool, GET_EXERCISE_CANDIDATES_TOOL,
                                  AUDIT_WORKOUT_PLAN_TOOL, ALLOCATE_WORKOUT_SETS_TOOL, GET_WORKOUT_DRAFT_TOOL, PROPOSE_WORKOUT_ALTERNATIVES_TOOL, ACCEPT_WORKOUT_ALTERNATIVE_TOOL])
            if training_history and requirements_approved(state['messages']):
                tools.append(GET_TRAINING_EVIDENCE_TOOL)
            generation_metadata: Optional[Dict[str, Any]] = None
            preview_ready = False
            pending_user_question = None
            deferred_preview = None
            requires_plan_revision = False
            failed_draft_signatures = set()
            failed_tool_signatures = set()
            weekly_screens = {}
            if user_input == '/continue':
                _, previous_audit = _latest_result(state['messages'], 'audit_workout_plan')
                if (previous_audit.get('submittedDraft') and previous_audit.get('errors')
                        and not previous_audit.get('executionFailure')):
                    failed_draft_signatures.add(planning_failure_signature(
                        'audit_workout_plan', {}, previous_audit, state['messages']))
            planning_pause = None
            tool_round = 0
            metadata_failures = 0
            execution_preparation_retry = None
            execution_preparation_id = None
            execution_preparation_source = None
            pending_user_draft = None
            repair_attempt_start_index = (args.repair_attempt_start_index if args.repair_attempt_start_index is not None
                                          else len(state['messages']))
            start_planning_budget()
            while True:
                persist_current()
                api_messages = _messages_for_api(state["messages"], bool(exercise_definitions), training_history, provided_equipment)
                planning_state = request_planning_state(api_messages)
                if tool_round == 0 and user_input.strip() in ('/continue', EXACT_GENERATION_CONFIRMATION):
                    audit_index, current_audit = _latest_result(state['messages'], 'audit_workout_plan')
                    preview = {'draft_id': current_audit.get('draftId'), 'draft_preview': current_audit.get('preview')}
                    if (not _structured_requirements_amendment(state['messages'])
                            and _current_preview_is_valid(planning_state, current_audit, preview,
                                getattr(training_history, 'fingerprint', None))
                            and not any(message.get('canonicalDraftPreview') == preview['draft_id']
                                and message.get('content') == preview['draft_preview']
                                for message in state['messages'][audit_index + 1:])):
                        state['messages'].append(_message('assistant', content=preview['draft_preview'],
                            canonicalDraftPreview=preview['draft_id']))
                        print_markdown(preview['draft_preview'], logger)
                        persist_current()
                        preview_ready = True
                        break
                capability_pause = _repair_capability_pause(planning_state, user_input)
                if capability_pause:
                    planning_pause = capability_pause
                    break
                new_instruction_pending = bool(planning_state.get('newInstructionPending'))
                candidate_conflict_diagnosis = (None if new_instruction_pending else
                    planning_state.get('candidateConflictDiagnosisTask')
                    if not (planning_state.get('acceptedAlternativeSubmission') or planning_state.get('conflictCandidateSubmission'))
                    else None)
                saved_reaudit = (planning_state.get('acceptedAlternativeSubmission') or planning_state.get('conflictCandidateSubmission')
                                 or (planning_state.get('unresolvedJointCandidate') or {}).get('submission')
                                 or pending_reaudit(planning_state, user_input))
                if (tool_round == 0 and planning_state.get('requirementsApproved')
                        and (new_instruction_pending or user_input == '/continue')
                        and not planning_state.get('acceptedAlternativeSubmission')
                        and not planning_state.get('conflictCandidateSubmission')):
                    from .user_revision import direct_submission
                    pending_user_draft = direct_submission(state['messages'], provided_equipment)
                user_directed_audit = pending_user_draft is not None
                if user_directed_audit:
                    saved_reaudit = pending_user_draft
                if planning_state.get('structuralRepairUnresolved') and not saved_reaudit:
                    planning_pause = planning_state['structuralRepairUnresolved'].get('reason',
                        'Exercise selection remains unresolved; the approved requirements are unchanged.')
                    break
                repair_task = planning_state.get('repairTask')
                construction_task = planning_state.get('constructionTask')
                menu_expansion_task = planning_state.get('candidateMenuExpansionTask')
                parallel_submission = planning_state.get('parallelSubmission')
                if planning_state.get('parallelSubmissionHistoryFingerprint') != (training_history.fingerprint if training_history else None):
                    parallel_submission = None
                if saved_reaudit:
                    parallel_submission = None
                if not saved_reaudit and not candidate_conflict_diagnosis:
                    planning_pause = _repair_budget_pause(planning_state, state['messages'],
                        repair_attempt_start_index, args.max_repair_rounds, provided_equipment)
                    if planning_pause:
                        break
                conflict_diagnosis = (None if saved_reaudit or menu_expansion_task or new_instruction_pending
                                       else candidate_conflict_diagnosis or planning_state.get('conflictDiagnosisTask'))
                diagnosis_unresolved = planning_state.get('candidateConflictDiagnosisUnresolved')
                if (diagnosis_unresolved and not candidate_conflict_diagnosis and not saved_reaudit
                        and not new_instruction_pending):
                    planning_pause = (diagnosis_unresolved.get('reason') if isinstance(diagnosis_unresolved, dict) else None) or (
                        'The saved candidate trade-off diagnosis did not complete. Candidate and proof are preserved; /continue retries the diagnosis.')
                    break
                mandatory_preparation_evidence = bool(construction_task
                    and construction_task.get('stage') == 'retrieve_evidence')
                evidence_needed = pending_evidence(planning_state, user_input) if training_history else []
                if (menu_expansion_task and menu_expansion_task.get('proofScope') == 'exercise_selection_repair'
                        and not mandatory_preparation_evidence):
                    explicit_evidence_errors = {'training_evidence_required', 'training_load_suitability_unresolved'}
                    if not any(error.get('code') in explicit_evidence_errors
                            for error in (planning_state.get('lastAudit') or {}).get('errors', [])
                            if isinstance(error, dict)):
                        evidence_needed = []
                if pending_user_draft:
                    from .user_revision import missing_evidence
                    evidence_needed = (missing_evidence(pending_user_draft, provided_equipment, training_history,
                        state['messages']) if training_history and tool_round == 0 else [])
                current_menu_tradeoff = (conflict_diagnosis or {}).get('allocationConflictFingerprint')
                if planning_state.get('menuExpansionUnresolved') and not current_menu_tradeoff and not saved_reaudit:
                    unresolved = planning_state['menuExpansionUnresolved']
                    planning_pause = (unresolved.get('instruction') if isinstance(unresolved, dict) else None) or (
                        'The available exercise menu could not be expanded with a validated candidate; requirements remain unchanged.')
                    break
                if planning_state.get('alternativeAssessmentRefreshUnresolved'):
                    planning_pause = planning_state['alternativeAssessmentRefreshUnresolved'].get('reason')
                    break
                omitted_references = [f'WORKOUT_{index}' for index, day in enumerate(
                    (planning_state.get('currentDraft') or {}).get('workouts', [])) if day.get('detailsOmitted')]
                request_tools = tools + [ASK_USER_TOOL]
                selection_tools_task = ({**menu_expansion_task, 'missingDraftReferences': omitted_references}
                    if menu_expansion_task else None)
                request_tools = _candidate_menu_expansion_tools(request_tools, selection_tools_task)
                selection_options = planning_state.get('preparationSelectionOptions') or {}
                configuration_clarification = (selection_options.get('admissibleDefinitionIds') == []
                    and bool(selection_options.get('unresolvedConfigurations')))
                if planning_state.get('preparationRepairTask'):
                    request_tools = _preparation_repair_tools(
                        planning_state['preparationRepairTask'], state['messages'], provided_equipment)
                needs_week_preparation = (
                    planning_state.get('metadataOnlyRepair')
                    and planning_state.get('metadataRepairTool') == 'prepare_workout_sessions'
                ) or (construction_task and (construction_task.get('remainingWeeklySessions') or 0) >= 2)
                week_preparation_tool = (prepare_workout_sessions_tool(messages, provided_equipment, training_history,
                    selection_options=planning_state.get('preparationSelectionOptions'))
                    if needs_week_preparation else None)
                session_preparation_tool = (prepare_workout_session_tool(messages, provided_equipment, training_history,
                    selection_options=planning_state.get('preparationSelectionOptions'))
                    if construction_task else None)
                empty_repair_domain = (planning_state.get('preparationRepairTask') or {}).get('allowedDefinitionIds') == []
                if ((empty_repair_domain and not configuration_clarification)
                        or (needs_week_preparation and week_preparation_tool is None)
                        or (construction_task and session_preparation_tool is None)):
                    planning_pause = ('No eligible exercises have the reviewed evidence needed for the approved '
                        'demand/family priorities. Review candidate evidence or explicitly revise that policy before selection.')
                    break
                if planning_state.get('metadataOnlyRepair'):
                    metadata_tool = planning_state.get('metadataRepairTool', 'audit_workout_plan')
                    request_tools = [tool for tool in request_tools + ([week_preparation_tool] if metadata_tool == 'prepare_workout_sessions' else [])
                                     if tool.get('function', {}).get('name') in (metadata_tool, 'ask_user')]
                if not omitted_references:
                    request_tools = [tool for tool in request_tools if tool.get('function', {}).get('name') != 'get_workout_draft']
                else:
                    request_tools = copy.deepcopy(request_tools)
                    for tool in request_tools:
                        if tool.get('function', {}).get('name') == 'get_workout_draft':
                            tool['function']['parameters']['properties']['workoutReferences']['items']['enum'] = omitted_references
                if construction_task:
                    request_tools.append(session_preparation_tool)
                    if (construction_task.get('remainingWeeklySessions') or 0) >= 2:
                        request_tools.append(week_preparation_tool)
                    if construction_task.get('reviewAllocationBeforeDrafting'):
                        request_tools.append({'type': 'function', 'function': {
                            'name': 'draft_workout_sessions',
                            'description': 'Choose the prepared menu for prescription drafting and the full joint solve.',
                            'parameters': {'type': 'object', 'properties': {
                                'preparationId': {'const': planning_state['parallelPreparation']['preparationId']}},
                                'required': ['preparationId'], 'additionalProperties': False}}})
                    request_tools = [tool for tool in request_tools if not construction_tool_failure(
                        tool.get('function', {}).get('name'), {}, planning_state)]
                blocked_discovery = set((planning_state.get('discoveryPaused') or {}).get('blockedTools', []))
                if blocked_discovery:
                    request_tools = [tool for tool in request_tools if tool.get('function', {}).get('name') not in blocked_discovery]
                    logger.log('Discovery returned no new information; reusing saved results for the pending draft task.')
                alternative_repair_task = planning_state.get('alternativeRepairTask')
                if alternative_repair_task and not candidate_conflict_diagnosis:
                    request_tools = [repair_workout_alternative_tool(alternative_repair_task), ASK_USER_TOOL]
                if (planning_state.get('requirementsApproved') and not planning_state.get('planningDecisionNeeded')
                        and not planning_state.get('newInstructionPending')):
                    request_tools = copy.deepcopy(request_tools)
                    for tool in request_tools[:]:
                        if tool.get('function', {}).get('name') != 'record_planning_decisions':
                            continue
                        item_schema = tool['function']['parameters']['properties']['decisions']['items']
                        typed_fields = [field for field in ('confirmedSetupAccess', 'confirmedStraightSetup', 'executionPrescription',
                            'confirmedCapabilityReference') if field in item_schema['properties']]
                        if typed_fields:
                            item_schema['anyOf'] = [{'required': [field]} for field in typed_fields]
                        else:
                            request_tools.remove(tool)
                if (not (repair_task or planning_state.get('editTask')) or (repair_task or {}).get('metadataFields')
                        or ((repair_task or {}).get('allocationNeedsStructuralChange')
                            and not (repair_task or {}).get('structuralAllocationAvailable'))):
                    request_tools = [tool for tool in request_tools if tool.get('function', {}).get('name') != 'allocate_workout_sets']
                if (repair_task or {}).get('structuralAllocationAvailable'):
                    request_tools = copy.deepcopy(request_tools)
                    for tool in request_tools:
                        if tool.get('function', {}).get('name') == 'allocate_workout_sets':
                            params = tool['function']['parameters']
                            params['properties'].pop('preferredSetsBySlot', None)
                            params['properties']['reallocateAcrossSessions'] = {'type': 'boolean', 'const': True}
                            params['required'].append('reallocateAcrossSessions')
                request_options = planner_response_profile(planning_state)
                if alternative_repair_task and not candidate_conflict_diagnosis:
                    request_options.update(reasoning_effort=None, activity='Repairing reviewed workout alternative',
                        tool_choice={'type': 'function', 'function': {'name': 'repair_workout_alternative'}})
                if menu_expansion_task and menu_expansion_task.get('proofScope') == 'exercise_selection_repair':
                    request_options.update(reasoning_effort=None, activity='Repairing exercise selection',
                        tool_choice=('required' if menu_expansion_task.get('stage') != 'discover_candidates'
                            else {'type': 'function', 'function': {'name': 'search_exercise_library'}}))
                elif menu_expansion_task and any(tool.get('function', {}).get('name') == 'audit_workout_plan'
                                                 for tool in request_tools):
                    request_options.update(reasoning_effort=None, activity='Expanding candidate menu',
                        tool_choice={'type': 'function', 'function': {'name': 'audit_workout_plan'}})
                if construction_task:
                    request_tools = [construction_workout_tool(construction_task) if tool.get('function', {}).get('name') == 'audit_workout_plan' else tool
                                     for tool in request_tools]
                    logger.log(f"Construction task: {construction_task['action']}; stage={construction_task['stage']}; "
                               f"remaining sessions={construction_task.get('remainingWeeklySessions')}, effort=low")
                active_draft_edit_task, sparse_repair_edits = _active_draft_edit_route(planning_state, repair_task)
                if active_draft_edit_task and not saved_reaudit:
                    request_tools = [REPAIR_WORKOUT_PLAN_TOOL if tool.get('function', {}).get('name') == 'audit_workout_plan' else tool
                                     for tool in request_tools]
                    from .planning_tools import coordinated_repair_tool, numeric_menu_repair
                    full_repair_draft, _ = latest_draft_submission(state['messages'], provided_equipment)
                    numeric_menu_task = numeric_menu_repair(active_draft_edit_task)
                    if (menu_expansion_task and (menu_expansion_task.get('proofScope') != 'exercise_selection_repair'
                            or numeric_menu_task)
                            and not saved_reaudit):
                        from .restriction_policy import effective_restrictions
                        from .repair_execution import solve_repair_candidate
                        from .repair_contract import redistribution_solver_constraints
                        _, approved_record = _latest_result(state['messages'], 'set_workout_requirements')
                        repair_contract = (active_draft_edit_task.get('repairContract')
                            or (planning_state.get('lastAudit') or {}).get('repairContract'))
                        logger.log_print('Computing a feasible menu from cached recipes before model selection...')
                        joint_menu, _, carry_error, contract_errors = solve_repair_candidate(full_repair_draft['workouts'],
                            approved_record['requirements'], provided_equipment,
                            effective_restrictions(approved_record, provided_equipment),
                            repair_contract=repair_contract, requirements_id=approved_record['requirementsId'],
                            training_history=training_history, messages=state['messages'],
                            allow_educated_load_guesses=args.allow_educated_load_guesses,
                            preserve_source_selection=False,
                            redistribution_constraints=redistribution_solver_constraints(repair_contract))
                        if carry_error or contract_errors:
                            joint_menu = {**joint_menu, 'feasible': False, 'status': 'repair_contract_conflict',
                                'errors': contract_errors, 'instruction': str(carry_error) if carry_error else ''}
                        logger.log_response('candidate_menu_solver', json.dumps(joint_menu), truncate_at=0)
                        if joint_menu.get('feasible'):
                            active_draft_edit_task['solverMenu'] = joint_menu
                        elif numeric_menu_task:
                            planning_pause = (
                                'Code could not produce an audited numerical repair from the current recipes '
                                f"(solver status: {joint_menu.get('status', 'unproven')}). "
                                'The candidate and requirements are preserved. Exercise selection, missing setup '
                                'evidence or an explicitly approved tradeoff must change before another attempt; '
                                'this result does not prove that every possible plan is infeasible.')
                            break
                    schema_task = {**active_draft_edit_task,
                        'requirementsId': planning_state.get('requirementsId'),
                        'baseDraftId': planning_state.get('currentDraftId'),
                        'currentDraft': full_repair_draft,
                        'requirements': planning_state.get('requirements', {}),
                        **({'preferSparseEdits': True} if sparse_repair_edits else {}),
                        'replacementDefinitionReferences': _retrieved_replacement_definition_references(planning_state),
                        'replacementDefinitionTypes': _replacement_definition_types(
                            provided_equipment, planning_state, full_repair_draft)}
                    from .planner_context import replacement_definition_references_by_occurrence
                    schema_task['replacementDefinitionReferencesByExercise'] = replacement_definition_references_by_occurrence(
                        full_repair_draft, schema_task['replacementDefinitionReferences'], provided_equipment,
                        schema_task['requirements'])
                    coordinated_tool = coordinated_repair_tool(schema_task)
                    request_tools = [coordinated_tool if tool.get('function', {}).get('name') == 'audit_workout_plan'
                                     else tool for tool in request_tools]
                    request_tools, strict_menu_repair = _strict_assessed_menu_repair_tools(
                        request_tools, coordinated_tool, schema_task)
                    if strict_menu_repair:
                        request_options['require_strict_tool_delivery'] = True
                text_task = planning_state.get('preparationRepairTask') or repair_task or {}
                if not saved_reaudit and planning_state.get('preparationRepairTask') and text_task.get('metadataFields') and all(is_metadata_error(error) for error in text_task.get('errors', [])):
                    text_tool = 'prepare_workout_sessions'
                    request_tools = [metadata_patch_tool(tool, text_task['metadataFields'])
                                     if tool.get('function', {}).get('name') == text_tool else tool for tool in request_tools]
                if (repair_task or planning_state.get('editTask')) and not saved_reaudit:
                    if repair_task:
                        logger.log(f"Repair task: {repair_task['baseDraftId']}, {len(repair_task.get('findingIndexes', [0]))} related finding(s) "
                                         f"({repair_task['findingCode']}); targeted patch, effort=low")
                request_tools = [_bind_current_draft_id(tool, planning_state.get('currentDraftId'))
                                 for tool in request_tools]
                request_tools = _authorized_action_tools(request_tools, state['messages'])
                if (not planning_state.get('requirementsApproved') and any(
                        tool.get('function', {}).get('name') == 'set_workout_requirements'
                        for tool in request_tools)):
                    # A mid-turn intake transition must not retain draft-stage tools.
                    request_tools = [tool for tool in request_tools if tool.get('function', {}).get('name') in (
                        'set_workout_requirements', 'record_planning_decisions',
                        ASK_USER_TOOL['function']['name'])]
                    request_options.update(require_strict_tool_delivery=True, reasoning_effort=None,
                                           activity='Extracting workout requirements')
                requirements_amendment = (_structured_requirements_amendment(state['messages'])
                    if tool_round == 0 else None)
                requirements_retry = requirements_amendment or (_requirements_review_retry_arguments(state['messages'], user_input, provided_equipment)
                    if tool_round == 0 else None)
                initial_intake = None
                if (tool_round == 0 and requirements_retry is None and exercise_definitions
                        and not planning_state.get('requirementsId')
                        and any(t['function']['name'] == 'set_workout_requirements' for t in request_tools)):
                    initial_intake = _initial_structured_intake(state['messages'])
                fixed_menu = (_required_menu(planning_state, provided_equipment, request_tools)
                              if tool_round == 0 and user_input == 'CONFIRM REQUIREMENTS' else None)
                execution_decision = (answered_execution_decision(state['messages'], provided_equipment,
                    getattr(training_history, 'fingerprint', None)) if tool_round == 0 and exercise_definitions else None)
                programming_decision = (answered_programming_decision(state['messages'], provided_equipment,
                    getattr(training_history, 'fingerprint', None)) if tool_round == 0 and exercise_definitions else None)
                alternative_approval = (next((tool for tool in request_tools
                    if tool.get('function', {}).get('name') == 'accept_workout_alternative'), None)
                    if tool_round == 0 and user_input.startswith('APPROVE ALTERNATIVE ') else None)
                screened_retry, selection_pause = _weekly_menu_retry(
                    planning_state, state['messages'], request_tools, provided_equipment, training_history, weekly_screens)
                if selection_pause:
                    planning_pause = selection_pause
                    break
                if confirmed_capabilities and tool_round == 0 and turn_reader and planning_state.get('requirementsApproved'):
                    from .planning_decisions import capability_proposal
                    proposal = capability_proposal(confirmed_capabilities, state['messages'], provided_equipment)
                    logger.log_print('Reviewing the supplied capability statement before exercise selection...')
                    content, reasoning_content = None, None
                    tool_calls = [SimpleNamespace(id='capability_' + uuid.uuid4().hex[:12], type='function',
                        function=SimpleNamespace(name='record_planning_decisions', arguments=json.dumps(proposal)))]
                elif execution_decision is not None:
                    logger.log_print('Recording your selected execution counting convention for independent review...')
                    content, reasoning_content = None, None
                    tool_calls = [SimpleNamespace(id='execution_choice_' + uuid.uuid4().hex[:12], type='function',
                        function=SimpleNamespace(name='record_planning_decisions',
                            arguments=json.dumps(execution_decision, ensure_ascii=False)))]
                elif programming_decision is not None:
                    logger.log_print('Recording your selected artifact and displayed tradeoffs for independent review...')
                    content, reasoning_content = None, None
                    tool_calls = [SimpleNamespace(id='programming_choice_' + uuid.uuid4().hex[:12], type='function',
                        function=SimpleNamespace(name='record_planning_decisions',
                            arguments=json.dumps(programming_decision, ensure_ascii=False)))]
                elif initial_intake is not None or requirements_retry is not None:
                    logger.log_print('Applying explicit structured requirements or retrying the saved source review before draft work.')
                    content, reasoning_content = None, None
                    prefix = ('requirements_intake_' if initial_intake is not None else
                              'requirements_amendment_' if requirements_amendment else 'requirements_review_')
                    intake_args = initial_intake if initial_intake is not None else requirements_retry
                    tool_calls = [SimpleNamespace(id=prefix + uuid.uuid4().hex[:12], type='function',
                        function=SimpleNamespace(name='set_workout_requirements',
                            arguments=json.dumps(intake_args, ensure_ascii=False)))]
                elif alternative_approval is not None:
                    logger.log_print('Checking your explicitly approved alternative against the saved proposal...')
                    content, reasoning_content = None, None
                    proposal_id = alternative_approval['function']['parameters']['properties']['proposalId']['enum'][0]
                    tool_calls = [SimpleNamespace(id='alternative_approval_' + uuid.uuid4().hex[:12], type='function',
                        function=SimpleNamespace(name='accept_workout_alternative',
                            arguments=json.dumps({'proposalId': proposal_id})))]
                elif execution_preparation_retry is not None:
                    logger.log_print('Resuming the saved movement menu with your reviewed counting convention...')
                    content, reasoning_content = None, None
                    tool_calls = [SimpleNamespace(id='execution_prepare_' + uuid.uuid4().hex[:12], type='function',
                        function=SimpleNamespace(name='prepare_workout_sessions',
                            arguments=json.dumps(execution_preparation_retry, ensure_ascii=False)))]
                    execution_preparation_retry = None
                elif tool_round == 0 and user_input == EXACT_GENERATION_CONFIRMATION:
                    logger.log_print('Checking the confirmed draft for export...')
                    content, reasoning_content = None, None
                    tool_calls = [SimpleNamespace(id='confirm_' + uuid.uuid4().hex[:12], type='function', function=SimpleNamespace(
                        name='generate_workout', arguments='{}'))]
                elif conflict_diagnosis:
                    logger.log_print('Refreshing the saved alternative assessment...' if conflict_diagnosis.get('staleAlternativeAssessment')
                                     else 'Diagnosing the saved menu conflict and validating negotiable alternatives...')
                    content, reasoning_content = None, None
                    tool_calls = [SimpleNamespace(id='diagnosis_' + uuid.uuid4().hex[:12], type='function', function=SimpleNamespace(
                        name='propose_workout_alternatives', arguments=json.dumps(conflict_diagnosis)))]
                elif parallel_submission:
                    logger.log_print('Auditing the combined session proposals...')
                    content, reasoning_content = None, None
                    tool_calls = [SimpleNamespace(id='combined_' + uuid.uuid4().hex[:12], type='function', function=SimpleNamespace(
                        name='audit_workout_plan', arguments=json.dumps(parallel_submission)))]
                elif evidence_needed:
                    logger.log_print(f'Retrieving missing evidence for {len(evidence_needed)} selected movements before further planning.')
                    content, reasoning_content = None, None
                    tool_calls = [SimpleNamespace(id='evidence_' + uuid.uuid4().hex[:12], type='function', function=SimpleNamespace(
                        name='get_training_evidence', arguments=json.dumps({'definition_ids': evidence_needed[start:start + 12]})))
                        for start in range(0, len(evidence_needed), 12)]
                elif saved_reaudit:
                    pending_user_draft = None
                    logger.log_print(f"Re-auditing saved draft {saved_reaudit.get('baseDraftId', 'proposal')} against the current requirements, decisions and validators.")
                    content, reasoning_content = None, None
                    saved_reaudit_action = (saved_reaudit.get('_internalAuditAction') or
                                            'saved_candidate_revalidation')
                    tool_calls = [SimpleNamespace(id='reaudit_' + uuid.uuid4().hex[:12], type='function', function=SimpleNamespace(
                        name='audit_workout_plan', arguments=json.dumps({key: value for key, value in saved_reaudit.items()
                            if key != '_internalAuditAction'})))]
                elif fixed_menu:
                    name, arguments = fixed_menu
                    logger.log_print('Preparing the exact approved exercise list for validation.')
                    content, reasoning_content = None, None
                    tool_calls = [SimpleNamespace(id='required_menu_' + uuid.uuid4().hex[:12], type='function',
                        function=SimpleNamespace(name=name, arguments=json.dumps(arguments)))]
                elif screened_retry:
                    logger.log_print('Checking another screened weekly menu against the approved requirements...')
                    content, reasoning_content = None, None
                    tool_calls = [SimpleNamespace(id='screened_menu_' + uuid.uuid4().hex[:12], type='function',
                        function=SimpleNamespace(name='prepare_workout_sessions',
                            arguments=json.dumps(screened_retry)))]
                elif (construction_task and construction_task.get('stage') == 'draft_sessions'
                      and (not construction_task.get('reviewAllocationBeforeDrafting')
                           or (execution_preparation_id and (planning_state.get('parallelPreparation') or {}).get('preparationId') == execution_preparation_id))):
                    logger.log_print('Drafting prepared sessions concurrently...')
                    content, reasoning_content = None, None
                    tool_calls = [SimpleNamespace(id='sessions_' + uuid.uuid4().hex[:12], type='function', function=SimpleNamespace(
                        name='draft_workout_sessions', arguments=json.dumps({'preparationId': planning_state['parallelPreparation']['preparationId']})))]
                elif construction_task and construction_task.get('stage') == 'retrieve_evidence':
                    planning_pause = 'Required session evidence could not be retrieved. Completed lookups are saved; use /continue to retry the missing records.'
                    break
                else:
                    if configuration_clarification:
                        request_tools = [tool for tool in request_tools
                            if tool.get('function', {}).get('name') in ('ask_user', 'record_planning_decisions')]
                        request_options.update(activity='Clarifying exercise configuration',
                            tool_choice={'type': 'function', 'function': {'name': ASK_USER_TOOL['function']['name']}})
                    model_messages = (focus_alternative_repair_request(api_messages, planning_state)
                                      if alternative_repair_task else api_messages)
                    if exercise_definitions:
                        model_messages = compact_planner_request(model_messages, provided_equipment,
                            weekly_selection=request_options.get('activity') == 'Selecting weekly movements')
                    if exercise_definitions:
                        logger.log(f"Planner context: {len(state['messages'])} saved messages -> {len(api_messages)} request messages; "
                                   f"{len(json.dumps(model_messages, ensure_ascii=False))} serialized model characters")
                    menu_choices = {}
                    if exercise_definitions and request_options.get('activity') == 'Selecting weekly movements':
                        from .menu_screening import menu_choice_tools, expand_menu_choices
                        comparison = request_planning_state(model_messages).get('menuComparison', {})
                        from .menu_tradeoffs import selection_review
                        from .planning_tools import standalone_structured_policy
                        tradeoffs = (selection_review(comparison, planning_state)
                                     if standalone_structured_policy(requirement_sources(state['messages'])) else None)
                        request_tools, menu_choices = menu_choice_tools(request_tools, comparison, review=tradeoffs)
                        from .selection_context import focus_weekly_choice
                        focused = focus_weekly_choice(model_messages, tradeoffs, menu_choices)
                        logger.log('Weekly menu search: ' + json.dumps({
                            'focused': focused is not model_messages,
                            'requestCharacters': [sum(len(m.get('content') or '') for m in batch)
                                                  for batch in (model_messages, focused)],
                            'search': comparison.get('search'), 'recommended': comparison.get('recommendedMenuId'),
                            'offered': menu_choices, 'reviewEnabled': bool(tradeoffs),
                        }, separators=(',', ':')))
                        model_messages = focused
                        weekly_screens[planning_state.get('requirementsId')] = comparison.get('options', [])
                        # A delegated weekly choice still needs a structured action
                        # when no comparison menu fits. Keep the question gate available.
                        names = {tool['function']['name'] for tool in request_tools}
                        if ((menu_choices and comparison.get('completeCatalog'))
                                or (planning_state.get('requirementsApproved')
                                    and (construction_task or {}).get('stage') == 'choose_movements'
                                    and {'prepare_workout_sessions', 'ask_user'} <= names)):
                            request_options.setdefault('tool_choice', 'required')
                    if request_options.get('activity') == 'Extracting workout requirements':
                        request_tools = _volume_intake_tools(request_tools)
                    with api_metrics_scope(logger, request_options.get('activity', 'Planning')):
                        content, tool_calls, reasoning_content = chat_call_with_loading(client, model_messages, request_tools, logger, **request_options)
                    if menu_choices:
                        expand_menu_choices(tool_calls, menu_choices, review=tradeoffs, state=planning_state,
                                            equipment=provided_equipment, logger=logger)
                    # Persist only the canonical call. Its complete schema, independent
                    # source review and confirmation gate run unchanged below.
                    if any(t['function']['name'] == 'set_volume_requirements' for t in request_tools):
                        for call in tool_calls or []:
                            if call.function.name == 'set_volume_requirements':
                                call.function.name = 'set_workout_requirements'

                # A structured replacement may name a real library definition
                # that has not yet had its authoritative metadata retrieved. Fetch
                # only those submitted IDs through the normal lookup tool before
                # attempting the edit. Unknown IDs still reach ordinary validation.
                if tool_calls:
                    submitted_audits = []
                    missing_replacement_details = set()
                    for call in tool_calls:
                        if call.function.name != 'audit_workout_plan':
                            continue
                        try:
                            submitted_arguments = json.loads(call.function.arguments)
                        except (ValueError, TypeError):
                            submitted_arguments = None
                        submitted_audits.append(submitted_arguments)
                        missing_replacement_details.update(submitted_unretrieved_replacement_references(
                            submitted_arguments, planning_state, provided_equipment))
                    if missing_replacement_details:
                        missing_replacement_details = sorted(missing_replacement_details)
                        logger.log_response('replacement_edit_batch_deferred_for_code_owned_lookup', json.dumps({
                            'submittedAuditArguments': submitted_audits,
                            'lookupDefinitionIds': missing_replacement_details}, ensure_ascii=False))
                        logger.log_print('Retrieving metadata for the explicitly selected replacement before auditing edits.')
                        maximum_ids = GET_EXERCISE_CANDIDATES_TOOL['function']['parameters']['properties'][
                            'definition_ids']['maxItems']
                        tool_calls = [SimpleNamespace(
                            id='replacement_details_' + uuid.uuid4().hex[:12], type='function',
                            function=SimpleNamespace(name='get_exercise_candidates', arguments=json.dumps(
                                {'definition_ids': missing_replacement_details[offset:offset + maximum_ids]},
                                ensure_ascii=False)))
                            for offset in range(0, len(missing_replacement_details), maximum_ids)]
                        content = None

                if content is None and tool_calls is None:
                    if tool_round == 0 and not state['messages'][-1].get('imageAttachments'):
                        state["messages"].pop()
                    logger.log_print("Cancelled. Returning to prompt...")
                    break

                has_content = content not in (None, "")
                has_tool_calls = bool(tool_calls)
                if deferred_preview and has_tool_calls:
                    deferred_preview = None

                if not has_content and not has_tool_calls:
                    if tool_round == 0 and not state['messages'][-1].get('imageAttachments'):
                        state["messages"].pop()
                    logger.log_print(
                        "The model returned an empty response with no tool call. "
                        "Nothing was added to the conversation; please retry."
                    )
                    if menu_expansion_task:
                        planning_pause = 'Candidate-menu expansion did not produce an audited candidate; the approved requirements remain unchanged.'
                        attempt = _candidate_menu_expansion_attempt(menu_expansion_task)
                        state['messages'].append(_message('assistant', content=planning_pause,
                            **({'candidateMenuExpansionAttempt': attempt} if attempt else {})))
                        persist_current()
                    break

                if menu_expansion_task and not has_tool_calls:
                    planning_pause = 'Candidate-menu expansion did not produce an audited candidate; the approved requirements remain unchanged.'

                assistant_message: Dict[str, Any] = _message("assistant")
                if menu_expansion_task and not has_tool_calls:
                    attempt = _candidate_menu_expansion_attempt(menu_expansion_task)
                    if attempt:
                        assistant_message['candidateMenuExpansionAttempt'] = attempt
                if reasoning_content is not None:
                    assistant_message["reasoning_content"] = reasoning_content
                if has_content:
                    assistant_message["content"] = content
                if has_tool_calls:
                    assistant_message["tool_calls"] = [
                        {
                            "id": tool_call.id,
                            "type": tool_call.type,
                            "function": {
                                "name": tool_call.function.name,
                                "arguments": tool_call.function.arguments,
                            },
                        }
                        for tool_call in tool_calls
                    ]
                    if saved_reaudit:
                        assistant_message['_internalAuditActions'] = {
                            call.id: saved_reaudit_action for call in tool_calls
                            if call.function.name == 'audit_workout_plan'}
                state["messages"].append(assistant_message)

                pending_audit = _latest_result(state['messages'], 'audit_workout_plan')[1]
                proposing = any(call.function.name in ('audit_workout_plan', 'allocate_workout_sets', 'record_planning_decisions') for call in (tool_calls or []))
                if has_content and (proposing or pending_audit.get('passed') is False):
                    assistant_message['unvalidatedProposal'] = True
                if has_content and not proposing:
                    if assistant_message.get('unvalidatedProposal'):
                        logger.log_print('Draft discussion — prescriptions and repairs below have not passed validation.')
                    print_markdown(content, logger)
                persist_current()

                if has_tool_calls:
                    pending_preview = None
                    batch_blocked = None
                    search_calls = []
                    for call in tool_calls:
                        if (call.function.name == "search_exercise_library" and call.function.name not in blocked_discovery
                                and not construction_tool_failure(call.function.name, {}, planning_state)):
                            try:
                                arguments = json.loads(call.function.arguments)
                                queries = arguments.get("queries")
                                if isinstance(queries, list) and 1 <= len(queries) <= 6 and all(isinstance(q, str) and 0 < len(q.strip()) <= 200 for q in queries):
                                    search_calls.append((call.id, arguments))
                            except (ValueError, AttributeError):
                                pass
                    grouped_searches = {}
                    lookup_messages = {}

                    def prepare_lookup_messages(call_ids):
                        for call in tool_calls:
                            if call.id in call_ids:
                                message = _message('tool', tool_call_id=call.id,
                                    content='Tool call started but did not complete. Treat this as a failed tool result if execution is interrupted.')
                                lookup_messages[call.id] = message
                                state['messages'].append(message)
                        persist_current()

                    def checkpoint_lookup(call_id, payload):
                        message = lookup_messages[call_id]
                        message.update(content=json.dumps(payload, ensure_ascii=False), timestamp=_timestamp_now())
                        persist_current()

                    if len(search_calls) > 1 and all(call.function.name == 'search_exercise_library'
                                                     for call in tool_calls[:len(search_calls)]):
                        prepare_lookup_messages({key for key, _ in search_calls})
                        started = time.monotonic()
                        logger.log(f"Combined library search started: {len(search_calls)} calls")
                        logger.log_request("combined library queries", json.dumps(search_calls))
                        try:
                            require_approved_requirements(state['messages'])
                            with LoadingIndicator("Searching exercise library (combined queries)") as search_loading:
                                with api_metrics_scope(logger, 'search_exercise_library'):
                                    grouped_searches = execute_library_searches(search_calls, provided_equipment, client, state["messages"],
                                        progress=lambda done, total: search_loading.update(f"Exercise search: {done}/{total} batches, up to 3 workers"),
                                        on_result=checkpoint_lookup)
                        except Exception as search_error:
                            grouped_searches = {call_id: (planning_tool_failure('search_exercise_library', search_error) if isinstance(search_error, PlanningInputError) else {
                                'passed': False, 'errors': [{'code': 'library_search_failed', 'message': str(search_error)}],
                                'instruction': 'Report the failed lookup. Do not automatically repeat it, invent matches, or change workout requirements to hide the failure.',
                            }) for call_id, _ in search_calls}
                        finally:
                            logger.log(f"Combined library search finished ({time.monotonic() - started:.2f}s)")
                        logger.log_print(f"Exercise search finished ({len(search_calls)} grouped calls, {time.monotonic() - started:.1f}s).")
                    elif (len(tool_calls) > 1 and requirements_approved(state['messages'])
                          and all(call.function.name in LOOKUP_TOOLS and call.function.name not in blocked_discovery
                                  and not construction_tool_failure(call.function.name, call.function.arguments, planning_state)
                                  for call in tool_calls)):
                        try:
                            independent = [(call.id, call.function.name, json.loads(call.function.arguments)) for call in tool_calls]
                        except (ValueError, TypeError):
                            independent = []
                        if independent:
                            prepare_lookup_messages({key for key, _, _ in independent})
                            batch_started = time.monotonic()
                            logger.log(f'Independent lookup batch started: {len(independent)} calls')
                            with LoadingIndicator(f'Retrieving {len(independent)} independent lookups'):
                                grouped_searches = execute_lookup_batch(independent, provided_equipment, client,
                                    state['messages'], training_history, logger, on_result=checkpoint_lookup)
                            logger.log_print(f'Independent lookups finished ({len(independent)} calls, {time.monotonic() - batch_started:.1f}s).')
                    for tool_call in tool_calls:
                        function_name = tool_call.function.name
                        argument_error = None
                        try:
                            function_args = json.loads(tool_call.function.arguments)
                        except json.JSONDecodeError as error:
                            function_args = {}
                            argument_error = error
                        logger.log_section("tool_call " + function_name)
                        logger.log_request("tool " + function_name, json.dumps(function_args, ensure_ascii=False))

                        completed_lookup = function_name in LOOKUP_TOOLS and tool_call.id in grouped_searches
                        if (planning_pause or batch_blocked) and not completed_lookup:
                            reason = planning_pause or batch_blocked
                            skipped = _message('tool', tool_call_id=tool_call.id, content=json.dumps({
                                'passed': False, 'skipped': True, 'tool': function_name,
                                'errors': [{'code': 'tool_batch_blocked', 'message': reason}],
                                'instruction': 'This tool was not executed. Resolve the preceding result before submitting dependent work again.'}))
                            if tool_call.id in lookup_messages:
                                lookup_messages[tool_call.id].update(skipped)
                            else:
                                state['messages'].append(skipped)
                            logger.log_print(f'Skipped {function_name}: a preceding step needs attention.')
                            persist_current()
                            continue

                        tool_message = lookup_messages.get(tool_call.id)
                        if tool_message is None:
                            tool_message = _message(
                                "tool", tool_call_id=tool_call.id,
                                content="Tool call started but did not complete. Treat this as a failed tool result if execution is interrupted.",
                            )
                            state["messages"].append(tool_message)

                        loading_label = {
                            'set_workout_requirements': 'Resolving workout requirements',
                            'record_planning_decisions': 'Checking planning choices',
                            "search_exercise_library": "Searching exercise library",
                            "audit_workout_plan": "Auditing workout volume",
                            'get_training_evidence': 'Retrieving training evidence',
                            'get_exercise_candidates': 'Retrieving exercise details',
                            'prepare_workout_session': 'Preparing next session',
                            'prepare_workout_sessions': 'Preparing shared weekly allocation',
                            'draft_workout_sessions': 'Drafting sessions in parallel',
                            'allocate_workout_sets': 'Allocating workout sets',
                        }.get(function_name)
                        loading = LoadingIndicator(loading_label) if loading_label and tool_call.id not in grouped_searches else None
                        if loading:
                            loading.start()
                        tool_started = time.monotonic()
                        latest_tool_checkpoint = None
                        coordinated_edit_submission = None
                        coordinated_repair_task = None
                        coordinated_repair_context = None
                        coordinated_base_draft = None
                        coordinated_qualification_required = False
                        coordinated_baseline_audit = copy.deepcopy(planning_state.get('lastAudit') or {})
                        try:
                            if isinstance(function_args, dict) and '_internalAuditAction' in function_args:
                                raise PlanningInputError('invalid_internal_audit_marker',
                                    'Internal audit markers are reserved for code-owned actions.', '/',
                                    'Remove the internal audit marker and submit a regular repair through the typed edit contract.')
                            if argument_error:
                                raise PlanningInputError('invalid_tool_json',
                                    f'Tool arguments are invalid JSON: {argument_error.msg} at character {argument_error.pos}.', '/',
                                    'Return one complete valid JSON object matching the tool schema. Preserve the intended fields; no arguments were executed.')
                            read_only_revalidation = (function_name == 'audit_workout_plan'
                                and _is_saved_draft_revalidation(function_args, planning_state))
                            if read_only_revalidation:
                                assistant_message.setdefault('_internalAuditActions', {})[tool_call.id] = 'saved_candidate_revalidation'
                            requirements_review_retry_call = (function_name == 'set_workout_requirements'
                                and tool_call.id.startswith('requirements_review_'))
                            if function_name == 'set_workout_requirements' and not requirements_review_retry_call:
                                validate(function_args, workout_requirements_tool(
                                    provided_equipment or {}, state['messages'])['function']['parameters'])
                                if session_library and exercise_definitions:
                                    session_library.complete_required(function_args, state['messages'], client)
                            if construction_task and function_name == 'audit_workout_plan' and not saved_reaudit and not parallel_submission and not read_only_revalidation:
                                from .planning_tools import validate_construction_submission
                                validate_construction_submission(function_args, construction_task)
                            if (function_name == 'record_planning_decisions' and planning_state.get('requirementsApproved')
                                    and not planning_state.get('planningDecisionNeeded') and not planning_state.get('newInstructionPending')
                                    and not any(item.get('confirmedSetupAccess') or item.get('confirmedStraightSetup')
                                        or item.get('executionPrescription')
                                        or item.get('confirmedCapabilityReference') for item in function_args.get('decisions', []))):
                                raise PlanningInputError('planning_decision_not_needed', 'No pending user authorization or requirement interpretation needs recording.', '/',
                                    'Apply ordinary exercise substitutions and prescriptions through a draft patch and audit. Ask about genuine new ambiguity instead of inventing a requirement decision.')
                            active_draft_edit_task, sparse_repair_edits = _active_draft_edit_route(planning_state, repair_task)
                            if active_draft_edit_task and function_name == 'audit_workout_plan' and not read_only_revalidation and (not saved_reaudit or 'edits' in saved_reaudit):
                                if not isinstance(function_args, dict) or not ('edits' in function_args or (
                                        uses_menu_selection(active_draft_edit_task)
                                        and ('sessionBlocks' in function_args or 'useSolverMenu' in function_args))):
                                    raise PlanningInputError('repair_edit_contract_required',
                                        'A saved-draft edit requires the current typed edit contract.', '/edits',
                                        'Submit stable WORKOUT_n and EXERCISE_n edits. For metadata-only repairs, change only explicitly permitted metadata fields. Do not send raw JSON Patch.')
                            if active_draft_edit_task and function_name == 'audit_workout_plan' and not read_only_revalidation and (not saved_reaudit or 'edits' in saved_reaudit):
                                current_repair_draft, _ = latest_draft_submission(state['messages'], provided_equipment)
                                if isinstance(function_args, dict) and ('edits' in function_args or 'sessionBlocks' in function_args or 'useSolverMenu' in function_args):
                                    coordinated_edit_submission = copy.deepcopy(function_args)
                                    coordinated_edit_submission['attemptedEdits'] = copy.deepcopy(
                                        {**function_args.get('edits', {}), **{
                                            key: function_args[key] for key in ('sessionBlocks', 'useSolverMenu')
                                            if key in function_args}})
                                    coordinated_qualification_required = ('useSolverMenu' in function_args or 'sessionBlocks' in function_args
                                        or _repair_requires_coordinated_qualification(function_args['edits'], current_repair_draft))
                                    coordinated_repair_task = copy.deepcopy(active_draft_edit_task)
                                    coordinated_repair_task['requirementsId'] = planning_state.get('requirementsId')
                                    coordinated_repair_task['baseDraftId'] = planning_state.get('currentDraftId')
                                    coordinated_base_draft = copy.deepcopy(current_repair_draft)
                                admission_task = {**active_draft_edit_task,
                                    'requirementsId': planning_state.get('requirementsId'),
                                    'baseDraftId': planning_state.get('currentDraftId'),
                                    **({'preferSparseEdits': True} if sparse_repair_edits else {}),
                                    'replacementDefinitionReferences': _retrieved_replacement_definition_references(planning_state),
                                    'replacementDefinitionTypes': _replacement_definition_types(
                                        provided_equipment, planning_state, current_repair_draft)}
                                from .planner_context import replacement_definition_references_by_occurrence
                                admission_task['replacementDefinitionReferencesByExercise'] = replacement_definition_references_by_occurrence(
                                    current_repair_draft, admission_task['replacementDefinitionReferences'], provided_equipment,
                                    planning_state.get('requirements', {}))
                                function_args, coordinated_repair_context = _admit_repair_scope(
                                    function_args, admission_task, current_repair_draft, state['messages'],
                                    repair_attempt_start_index, args.max_repair_rounds, provided_equipment,
                                    return_context=True, submission_context=coordinated_edit_submission,
                                    history_fingerprint=(training_history.fingerprint if training_history else None))
                            discovery_failure = (construction_tool_failure(function_name, function_args, planning_state)
                                                 or discovery_tool_failure(function_name, planning_state)) if not saved_reaudit and not read_only_revalidation else None
                            if discovery_failure:
                                function_result = {'result': json.dumps(discovery_failure), 'should_exit': False, 'generation_result': None}
                            elif function_name == 'draft_workout_sessions':
                                def checkpoint_sessions(payload):
                                    tool_message['content'] = json.dumps(payload, ensure_ascii=False)
                                    persist_current()
                                payload = draft_workout_sessions(client, function_args, state['messages'], provided_equipment,
                                    {**planning_state, 'historyFingerprint': training_history.fingerprint if training_history else None},
                                    logger=logger, progress=(lambda text: loading.update(text)) if loading else None,
                                    checkpoint=checkpoint_sessions, training_history=training_history,
                                    allow_educated_load_guesses=args.allow_educated_load_guesses)
                                function_result = {'result': json.dumps(payload, ensure_ascii=False),
                                                   'waiting_for_user': bool(payload.get('userQuestion')),
                                                   'should_exit': False, 'generation_result': None}
                            elif tool_call.id in grouped_searches:
                                function_result = {"result": json.dumps(grouped_searches[tool_call.id]), "should_exit": False, "generation_result": None}
                            elif requirements_review_retry_call:
                                saved_candidate = _recompile_requirements_review_candidate(
                                    state['messages'], provided_equipment, client,
                                    ((lambda stage: loading.update(stage)) if loading else None))
                                payload = review_requirements(client, saved_candidate, state['messages'], logger,
                                    progress=((lambda stage: loading.update(stage)) if loading else None),
                                    planning_decisions=function_args.get('planningDecisions'), equipment=provided_equipment)
                                if not payload['passed'] and payload.get('requirementsReviewQuestion'):
                                    payload['userQuestion'] = payload['requirementsReviewQuestion']
                                    function_result = {'result': json.dumps(payload, ensure_ascii=False),
                                        'waiting_for_user': True,
                                        'requirements_review_findings': payload.get('errors', []),
                                        'should_exit': False, 'generation_result': None}
                                else:
                                    pending = not requirements_approved(state['messages'], payload)
                                    function_result = {'result': json.dumps(payload, ensure_ascii=False),
                                        'requirements_preview': payload.get('requirementsPreview') if pending else None,
                                        'requirements_pending': pending,
                                        'requirements_id': payload['requirementsId'],
                                        'should_exit': False, 'generation_result': None}
                            else:
                                def checkpoint_review(payload):
                                    nonlocal latest_tool_checkpoint
                                    latest_tool_checkpoint = copy.deepcopy(payload)
                                    tool_message.update(content=json.dumps(payload, ensure_ascii=False), timestamp=_timestamp_now())
                                    persist_current()
                                construction = planning_state.get('constructionTask') or {}
                                preserve_prior_menu = (function_name == 'prepare_workout_sessions'
                                    and construction.get('reviewAllocationBeforeDrafting') is True
                                    and not repair_task and not planning_state.get('editTask')
                                    and not planning_state.get('preparationRepairTask'))
                                with api_metrics_scope(logger, function_name, submission_id=tool_call.id):
                                    function_result = handle_function_call_dep(
                                        client,
                                        state["messages"],
                                        function_name,
                                        function_args,
                                        provided_equipment,
                                        logger,
                                        script_dir,
                                        force_use_reasoner=force_use_reasoner,
                                        allow_educated_load_guesses=args.allow_educated_load_guesses,
                                        training_history=training_history,
                                        progress=((lambda done, total: loading.update(f"Exercise search: {done}/{total} batches, up to 3 workers"))
                                                  if function_name == 'search_exercise_library' else (lambda stage: loading.update(stage))) if loading else None,
                                        **({'checkpoint': checkpoint_review} if function_name == 'audit_workout_plan' else {}),
                                        **({'coordinated_repair': coordinated_repair_context}
                                           if function_name == 'audit_workout_plan'
                                           and coordinated_qualification_required else {}),
                                        **({'alternative_repair_task': alternative_repair_task}
                                           if function_name == 'repair_workout_alternative' else {}),
                                        **({'preserve_prior_menu': preserve_prior_menu}
                                           if function_name == 'prepare_workout_sessions' else {}),
                                    )
                        except Exception as tool_error:
                            if isinstance(tool_error, (ValueError, ValidationError)):
                                record_submission_rejection(tool_error, logger=logger,
                                    stage=function_name, submission_id=tool_call.id)
                            failure = planning_tool_failure(function_name, tool_error, function_args)
                            from .equipment_choices import EquipmentReview
                            if isinstance(tool_error, EquipmentReview):
                                failure['userQuestion'] = {k: tool_error.issue[k] for k in ('question', 'options')}
                                failure['equipmentReview'] = tool_error.issue
                            if (function_name == 'propose_workout_alternatives'
                                    and isinstance(function_args, dict)
                                    and function_args.get('repairCandidateId')):
                                from .joint_planning import _repair_candidate_binding
                                source_refs = {key: copy.deepcopy(function_args[key]) for key in (
                                    'requirementsId', 'baseDraftId', 'repairCandidateId',
                                    'submittedMenuFingerprint', 'feasibilityDomainFingerprint')
                                    if key in function_args}
                                failure.update(outcome='unresolved', executionFailure=True,
                                    candidateDiagnosisSource=source_refs,
                                    reason=('Candidate-scoped trade-off diagnosis did not complete: '
                                        + str(tool_error) + ' The exact candidate and saved infeasibility proof remain in the conversation; '
                                        'no requirements were relaxed or accepted. Type /continue to retry this diagnosis.'))
                                saved_candidate = _repair_candidate_binding(state['messages'],
                                    function_args['repairCandidateId'])
                                if saved_candidate:
                                    failure['candidateDiagnosisCandidate'] = copy.deepcopy(saved_candidate)
                                if function_args.get('staleAlternativeAssessment'):
                                    failure.update(requirementsId=function_args.get('requirementsId'),
                                        baseDraftId=function_args.get('baseDraftId'),
                                        assessmentRefresh={'status': 'unresolved',
                                            'repairCandidateId': function_args['repairCandidateId'],
                                            'reason': 'Saved candidate review refresh failed: ' + str(tool_error)})
                            if function_name == 'repair_workout_alternative' and isinstance(alternative_repair_task, dict):
                                failure.update(outcome='unresolved', attemptStatus='repair_failed',
                                    repairCandidateId=alternative_repair_task.get('repairCandidateId'),
                                    originalRequirementsId=alternative_repair_task.get('originalRequirementsId'),
                                    candidateSnapshot=copy.deepcopy(alternative_repair_task),
                                    reason='The bounded alternative repair failed; the exact candidate and review evidence remain saved. No alternative was approved or declared impossible.')
                            if coordinated_edit_submission is not None:
                                if not coordinated_edit_submission.get('proposalCompiled'):
                                    previous = ((coordinated_repair_task or {}).get('rejectedCoordinatedRepair') or {}).get('submittedEdits')
                                    coordinated_edit_submission['submittedEdits'] = copy.deepcopy(
                                        previous if isinstance(previous, dict) else coordinated_edit_submission.get('attemptedEdits', {}))
                                receipt = {
                                    'status': 'rejected_before_materialization',
                                    'baseDraftId': coordinated_edit_submission.get('baseDraftId'),
                                    'currentDraftId': coordinated_edit_submission.get('baseDraftId'),
                                    'requirementsId': coordinated_edit_submission.get('requirementsId'),
                                    'submittedEdits': copy.deepcopy(coordinated_edit_submission.get('submittedEdits', coordinated_edit_submission.get('edits'))),
                                    'findingsAssessment': copy.deepcopy((coordinated_repair_task or {}).get('findingsAssessment')),
                                    'reviewFindings': copy.deepcopy((coordinated_repair_task or {}).get('reviewFindings', [])),
                                    **_coordinated_repair_receipt_context(coordinated_repair_task, coordinated_baseline_audit),
                                }
                                if coordinated_edit_submission.get('attemptedEdits') != receipt['submittedEdits']:
                                    receipt['rejectedAttemptEdits'] = copy.deepcopy(coordinated_edit_submission.get('attemptedEdits'))
                                if coordinated_edit_submission.get('replacedSubmittedEdits') is not None:
                                    receipt['replacedSubmittedEdits'] = copy.deepcopy(coordinated_edit_submission['replacedSubmittedEdits'])
                                failure['coordinatedRepairReceipt'] = receipt
                                failure['findingsAssessment'] = copy.deepcopy(receipt['findingsAssessment'])
                                failure['reviewFindings'] = copy.deepcopy(receipt['reviewFindings'])
                                failure['requirementsId'] = receipt['requirementsId']
                                failure['currentDraftId'] = receipt['currentDraftId']
                                if coordinated_base_draft is not None:
                                    failure['currentDraft'] = copy.deepcopy(coordinated_base_draft)
                            if latest_tool_checkpoint is not None:
                                failure = _merge_completed_tool_checkpoint(failure, latest_tool_checkpoint)
                            _solver_menu_decline_question(failure)
                            function_result = {
                                "waiting_for_user": bool(failure.get('userQuestion')),
                                "result": json.dumps(failure, ensure_ascii=False),
                                "should_exit": False,
                                "generation_result": None,
                            }
                        finally:
                            if loading:
                                loading.stop()
                            logger.log(f"Tool {function_name} finished ({time.monotonic() - tool_started:.2f}s)")

                        if training_history and function_name == 'search_exercise_library':
                            payload = json.loads(function_result.get('result', '{}'))
                            if 'results' in payload:
                                function_result['result'] = json.dumps(training_history.annotate_search(payload, provided_equipment))
                        if function_name == 'audit_workout_plan' and menu_expansion_task and function_result.get('result'):
                            try:
                                payload = json.loads(function_result['result'])
                            except (ValueError, TypeError):
                                payload = None
                            if isinstance(payload, dict):
                                marker = _candidate_menu_expansion_audit_marker(
                                    menu_expansion_task, payload, function_args)
                                if marker:
                                    payload['candidateMenuExpansion'] = marker
                                    function_result['result'] = json.dumps(payload, ensure_ascii=False)
                        if coordinated_edit_submission is not None and function_result.get('result'):
                            try:
                                payload = json.loads(function_result['result'])
                            except (ValueError, TypeError):
                                payload = None
                            if isinstance(payload, dict) and payload.get('passed') is False:
                                base_id = coordinated_edit_submission.get('baseDraftId')
                                submitted = payload.get('submittedDraft')
                                changed_candidate = (isinstance(submitted, dict) and coordinated_base_draft is not None
                                                     and submitted != coordinated_base_draft)
                                status = ('attempted_pending_validation'
                                          if payload.get('currentDraftId') != base_id or changed_candidate
                                          else 'rejected_before_materialization')
                                receipt = {
                                    'status': status,
                                    'baseDraftId': base_id,
                                    'currentDraftId': payload.get('currentDraftId', base_id),
                                    'requirementsId': coordinated_edit_submission.get('requirementsId'),
                                    'submittedEdits': copy.deepcopy(coordinated_edit_submission.get('submittedEdits', coordinated_edit_submission.get('edits'))),
                                    'findingsAssessment': copy.deepcopy((coordinated_repair_task or {}).get('findingsAssessment')),
                                    'reviewFindings': copy.deepcopy((coordinated_repair_task or {}).get('reviewFindings', [])),
                                    **_coordinated_repair_receipt_context(coordinated_repair_task, coordinated_baseline_audit),
                                }
                                if coordinated_edit_submission.get('attemptedEdits') != receipt['submittedEdits']:
                                    receipt['rejectedAttemptEdits'] = copy.deepcopy(coordinated_edit_submission.get('attemptedEdits'))
                                if coordinated_edit_submission.get('replacedSubmittedEdits') is not None:
                                    receipt['replacedSubmittedEdits'] = copy.deepcopy(coordinated_edit_submission['replacedSubmittedEdits'])
                                payload['coordinatedRepairReceipt'] = receipt
                                payload.setdefault('findingsAssessment', copy.deepcopy(receipt['findingsAssessment']))
                                payload.setdefault('reviewFindings', copy.deepcopy(receipt['reviewFindings']))
                                function_result['result'] = json.dumps(payload, ensure_ascii=False)
                        if loading:
                            payload = json.loads(function_result.get('result', '{}'))
                            needs_attention = payload.get('passed') is False or payload.get('errors') or any(item.get('error') for item in payload.get('results', []))
                            stage = {'set_workout_requirements': 'Requirements', 'record_planning_decisions': 'Planning choices', 'search_exercise_library': 'Exercise search', 'get_training_evidence': 'Training history',
                                     'audit_workout_plan': 'Programming audit', 'get_exercise_candidates': 'Exercise details',
                                     'prepare_workout_session': 'Session preparation',
                                     'prepare_workout_sessions': 'Week preparation', 'draft_workout_sessions': 'Parallel drafting',
                                     'allocate_workout_sets': 'Set allocation'}[function_name]
                            logger.log_print(f"{stage}: {'needs attention' if needs_attention else 'complete'} ({time.monotonic() - tool_started:.1f}s).")
                            if function_name == 'audit_workout_plan' and payload.get('reviewPending'):
                                logger.log_print('Full execution review deferred until programming and evidence checks pass.')
                        record_tool_rejections(function_result.get('result', ''), logger=logger,
                            stage=function_name, submission_id=tool_call.id)
                        logger.log_response("tool result " + function_name, function_result.get("result", ""), truncate_at=8000)
                        tool_result_text = function_result.get("result", "")
                        if tool_result_text and function_name == "generate_workout":
                            if function_result.get("continue_planning"):
                                logger.log_print("The current draft needs validation. Returning to planning before asking for fresh confirmation.")
                            elif (function_result.get("generation_result") or {}).get("requires_plan_revision"):
                                logger.log_print("The programming audit found issues. Returning them to the conversation to revise the plan before asking for confirmation again.")
                            else:
                                logger.log_print(tool_result_text)
                        tool_message["content"] = function_result["result"]
                        tool_message["timestamp"] = _timestamp_now()
                        persist_current()
                        if function_result.get('waiting_for_user'):
                            findings = function_result.get('requirements_review_findings') or []
                            if findings:
                                print_markdown('\n\n'.join(
                                    finding['message'] + ('\n\n' + finding['repair'] if finding.get('repair') else '')
                                    for finding in findings), logger)
                            preview_ready = True
                            pending_preview = None
                            pending_user_question = json.loads(function_result['result'])['userQuestion']
                            batch_blocked = 'Waiting for the user to answer the displayed question.'
                        if function_result.get('decision_preview'):
                            print_markdown(function_result['decision_preview'], logger)
                        try:
                            feedback = json.loads(function_result['result'])
                        except (ValueError, TypeError):
                            feedback = {}
                        if isinstance(feedback, dict):
                            if (function_name == 'record_planning_decisions' and tool_call.id.startswith('execution_choice_')
                                    and feedback.get('passed') is True
                                    and feedback.get('decisionReview', {}).get('passed') is True):
                                execution_preparation_retry = execution_preparation_arguments(state['messages'],
                                    provided_equipment, getattr(training_history, 'fingerprint', None))
                                if execution_preparation_retry is not None:
                                    _, execution_preparation_source = _latest_result(state['messages'], 'prepare_workout_sessions')
                            elif (function_name == 'prepare_workout_sessions' and tool_call.id.startswith('execution_prepare_')
                                    and feedback.get('preparationId') and not feedback.get('errors')
                                    and execution_preparation_source
                                    and all(feedback.get(key) == execution_preparation_source.get(key) for key in (
                                        'recipeSessions', 'sourceWorkingSetBudget', 'requirementsId',
                                        'baseDraftId', 'libraryFingerprint', 'historyFingerprint'))):
                                execution_preparation_id = feedback['preparationId']
                            if (function_name in ('record_planning_decisions', 'set_workout_requirements', 'audit_workout_plan')
                                    and feedback.get('passed') is False) or function_result.get('requirements_pending'):
                                batch_blocked = f'{function_name} must be resolved before dependent work can run.'
                            failures = feedback.get('errors') or [item['error'] for item in feedback.get('results', []) if item.get('error')]
                            if not failures:
                                metadata_failures = 0
                            if failures:
                                if not planning_pause:
                                    planning_pause = _repair_cap_pause(failures)
                                unchanged_repair_task = (repair_task if function_name == 'audit_workout_plan'
                                    else alternative_repair_task if function_name == 'repair_workout_alternative' else None)
                                if (not planning_pause and unchanged_repair_task
                                        and feedback.get('passed') is False):
                                    planning_pause = _unchanged_repair_failure_pause(
                                        unchanged_repair_task, feedback, state['messages'], repair_attempt_start_index)
                                if (function_name == 'repair_workout_alternative'
                                        and feedback.get('attemptStatus') == 'joint_repair_unresolved'
                                        and not planning_pause):
                                    planning_pause = (feedback.get('reason') or
                                        'The bounded joint repair solve did not establish feasibility or infeasibility.')
                                joint_status = (feedback.get('coordinatedJointPlanning') or feedback.get('automaticAllocation') or {}).get('status')
                                if feedback.get('jointPlanningStopped') and joint_status != 'infeasible' and not planning_pause:
                                    planning_pause = feedback.get('instruction', 'Joint planning stopped; the draft is preserved.')
                                if function_name == 'audit_workout_plan' and joint_status == 'unproven' and not planning_pause:
                                    planning_pause = (feedback.get('instruction') or
                                        'Joint feasibility remains unresolved. The candidate is saved; use /continue to retry the unfinished solve.')
                                if feedback.get('executionFailure') and not feedback.get('jointConflictCandidate') and function_name == 'draft_workout_sessions' and not planning_pause:
                                    planning_pause = feedback.get('instruction', 'Joint planning stopped; completed recipes are saved.')
                                review_failure = next((error for error in failures if isinstance(error, dict)
                                    and error.get('code') in ('review_execution_failed', 'requirements_review_failed', 'decision_review_failed')), None)
                                if review_failure and not planning_pause:
                                    review_stage = {'review_execution_failed': 'Independent review',
                                                    'requirements_review_failed': 'Requirements review',
                                                    'decision_review_failed': 'Planning choice review'}[review_failure['code']]
                                    planning_pause = review_stage + ' failed: ' + review_failure.get('message', review_failure['code'])
                                execution_failure = next((error for error in failures if isinstance(error, dict)
                                    and error.get('code') == 'tool_execution_failed'), None)
                                if execution_failure and not planning_pause:
                                    planning_pause = function_name + ' failed internally: ' + execution_failure.get('message', 'Tool execution failed.')
                                if feedback.get('validationFailure') and not planning_pause:
                                    planning_pause = 'Session validation repair needs another attempt; completed sessions and unfinished proposals are saved.'
                                signature = planning_failure_signature(function_name, function_args, feedback, state['messages'])
                                metadata_failures = metadata_failures + 1 if all(is_metadata_error(error) for error in failures) else 0
                                if metadata_failures >= 3 and not planning_pause:
                                    planning_pause = 'Text repair failed three times; the rejected proposal and validation feedback are saved.'
                                discovery_blocked = any(isinstance(error, dict) and error.get('code') == 'discovery_complete' for error in failures)
                                if discovery_blocked:
                                    audit_index, _ = _latest_result(state['messages'], 'audit_workout_plan')
                                    signature = json.dumps([function_name, 'discovery_complete', audit_index])
                                    tools = [tool for tool in tools if tool.get('function', {}).get('name') != 'search_exercise_library']
                                    logger.log('Search unavailable until the draft is revised and audited; rephrasing cannot reopen discovery.')
                                if signature in failed_tool_signatures and not planning_pause:
                                    planning_pause = ('Search is still blocked for the same draft; rewording queries made no progress.' if discovery_blocked
                                                      else 'The same tool request failed again without a change.')
                                failed_tool_signatures.add(signature)
                        if function_result.get("continue_planning"):
                            requires_plan_revision = True
                            tools = [search_tool, GET_EXERCISE_CANDIDATES_TOOL, requirements_tool,
                                     record_planning_decisions_tool(state['messages'], provided_equipment), AUDIT_WORKOUT_PLAN_TOOL, ALLOCATE_WORKOUT_SETS_TOOL, GET_WORKOUT_DRAFT_TOOL, PROPOSE_WORKOUT_ALTERNATIVES_TOOL, ACCEPT_WORKOUT_ALTERNATIVE_TOOL] if exercise_definitions else []
                            if training_history:
                                tools.append(GET_TRAINING_EVIDENCE_TOOL)

                        if function_result.get("requirements_preview"):
                            state['messages'].append(_message('assistant', content=function_result['requirements_preview'],
                                canonicalRequirementsPreview=function_result['requirements_id']))
                            print_markdown(function_result["requirements_preview"], logger)
                            persist_current()
                        if function_result.get('alternative_previews'):
                            for proposal in function_result['alternative_previews']:
                                state['messages'].append(_message('assistant', content=proposal['text'], canonicalAlternativePreview=proposal['id']))
                                print_markdown(proposal['text'], logger)
                            persist_current()
                            preview_ready = True
                        if function_result.get('requirements_pending'):
                            tools = [requirements_tool, record_planning_decisions_tool(state['messages'], provided_equipment)]
                            preview_ready = True
                        if function_name == "audit_workout_plan":
                            pending_preview = function_result if function_result.get("draft_preview") else None
                            # Direct revisions already implement the follow-up. Only a
                            # background refresh needs another planning turn.
                            if (pending_preview and saved_reaudit and not user_directed_audit
                                    and planning_state.get('pendingPreviewFollowup')):
                                deferred_preview = pending_preview
                                pending_preview = None
                                logger.log_print('Review refreshed; returning to your pending request before showing a new preview.')
                            elif feedback.get('passed') is False:
                                deferred_preview = None
                            feedback = json.loads(function_result['result'])
                            errors = feedback.get('errors', [])
                            lookup_needed = errors and all(error.get('code') == 'training_evidence_required' for error in errors)
                            if feedback.get('passed') is False and not lookup_needed:
                                signature = planning_failure_signature(function_name, function_args, feedback, state['messages'])
                                if signature in failed_draft_signatures:
                                    finding = errors[0] if errors else {}
                                    planning_pause = ('Repeated unchanged draft: ' + finding.get('code', 'audit failed')
                                                      + '. ' + finding.get('repair', 'Revise the affected slot.'))
                                failed_draft_signatures.add(signature)
                                if requirements_approved(state['messages']) and search_tool not in tools:
                                    tools.append(search_tool)

                        generation_result = function_result.get("generation_result")
                        if generation_result is not None:
                            if generation_result.get("requires_plan_revision"):
                                requires_plan_revision = True
                                tools = [search_tool, GET_EXERCISE_CANDIDATES_TOOL, requirements_tool,
                                         record_planning_decisions_tool(state['messages'], provided_equipment), AUDIT_WORKOUT_PLAN_TOOL, ALLOCATE_WORKOUT_SETS_TOOL, GET_WORKOUT_DRAFT_TOOL, PROPOSE_WORKOUT_ALTERNATIVES_TOOL, ACCEPT_WORKOUT_ALTERNATIVE_TOOL] if exercise_definitions else []
                                if training_history:
                                    tools.append(GET_TRAINING_EVIDENCE_TOOL)
                            current_record = load_conversation_record(state["conversation_id"], script_dir) or {}
                            generation_metadata = _metadata_for_generation_result(
                                generation_result,
                                state["log_path"],
                                current_record.get("metadata", {}).get("generated_output_paths"),
                            )
                    if pending_user_question:
                        state['messages'].append(_message('assistant', content=format_question(pending_user_question)))
                        persist_current()
                    if pending_preview:
                        preview = pending_preview["draft_preview"]
                        state["messages"].append(_message("assistant", content=preview,
                            canonicalDraftPreview=pending_preview["draft_id"]))
                        print_markdown(preview, logger)
                        persist_current()
                        preview_ready = True
                if deferred_preview and has_content and not has_tool_calls and not pending_user_question:
                    audit_index, current_audit = _latest_result(state['messages'], 'audit_workout_plan')
                    preview_id = deferred_preview.get('draft_id')
                    preview_text = deferred_preview.get('draft_preview')
                    current_preview_is_valid = _current_preview_is_valid(planning_state, current_audit,
                        deferred_preview, getattr(training_history, 'fingerprint', None))
                    already_displayed = any(message.get('canonicalDraftPreview') == preview_id
                        and message.get('content') == preview_text
                        for message in state['messages'][audit_index + 1:])
                    if current_preview_is_valid and not already_displayed:
                        state['messages'].append(_message('assistant', content=preview_text,
                            canonicalDraftPreview=preview_id))
                        print_markdown(preview_text, logger)
                        persist_current()
                        preview_ready = True
                    deferred_preview = None
                if planning_pause or preview_ready or not has_tool_calls or (not requires_plan_revision and any(call.function.name == "generate_workout" for call in tool_calls)):
                    break
                tool_round += 1
                if tool_round >= 40:
                    planning_pause = 'Planning reached its 40-round work budget; completed work and pending repairs are saved.'
                    break

            if planning_pause:
                logger.log_print(f"Planning paused: {planning_pause} Draft, lookups and audit feedback are saved. Type /continue to resume; you do not need to rewrite your requirements. Generation still requires a passing preview and fresh CONFIRM GENERATE.")

            persist_current(generation_metadata)
            if generation_metadata or planning_pause:
                report_usage(logger)

        except KeyboardInterrupt:
            logger.log_print("\nCancelled. Returning to prompt...")
            for message in state["messages"]:
                if message.get("role") == "tool" and str(message.get("content", "")).startswith("Tool call started"):
                    message["content"] = "Tool execution cancelled by the user. Do not treat this as a successful result."
            state["messages"] = normalize_conversation_messages(state["messages"])
            persist_current()
            report_usage(logger)
            continue
        except Exception as e:
            logger.log_print(f"Error: {e}")
            if turn_reader:
                state['turn_result'] = {'success': False, 'error': str(e)}
            state["messages"] = normalize_conversation_messages(state["messages"])
            persist_current()
            report_usage(logger)
