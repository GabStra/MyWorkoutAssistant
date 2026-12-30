"""Choose an executable week from finite, validated prescription recipes."""

import copy
import hashlib
import itertools
import json
import math
import os
import time
from collections import Counter
from fractions import Fraction

from jsonschema import Draft7Validator, ValidationError

from .allocation import _audit_raw, _MILP_SOLUTION_TOLERANCE, _weekly_role_bounds
from .cp_solver import solve as _cp_solve, SolverSession, _rational
from .generation_audit import (MUSCLES, effective_concentration_status,
                               physical_setup_requirements, primary_inventory_key, primary_inventory_switch_evidence,
                               setup_resource_profile, executable_setup_evidence,
                               validate_family_set_bounds, weekly_family_set_counts,
                               volume_target_bounds, preferred_volume_target_bounds,
                               volume_preference_deviation, _setup_evidence_for_blocks,
                               _setup_resource_transition, _setup_profile_at_set)
from .planning_tools import _DRAFT_SCHEMA, _REQUIREMENTS, _strip_legacy_calibration_fields, PlanningInputError
from .programming_policy import (source_balance_dose_components, selection_precedes_execution,
    goal_tier_names, goal_programming_costs, goal_total_weights, expand_goal_tiers, settled_dose_goal_stages,
    add_relative_share_objective, relative_exposure_costs, role_concentration_keys,
    unknown_exposure_muscles, RELATIVE_SHARE_UNITS, arrangement_objectives,
    same_weekly_training_doses, marked_arrangement_comparable,
    resolve_exercise_choices, exercise_preference_cost, semantic_selection_ids,
    SESSION_BALANCE_METRICS, session_balance_count, conserved_coverage_roles, muscle_distribution_scope)
from .programming_guidelines import (
    approved_work_set_bounds, session_work_set_caps, audit_execution_details, audit_execution_rules,
    audit_training_schedule, complete_training_schedule,
    session_structure_limits,
    EXECUTION_ORDER_POLICY, execution_block_priority, execution_member_order,
    execution_block_order_key, execution_order_indices, execution_order_predecessors, equipment_setup_resources,
    movement_overlap_roles, movement_pair_evidence, execution_interference_profile, inferred_grip_demand, superset_lower_body_pair_sets,
    superset_resource_relation, superset_setup_compatibility,
)
from .programming_demands import (
    demand_distribution_inputs, demand_union_exposure_input, definition_demand_facts,
)
from .recipe_contracts import (
    progression_capability, progression_margin, recorded_evidence, reviewed_exercise_family_evidence,
    reviewed_execution_properties, CODE_OWNED_DIRECT_COVERAGE_ROLES,
)

SELECTION_POLICY_VERSION = 12
RECORDED_EVIDENCE_POLICY_VERSION = 1
_SOLVER_STAGE_SECONDS = 60
_SOLVER_SEARCH_SECONDS = 120
_SOLVER_REFINEMENT_SECONDS = 10


def solver_search_seconds():
    seconds = float(os.environ.get('MYWORKOUT_SOLVER_SEARCH_SECONDS', _SOLVER_SEARCH_SECONDS))
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError('MYWORKOUT_SOLVER_SEARCH_SECONDS must be a positive finite number of seconds.')
    return seconds


def _pending_search_blocks(goals, position, selection_prefix_stages=None):
    pending = [name for name, costs in goals[position:] if costs
        and (selection_prefix_stages is None or name not in selection_prefix_stages)]
    if goals[position][0].startswith('goal_tier_'):
        # Shared tiers retain one combined reserve for later polishing.
        return sum(name.startswith('goal_tier_') for name in pending) + int(any(
            not name.startswith('goal_tier_') for name in pending))
    return len({'execution_order' if _split_execution_goal(name) else
        'exercise_distribution' if name.startswith('exercise_distribution') else name
        for name in pending})


JOINT_POLICY_DESCRIPTOR = {
    'balanceRefinement': 'retain_proven_selected_menu_workload_and_session_spreads_if_realized_v1',
    'semanticDoseSelection': 'stable_simple_workload_balance_weakest_split_direct_shared_main_days_accessory_change_direct_days_isolation_peak_daily_support_overlap_repeat_and_setup_v10',
    'candidateOrdering': 'approved_explicit_policy_cp_sat_joint_optional_block_circuit; neutral_straight_set_ties_count_weighted_bounded_permutations; shared_tiers_follow_explicit_dose_authority; standalone_sequence_scores_require_same_selected_session_or_weekly_work',
    'developmentEmphasis': 'explicit_approved_order_only_with_binding_coverage_floors',
    'sourceBalance': 'explicit_goal_targets_saturate_at_approved_accepted_balance; standalone_after_workload_cannot_add_physical_work; legacy_ungrouped_policies_preserve_connected_approved_role_exposure',
    'workloadEconomy': 'physical_weekly_sets_before_dose_preserving_distribution',
    'structuralConcentration': 'worst_then_sum_targeted_primary_muscle_and_development_role_peaks; selection_before_sequence_preserves_physical_workload_and_prior_objective_faces; other_policies_preserve_training_doses',
    'muscleDistribution': 'selection_before_sequence_allows_within_preference_muscle_and_role_dose_changes_at_fixed_physical_workload; other_policies_preserve_training_doses',
    'relativeExposure': 'relative_role_peak_and_mean_supported_muscle_total_variation; targeted_regions_replace_parent_aggregate; upward_rounded_to_0.001_share; preworkload_shared_tiers_may_select_dose; explicit_postworkload_tiers_preserve_weekly_training_doses_and_selected_membership',
    'exerciseDistribution': 'reviewed_family_peaks_development_before_inclusion_with_fixed_weekly_development_role_doses_when_workload_precedes_diversity',
    'supersetSelection': 'documented_same_family_and_limb_form_overlap_shared_by_selection_and_comparison; reviewed_complementary_forms_exempt_and_unknown_pairs_neutral; enumerate_audited_compatible_pairs_including_reviewed_weekly_dose_references; prefer_fewer_repeated_major_lower_body_pair_sets_after_movement_overlap; no_fatigue_prediction',
    'groupArrangement': 'compare_per_session_keep_split_variants_as_complete_weeks_then_native_audit_the_selected_week; preserve_dose_and_occurrence_lineage',
}
JOINT_REPAIRABLE_AUDIT_ERRORS = frozenset({
    'session_time_exceeded', 'training_rotation_mismatch',
    'volume_below_target', 'volume_above_target',
    'weekly_direct_below_minimum', 'weekly_indirect_above_maximum',
    'superset_set_count_mismatch', 'execution_sessionStructure', 'execution_order',
    'execution_supersetNoReconfiguration',
    'required_coverage_weekly_sets_below_minimum',
    'required_coverage_sessions_below_minimum',
})
_CODE_PREPARATION_BUDGET_SEEDS = frozenset({
    'code_preparation_volume_only_seed',
    'code_preparation_hard_feasible_set_allocation_plus_existing_source_sessions',
    'submitted_candidate_session_counts',
    'solver_derived_hard_feasible_baseline',
})


def prescription_fingerprint(sessions):
    return hashlib.sha256(json.dumps([{key: value for key, value in day.items() if key not in ('name', 'description')}
        | {'exercises': [{key: value for key, value in item.items() if key not in ('placementNotes', 'satisfiesCoverage')} for item in day['exercises']]}
        for day in sessions], sort_keys=True).encode()).hexdigest()


def _source_working_set_budget_identity(sessions, source_working_set_budget):
    if source_working_set_budget is None:
        return {'source': 'unbounded_by_user', 'variableWeeklyWorkingSets': None}
    if source_working_set_budget == {'source': 'unbounded_by_user', 'variableWeeklyWorkingSets': None}:
        return {'source': 'unbounded_by_user', 'variableWeeklyWorkingSets': None}
    if (not isinstance(source_working_set_budget, dict)
            or type(source_working_set_budget.get('variableWeeklyWorkingSets')) is not int
            or source_working_set_budget['variableWeeklyWorkingSets'] < 0
            or not isinstance(source_working_set_budget.get('source'), str)
            or not source_working_set_budget['source']
            or ('preparationId' in source_working_set_budget
                and not isinstance(source_working_set_budget['preparationId'], str))):
        raise ValueError('Malformed code-owned source working-set budget provenance.')
    if source_working_set_budget['source'] in _CODE_PREPARATION_BUDGET_SEEDS:
        # A generated allocation is a search seed, not an approved workload limit.
        return {'source': 'unbounded_by_user', 'variableWeeklyWorkingSets': None}
    result = {'source': source_working_set_budget['source'],
        'variableWeeklyWorkingSets': source_working_set_budget['variableWeeklyWorkingSets']}
    if source_working_set_budget.get('preparationId'):
        result['preparationId'] = source_working_set_budget['preparationId']
    return result


def _reviewed_dose_reference_identity(workouts):
    """Canonicalize the reviewed weekly dose used only as a final tie-break."""
    if workouts is None:
        return None
    if isinstance(workouts, dict):
        frequency = workouts.get('frequency')
        weekly_sets = workouts.get('weeklySetsByDefinition')
        if (set(workouts) != {'frequency', 'weeklySetsByDefinition'}
                or type(frequency) is not int or frequency < 1
                or not isinstance(weekly_sets, dict)
                or any(not isinstance(reference, str) or not reference
                    or type(count) is not int or count < 0
                    for reference, count in weekly_sets.items())):
            raise ValueError('Malformed canonical reviewed workout-dose reference.')
        return {'frequency': frequency,
            'weeklySetsByDefinition': dict(sorted(weekly_sets.items()))}
    if not isinstance(workouts, list):
        raise ValueError('Malformed reviewed workout-dose reference.')
    weekly_sets = Counter()
    frequency_total = 0
    for workout in workouts:
        frequency = workout.get('timesCompletedInAWeek') if isinstance(workout, dict) else None
        exercises = workout.get('exercises') if isinstance(workout, dict) else None
        if type(frequency) is not int or frequency < 1 or not isinstance(exercises, list):
            raise ValueError('Malformed reviewed workout-dose reference.')
        frequency_total += frequency
        for item in exercises:
            if (not isinstance(item, dict) or not isinstance(item.get('definition_id'), str)
                    or type(item.get('numWorkSets')) is not int or item['numWorkSets'] < 0):
                raise ValueError('Malformed reviewed workout-dose reference.')
            weekly_sets[item['definition_id']] += item['numWorkSets'] * frequency
    return {'frequency': frequency_total,
        'weeklySetsByDefinition': dict(sorted(weekly_sets.items()))}


def _ordered_joint_objective_names(requirements, available):
    """Return the same shared lexicographic goal order used by the joint solver."""
    approved_order = requirements.get('objectiveOrder')
    objective_order = list(approved_order) if approved_order is not None else ['preservation']
    ordered = [name for name in objective_order if available.get(name, False)
        or name.startswith('goal_tier_')]
    if 'execution_order' in ordered:
        from .programming_policy import execution_interference_metric_names
        index = ordered.index('execution_order')
        ordered[index:index + 1] = ['ordering_' + name
            for name in execution_interference_metric_names(requirements)]
    if 'demand_distribution' in objective_order and available.get('demand_colocation', False):
        demand_index = next((index for index, name in enumerate(ordered)
            if name == 'demand_distribution'), None)
        if demand_index is not None:
            ordered.insert(demand_index + 1, 'demand_colocation')
    if 'movement_overlap' in ordered and available.get('superset_lower_body_overlap', False):
        ordered.insert(ordered.index('movement_overlap') + 1, 'superset_lower_body_overlap')
    if 'distribution' in ordered and available.get('distribution_worst', False):
        ordered.insert(ordered.index('distribution'), 'distribution_worst')
    if 'role_concentration' in ordered and available.get('role_concentration_tiebreak', False):
        role_index = ordered.index('role_concentration')
        ordered.insert(role_index + 1, 'role_concentration_tiebreak')
    if 'setup_economy' in ordered and available.get('setup_economy_transitions', False):
        ordered.insert(ordered.index('setup_economy') + 1, 'setup_economy_transitions')
    if 'setup_economy' in ordered and available.get('setup_economy_resource_switches', False):
        # Moving between ready resources is a tie-break after known setup changes.
        after = max(ordered.index(name) for name in (
            'setup_economy', 'setup_economy_transitions') if name in ordered)
        ordered.insert(after + 1, 'setup_economy_resource_switches')
    if selection_precedes_execution(requirements):
        sequence_tiebreaks = [name for name in ('setup_economy_transitions', 'setup_economy_resource_switches')
            if name in ordered]
        ordering = [name for name in ordered if name.startswith('ordering_')]
        if ordering:
            ordered = [name for name in ordered if name not in sequence_tiebreaks]
            after = ordered.index(ordering[-1]) + 1
            ordered[after:after] = sequence_tiebreaks
    # An approved execution phase expands into all its protection metrics. Keep
    # unknown components in comparison order so a later goal cannot bypass them.
    return [name for name in expand_goal_tiers(requirements, ordered)
            if available.get(name) or name.startswith('ordering_')]


def _goal_programming_objectives(variable, constraint, variables, requirements, objective_costs, offsets):
    """Compile the same target misses used by native candidate comparison."""
    goals = []
    for tier_index, tier in enumerate(requirements.get('objectiveTiers', [])):
        misses, bounds = {}, []
        for goal_index, (goal, weight) in enumerate(zip(tier, goal_total_weights(tier))):
            metric = goal['metric']
            if metric not in objective_costs:
                raise ValueError(f'Goal metric has no executable evidence: {metric}.')
            scale = _rational(goal['scale'])
            coefficients = {index: float(_rational(value) / scale)
                for index, value in objective_costs[metric].items()}
            offset = float((_rational(offsets.get(metric, 0)) - _rational(goal['target'])) / scale)
            upper = max(0, math.ceil(_rational(offset) + sum(_rational(value) * _rational(variables[index][
                'upper' if value >= 0 else 'lower']) for index, value in coefficients.items())))
            miss = variable(upper=upper, integer=False, domain_identity={
                'kind': 'goal_target_miss', 'tier': tier_index, 'metric': metric})
            constraint(('goal_target_miss', tier_index, goal_index), -math.inf, 0,
                {**coefficients, miss: -1}, offset)
            misses[miss] = float(weight)
            bounds.append(upper)
        peak = variable(upper=max(bounds), integer=False,
            domain_identity={'kind': 'goal_tier_peak', 'tier': tier_index})
        for miss in misses:
            constraint(('goal_tier_peak', tier_index, miss), -math.inf, 0, {miss: 1, peak: -1})
        goals.extend([(f'goal_tier_{tier_index}_worst', {peak: 1}),
            (f'goal_tier_{tier_index}_total', misses)])
    ordered = dict(goals)
    return [(name, ordered[name]) for name in goal_tier_names(requirements)]


def _setup_resource_groups(requirements):
    return [group for rule in (requirements or {}).get('executionRules', [])
        if rule.get('kind') == 'supersetNoReconfiguration' for group in rule.get('sharedResourceGroups', [])]


def _candidate_setup_transition_evidence(workout, definitions, requirements=None, equipment_by_id=None):
    """Use the same executed transition evidence as the final artifact audit."""
    evidence = executable_setup_evidence(workout, definitions, _setup_resource_groups(requirements), equipment_by_id)
    return {key: evidence[key] for key in ('preparationTaskCount',
        'declaredResourceConfigurations', 'distinctDeclaredResourceConfigurationCount',
        'unclassifiedConfigurationResourceIds',
        'resourceReferenceReturnCount', 'scheduledTransitionOccurrenceCount',
        'knownDeclaredChanges', 'unknownTransitions', 'unknownConfigurationTransitions',
        'declaredResourceSwitches', 'resourceIdentityComplete',
        'physicalPrimaryInventorySwitchCount', 'unknownPrimaryInventoryCount', 'primaryInventorySwitchBasis',
        'physicalConfigurationTransitions', 'knownPhysicalConfigurationChanges',
        'sameDeclaredPhysicalConfigurationStates', 'unknownPhysicalConfigurationTransitions',
        'physicalConfigurationEvidencePartial', 'physicalResourceIndependenceVerified',
        'physicalConfigurationInterpretation', 'physicalPreparationCount', 'physicalRequiredChanges',
        'initialResourceActivationCount', 'physicalPreparationTaskCount', 'readyResourceAccesses',
        'unknownPhysicalPreparationCount', 'setupEvidenceCoverage', 'unknownSetupEvidenceKey')}


def _setup_evidence_losses(baseline, candidate):
    """Preserve an exercise's evidence across placement; new unknown replacements cannot hide known requirements."""
    losses = []
    previous = [row for before in baseline for row in before.get('setupEvidenceCoverage', [])]
    retained_definitions = {row.get('definitionId') for after in candidate
        for row in after.get('setupEvidenceCoverage', []) if row.get('definitionId') is not None}
    for index, after in enumerate(candidate):
        for row in after.get('setupEvidenceCoverage', []):
            if row in previous:
                continue
            key = (row['resourceId'], row['role'], row['implementQuantity'])
            resource_matches = [old for old in previous
                if (old['resourceId'], old['role'], old['implementQuantity']) == key]
            same_exercise = [old for old in resource_matches if row.get('definitionId') is not None
                and old.get('definitionId') == row['definitionId']]
            matched = same_exercise or [old for old in resource_matches
                if old.get('definitionId') not in retained_definitions]
            lost = row['resourceId'] is None
            if matched:
                lost |= any(not set(old['knownStateDimensions']).issubset(row['knownStateDimensions'])
                    or old['loadKnown'] and not row['loadKnown'] for old in matched)
            if lost:
                losses.append({'workoutIndex': index, 'definitionId': row.get('definitionId'),
                    'resourceId': row['resourceId'], 'role': row['role']})
    return losses


def _selected_setup_evidence_gaps(menu_coverage, selected_sessions):
    """Report annotation gaps relative to the menu, without asserting infeasibility."""
    available = {}
    for row in menu_coverage:
        key = (row['resourceId'], row['role'], row['implementQuantity'])
        dimensions, load_known = available.get(key, (set(), False))
        available[key] = (dimensions | set(row['knownStateDimensions']), load_known or row['loadKnown'])
    gaps = []
    for session in selected_sessions:
        for row in session['setup'].get('setupEvidenceCoverage', []):
            key = (row['resourceId'], row['role'], row['implementQuantity'])
            dimensions, load_known = available.get(key, (set(), False))
            missing = sorted(dimensions - set(row['knownStateDimensions']))
            if row['resourceId'] is None or missing or load_known and not row['loadKnown']:
                gap = {'workoutIndex': session['workoutIndex'], 'resourceId': row['resourceId'],
                    'role': row['role'], 'implementQuantity': row['implementQuantity'],
                    'missingStateDimensions': missing, 'missingLoad': load_known and not row['loadKnown']}
                if gap not in gaps:
                    gaps.append(gap)
    return gaps


def evaluate_audited_execution(candidate, definitions, requirements, equipment_by_id=None):
    """Describe the audited execution, independently of objective order or search claims."""
    workouts, audit = candidate['workouts'], candidate['audit']
    families = {reference: definition.get('reviewedExerciseFamily', {}).get('exerciseFamilyId')
        for reference, definition in definitions.items()}
    execution = {reference: definition.get('reviewedExecution') or {}
        for reference, definition in definitions.items()}
    sessions = []
    for index, (workout, day) in enumerate(zip(workouts, audit['workouts'], strict=True)):
        exercises = workout.get('exercises', [])
        missing = sorted({item['definition_id'] for item in exercises} - set(definitions))
        if missing:
            setup = {'status': 'unavailable_definition_evidence', 'missingDefinitionReferences': missing}
        else:
            setup = _candidate_setup_transition_evidence(workout, definitions, requirements, equipment_by_id)
        groups = [list(members) for _, members in itertools.groupby(enumerate(exercises),
            lambda entry: ('group', entry[1]['superset']) if entry[1].get('superset') is not None
                else ('single', entry[0]))]
        ordering_profile = execution_interference_profile(
            [definitions.get(item['definition_id'], {}) for item in exercises],
            [item['numWorkSets'] for item in exercises], [], requirements)
        sessions.append({'workoutIndex': index, 'name': workout.get('name'),
            'orderingEvidence': {key: ordering_profile[key] for key in (
                'primaryKnown', 'executionSupportEvidence', 'supportingCountsMeaning')},
            'movementPairEvidence': movement_pair_evidence(exercises, families, execution),
            'timesCompletedInAWeek': workout.get('timesCompletedInAWeek', 1),
            'exerciseCount': len(exercises),
            'uniqueDefinitionCount': len({item['definition_id'] for item in exercises}),
            'workingSets': sum(item['numWorkSets'] for item in exercises),
            'supersetCount': sum(len(group) > 1 for group in groups),
            'coverageSets': copy.deepcopy(day.get('coverageSets', {})),
            'effectiveMuscleSets': {muscle: value['effective']
                for muscle, value in day.get('volume', {}).items()},
            'setup': setup})
    complete_setup = all('knownDeclaredChanges' in day['setup'] for day in sessions)
    return {'sessions': sessions,
        'weeklyWorkingSets': sum(day['workingSets'] * day['timesCompletedInAWeek'] for day in sessions),
        'weeklyKnownSetupChanges': (sum(day['setup']['physicalRequiredChanges'] * day['timesCompletedInAWeek']
            for day in sessions) if complete_setup else None),
        'weeklyUnknownSetupTransitions': (sum(day['setup']['unknownPhysicalPreparationCount'] * day['timesCompletedInAWeek']
            for day in sessions) if complete_setup else None),
        'weeklyPhysicalPrimaryInventorySwitches': (sum(
            day['setup']['physicalPrimaryInventorySwitchCount'] * day['timesCompletedInAWeek']
            for day in sessions) if all(day['setup'].get('physicalPrimaryInventorySwitchCount') is not None
                for day in sessions) else None),
        'weeklyDeclaredResourceSwitches': (sum(day['setup']['declaredResourceSwitches']
            * day['timesCompletedInAWeek'] for day in sessions)
            if all(day['setup'].get('resourceIdentityComplete') for day in sessions) else None),
        'weeklyKnownPhysicalConfigurationChanges': (sum(day['setup']['knownPhysicalConfigurationChanges']
            * day['timesCompletedInAWeek'] for day in sessions) if complete_setup else None),
        'weeklySameDeclaredPhysicalConfigurationStates': (sum(day['setup']['sameDeclaredPhysicalConfigurationStates']
            * day['timesCompletedInAWeek'] for day in sessions) if complete_setup else None),
        'weeklyUnknownPhysicalConfigurationTransitions': (sum(day['setup']['unknownPhysicalConfigurationTransitions']
            * day['timesCompletedInAWeek'] for day in sessions) if complete_setup else None),
        'scope': 'Exact audited execution; overlap is accounting and does not establish personal '
            'fatigue or suitability. Physical configuration facts compare sourced partial requirements, not actual '
            'retained equipment state, independent inventory, measured setup time or proof of no physical setup action.'}


def _attempted_objective_order(approved_order, stages, fallback_order=None):
    """List approved objectives whose solver stages were actually attempted."""
    objective_order = approved_order if approved_order is not None else (fallback_order or [])
    attempted = {stage.get('goal') for stage in stages if isinstance(stage, dict)}
    if 'distribution_worst' in attempted:
        attempted.add('distribution')
    return [name for name in objective_order if name in attempted
        or name.startswith('goal_tier_') and any(goal.startswith(name + '_') for goal in attempted)
        or name == 'execution_order' and any(goal.startswith('ordering_') for goal in attempted)]


def _candidate_audit_errors(candidate, requirements, context):
    workouts = candidate.get('workouts')
    audit = candidate.get('audit')
    if not isinstance(workouts, list) or not workouts or not isinstance(audit, dict):
        return ['missing_native_workouts_or_audit']
    native_errors = audit.get('errors') or []
    native_error_codes = [error.get('code') if isinstance(error, dict) else error
        for error in native_errors]
    native_errors_are_repairable = bool(native_error_codes) and all(
        code in JOINT_REPAIRABLE_AUDIT_ERRORS for code in native_error_codes)
    native_audit_has_errors = bool(native_error_codes)
    audit_workouts = audit.get('workouts')
    weekly_coverage = audit.get('weeklyCoverageSets')
    if (not isinstance(audit_workouts, list) or len(audit_workouts) != len(workouts)
            or not isinstance(weekly_coverage, dict)):
        return ['native_audit_shape_mismatch']
    role_evidence = context.get('qualifiedRoleEvidence')
    if not isinstance(role_evidence, dict):
        return ['missing_shared_qualified_role_evidence']
    budget = context.get('sourceWorkingSetBudget')
    try:
        budget = _source_working_set_budget_identity([], budget)
    except ValueError:
        return ['malformed_shared_source_budget']
    weekly_sets = 0
    fixed_workouts = context.get('fixedWorkouts', [])
    if (not isinstance(fixed_workouts, list)
            or workouts[:len(fixed_workouts)] != fixed_workouts):
        return ['fixed_workout_prefix_mismatch']
    for workout in workouts[len(fixed_workouts):]:
        if not isinstance(workout, dict) or not isinstance(workout.get('exercises'), list):
            return ['malformed_workout']
        frequency = workout.get('timesCompletedInAWeek', 1)
        if type(frequency) is not int or frequency < 1:
            return ['malformed_workout_frequency']
        for item in workout['exercises']:
            if not isinstance(item, dict):
                return ['malformed_exercise']
            definition_id = item.get('definition_id')
            qualified_roles = role_evidence.get(definition_id)
            if not isinstance(definition_id, str) or qualified_roles is None:
                return ['exercise_outside_shared_qualification_union']
            if isinstance(qualified_roles, dict):
                qualified_roles = qualified_roles.get('roles')
            if not isinstance(qualified_roles, (list, tuple, set)):
                return ['malformed_shared_qualification_evidence']
            claimed_roles = item.get('satisfiesCoverage', [])
            if (not isinstance(claimed_roles, list)
                    or set(claimed_roles) != set(qualified_roles)):
                return ['candidate_role_claim_exceeds_qualified_evidence']
            instance_id = item.get('id')
            audit_role_map = audit.get('coverageByExercise')
            if instance_id and isinstance(audit_role_map, dict):
                audited_roles = audit_role_map.get(instance_id)
                if (not isinstance(audited_roles, list)
                        or set(audited_roles) != set(claimed_roles)):
                    return ['native_audit_role_map_mismatch']
            sets = item.get('numWorkSets')
            if type(sets) is not int or sets < 0:
                return ['malformed_working_set_count']
            weekly_sets += sets * frequency
    if (budget['variableWeeklyWorkingSets'] is not None
            and weekly_sets > budget['variableWeeklyWorkingSets']):
        return ['candidate_exceeds_shared_source_budget']
    if any(not isinstance(day, dict) or not isinstance(day.get('volume'), dict)
           or not isinstance(day.get('coverageSets'), dict)
           for day in audit_workouts):
        return ['native_audit_missing_comparison_fields']
    if native_audit_has_errors:
        return (['native_audit_has_errors'] if native_errors_are_repairable
            else ['native_audit_has_unclassified_errors'])
    return []


def _exercise_distribution_profiles(definitions_by_role, required_roles, family_by_reference,
                                    role_intents=None):
    """Compare sourced families only within completely classified executable role pools."""
    role_intents = role_intents or {}
    profile_roles = {}
    for role in required_roles:
        definitions = tuple(sorted(set(definitions_by_role.get(role, ()))))
        if (len(definitions) >= 2 and all(ref in family_by_reference for ref in definitions)
                and len({family_by_reference[ref] for ref in definitions}) >= 2):
            profile_roles.setdefault(definitions, []).append(role)
    profiles = [{'roles': sorted(roles),
             'intent': ('development' if any(role_intents.get(role) == 'development'
                 for role in roles) else 'inclusion'), 'definitionRefs': list(definitions),
             'familyDefinitions': {family: [ref for ref in definitions if family_by_reference[ref] == family]
                for family in sorted({family_by_reference[ref] for ref in definitions})}}
        for definitions, roles in sorted(profile_roles.items())]
    # Inclusion pools must not suppress a development pool, or vice versa.
    return [profile for profile in profiles if not any(
        profile['intent'] == other['intent']
        and set(profile['definitionRefs']) < set(other['definitionRefs']) for other in profiles)]


def _add_exercise_distribution_objective(variable, constraint, option_variables, sessions,
                                         fixed_workouts, required_roles, family_by_reference,
                                         role_intents=None, *, profiles=None):
    if profiles is None:
        definitions_by_role = {role: set() for role in required_roles}
        for _, _, _, option in option_variables:
            for item in option['items']:
                for role in set(item.get('satisfiesCoverage', [])) & set(definitions_by_role):
                    if role:
                        definitions_by_role[role].add(item['definition_id'])
        for workout in fixed_workouts:
            for item in workout.get('exercises', []):
                for role in set(item.get('satisfiesCoverage', [])) & set(definitions_by_role):
                    definitions_by_role[role].add(item['definition_id'])
        profiles = _exercise_distribution_profiles(definitions_by_role, required_roles,
            family_by_reference, role_intents)
    costs, peaks = {}, []
    for profile_index, profile in enumerate(profiles):
        refs = set(profile['definitionRefs'])
        fixed_weekly = {family: sum(item.get('numWorkSets', 0)
                * workout.get('timesCompletedInAWeek', 1)
            for workout in fixed_workouts for item in workout.get('exercises', [])
            if item.get('definition_id') in family_refs)
            for family, family_refs in profile['familyDefinitions'].items()}
        upper = sum(fixed_weekly.values()) + sum(
            option['count'] * sessions[day]['timesCompletedInAWeek']
                * sum(item.get('definition_id') in refs for item in option['items'])
            for _, day, _, option in option_variables)
        peak = variable(upper=upper, lower=max(fixed_weekly.values(), default=0),
            integer=False, domain_identity={'kind': 'exercise_distribution_peak',
                'profileIndex': profile_index, 'roles': profile['roles'],
                'definitionRefs': profile['definitionRefs']})
        costs[peak] = 1
        peaks.append((profile, peak))
        for family, family_refs in profile['familyDefinitions'].items():
            coefficients = {index: option['count'] * sessions[day]['timesCompletedInAWeek']
                    * sum(item.get('definition_id') in family_refs for item in option['items'])
                for index, day, _, option in option_variables
                if any(item.get('definition_id') in family_refs for item in option['items'])}
            constraint(('exercise_distribution', profile_index, family), -math.inf, 0,
                {**coefficients, peak: -1}, fixed_weekly[family])
    return costs, profiles, peaks


def _qualified_exercise_distribution_profiles(requirements, context):
    """Keep the qualified family comparison universe stable while choices narrow."""
    required_roles = [rule['key'] for rule in requirements.get('requiredCoverage', [])]
    role_intents = {rule['key']: rule.get('intent') for rule in requirements.get('requiredCoverage', [])}
    definitions_by_role = {role: [] for role in required_roles}
    for reference, evidence in context.get('qualifiedRoleEvidence', {}).items():
        roles = evidence.get('roles', []) if isinstance(evidence, dict) else evidence
        for role in set(roles or ()) & set(required_roles):
            definitions_by_role[role].append(reference)
    families = (context.get('exerciseFamilyEvidence') or {}).get('familyByReference') or {}
    return _exercise_distribution_profiles(definitions_by_role, required_roles, families, role_intents)


def _add_execution_complementarity_objective(variable, constraint, option_variables, sessions,
                                             execution_by_reference, family_by_reference=None):
    """Penalize documented repeated forms while retaining unknown pair evidence."""
    costs, inventory = {}, {
        'verifiedComplementaryPairs': [], 'documentedOverlapPairs': [], 'unresolvedPairs': []}
    for day_index in range(len(sessions)):
        items = [item for _, day, _, option in option_variables if day == day_index
            for item in option['items']]
        frequency = sessions[day_index]['timesCompletedInAWeek']
        active_by_reference = {}
        for pair_evidence in movement_pair_evidence(items, family_by_reference, execution_by_reference):
            pair_evidence = {'workoutIndex': day_index, **pair_evidence}
            if pair_evidence['status'] == 'documented_complementary':
                inventory['verifiedComplementaryPairs'].append(pair_evidence)
                continue
            if pair_evidence['status'] == 'unknown':
                inventory['unresolvedPairs'].append(pair_evidence)
                continue
            inventory['documentedOverlapPairs'].append(pair_evidence)
            first, second = pair_evidence['definitionReferences']
            for reference in (first, second):
                if reference in active_by_reference:
                    continue
                matching = [index for index, option_day, _, option in option_variables
                    if option_day == day_index and any(item['definition_id'] == reference
                        for item in option['items'])]
                active = variable(domain_identity={'kind': 'execution_role_definition_active',
                    'workoutIndex': day_index, 'definitionRef': reference})
                active_by_reference[reference] = active
                for index in matching:
                    constraint(('execution_role_definition_selected', day_index, reference, index),
                        -math.inf, 0, {index: 1, active: -1})
                constraint(('execution_role_definition_active', day_index, reference),
                    -math.inf, 0, {active: 1, **dict.fromkeys(matching, -1)})
            pair_var = variable(domain_identity={'kind': 'execution_complementarity_pair',
                'workoutIndex': day_index, 'definitionRefs': [first, second]})
            costs[pair_var] = frequency
            constraint(('execution_complementarity_pair_used', day_index, first, second),
                -1, math.inf, {pair_var: 1, active_by_reference[first]: -1,
                    active_by_reference[second]: -1})
            for reference in (first, second):
                constraint(('execution_complementarity_pair_selected', day_index, first, second, reference),
                    -math.inf, 0, {pair_var: 1, active_by_reference[reference]: -1})
    return costs, inventory


def _add_balance_control_objective(variable, constraint, option_variables, sessions,
                                   eligible_references, fixed_workouts):
    """Reward one verified weekly balance-control exposure, without rewarding extra sets."""
    fixed_present = any(item.get('definition_id') in eligible_references
        for workout in fixed_workouts for item in workout.get('exercises', []))
    if fixed_present:
        return {}
    options = [index for index, _, _, option in option_variables
        if any(item['definition_id'] in eligible_references for item in option['items'])]
    if not options:
        return {}
    active = variable(upper=1, lower=0, integer=True,
        domain_identity={'kind': 'verified_balance_control_weekly_presence'})
    for index in options:
        # Recipe-option variables are binary; one selected occurrence is enough.
        constraint(('balance_control_presence_requires_selected_option', index), -math.inf, 0,
            {index: 1, active: -1})
    constraint(('balance_control_presence_requires_eligible_option',), -math.inf, 0,
        {active: 1, **dict.fromkeys(options, -1)})
    missing = variable(upper=1, lower=0, integer=True,
        domain_identity={'kind': 'verified_balance_control_weekly_absence'})
    constraint(('balance_control_presence_or_absence'), 1, 1, {active: 1, missing: 1})
    return {missing: 1}


def _add_reviewed_dose_preservation_objective(variable, constraint, option_variables,
                                               sessions, reference):
    if reference is None:
        return {}, 0
    if (not isinstance(reference, dict)
            or reference.get('frequency') != sum(session['timesCompletedInAWeek'] for session in sessions)
            or not isinstance(reference.get('weeklySetsByDefinition'), dict)):
        raise ValueError('The reviewed dose reference does not match the current session schedule.')

    baseline = reference['weeklySetsByDefinition']
    candidate_definitions = {item['definition_id'] for _, day_index, _, option in option_variables
        for item in option['items']}
    costs = {}

    fixed_offset = 0
    for definition_ref in sorted(candidate_definitions | set(baseline)):
        target = baseline.get(definition_ref, 0)
        coefficients = {index: option['count'] * sessions[day_index]['timesCompletedInAWeek'] * sum(
            item['definition_id'] == definition_ref for item in option['items'])
            for index, day_index, _, option in option_variables
            if any(item['definition_id'] == definition_ref for item in option['items'])}
        if not coefficients:
            fixed_offset += target
            continue
        upper = target + sum(coefficients.values())
        deviation = variable(upper=upper, lower=0, integer=False,
            domain_identity={'kind': 'reviewed_dose_deviation', 'definitionRef': definition_ref})
        constraint(('reviewed_dose_deviation', definition_ref, 1), -math.inf, 0,
            {**coefficients, deviation: -1}, -target)
        constraint(('reviewed_dose_deviation', definition_ref, -1), -math.inf, 0,
            {**{index: -value for index, value in coefficients.items()}, deviation: -1}, target)
        costs[deviation] = 1
    return costs, fixed_offset


def _exercise_distribution_summary(workouts, profiles, stage, requested, family_evidence,
                                   development_stage=None, dose_locking=None):
    weekly_sets_by_definition = {}
    for workout in workouts:
        frequency = workout.get('timesCompletedInAWeek', 1)
        for item in workout.get('exercises', []):
            reference = item.get('definition_id')
            weekly_sets_by_definition[reference] = weekly_sets_by_definition.get(reference, 0) + (
                item.get('numWorkSets', 0) * frequency)
    profile_summaries = []
    for profile in profiles:
        exposure = {reference: weekly_sets_by_definition.get(reference, 0)
            for reference in profile['definitionRefs']}
        family_exposure = {family: sum(exposure[ref] for ref in refs)
            for family, refs in profile['familyDefinitions'].items()}
        profile_summaries.append({**copy.deepcopy(profile),
            'weeklyWorkingSetsByDefinition': exposure,
            'weeklyWorkingSetsByFamily': family_exposure,
            'peakFamilyWeeklyWorkingSets': max(family_exposure.values(), default=0)})
    development_profile_count = sum(profile.get('intent') == 'development' for profile in profiles)
    return {
        'status': stage.get('status') if stage else
            'not_requested' if not requested else 'no_completely_reviewed_alternative_family_pools'
            if not profiles else 'not_run_after_solver_stop',
        'objectiveValue': stage.get('value') if stage else None,
        'unit': 'sum_of_peak_family_weekly_working_sets_per_deduplicated_role_profile',
        'profiles': profile_summaries,
        'familyEvidence': copy.deepcopy(family_evidence),
        'developmentPriority': ({'status': development_stage.get('status'),
            'objectiveValue': development_stage.get('value'),
            'profileCount': development_profile_count}
            if development_stage else {'status': ('not_run_after_solver_stop' if development_profile_count
                else 'no_multifamily_development_profiles'),
                'objectiveValue': None,
                'profileCount': development_profile_count}),
        'doseLocking': copy.deepcopy(dose_locking or {
            'scope': 'not_applied', 'roleWeeklyWorkingSets': {}}),
        'knownScope': ('Only maximal completely family-classified qualified role pools represented by executable recipes '
            'in this menu. Unclassified pools are omitted, never scored as diverse. '
            'Strict subset pools are removed within the same intent; overlapping development and inclusion pools '
            'remain separate preferences. '
            'This is not the full library or a fatigue, adequacy, or suitability score.'),
        'interpretation': ('Development-profile family concentration is optimized before total family concentration. '
            'When workload_economy precedes family distribution, weekly totals for explicitly intended development '
            'roles are held at the workload-stage values while exercise-family choices can change. Inclusion-role '
            'amounts remain free to change subject to hard requirements. Otherwise, family distribution preserves '
            'only approved hard floors.'),
    }


def _weekly_role_dose_coefficients(option_variables, sessions, required_roles):
    coefficients = {role: {} for role in required_roles}
    for index, day_index, _, option in option_variables:
        frequency = sessions[day_index]['timesCompletedInAWeek']
        for role in required_roles:
            exposure = option['coverage'].get(role, 0) * frequency
            if exposure:
                coefficients[role][index] = exposure
    return coefficients


def _weekly_role_doses(chosen, coefficients, required_roles, fixed_coverage=None):
    fixed_coverage = fixed_coverage or {}
    return {role: fixed_coverage.get(role, 0) + sum(
        value * chosen[index] for index, value in coefficients.get(role, {}).items())
        for role in required_roles}


def _lock_weekly_role_doses(features, chosen, coefficients, required_roles):
    """Preserve qualified weekly role totals while leaving recipe choice free."""
    locked = _weekly_role_doses(chosen, coefficients, required_roles)
    for role, values in coefficients.items():
        target = sum(value * chosen[index] for index, value in values.items())
        features.append((('exercise_distribution_role_dose', role), target, target, 0, values))
    return locked


def _role_concentration_keys(requirements):
    return role_concentration_keys(requirements)


def _unknown_volume_preference_targets(report, requirements):
    targets = {muscle for key in ('weeklyEffectiveSets', 'perSessionEffectiveSets')
        for muscle, bounds in requirements.get('auditTargets', {}).get(key, {}).items()
        if preferred_volume_target_bounds(bounds) is not None}
    unknown = {muscle for muscle in targets if report.get('regionalTargetEvidence', {}).get(
        muscle, {}).get('status') == 'unknown_selected_aggregate_contributions'}
    evidence = report.get('volumePreferenceEvidence', {})
    unknown.update(item['muscle'] for key in ('weekly', 'perSession') for item in evidence.get(key, [])
        if item.get('muscle') in targets and item.get('status') == 'unknown')
    return unknown


def _joint_candidate_objective_costs(candidate, requirements, context):
    """Score the audited artifact with solver-equivalent objective formulas.

    Role peak comparison costs retain the solver's raw frequency-scaled numerator;
    the solver receipt separately reports per-occurrence values after division by
    total training frequency.
    """
    workouts, report = candidate['workouts'], candidate['audit']
    audited_days = report['workouts']
    frequencies = [workout.get('timesCompletedInAWeek', 1) for workout in workouts]
    total_frequency = sum(frequencies)
    costs = {}
    if 'exercise_preference' in (requirements.get('objectiveOrder') or []):
        definitions = context.get('setupDefinitions')
        costs['exercise_preference'] = None
        if definitions is not None:
            choices = resolve_exercise_choices(requirements, {'exerciseDefinitions': list(definitions.values())})
            costs['exercise_preference'] = exercise_preference_cost(workouts, definitions, choices)
    if 'execution_order' in (requirements.get('objectiveOrder') or []):
        from .programming_guidelines import execution_interference_score
        from .programming_policy import execution_interference_metric_names
        names = execution_interference_metric_names(requirements)
        definitions = context.get('setupDefinitions')
        sequence_costs = {name: 0 for name in names}
        if definitions is not None:
            known = True
            for workout in workouts[len(context.get('fixedWorkouts', [])):]:
                blocks = list(_blocks([workout]))
                profiles = [execution_interference_profile(
                    [definitions[item['definition_id']] for item in block],
                    [item['numWorkSets'] for item in block],
                    set().union(*(set(item.get('satisfiesCoverage', [])) for item in block)), requirements)
                    for block in blocks]
                known &= all(profile['primaryKnown'] for profile in profiles)
                values = execution_interference_score(list(range(len(blocks))), profiles, requirements)
                for name, value in zip(names, values):
                    sequence_costs[name] += value * workout.get('timesCompletedInAWeek', 1)
            costs.update({'ordering_' + name: value if known else None
                for name, value in sequence_costs.items()})
    if 'exercise_count' in (requirements.get('objectiveOrder') or []):
        from .programming_policy import exercise_count_preference_facts
        definitions = context.get('setupDefinitions')
        costs['exercise_count'] = None
        if definitions is not None:
            domain_refs = context.get('qualifiedRoleEvidence', definitions).keys()
            domain_facts = exercise_count_preference_facts(
                [definitions[reference] for reference in domain_refs if reference in definitions], requirements)
            selected_facts = exercise_count_preference_facts([
                definitions[item['definition_id']] for workout in workouts
                for item in workout.get('exercises', [])], requirements)
            known_muscles = {muscle for muscle, fact in domain_facts.items() if fact['count'] is not None}
            costs['exercise_count'] = (sum(fact['shortfall'] + fact['excess']
                for muscle, fact in selected_facts.items()
                if muscle in known_muscles and fact['count'] is not None) if known_muscles else None)
    if 'setup_economy' in (requirements.get('objectiveOrder') or []):
        costs['execution_blocks'] = sum(len(list(_blocks([workout])))
            * workout.get('timesCompletedInAWeek', 1)
            for workout in workouts[len(context.get('fixedWorkouts', [])):])
        definitions = context.get('setupDefinitions')
        costs['setup_economy'] = None
        costs['setup_economy_resource_switches'] = None
        if definitions is not None and all(item['definition_id'] in definitions
                for workout in workouts for item in workout.get('exercises', [])):
            variable_workouts = workouts[len(context.get('fixedWorkouts', [])):]
            transition_evidence = [_candidate_setup_transition_evidence(workout, definitions, requirements,
                context.get('setupEquipmentById'))
                for workout in variable_workouts]
            costs['setup_economy'] = sum(row['physicalPreparationCount']
                * workout.get('timesCompletedInAWeek', 1)
                for row, workout in zip(transition_evidence, variable_workouts))
            costs['setup_economy_transitions'] = sum(
                row['physicalRequiredChanges'] * workout.get('timesCompletedInAWeek', 1)
                for row, workout in zip(transition_evidence, variable_workouts))
            if all(row['physicalPrimaryInventorySwitchCount'] is not None for row in transition_evidence):
                costs['setup_economy_resource_switches'] = sum(
                    row['physicalPrimaryInventorySwitchCount'] * workout.get('timesCompletedInAWeek', 1)
                    for row, workout in zip(transition_evidence, variable_workouts))
            costs['setup_economy_transition_unknowns'] = sum(
                row['unknownPhysicalPreparationCount'] * workout.get('timesCompletedInAWeek', 1)
                for row, workout in zip(transition_evidence, variable_workouts))
            if not all(row['resourceIdentityComplete'] for row in transition_evidence):
                costs['setup_economy'] = costs['setup_economy_transitions'] = None

    if 'movement_overlap' in (requirements.get('objectiveOrder') or []):
        costs['movement_overlap'] = sum(workout.get('timesCompletedInAWeek', 1) * len(
            overlapping_movement_pairs(workout.get('exercises', []),
                (context.get('exerciseFamilyEvidence') or {}).get('familyByReference'),
                context.get('executionPropertiesByReference')))
            for workout in workouts[len(context.get('fixedWorkouts', [])):])


    if 'movement_overlap' in (requirements.get('objectiveOrder') or []) and context.get('setupDefinitions') is not None:
        definitions = context['setupDefinitions']
        paired = 0
        for workout in workouts[len(context.get('fixedWorkouts', [])):]:
            groups = []
            for item in workout.get('exercises', []):
                if groups and item.get('superset') is not None and groups[-1][-1].get('superset') == item['superset']:
                    groups[-1].append(item)
                else:
                    groups.append([item])
            paired += workout.get('timesCompletedInAWeek', 1) * sum(superset_lower_body_pair_sets(
                [definitions[item['definition_id']] for item in group],
                [item['numWorkSets'] for item in group]) for group in groups)
        costs['superset_lower_body_overlap'] = paired

    if 'workload_economy' in (requirements.get('objectiveOrder') or []):
        costs['workload_economy'] = sum(item['numWorkSets'] * workout.get('timesCompletedInAWeek', 1)
            for workout in workouts[len(context.get('fixedWorkouts', [])):]
            for item in workout.get('exercises', []))

    if 'heavy_workload_economy' in (requirements.get('objectiveOrder') or []):
        counts = [session_balance_count(day['exercises'], context.get('setupDefinitions') or {},
            'session_heavy_set_balance') for day in workouts[len(context.get('fixedWorkouts', [])):]]
        costs['heavy_workload_economy'] = (sum(count * day.get('timesCompletedInAWeek', 1)
            for count, day in zip(counts, workouts[len(context.get('fixedWorkouts', [])):]))
            if None not in counts else None)

    targets = requirements.get('auditTargets', {})
    if 'volume_target' in (requirements.get('objectiveOrder') or []):
        cost = 0.0
        for scope, key in (('weekly', 'weeklyEffectiveSets'), ('session', 'perSessionEffectiveSets')):
            for muscle, bounds in targets.get(key, {}).items():
                if 'preferredMinimum' not in bounds:
                    continue
                volumes = ([report.get('weeklyVolume', {})] if scope == 'weekly' else
                    [day.get('volume', {}) for day in audited_days])
                for volume in volumes:
                    actual = volume.get(muscle, {}).get('effective')
                    if type(actual) not in (int, float) or not math.isfinite(actual):
                        return None
                    cost += volume_preference_deviation(actual, bounds)
        costs['volume_target'] = cost
        if _unknown_volume_preference_targets(report, requirements):
            costs['volume_target'] = None
    muscle_keys = set(targets.get('weeklyEffectiveSets', {})) | set(
        targets.get('perSessionEffectiveSets', {}))
    if total_frequency and muscle_keys:
        score = 0.0
        worst_deviation = 0.0
        for muscle in muscle_keys:
            weekly = report.get('weeklyVolume', {}).get(muscle, {}).get('effective')
            if type(weekly) not in (int, float) or not math.isfinite(weekly):
                return None
            for day, frequency in zip(audited_days, frequencies):
                session_value = day.get('volume', {}).get(muscle, {}).get('effective')
                if type(session_value) not in (int, float) or not math.isfinite(session_value):
                    return None
                deviation = 2 * abs(total_frequency * session_value - weekly)
                worst_deviation = max(worst_deviation, deviation)
                score += frequency * deviation
        costs['distribution_worst'] = worst_deviation
        costs['distribution'] = score

    for metric in SESSION_BALANCE_METRICS:
        if metric in (requirements.get('objectiveOrder') or []):
            counts = [session_balance_count(day['exercises'], context.get('setupDefinitions') or {}, metric)
                for day in workouts]
            costs[metric] = None if None in counts else max(counts, default=0) - min(counts, default=0)
    from .programming_policy import coverage_balance_cost
    balance_score = coverage_balance_cost(requirements, report)
    if balance_score is not None:
        costs['source_balance'] = balance_score

    concentration_roles = _role_concentration_keys(requirements)
    if ('role_concentration' in (requirements.get('objectiveOrder') or [])
            and concentration_roles and total_frequency):
        peak_surplus = 0.0
        profile_surplus_by_signature = {}
        weekly_coverage = report.get('weeklyCoverageSets', {})
        role_evidence = context.get('qualifiedRoleEvidence') or {}
        evidence_references = sorted(role_evidence)
        fixed_workouts = context.get('fixedWorkouts') or []
        for role in concentration_roles:
            weekly = weekly_coverage.get(role)
            if type(weekly) not in (int, float) or not math.isfinite(weekly):
                return None
            role_membership = tuple(reference for reference in evidence_references
                if reference in role_evidence and role in set(
                    role_evidence[reference].get('roles', [])
                    if isinstance(role_evidence[reference], dict) else role_evidence[reference]))
            fixed_exposure = tuple((workout.get('timesCompletedInAWeek', 1), sum(
                item.get('numWorkSets', 0) for item in workout.get('exercises', [])
                if role in item.get('satisfiesCoverage', []))) for workout in fixed_workouts)
            profile_signature = ((role_membership, fixed_exposure) if evidence_references
                else (role, fixed_exposure))
            profile_peak = 0.0
            for day, frequency in zip(audited_days, frequencies):
                session_value = day.get('coverageSets', {}).get(role, 0)
                if type(session_value) not in (int, float) or not math.isfinite(session_value):
                    return None
                surplus = total_frequency * session_value - weekly
                peak_surplus = max(peak_surplus, surplus)
                profile_peak = max(profile_peak, surplus)
            profile_surplus_by_signature[profile_signature] = max(0.0, profile_peak)
        costs['role_concentration'] = max(0.0, peak_surplus)
        costs['role_concentration_tiebreak'] = sum(profile_surplus_by_signature.values())

    development_roles = sorted(rule['key'] for rule in requirements.get('requiredCoverage', [])
        if rule.get('intent') == 'development')
    if development_roles:
        weekly_coverage = report['weeklyCoverageSets']
        role_totals = {role: weekly_coverage.get(role, 0) for role in development_roles}
        costs['development_emphasis'] = -min(role_totals.values())
        costs['development_exposure'] = -sum(role_totals.values())

    objective_order = requirements.get('objectiveOrder') or []
    if 'exercise_distribution' in objective_order:
        role_evidence = context.get('qualifiedRoleEvidence')
        if not isinstance(role_evidence, dict):
            costs['exercise_distribution'] = None
        else:
            profiles = _qualified_exercise_distribution_profiles(requirements, context)
            weekly_sets_by_definition = {}
            for workout, frequency in zip(workouts, frequencies):
                for item in workout.get('exercises', []):
                    definition_ref = item['definition_id']
                    weekly_sets_by_definition[definition_ref] = weekly_sets_by_definition.get(
                        definition_ref, 0) + item['numWorkSets'] * frequency
            profile_costs = {profile_index: max(
                (sum(weekly_sets_by_definition.get(ref, 0) for ref in family_refs)
                    for family_refs in profile['familyDefinitions'].values()), default=0)
                for profile_index, profile in enumerate(profiles)}
            costs['exercise_distribution'] = sum(profile_costs.values())
            development_cost = sum(profile_costs[index] for index, profile in enumerate(profiles)
                if profile.get('intent') == 'development')
            if any(profile.get('intent') == 'development' for profile in profiles):
                costs['exercise_distribution_development'] = development_cost
            if not profiles:
                costs['exercise_distribution'] = None

    execution_properties = context.get('executionPropertiesByReference')
    if 'execution_complementarity' in objective_order:
        costs['execution_complementarity'] = sum(workout.get('timesCompletedInAWeek', 1) * len(
            overlapping_movement_pairs(workout.get('exercises', []),
                (context.get('exerciseFamilyEvidence') or {}).get('familyByReference'),
                execution_properties))
            for workout in workouts[len(context.get('fixedWorkouts', [])):])

    if 'balance_control' in objective_order:
        if not isinstance(execution_properties, dict):
            costs['balance_control'] = None
        else:
            eligible = set(context.get('balanceControlCandidateReferences') or [])
            selected = {item['definition_id'] for workout in workouts
                for item in workout.get('exercises', [])}
            costs['balance_control'] = (0 if selected & eligible else 1) if eligible else None

    demand_evidence = context.get('demandEvidence')
    demand_groups = (demand_evidence or {}).get('groups')
    if ('demand_distribution' in (requirements.get('objectiveOrder') or [])
            and (not isinstance(demand_evidence, dict)
                 or demand_evidence.get('status') != 'available'
                 or not isinstance(demand_groups, dict)
                 or any(not isinstance(group.get('presentDefinitionRefs'), list)
                        for group in demand_groups.values()))):
        costs['demand_distribution'] = None
        costs['demand_colocation'] = None
    elif isinstance(demand_groups, dict):
        by_session = []
        for workout in workouts:
            day_counts = {}
            for item in workout.get('exercises', []):
                definition_id = item.get('definition_id')
                sets = item.get('numWorkSets', 0)
                for key, group in demand_groups.items():
                    if definition_id in set(group['presentDefinitionRefs']):
                        day_counts[key] = day_counts.get(key, 0) + sets
            by_session.append(day_counts)
        costs['demand_distribution'] = sum(max((day.get(key, 0) for day in by_session), default=0)
            for key in demand_groups)
        union = context.get('demandUnion')
        if union and not isinstance(union.get('presentDefinitionRefs'), list):
            costs['demand_colocation'] = None
        union_ids = set((union or {}).get('presentDefinitionRefs', []))
        if union_ids:
            costs['demand_colocation'] = max((sum(item.get('numWorkSets', 0)
                for item in workout.get('exercises', []) if item.get('definition_id') in union_ids)
                for workout in workouts), default=0)

    if 'preservation' in (requirements.get('objectiveOrder') or []):
        costs['preservation'] = None

    for tier in requirements.get('objectiveTiers', []):
        for goal in tier:
            if goal['metric'].startswith(('weekly_volume:', 'weekly_effective_sets:')):
                muscle = goal['metric'].split(':', 1)[1]
                bounds = requirements.get('auditTargets', {}).get('weeklyEffectiveSets', {}).get(muscle, {})
                actual = report.get('weeklyVolume', {}).get(muscle, {}).get('effective')
                costs[goal['metric']] = ((-actual if goal['metric'].startswith('weekly_effective_sets:')
                    else volume_preference_deviation(actual, bounds))
                    if type(actual) in (int, float) and 'preferredMinimum' in bounds
                    and muscle not in _unknown_volume_preference_targets(report, requirements) else None)
    costs.update(relative_exposure_costs(workouts, report, requirements,
        context.get('qualifiedRoleEvidence') or {}))
    costs.update(goal_programming_costs(requirements, costs, report.get('weeklyCoverageSets')))
    return costs


def _development_role_weekly_doses(candidate, requirements):
    weekly = candidate.get('audit', {}).get('weeklyCoverageSets', {})
    return {rule['key']: weekly.get(rule['key'], 0)
        for rule in requirements.get('requiredCoverage', [])
        if rule.get('intent') == 'development'}


def _source_balance_doses(candidate, requirements):
    report = candidate['audit']
    return [{'scope': component['scope'], 'roles': component['roles'],
        'combinedWorkingSetExposure': [sum(counts.get(role, 0) for role in component['roles'])
            for counts in ([report.get('weeklyCoverageSets', {})]
                if component['scope'] == 'weekly' else
                [day.get('coverageSets', {}) for day in report.get('workouts', [])])]}
        for component in source_balance_dose_components(requirements)]


def _selected_session_work(workouts, definitions):
    selected = []
    for day in workouts:
        counts = Counter()
        for item in day.get('exercises', []):
            reference = item['definition_id']
            identifier = definitions.get(reference, {}).get('id', reference)
            counts[identifier] += item['numWorkSets']
        selected.append(dict(sorted(counts.items())))
    return selected


def _selected_weekly_work(workouts, definitions):
    weekly = Counter()
    for day, work in zip(workouts, _selected_session_work(workouts, definitions), strict=True):
        weekly.update({identifier: count * day.get('timesCompletedInAWeek', 1)
            for identifier, count in work.items()})
    return dict(weekly)


def compare_audited_joint_candidates(baseline, candidate, *, requirements, context):
    """Compare two code-audited weeks without treating a new menu as the same solver domain.

    This is a numeric promotion decision only. A `retain_baseline` result does not
    resolve or discard review/repair obligations attached to either candidate.
    """
    if not isinstance(baseline, dict) or not isinstance(candidate, dict):
        return {'decision': 'incomparable', 'reason': 'malformed_candidate_input',
            'firstDifferingObjective': None, 'comparisons': []}
    result = {
        'decision': 'incomparable', 'reason': None, 'firstDifferingObjective': None,
        'comparisons': [], 'baselineSearchStatus': baseline.get('searchStatus'),
        'candidateSearchStatus': candidate.get('searchStatus'),
    }
    if not isinstance(requirements, dict) or not isinstance(context, dict):
        result['reason'] = 'missing_shared_approved_context'
        return result
    required_context = ('restrictionPolicy', 'libraryFingerprint', 'historyFingerprint',
        'sourceWorkingSetBudget', 'qualifiedRoleEvidence', 'demandEvidence', 'demandUnion')
    if any(key not in context for key in required_context):
        result['reason'] = 'incomplete_shared_approved_context'
        return result
    if (not isinstance(context['restrictionPolicy'], dict)
            or not isinstance(context['libraryFingerprint'], str)
            or not context['libraryFingerprint']):
        result['reason'] = 'invalid_shared_authority_context'
        return result

    baseline_errors = _candidate_audit_errors(baseline, requirements, context)
    candidate_errors = _candidate_audit_errors(candidate, requirements, context)
    result['baselineAuditErrors'] = baseline_errors
    result['candidateAuditErrors'] = candidate_errors
    baseline_has_only_native_audit_errors = baseline_errors == ['native_audit_has_errors']
    if baseline_errors and not baseline_has_only_native_audit_errors:
        result['reason'] = 'baseline_not_eligible_for_comparison'
        return result
    if candidate_errors:
        if baseline_has_only_native_audit_errors:
            result['reason'] = 'neither_candidate_is_scope_valid_and_natively_feasible'
            return result
        result['decision'] = 'retain_baseline'
        result['reason'] = 'candidate_failed_native_audit_or_scope_checks'
        return result

    if baseline['audit'].get('targets') != candidate['audit'].get('targets'):
        result['reason'] = 'audit_target_context_mismatch'
        return result
    if baseline['audit'].get('targets') != requirements.get('auditTargets'):
        result['reason'] = 'native_audit_does_not_match_approved_targets'
        return result

    definitions = context.get('setupDefinitions') or {}
    result['executionEvaluation'] = {
        'baseline': evaluate_audited_execution(baseline, definitions, requirements, context.get('setupEquipmentById')),
        'candidate': evaluate_audited_execution(candidate, definitions, requirements, context.get('setupEquipmentById')),
        'scope': 'Pairwise comparison of these audited artifacts, not proof of the best possible plan.'}

    if baseline_has_only_native_audit_errors:
        result['decision'] = 'promote_candidate'
        result['firstDifferingObjective'] = 'native_audit_feasibility'
        result['reason'] = 'hard_feasibility_restored'
        return result

    if 'setup_economy' in (requirements.get('objectiveOrder') or []):
        setups = [[row['setup'] for row in result['executionEvaluation'][key]['sessions']]
            for key in ('baseline', 'candidate')]
        losses = _setup_evidence_losses(*setups)
        if losses:
            result['reason'] = 'candidate_setup_evidence_loss'
            result['setupEvidenceLoss'] = losses
            return result

    baseline_costs = _joint_candidate_objective_costs(baseline, requirements, context)
    candidate_costs = _joint_candidate_objective_costs(candidate, requirements, context)
    if baseline_costs is None or candidate_costs is None:
        result['reason'] = 'native_audit_missing_objective_values'
        return result
    result['objectiveCosts'] = {'baseline': baseline_costs, 'candidate': candidate_costs}
    available = {name: (baseline_costs.get(name) is not None
        and candidate_costs.get(name) is not None)
        for name in set(baseline_costs) | set(candidate_costs)}
    available.update(dict.fromkeys(goal_tier_names(requirements), True))
    if 'execution_order' in (requirements.get('objectiveOrder') or []):
        available['execution_order'] = True
    if 'setup_economy_transitions' in available:
        result['setupTransitionEvidence'] = {
            'baselineUnknownEdges': baseline_costs.get('setup_economy_transition_unknowns'),
            'candidateUnknownEdges': candidate_costs.get('setup_economy_transition_unknowns'),
            'status': 'compared_known_physical_requirements_with_unknown_dimensions_disclosed',
            'scoring': 'resource_activations_and_known_required_changes; unknown_not_measured'}
    if 'demand_distribution' in (requirements.get('objectiveOrder') or []):
        available['demand_distribution'] = True
    if 'preservation' in (requirements.get('objectiveOrder') or []):
        available['preservation'] = True
    if 'exercise_distribution' in (requirements.get('objectiveOrder') or []):
        available['exercise_distribution'] = True
    if 'progression' in (requirements.get('objectiveOrder') or []):
        available['progression'] = True
    if 'setup_economy' in (requirements.get('objectiveOrder') or []):
        # An unmeasurable approved priority must not silently disappear before later goals.
        available['setup_economy'] = True
        available['setup_economy_resource_switches'] = True
    if ('volume_target' in (requirements.get('objectiveOrder') or [])
            and any(preferred_volume_target_bounds(bounds) is not None
                for key in ('weeklyEffectiveSets', 'perSessionEffectiveSets')
                for bounds in requirements.get('auditTargets', {}).get(key, {}).values())):
        available['volume_target'] = True
    if ('role_concentration' in (requirements.get('objectiveOrder') or [])
            and _role_concentration_keys(requirements)):
        available['role_concentration'] = True
        available['role_concentration_tiebreak'] = True
    for metric in ('relative_role_concentration', 'relative_distribution', 'relative_distribution_worst'):
        if metric in (requirements.get('objectiveOrder') or []):
            # Unknown approved evidence must block comparison before later tie-breakers.
            available[metric] = True
    same_doses = same_weekly_training_doses(baseline, candidate, requirements)
    baseline_session_work = _selected_session_work(baseline['workouts'], definitions)
    candidate_session_work = _selected_session_work(candidate['workouts'], definitions)
    same_session_work = baseline_session_work == candidate_session_work
    same_weekly_work = (same_doses is True
        and _selected_weekly_work(baseline['workouts'], definitions)
            == _selected_weekly_work(candidate['workouts'], definitions))
    result['arrangementComparison'] = {
        'status': ('applicable' if same_doses else 'inapplicable_different_weekly_doses'
            if same_doses is False else 'unknown_weekly_doses'),
        'scope': 'placement_of_the_same_audited_weekly_muscle_and_role_doses'}
    grouped_metrics = {goal['metric'] for tier in requirements.get('objectiveTiers', []) for goal in tier}
    if same_doses is False:
        for name in (set(arrangement_objectives) - grouped_metrics) | settled_dose_goal_stages(requirements):
            available[name] = False
    settled_stages = settled_dose_goal_stages(requirements)
    marked_comparable = marked_arrangement_comparable(baseline, candidate, requirements)
    result['arrangementComparison']['markedTierStatus'] = ('applicable' if marked_comparable else
        'inapplicable_changed_weekly_work_or_membership' if marked_comparable is False else 'unknown_weekly_work_or_membership')
    if marked_comparable is False:
        for name in settled_stages:
            available[name] = False
    elif marked_comparable is None:
        for name in settled_stages:
            baseline_costs[name] = candidate_costs[name] = None
    ordered = _ordered_joint_objective_names(requirements, available)
    if requirements.get('preferenceResolution') == 'explicit_tradeoffs':
        from .programming_policy import assess_audited_programming_tradeoff
        requested = requirements.get('objectiveOrder') or []
        names = list(dict.fromkeys([*ordered, *(name for name in requested
            if (name in baseline_costs or name in candidate_costs)
            and (same_doses is not False or name not in arrangement_objectives or name in grouped_metrics))]))
        assessment = assess_audited_programming_tradeoff(baseline, candidate,
            requirements=requirements, baseline_costs=baseline_costs,
            candidate_costs=candidate_costs, objective_names=names,
            same_selected_work=same_session_work, same_selected_weekly_work=same_weekly_work)
        result['programmingTradeoff'] = assessment
        result['comparisons'] = [{**entry, 'baselineCost': entry['baseline'],
            'candidateCost': entry['candidate'], 'status': relation}
            for relation in ('improved', 'worsened', 'unchanged') for entry in assessment[relation]]
        status = assessment['status']
        result['decision'] = ('promote_candidate' if status in ('candidate_dominates', 'candidate_preferred') else
            'retain_baseline' if status in ('baseline_dominates', 'baseline_preferred', 'equivalent', 'hard_violation') else
            'incomparable')
        result['reason'] = ('soft_preference_tradeoff_requires_decision'
            if status in ('requires_programming_decision', 'unknown') else
            'audited_preference_' + status)
        return result
    for objective in ordered:
        if objective in arrangement_objectives and same_doses is None:
            result['firstDifferingObjective'] = objective
            result['reason'] = 'objective_evidence_unavailable:' + objective
            return result
        if objective.startswith('ordering_'):
            if not (same_session_work or same_weekly_work):
                result['firstDifferingObjective'] = 'execution_order'
                result['reason'] = 'execution_order_requires_same_selected_session_work'
                result['comparisons'].append({'objective': 'execution_order',
                    'status': 'incomparable_selected_session_work',
                    'baselineSelectedSessionWork': baseline_session_work,
                    'candidateSelectedSessionWork': candidate_session_work})
                return result
        if objective == 'progression':
            result['firstDifferingObjective'] = objective
            result['reason'] = 'progression_requires_app_owned_evidence'
            return result
        if objective == 'preservation':
            result['comparisons'].append({'objective': objective,
                'baselineCost': None, 'candidateCost': None,
                'status': 'baseline_retained_on_tie'})
            result['firstDifferingObjective'] = objective
            result['decision'] = 'retain_baseline'
            result['reason'] = 'preservation_tie_break_retains_saved_baseline'
            return result
        baseline_value = baseline_costs.get(objective)
        candidate_value = candidate_costs.get(objective)
        if objective == 'source_balance':
            baseline_doses = _source_balance_doses(baseline, requirements)
            candidate_doses = _source_balance_doses(candidate, requirements)
            lower_exposure = any(after < before
                for baseline_dose, candidate_dose in zip(baseline_doses, candidate_doses)
                for before, after in zip(baseline_dose['combinedWorkingSetExposure'],
                    candidate_dose['combinedWorkingSetExposure']))
            if (baseline_doses != candidate_doses
                    and (not selection_precedes_execution(requirements) or lower_exposure)):
                result['firstDifferingObjective'] = objective
                result['reason'] = 'combined_role_doses_differ_at_source_balance'
                result['comparisons'].append({'objective': objective,
                    'status': 'incomparable_combined_role_doses',
                    'baselineCombinedRoleDoses': baseline_doses,
                    'candidateCombinedRoleDoses': candidate_doses})
                return result
        if objective == 'exercise_distribution':
            approved_order = requirements.get('objectiveOrder') or []
            workload_precedes_family = ('workload_economy' in approved_order
                and 'exercise_distribution' in approved_order
                and approved_order.index('workload_economy') < approved_order.index('exercise_distribution'))
            if workload_precedes_family:
                baseline_roles = _development_role_weekly_doses(baseline, requirements)
                candidate_roles = _development_role_weekly_doses(candidate, requirements)
                if baseline_roles != candidate_roles:
                    result['firstDifferingObjective'] = objective
                    result['reason'] = 'development_role_doses_differ_at_exercise_distribution'
                    result['comparisons'].append({'objective': objective,
                        'status': 'incomparable_development_role_doses',
                        'baselineDevelopmentRoleWeeklyWorkingSets': baseline_roles,
                        'candidateDevelopmentRoleWeeklyWorkingSets': candidate_roles})
                    return result
        if baseline_value is None or candidate_value is None:
            result['reason'] = ('higher_priority_demand_evidence_unavailable'
                if objective in ('demand_distribution', 'demand_colocation')
                else f'objective_evidence_unavailable:{objective}')
            return result
        if objective == 'exercise_distribution':
            baseline_development = baseline_costs.get('exercise_distribution_development')
            candidate_development = candidate_costs.get('exercise_distribution_development')
            if baseline_development is not None or candidate_development is not None:
                if baseline_development is None or candidate_development is None:
                    result['reason'] = 'objective_evidence_unavailable:exercise_distribution_development'
                    return result
                development_status = ('tie' if math.isclose(baseline_development,
                    candidate_development, abs_tol=1e-9) else
                    'candidate_better' if candidate_development < baseline_development else 'baseline_better')
                result['comparisons'].append({'objective': 'exercise_distribution_development',
                    'baselineCost': baseline_development,
                    'candidateCost': candidate_development,
                    'status': development_status})
                if development_status != 'tie':
                    result['firstDifferingObjective'] = objective
                    result['decision'] = ('promote_candidate' if development_status == 'candidate_better'
                        else 'retain_baseline')
                    result['reason'] = 'first_differing_approved_objective'
                    return result
        comparison = {'objective': objective, 'baselineCost': baseline_value,
            'candidateCost': candidate_value,
            'status': 'tie' if math.isclose(baseline_value, candidate_value, abs_tol=1e-9)
                else 'candidate_better' if candidate_value < baseline_value else 'baseline_better'}
        if objective in ('role_concentration', 'role_concentration_tiebreak'):
            comparison['unit'] = 'frequency_scaled_peak_surplus'
        elif objective == 'superset_lower_body_overlap':
            comparison['unit'] = 'weekly_paired_major_lower_body_sets'
        elif objective == 'setup_economy_transitions':
            comparison['unit'] = 'known_declared_resource_or_load_changes_per_week'
        elif objective == 'setup_economy_resource_switches':
            comparison['unit'] = 'physical_primary_inventory_switches_per_week; independent of loads; not physical changeover time'
        result['comparisons'].append(comparison)
        if comparison['status'] != 'tie':
            result['firstDifferingObjective'] = objective
            if objective == 'progression':
                result['reason'] = f'objective_requires_unavailable_comparison:{objective}'
                return result
            result['decision'] = ('promote_candidate' if comparison['status'] == 'candidate_better'
                else 'retain_baseline')
            result['reason'] = 'first_differing_approved_objective'
            return result
    result['decision'] = 'retain_baseline'
    result['reason'] = 'no_numeric_improvement_baseline_wins_tie'
    return result


def candidate_menu_fingerprint(workouts):
    """Identify substantive movement choices, placements, and pairings only.

    Numeric allocation, labels, local coaching notes, and other metadata do not
    expand the candidate menu. The source order and superset membership do,
    because they change executable placement and setup choices.
    """
    canonical = []
    for day in workouts or []:
        blocks, index = [], 0
        exercises = day.get('exercises', [])
        while index < len(exercises):
            item = exercises[index]
            group = item.get('superset')
            members = [item.get('definition_id')]
            index += 1
            if group is not None:
                while index < len(exercises) and exercises[index].get('superset') == group:
                    members.append(exercises[index].get('definition_id'))
                    index += 1
            blocks.append({'members': members, 'paired': len(members) > 1})
        canonical.append({'timesCompletedInAWeek': day.get('timesCompletedInAWeek'), 'blocks': blocks})
    payload = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(payload.encode()).hexdigest()


def _semantic_workout_scope(sessions, existing, selection):
    """Normalize a recognized fixed prefix once at the shared numerical boundary."""
    prefix = (selection or {}).get('fixedWorkouts', [])
    if not prefix:
        return sessions, existing, False
    from .planning_tools import PlanningInputError
    if existing is not None:
        if existing.get('workouts', []) == prefix:
            return sessions, existing, False
    elif sessions[:len(prefix)] == prefix:
        return sessions[len(prefix):], {'name': 'Retained workouts', 'workouts': copy.deepcopy(prefix)}, True
    raise PlanningInputError('semantic_fixed_prefix_mismatch',
        'The accepted fixed workouts differ from the semantic menu scope.', '/semanticSelection/fixedWorkouts',
        'Restore the accepted fixed workouts or obtain a new semantic selection for the intended edit.')


def joint_problem_fingerprint(sessions, requirements, equipment, history=None, messages=None,
                              *, restriction_policy=None, existing=None,
                              allow_educated_load_guesses=True,
                              preserve_source_selection=False,
                              redistribution_constraints=None,
                              source_working_set_budget=None,
                              reviewed_baseline_workouts=None, semantic_selection=None,
                              _infer_semantic_selection=True):
    from .planning_tools import AUDIT_VERSION, library_fingerprint
    from .planning_decisions import _active_reusable_decision_state, resolved_decisions

    current_history = getattr(history, 'fingerprint', None)
    library_hash = library_fingerprint(equipment)
    if _infer_semantic_selection and semantic_selection is None and messages:
        from .session_drafting import current_semantic_selection
        semantic_selection = current_semantic_selection(messages, equipment, history_fingerprint=current_history)
    sessions, existing, _ = _semantic_workout_scope(sessions, existing, semantic_selection)
    sessions = complete_training_schedule(sessions, requirements, (existing or {}).get('workouts', []))
    full_workouts = [*(existing or {}).get('workouts', []), *sessions]
    payload = {'requirements': requirements,
        'inputWorkouts': [{key: value for key, value in day.items() if key not in ('name', 'description')}
                          for day in full_workouts],
        'prescriptionFingerprint': prescription_fingerprint(full_workouts),
        'libraryFingerprint': library_hash, 'historyFingerprint': current_history,
        'recordedEvidencePolicyVersion': RECORDED_EVIDENCE_POLICY_VERSION,
        'recordedEvidence': _selected_recorded_evidence(
            messages or [], library_hash, current_history, equipment, full_workouts),
        'selectionPolicyVersion': SELECTION_POLICY_VERSION, 'auditVersion': AUDIT_VERSION,
        'jointPolicy': JOINT_POLICY_DESCRIPTOR,
        'exerciseFamilyEvidence': reviewed_exercise_family_evidence(equipment),
        'executionProperties': reviewed_execution_properties(equipment),
        'sourceWorkingSetBudget': _source_working_set_budget_identity(sessions, source_working_set_budget),
        'reviewedDoseReference': _reviewed_dose_reference_identity(reviewed_baseline_workouts),
        'preserveSourceSelection': bool(preserve_source_selection),
        'restrictionPolicy': restriction_policy,
        'allowEducatedLoadGuesses': allow_educated_load_guesses}
    decisions = _active_reusable_decision_state(resolved_decisions(messages or []))
    if semantic_selection is not None:
        payload['semanticSelection'] = {'mode': 'selected_menu',
            'definitionIds': sorted(semantic_selection_ids(semantic_selection, equipment)),
            'fixedWorkoutCount': len((existing or {}).get('workouts', []))}
    if decisions:
        payload['resolvedPlanningDecisions'] = decisions
    if redistribution_constraints:
        payload['redistributionConstraints'] = copy.deepcopy(redistribution_constraints)
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _selected_recorded_evidence(messages, library_hash, history_fingerprint, equipment, sessions):
    """Hash only history evidence used by the solver for these selected recipes."""
    selected_references = {item.get('definition_id') for day in sessions
        for item in day.get('exercises', []) if isinstance(item, dict)}
    definitions = sorted((equipment or {}).get('exerciseDefinitions', []), key=lambda item: item['id'])
    selected_definition_ids = {definition['id'] for index, definition in enumerate(definitions)
        if f'LIBRARY_{index}' in selected_references}
    evidence = recorded_evidence(messages, library_hash, history_fingerprint, equipment=equipment)
    return {definition_id: item for definition_id, item in evidence.items()
        if definition_id in selected_definition_ids}


def _joint_model_domain_fingerprint(variables, features, *, library_hash, history_fingerprint,
                                    evidence, restriction_policy, allow_educated_load_guesses,
                                    preserve_source_selection):
    """Hash the actual finite-domain rows, variable bounds and source identities.

    Objective coefficients and current count seeds are intentionally omitted. The
    option identities carry generated counts and muscle credits; matrix
    rows bind those alternatives to every hard feasibility constraint.
    """
    def finite_value(value):
        if isinstance(value, float) and math.isinf(value):
            return 'Infinity' if value > 0 else '-Infinity'
        return value

    optional_objective_slack = {'coverage_balance_deviation', 'distribution_deviation', 'distribution_peak',
                                *(metric + '_deviation' for metric in SESSION_BALANCE_METRICS),
                                'demand_distribution_peak',
                                'development_exposure_deficit', 'role_concentration_peak',
                                'role_concentration_profile_peak',
                                'demand_colocation_peak', 'exercise_distribution_peak',
                                'goal_target_miss', 'goal_tier_peak',
                                'relative_share', 'relative_share_denominator', 'relative_exposure_peak'}
    feasibility_indexes = [index for index, variable in enumerate(variables)
        if not (isinstance(variable.get('domainIdentity'), dict)
            and variable['domainIdentity'].get('kind') in optional_objective_slack)]
    index_map = {old: new for new, old in enumerate(feasibility_indexes)}
    variable_domain = [{
        'lower': finite_value(variable['lower']),
        'upper': finite_value(variable['upper']),
        'integer': variable.get('integer', True),
        'identity': variable.get('domainIdentity'),
    } for index, variable in enumerate(variables) if index in index_map]
    rows = []
    for label, lower, upper, intercept, coefficients in features:
        # These deviations are optional objective slack. They can never turn an
        # otherwise infeasible plan into a feasible one, so omit their variables
        # and rows from the hard feasibility domain identity.
        if isinstance(label, tuple) and label and label[0] in (
                'coverage_balance', 'distribution_deviation', 'distribution_peak',
                'demand_distribution_peak', *SESSION_BALANCE_METRICS,
                'development_emphasis', 'role_concentration', 'demand_colocation',
                'role_concentration_peak', 'role_concentration_profile_peak',
                'demand_colocation_peak', 'exercise_distribution', 'goal_target_miss', 'goal_tier_peak',
                'relative_share', 'relative_role_concentration', 'relative_distribution',
                'relative_distribution_worst'):
            continue
        coefficient_items = (coefficients.items() if isinstance(coefficients, dict)
                             else enumerate(coefficients))
        rows.append({
            'label': label,
            'lower': finite_value(lower),
            'upper': finite_value(upper),
            'intercept': finite_value(intercept),
            'coefficients': [[index_map[index], value] for index, value in sorted(coefficient_items)
                             if value and index in index_map],
        })
    payload = {
        'modelDomainVersion': 2,
        'variables': variable_domain,
        'constraints': rows,
        'libraryFingerprint': library_hash,
        'historyFingerprint': history_fingerprint,
        'recordedEvidencePolicyVersion': RECORDED_EVIDENCE_POLICY_VERSION,
        'recordedEvidence': evidence,
        'restrictionPolicy': restriction_policy,
        'allowEducatedLoadGuesses': bool(allow_educated_load_guesses),
        'preserveSourceSelection': bool(preserve_source_selection),
        'selectionPolicyVersion': SELECTION_POLICY_VERSION,
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
        separators=(',', ':')).encode()).hexdigest()


def _canonicalize_objective_epigraphs(variables, features, candidate, goals, *, auxiliary_lattice=None):
    """Canonicalize epigraphs and recheck their source rows at solver tolerance."""
    def exact(value):
        try:
            return _rational(value)
        except ValueError:
            # Legacy tolerance diagnostics accept arbitrary floats; CP admission remains strict.
            if auxiliary_lattice is None and type(value) is float and math.isfinite(value):
                return Fraction(value)
            raise
    epigraph_kinds = {'coverage_balance_deviation', 'distribution_deviation', 'distribution_peak',
                      *(metric + '_deviation' for metric in SESSION_BALANCE_METRICS),
                      'volume_target_deviation', 'exercise_count_deviation', 'execution_exposure_peak',
                      'demand_distribution_peak', 'redistribution_peak', 'development_exposure_deficit',
                      'role_concentration_peak', 'role_concentration_profile_peak',
                      'demand_colocation_peak', 'exercise_distribution_peak', 'goal_target_miss', 'goal_tier_peak',
                      'relative_share', 'relative_exposure_peak'}
    costs = {index: cost for _, goal_costs in goals for index, cost in goal_costs.items() if cost}
    values = list(candidate)
    rows_by_epigraph = {index: [] for index, variable in enumerate(variables)
        if (variable.get('domainIdentity') or {}).get('kind') in epigraph_kinds}
    for row in features:
        coefficients = row[4]
        coefficient_items = coefficients.items() if isinstance(coefficients, dict) else enumerate(coefficients)
        for index, coefficient in coefficient_items:
            if coefficient and index in rows_by_epigraph:
                rows_by_epigraph[index].append(row)
    for index, variable in enumerate(variables):
        identity = variable.get('domainIdentity')
        if not isinstance(identity, dict):
            continue
        kind = identity.get('kind')
        if kind not in epigraph_kinds:
            continue
        lower, upper = variable['lower'], variable['upper']
        if auxiliary_lattice is not None:
            lower, upper = exact(lower), exact(upper)
        for _, row_lower, row_upper, intercept, coefficients in rows_by_epigraph[index]:
            coefficient = (coefficients.get(index, 0) if isinstance(coefficients, dict)
                            else coefficients[index] if index < len(coefficients) else 0)
            if not coefficient:
                continue
            coefficient_items = (coefficients.items() if isinstance(coefficients, dict)
                                 else enumerate(coefficients))
            # Preserve the exact CP lattice while reconstructing derived values.
            rest = exact(intercept) + sum(exact(value) * exact(values[column])
                for column, value in coefficient_items if column != index)
            exact_coefficient = exact(coefficient)
            if coefficient > 0:
                if math.isfinite(row_lower):
                    bound = (exact(row_lower) - rest) / exact_coefficient
                    lower = max(lower, bound if auxiliary_lattice is not None else float(bound))
                if math.isfinite(row_upper):
                    bound = (exact(row_upper) - rest) / exact_coefficient
                    upper = min(upper, bound if auxiliary_lattice is not None else float(bound))
            else:
                if math.isfinite(row_upper):
                    bound = (exact(row_upper) - rest) / exact_coefficient
                    lower = max(lower, bound if auxiliary_lattice is not None else float(bound))
                if math.isfinite(row_lower):
                    bound = (exact(row_lower) - rest) / exact_coefficient
                    upper = min(upper, bound if auxiliary_lattice is not None else float(bound))
        tolerance = _MILP_SOLUTION_TOLERANCE
        if lower > upper + tolerance:
            raise RuntimeError(
                f"Epigraph {identity!r} has no feasible canonical value for the selected options "
                f"(lower={lower!r}, upper={upper!r}).")
        if auxiliary_lattice is not None:
            scale = 1 if variable.get('integer', True) else auxiliary_lattice
            lower = Fraction(math.ceil(lower * scale), scale)
            upper = Fraction(math.floor(upper * scale), scale)
            if lower > upper:
                raise RuntimeError(f'Epigraph {identity!r} has no feasible value on the CP auxiliary lattice.')
        elif variable.get('integer', True):
            lower, upper = math.ceil(lower - tolerance), math.floor(upper + tolerance)
        if lower > upper:
            # There is no exact interval, but the discrepancy is within the
            # solver's documented feasibility tolerance. Preserve the incumbent
            # and let the complete source-row check decide feasibility.
            values[index] = candidate[index]
        elif index not in costs:
            # Some derived epigraphs are not objective tie-breakers. Clamp only
            # numerical drift; do not invent a preference for their value.
            values[index] = min(max(candidate[index], lower), upper)
        else:
            values[index] = lower if costs[index] > 0 else upper
        if auxiliary_lattice is not None:
            values[index] = int(values[index]) if variable.get('integer', True) else exact(values[index])
    for label, lower, upper, intercept, coefficients in features:
        coefficient_items = (coefficients.items() if isinstance(coefficients, dict)
                             else enumerate(coefficients))
        if auxiliary_lattice is not None:
            activity = exact(intercept) + sum(exact(value) * exact(values[index])
                for index, value in coefficient_items)
            valid = ((not math.isfinite(lower) or activity >= exact(lower))
                and (not math.isfinite(upper) or activity <= exact(upper)))
        else:
            activity = math.fsum((intercept, *(value * values[index] for index, value in coefficient_items)))
            valid = lower - _MILP_SOLUTION_TOLERANCE <= activity <= upper + _MILP_SOLUTION_TOLERANCE
        if not valid:
            lower_slack = activity - lower if math.isfinite(lower) else math.inf
            upper_slack = upper - activity if math.isfinite(upper) else math.inf
            raise RuntimeError(
                f"Canonical epigraphs violate joint-planning row {label!r}: "
                f"activity={activity!r}, bounds=({lower!r}, {upper!r}), "
                f"slack=({lower_slack!r}, {upper_slack!r}).")
    return values


def _exact_objective_value(values, costs, offset=0):
    return _rational(offset) + sum(_rational(cost) * _rational(values[index])
        for index, cost in costs.items())


def _objective_variable_bound(variables, costs, offset=0, *, exact=False):
    """Return a proven separable lower bound from variable bounds, or None."""
    bound = _rational(offset)
    for index, cost in costs.items():
        if cost == 0:
            continue
        variable = variables[index]
        endpoint = variable.get('lower', 0) if cost > 0 else variable.get('upper')
        if endpoint is None or not math.isfinite(endpoint):
            return None
        bound += _rational(cost) * _rational(endpoint)
    return bound if exact else float(bound)


def _prepared_selection_seed(messages, equipment, training_history, sessions, definitions):
    """Use only the current successful preparation's selected sessions as a solve seed."""
    if not messages:
        return None
    from .planning_tools import (_latest_result, active_requirement_result,
        library_fingerprint, requirement_sources, source_message_context)

    _, requirements_receipt = active_requirement_result(messages)
    _, prepared = _latest_result(messages, 'prepare_workout_sessions')
    _, workers = _latest_result(messages, 'draft_workout_sessions')
    requirements_id = requirements_receipt.get('requirementsId')
    current_history = getattr(training_history, 'fingerprint', None)
    if (not isinstance(prepared, dict) or not prepared.get('setAllocation', {}).get('feasible')
            or not isinstance(workers, dict)
            or not requirements_id
            or prepared.get('requirementsId') != requirements_id
            or prepared.get('libraryFingerprint') != library_fingerprint(equipment)
            or prepared.get('historyFingerprint') != current_history
            or prepared.get('sourceMessages') != source_message_context(requirement_sources(messages))
            or prepared.get('preparationId') != workers.get('preparationId')
            or prepared.get('baseDraftId') != workers.get('baseDraftId')):
        return None
    seed_sessions = prepared.get('sessions')
    if not isinstance(seed_sessions, list) or len(seed_sessions) != len(sessions):
        return None
    filtered_seed_sessions = []
    for source, candidate in zip(seed_sessions, sessions):
        if (source.get('timesCompletedInAWeek') != candidate.get('timesCompletedInAWeek')
                or source.get('trainingDays') != candidate.get('trainingDays')):
            return None
        candidate_ids = {definitions.get(item.get('definition_id'), {}).get('id', item.get('definition_id'))
            for item in candidate.get('exercises', [])}
        exercises = [copy.deepcopy(item) for item in source.get('exercises', [])
            if definitions.get(item.get('definition_id'), {}).get('id', item.get('definition_id'))
                in candidate_ids]
        if not exercises:
            return None
        filtered = copy.deepcopy(source)
        filtered['exercises'] = exercises
        filtered_seed_sessions.append(filtered)
    return filtered_seed_sessions


def _saved_prescription_seeds(messages):
    """Retained source documents are hints only; current native checks still apply."""
    calls = {call.get('id'): call.get('function', {}).get('name')
        for message in messages or [] for call in message.get('tool_calls', [])}
    for message in reversed(messages or []):
        if message.get('role') != 'tool' or calls.get(message.get('tool_call_id')) != 'audit_workout_plan':
            continue
        try:
            receipt = json.loads(message.get('content', '{}'))
        except (ValueError, TypeError):
            continue
        draft = receipt.get('submittedDraft') if isinstance(receipt, dict) else None
        if isinstance(draft, dict) and isinstance(draft.get('workouts'), list):
            yield draft['workouts']


def _prescription_decision_hint(candidate, sessions, day_blocks, variables, requirements, audit,
                                *, allow_partial=False):
    """Map an audited source to exact finite recipe choices without fixing them."""
    if len(candidate) != len(sessions):
        return None
    ignored = {'allocationBounds', 'placementNotes', 'superset', 'satisfiesCoverage'}
    item_key = lambda item: {key: value for key, value in item.items() if key not in ignored}
    selected, selected_blocks, reconstructed = {}, [], copy.deepcopy(sessions)
    for day_index, (day, source, blocks) in enumerate(zip(candidate, sessions, day_blocks)):
        if any(day.get(key) != source.get(key) for key in ('timesCompletedInAWeek', 'trainingDays')):
            return None
        used_positions, block_order, items = set(), [], []
        for desired in _blocks([day]):
            match = None
            for block_index, block in enumerate(blocks):
                if block_index in block_order:
                    continue
                for index, option in block['optionValues'].items():
                    recipe = block['optionRecipes'][index]
                    positions = {tuple(position) for position in recipe['sourcePositions']}
                    if positions & used_positions:
                        continue
                    if [item_key(item) for item in desired] == [item_key(item) for item in option['items']]:
                        match = block_index, index, positions
                        break
                if match is not None:
                    break
            if match is None:
                if allow_partial:
                    continue
                return None
            block_index, option_index, positions = match
            used_positions.update(positions)
            block_order.append(block_index)
            selected[option_index] = 1
        if allow_partial:
            continue
        try:
            local_order = execution_order_indices([blocks[index]['recipe']['roles'] for index in block_order],
                [_block_order_key(blocks, index, requirements=requirements) for index in block_order], requirements)
        except ValueError:
            return None
        block_order = [block_order[index] for index in local_order]
        for block_index in block_order:
            block = blocks[block_index]
            option = next(option for index, option in block['optionValues'].items() if index in selected)
            for item in copy.deepcopy(option['items']):
                item['superset'] = f'HINT_{block_index}' if len(option['items']) > 1 else None
                items.append(item)
        reconstructed[day_index]['exercises'] = items
        selected_blocks.append(block_order)
    if allow_partial:
        # Unmatched choices stay free; only CP-SAT can establish feasibility.
        return selected or None
    if not audit(reconstructed):
        return None
    hint = {index: int(index in selected) for index, variable in enumerate(variables)
        if (variable.get('domainIdentity') or {}).get('kind') == 'recipe_option'}
    for day_index, (blocks, order) in enumerate(zip(day_blocks, selected_blocks)):
        nodes = [0, *(index + 1 for index in order), 0]
        edges = set(zip(nodes, nodes[1:])) | {(index + 1, index + 1)
            for index in range(len(blocks)) if index not in order}
        for index, variable in enumerate(variables):
            identity = variable.get('domainIdentity') or {}
            if identity.get('workoutIndex') != day_index:
                continue
            kind = identity.get('kind')
            if kind == 'execution_arc':
                hint[index] = int((identity['tail'], identity['head']) in edges)
            elif kind in ('execution_presence', 'execution_rank', 'execution_set_count'):
                block_index = identity['blockIndex']
                if kind == 'execution_presence':
                    hint[index] = int(block_index in order)
                elif kind == 'execution_rank':
                    hint[index] = order.index(block_index) + 1 if block_index in order else 0
                else:
                    hint[index] = next((option['count'] for option_index, option in blocks[block_index]['optionValues'].items()
                        if option_index in selected), 0)
            elif kind == 'first_block':
                hint[index] = int(bool(order) and blocks[order[0]]['first'] == index)
            elif kind == 'execution_before':
                before, after = identity['before'], identity['after']
                hint[index] = int(before in order and after in order and order.index(before) < order.index(after))
    return hint


def _repair_candidate_binding(messages, candidate_id):
    calls = {call.get('id'): call.get('function', {})
             for message in messages or [] for call in message.get('tool_calls', [])}
    diagnosed = []
    for index, message in enumerate(messages or []):
        if calls.get(message.get('tool_call_id'), {}).get('name') != 'propose_workout_alternatives':
            continue
        try:
            payload = json.loads(message.get('content', ''))
        except (TypeError, ValueError):
            continue
        for candidate in payload.get('alternativeRepairCandidates', []):
            if candidate.get('repairCandidateId') == candidate_id:
                return candidate
            diagnosed.append((index, candidate))
    # A failed independent review creates a new materialized revision ID. Resolve
    # it through the same validated lineage authority used by planner resumption.
    from .alternative_repair import _latest_materialized_reviewed_candidate
    for index, candidate in reversed(diagnosed):
        materialized = _latest_materialized_reviewed_candidate(messages, candidate, after_index=index)
        if materialized and materialized.get('repairCandidateId') == candidate_id:
            return materialized
    return None


def _current_repair_identity(messages):
    for message in reversed(messages or []):
        if message.get('role') != 'assistant':
            continue
        for call in reversed(message.get('tool_calls', [])):
            function = call.get('function', {})
            if function.get('name') != 'repair_workout_alternative':
                continue
            try:
                arguments = json.loads(function.get('arguments', '{}'))
            except (TypeError, ValueError):
                continue
            candidate_id = arguments.get('repairCandidateId')
            source_candidate = _repair_candidate_binding(messages, candidate_id)
            if not source_candidate:
                continue
            expected_original = arguments.get('originalRequirementsId')
            if expected_original != source_candidate.get('originalRequirementsId'):
                continue
            return source_candidate
    return None


def _known_infeasible_repair_domain(messages, domain_fingerprint,
                                    library_hash, history_fingerprint):
    """Find a proven prior repair-domain failure for this exact candidate authority."""
    source_candidate = _current_repair_identity(messages)
    if not source_candidate:
        return None
    calls = {call.get('id'): call.get('function', {})
             for message in messages or [] for call in message.get('tool_calls', [])}
    for index in reversed(range(len(messages or []))):
        message = messages[index]
        if calls.get(message.get('tool_call_id'), {}).get('name') != 'repair_workout_alternative':
            continue
        try:
            result = json.loads(message.get('content', ''))
        except (TypeError, ValueError):
            continue
        receipt = result.get('jointSolve') if isinstance(result, dict) else None
        snapshot = result.get('candidateSnapshot') if isinstance(result, dict) else None
        if (not isinstance(receipt, dict) or receipt.get('status') != 'infeasible'
                or result.get('attemptStatus') != 'repair_menu_infeasible'
                or receipt.get('rejectedOptions')
                or not isinstance(snapshot, dict)):
            continue
        bound_keys = ('repairCandidateId', 'originalRequirementsId', 'originalRequirementsHash',
                      'requirementsId', 'sourceDraftId', 'sourceMenuFingerprint',
                      'libraryFingerprint', 'trainingHistoryFingerprint')
        if any(snapshot.get(key, snapshot.get('baseDraftId') if key == 'sourceDraftId' else None)
               != source_candidate.get(key, source_candidate.get('baseDraftId') if key == 'sourceDraftId' else None)
               for key in bound_keys):
            continue
        if (result.get('repairCandidateId') != source_candidate.get('repairCandidateId')
                or result.get('originalRequirementsId') != source_candidate.get('originalRequirementsId')
                or result.get('requirementsId') != source_candidate.get('requirementsId')
                or result.get('libraryFingerprint') != library_hash
                or result.get('trainingHistoryFingerprint') != history_fingerprint):
            continue
        prior_domain = receipt.get('feasibilityDomainFingerprint')
        prior_policy = receipt.get('selectionPolicyVersion')
        if (prior_domain and prior_domain == domain_fingerprint
                and prior_policy == SELECTION_POLICY_VERSION
                and receipt.get('preserveSourceSelection') is True):
            return {'receipt': copy.deepcopy(receipt), 'sourceResultIndex': index,
                    'match': 'generated_model_domain'}
    return None


def _priority_execution(approved_order, objective_costs, stages, goal_names, balance_rules,
                        demand_evidence_status='unavailable', development_roles=(),
                        development_budget=None, execution_selection=None,
                        volume_target_evidence_status='available',
                        relative_distribution_evidence_status='available', grouped_metrics=()):
    """Expose the owner and actual solver outcome for approved soft priorities."""
    stage_by_goal = {stage['goal']: stage for stage in stages}
    solver_owners = {'execution_order': 'joint_solver',
                     'exercise_count': 'joint_solver', **dict.fromkeys(SESSION_BALANCE_METRICS, 'joint_solver'), 'exercise_preference': 'joint_solver',
                     'source_balance': 'joint_solver', 'distribution': 'joint_solver', 'role_concentration': 'joint_solver',
                     'demand_distribution': 'joint_solver', 'development_emphasis': 'joint_solver',
                     'development_exposure': 'joint_solver',
                     'workload_economy': 'joint_solver', 'heavy_workload_economy': 'joint_solver', 'volume_target': 'joint_solver', 'setup_economy': 'joint_solver',
                     'movement_overlap': 'joint_solver',
                     'exercise_distribution': 'joint_solver', 'execution_complementarity': 'joint_solver',
                     'balance_control': 'joint_solver', 'preservation': 'joint_solver',
                     'relative_role_concentration': 'joint_solver', 'relative_distribution': 'joint_solver',
                     'relative_distribution_worst': 'joint_solver'}
    priorities = []
    priority_statuses = {}
    development_stage = next((stage for stage in stages if stage.get('goal') == 'development_emphasis'), None)
    development_exposure_stage = next((stage for stage in stages
        if stage.get('goal') == 'development_exposure'), None)
    development_exposure_planned = 'development_exposure' in goal_names
    development_exposure_status = (development_exposure_stage.get('status')
        if development_exposure_stage else
        'not_run_after_solver_stop' if development_exposure_planned else
        'no_applicable_options' if 'development_exposure' in (approved_order or []) else 'not_requested')
    if development_exposure_stage and development_exposure_status in (
            'optimal', 'optimal_zero_lower_bound'):
        exposure_position = goal_names.index('development_exposure')
        for preceding in goal_names[:exposure_position]:
            preceding_stage = next((stage for stage in stages
                if stage.get('goal') == preceding), None)
            if preceding_stage:
                if preceding_stage.get('status') not in ('optimal', 'optimal_zero_lower_bound'):
                    development_exposure_status = 'feasible'
                    break
            elif preceding == 'demand_distribution' and demand_evidence_status != 'available':
                development_exposure_status = 'feasible'
                break
            elif any(objective_costs.get(preceding, {}).values()):
                development_exposure_status = 'feasible'
                break
    development_goal_position = (goal_names.index('development_emphasis')
        if 'development_emphasis' in goal_names else None)
    development_preceding_priorities = (goal_names[:development_goal_position]
        if development_goal_position is not None else [])
    if 'demand_distribution' in (approved_order or []) and 'demand_distribution' not in goal_names:
        development_preceding_priorities = ['demand_distribution', *development_preceding_priorities]
    development_status = (development_budget.get('status') if development_budget
        and development_budget.get('status') in ('source_budget_conflict_requires_review',
            'source_budget_unproven_requires_review', 'hard_infeasible', 'hard_feasibility_unproven')
        else development_stage.get('status') if development_stage
        else 'not_requested' if 'development_emphasis' not in (approved_order or []) else 'not_run')
    if development_stage and development_stage.get('status') in (
            'optimal', 'optimal_zero_lower_bound', 'feasible'):
        for preceding in development_preceding_priorities:
            preceding_stage = next((stage for stage in stages if stage.get('goal') == preceding), None)
            if preceding_stage and preceding_stage.get('status') not in ('optimal', 'optimal_zero_lower_bound'):
                development_status = 'feasible'
                break
            if preceding == 'demand_distribution' and demand_evidence_status != 'available':
                development_status = 'feasible'
                break
            if (preceding_stage is None and preceding != 'progression'
                    and any(objective_costs.get(preceding, {}).values())):
                development_status = 'feasible'
                break
        if development_exposure_planned and development_exposure_status not in (
                'optimal', 'optimal_zero_lower_bound'):
            development_status = 'feasible'
    for position, priority in enumerate(approved_order or []):
        owner = ('movement_selection_and_review' if priority == 'progression'
                 else 'joint_solver' if priority.startswith('goal_tier_')
                 else solver_owners[priority])
        stage = stage_by_goal.get(priority)
        if priority.startswith('goal_tier_'):
            planned = [name for name in goal_names if name.startswith(priority + '_')]
            completed = [stage_by_goal[name] for name in planned if name in stage_by_goal]
            stage = {'status': ('optimal' if all(item['status'] in ('optimal', 'optimal_zero_lower_bound')
                for item in completed) else 'feasible')
                if planned and len(completed) == len(planned) else 'not_run_after_solver_stop',
                'priorObjectiveBoundsProven': all(item.get('priorObjectiveBoundsProven', False) for item in completed),
                'value': {item['goal']: item.get('value') for item in completed}}
        if priority == 'execution_order':
            planned = [name for name in goal_names if name.startswith('ordering_')]
            completed = [stage_by_goal[name] for name in planned if name in stage_by_goal]
            stage = ({'status': ('optimal' if all(item['status'] in ('optimal', 'optimal_zero_lower_bound')
                for item in completed) else 'feasible')
                if len(completed) == len(planned) else 'not_run_after_solver_stop',
                'value': {item['goal']: item.get('value') for item in completed}}
                if planned else {'status': 'unavailable_evidence'})
        if priority == 'progression':
            status = 'outside_joint_solver'
        elif stage:
            status = stage['status']
        elif priority == 'volume_target' and volume_target_evidence_status == 'unavailable_evidence':
            status = 'unavailable_evidence'
        elif (priority in ('relative_distribution', 'relative_distribution_worst')
                and relative_distribution_evidence_status == 'unavailable_evidence'):
            status = 'unavailable_evidence'
        elif priority == 'demand_distribution' and demand_evidence_status == 'unavailable':
            status = 'unavailable_evidence'
        elif priority == 'demand_distribution' and not any(objective_costs[priority].values()):
            status = 'no_positive_exposure'
        elif priority == 'balance_control' and execution_selection:
            status = execution_selection.get('balanceControl', {}).get('status', 'unavailable_evidence')
        elif priority == 'execution_complementarity' and execution_selection:
            status = execution_selection.get('complementarity', {}).get('status', 'unavailable_evidence')
        elif priority == 'exercise_count' and not objective_costs[priority]:
            status = 'unavailable_evidence'
        elif not any(objective_costs[priority].values()):
            status = 'no_applicable_options'
        elif priority in goal_names:
            status = 'not_run_after_solver_stop'
        else:
            status = 'not_run'
        if stage and status in ('optimal', 'optimal_zero_lower_bound'):
            prefix_proven = stage.get('priorObjectiveBoundsProven', True)
            for preceding in (approved_order or [])[:position]:
                if preceding == 'progression' or preceding in grouped_metrics or preceding.startswith('goal_tier_'):
                    continue
                preceding_status = priority_statuses.get(preceding)
                if preceding_status is not None:
                    if preceding_status not in ('optimal', 'optimal_zero_lower_bound', 'no_applicable_options'):
                        prefix_proven = False
                        break
                    continue
                prior_stage = stage_by_goal.get(preceding)
                if prior_stage:
                    if prior_stage.get('status') not in ('optimal', 'optimal_zero_lower_bound'):
                        prefix_proven = False
                        break
                elif preceding == 'demand_distribution':
                    if demand_evidence_status != 'available':
                        prefix_proven = False
                        break
                elif any(objective_costs.get(preceding, {}).values()):
                    prefix_proven = False
                    break
            if not prefix_proven:
                status = 'feasible'
            if priority == 'distribution':
                worst_stage = stage_by_goal.get('distribution_worst')
                if worst_stage and worst_stage.get('status') not in ('optimal', 'optimal_zero_lower_bound'):
                    status = 'feasible'
            if priority == 'role_concentration':
                tie_break_stage = stage_by_goal.get('role_concentration_tiebreak')
                if ('role_concentration_tiebreak' in goal_names
                        and (not tie_break_stage or tie_break_stage.get('status') not in (
                            'optimal', 'optimal_zero_lower_bound'))):
                    status = 'feasible'
            if (development_goal_position is not None
                    and priority in goal_names
                    and development_goal_position < goal_names.index(priority)
                    and development_status not in ('optimal', 'optimal_zero_lower_bound')):
                status = 'feasible'
            if priority == 'exercise_distribution' and 'exercise_distribution_development' in goal_names:
                development_family_stage = stage_by_goal.get('exercise_distribution_development')
                if not development_family_stage or development_family_stage.get('status') not in (
                        'optimal', 'optimal_zero_lower_bound'):
                    status = 'feasible'
        priority_statuses[priority] = status
        priority_entry = {'priority': priority, 'owner': owner, 'status': status,
            'solverStage': copy.deepcopy(stage) if stage else None}
        if priority.startswith('relative_'):
            priority_entry.update(unit='normalized_exposure_share',
                resolution=1 / RELATIVE_SHARE_UNITS,
                interpretation='Distribution of selected dose; does not measure dose adequacy.')
        if priority == 'movement_overlap' and 'superset_lower_body_overlap' in goal_names:
            paired_stage = stage_by_goal.get('superset_lower_body_overlap')
            priority_entry['subStages'] = [copy.deepcopy(paired_stage) if paired_stage else {
                'goal': 'superset_lower_body_overlap', 'status': 'not_run_after_solver_stop'}]
            priority_entry['interpretation'] = ('Repeated paired sets from two major lower-body movements; '
                'an exposure preference, not a fatigue prediction or hard cap.')
            if not paired_stage or paired_stage.get('status') not in ('optimal', 'optimal_zero_lower_bound'):
                priority_entry['status'] = 'feasible' if stage else status
                priority_statuses[priority] = priority_entry['status']
        if priority == 'distribution':
            sub_stages = []
            for name in ('distribution_worst', 'distribution'):
                sub_stage = stage_by_goal.get(name)
                if sub_stage is None:
                    sub_stage = {'goal': name, 'status': ('not_run_after_solver_stop'
                        if name in goal_names else 'not_requested'), 'planned': name in goal_names}
                sub_stages.append(sub_stage)
            priority_entry['subStages'] = copy.deepcopy(sub_stages)
        if priority == 'role_concentration':
            tie_break_stage = stage_by_goal.get('role_concentration_tiebreak')
            if tie_break_stage is None and 'role_concentration_tiebreak' in goal_names:
                tie_break_stage = {'goal': 'role_concentration_tiebreak',
                    'status': 'not_run_after_solver_stop', 'planned': True}
            priority_entry['subStages'] = ([copy.deepcopy(tie_break_stage)]
                if tie_break_stage else [])
        priorities.append(priority_entry)

    balance_stage = stage_by_goal.get('source_balance')
    balance_approved = 'source_balance' in (approved_order or [])
    if balance_approved:
        balance_status = (priority_statuses.get('source_balance', balance_stage['status']) if balance_stage else
            'no_applicable_options' if not any(objective_costs['source_balance'].values()) else
            'not_run_after_solver_stop' if 'source_balance' in goal_names else 'not_run')
    else:
        balance_status = 'semantic_review_required'
    balances = [{'kind': 'coverageBalance', 'first': rule['first'], 'second': rule['second'],
                 'scope': rule['scope'],
                 **({'relationship': rule['relationship']} if 'relationship' in rule else {}),
                 'owner': 'joint_solver' if balance_approved else 'semantic_review',
                 'status': balance_status,
                 'solverStage': copy.deepcopy(balance_stage) if balance_stage else None}
                for rule in balance_rules]
    development = {'owner': 'joint_solver', 'policy': JOINT_POLICY_DESCRIPTOR['developmentEmphasis'],
        'status': development_status,
        'source': 'approved requiredCoverage entries with intent=development',
        'roleKeys': sorted(development_roles),
        'comparison': 'maximize the minimum weekly raw working-set exposure across development roles',
        'unit': 'weekly_raw_working_sets',
        'minimumWeeklyWorkingSets': None,
        'roleWeeklyWorkingSets': None,
        'optimizationStageMinimumWeeklyWorkingSets': (
            development_stage.get('value') if development_stage else None),
        'optimizationStageRoleWeeklyWorkingSets': (
            copy.deepcopy(development_stage.get('roleWeeklyWorkingSets'))
            if development_stage else None),
        'combinedExposure': {
            'status': development_exposure_status,
            'weeklyWorkingSets': (development_exposure_stage.get('value')
                if development_exposure_stage else sum(
                    (development_stage or {}).get('roleWeeklyWorkingSets', {}).values())),
            'roleWeeklyWorkingSets': copy.deepcopy(
                development_exposure_stage.get('roleWeeklyWorkingSets')
                if development_exposure_stage else
                (development_stage or {}).get('roleWeeklyWorkingSets')),
            'unit': 'sum_of_weekly_qualified_role_working_sets',
            'solverStage': copy.deepcopy(development_exposure_stage),
        },
        'solverStage': copy.deepcopy(development_stage),
        'sourceBudget': copy.deepcopy(development_budget),
        'scope': ('Qualified executable recipes in the supplied finite menu, under approved hard constraints and the recorded source weekly set budget. '
                  'A solver score describes the selected tags; it does not establish accurate role classification, adequate stimulus, '
                  'exercise capability, or physiological suitability.')}
    return {'approvedPriorities': priorities, 'coverageBalance': balances,
            'developmentEmphasis': development}


def _finalize_development_exposure(priority_execution, weekly_coverage_sets):
    """Report selected exposure from the final audited plan, separately from the stage snapshot."""
    development = priority_execution.get('developmentEmphasis') or {}
    role_keys = development.get('roleKeys') or []
    if not role_keys:
        return
    role_totals = {role: weekly_coverage_sets.get(role, 0) for role in role_keys}
    development['roleWeeklyWorkingSets'] = role_totals
    development['minimumWeeklyWorkingSets'] = min(role_totals.values(), default=0)
    development['finalExposureSource'] = 'final_production_audit'


def _attach_concentration_substage(priority_execution, priority, stage):
    if not stage:
        return
    item = next((entry for entry in priority_execution.get('approvedPriorities', [])
        if entry.get('priority') == priority), None)
    if item is None:
        return
    item.setdefault('subStages', []).append(copy.deepcopy(stage))
    if (stage.get('status') not in ('optimal', 'optimal_zero_lower_bound')
            and item.get('status') in ('optimal', 'optimal_zero_lower_bound')):
        item['status'] = 'feasible'


def _add_peak_surplus_objective(variable, constraint, option_variables, sessions, profiles, kind,
                                profile_index_offset=0):
    """Minimize the worst per-occasion peak surplus across source-backed profiles."""
    fixed_frequencies = profiles[0]['fixedFrequencies'] if profiles else []
    total_frequency = sum(day.get('timesCompletedInAWeek', 1) for day in sessions) + sum(fixed_frequencies)
    if not total_frequency or not profiles:
        return None
    upper = 0
    for profile in profiles:
        for day_index in range(len(sessions)):
            upper = max(upper, total_frequency * sum(
                profile['exposureByOption'].get(index, 0)
                for index, variable_day, _, _ in option_variables if variable_day == day_index))
        upper = max(upper, total_frequency * max(profile['fixedExposures'], default=0))
    peak = variable(upper=upper, integer=False, domain_identity={'kind': kind})
    for local_profile_index, profile in enumerate(profiles):
        profile_index = profile_index_offset + local_profile_index
        fixed_weekly = sum(exposure * frequency for exposure, frequency in zip(
            profile['fixedExposures'], profile['fixedFrequencies']))
        for day_index in range(len(sessions)):
            coefficients = {index: total_frequency * profile['exposureByOption'].get(index, 0)
                for index, variable_day, _, _ in option_variables
                if variable_day == day_index and profile['exposureByOption'].get(index, 0)}
            for index, variable_day, _, _ in option_variables:
                exposure = profile['exposureByOption'].get(index, 0)
                if exposure:
                    coefficients[index] = coefficients.get(index, 0) - sessions[variable_day].get(
                        'timesCompletedInAWeek', 1) * exposure
            coefficients[peak] = -1
            constraint((kind, profile_index, 'session', day_index), -math.inf, 0,
                coefficients, -fixed_weekly)
        for workout_index, (exposure, frequency) in enumerate(zip(
                profile['fixedExposures'], profile['fixedFrequencies'])):
            coefficients = {index: -sessions[day_index].get('timesCompletedInAWeek', 1)
                * profile['exposureByOption'].get(index, 0)
                for index, day_index, _, _ in option_variables
                if profile['exposureByOption'].get(index, 0)}
            coefficients[peak] = -1
            constraint((kind, profile_index, 'fixed', workout_index), -math.inf, 0,
                coefficients, total_frequency * exposure - fixed_weekly)
    return peak


def _peak_surplus_value(chosen, profile, option_variables, sessions):
    total_frequency = sum(day.get('timesCompletedInAWeek', 1) for day in sessions) + sum(
        profile['fixedFrequencies'])
    fixed_weekly = sum(exposure * frequency for exposure, frequency in zip(
        profile['fixedExposures'], profile['fixedFrequencies']))
    weekly = fixed_weekly + sum(sessions[day].get('timesCompletedInAWeek', 1)
        * profile['exposureByOption'].get(index, 0) * chosen[index]
        for index, day, _, _ in option_variables)
    per_session = [sum(profile['exposureByOption'].get(index, 0) * chosen[index]
        for index, day, _, _ in option_variables if day == session_index)
        for session_index in range(len(sessions))]
    per_session.extend(profile['fixedExposures'])
    return max([0, *(total_frequency * value - weekly for value in per_session)]) / total_frequency


def _option_expression_upper(coefficients, option_groups, intercept=0):
    """Bound an exposure expression without counting mutually exclusive recipes twice."""
    return math.ceil(intercept + sum(max((coefficients.get(index, 0)
        for index in group), default=0) for group in option_groups))


def _add_relative_exposure_objectives(variable, constraint, variables, option_variables,
        sessions, day_blocks, base_report, fixed_workouts, role_profiles, role_profile_peaks,
        requirements, unknown_muscles=()):
    """Measure placement shares while leaving selected dose and recipes variable."""
    requested = set(requirements.get('objectiveOrder') or []) | {
        goal['metric'] for tier in requirements.get('objectiveTiers', []) for goal in tier}
    result = {'relative_role_concentration': {}, 'relative_distribution': {},
        'relative_distribution_worst': {}}
    total_frequency = sum(day.get('timesCompletedInAWeek', 1) for day in sessions) + sum(
        day.get('timesCompletedInAWeek', 1) for day in fixed_workouts)
    if total_frequency <= 1:
        return result
    option_groups = [block['options'] for blocks in day_blocks for block in blocks]
    if 'relative_role_concentration' in requested:
        shares = []
        for profile_index, (profile, numerator) in enumerate(zip(role_profiles, role_profile_peaks)):
            if numerator is None:
                continue
            fixed_weekly = sum(exposure * frequency for exposure, frequency in zip(
                profile['fixedExposures'], profile['fixedFrequencies']))
            denominator_coefficients = {index: (total_frequency - 1)
                * sessions[day].get('timesCompletedInAWeek', 1)
                * profile['exposureByOption'].get(index, 0)
                for index, day, _, _ in option_variables if profile['exposureByOption'].get(index, 0)}
            denominator_intercept = (total_frequency - 1) * fixed_weekly
            shares.append(add_relative_share_objective(variable, constraint, {numerator: 1},
                denominator_coefficients, denominator_intercept=denominator_intercept,
                denominator_upper=_option_expression_upper(denominator_coefficients,
                    option_groups, denominator_intercept),
                label=('relative_role_concentration', profile_index)))
        if shares:
            peak = variable(upper=RELATIVE_SHARE_UNITS, domain_identity={'kind': 'relative_exposure_peak',
                'metric': 'relative_role_concentration'})
            for share in shares:
                constraint(('relative_role_concentration', 'peak', share), -math.inf, 0,
                    {share: 1, peak: -1})
            result['relative_role_concentration'] = {peak: 1 / RELATIVE_SHARE_UNITS}
    if not unknown_muscles and requested & {'relative_distribution', 'relative_distribution_worst'}:
        muscles = muscle_distribution_scope(requirements)
        shares = []
        for muscle in muscles:
            numerator_coefficients = {index: (fixed_workouts[identity['workoutIndex']]
                    .get('timesCompletedInAWeek', 1) if identity.get('fixed') else
                    sessions[identity['workoutIndex']].get('timesCompletedInAWeek', 1))
                for index, item in enumerate(variables)
                if (identity := item.get('domainIdentity') or {}).get('kind') == 'distribution_deviation'
                and identity.get('muscle') == muscle}
            denominator_coefficients = {index: 4 * (total_frequency - 1)
                * sessions[day].get('timesCompletedInAWeek', 1)
                * option['volume'].get(muscle, {}).get('effective', 0)
                for index, day, _, option in option_variables
                if option['volume'].get(muscle, {}).get('effective', 0)}
            denominator_intercept = 4 * (total_frequency - 1) * (base_report or {}).get(
                'weeklyVolume', {}).get(muscle, {}).get('effective', 0)
            shares.append(add_relative_share_objective(variable, constraint, numerator_coefficients,
                denominator_coefficients, denominator_intercept=denominator_intercept,
                denominator_upper=_option_expression_upper(denominator_coefficients,
                    option_groups, denominator_intercept), label=('relative_distribution', muscle)))
        if shares:
            result['relative_distribution'] = {
                share: 1 / (RELATIVE_SHARE_UNITS * len(muscles)) for share in shares}
            peak = variable(upper=RELATIVE_SHARE_UNITS, domain_identity={'kind': 'relative_exposure_peak',
                'metric': 'relative_distribution_worst'})
            for share in shares:
                constraint(('relative_distribution_worst', share), -math.inf, 0, {share: 1, peak: -1})
            result['relative_distribution_worst'] = {peak: 1 / RELATIVE_SHARE_UNITS}
    return result


def _add_peak_session_exposure_objective(variable, constraint, option_variables, sessions,
                                         profile, kind):
    """Minimize the maximum unique prescribed sets in any one session occurrence."""
    per_day = [{index: profile['exposureByOption'].get(index, 0)
        for index, day, _, _ in option_variables if day == day_index
        and profile['exposureByOption'].get(index, 0)} for day_index in range(len(sessions))]
    upper = max([0, *(sum(values.values()) for values in per_day),
        *profile['fixedExposures']])
    peak = variable(upper=upper, integer=False, domain_identity={'kind': kind})
    for day_index, coefficients in enumerate(per_day):
        constraint((kind, 'session', day_index), -math.inf, 0, {**coefficients, peak: -1})
    for workout_index, exposure in enumerate(profile['fixedExposures']):
        constraint((kind, 'fixed', workout_index), -math.inf, 0, {peak: -1}, exposure)
    return peak


def _peak_session_exposure_value(chosen, profile, option_variables, sessions):
    per_day = [sum(profile['exposureByOption'].get(index, 0) * chosen[index]
        for index, day, _, _ in option_variables if day == day_index)
        for day_index in range(len(sessions))]
    return max([0, *per_day, *profile['fixedExposures']])


def _shared_primary_costs(option_variables, sessions, definitions, targets):
    """Count physical sets credited directly to multiple broad weekly targets once."""
    from .muscle_roles import shared_primary_contribution, muscle_credits_per_set
    shared = {}
    costs = {}
    for index, day, _, option in option_variables:
        for item in option['items']:
            ref = item['definition_id']
            if ref not in shared:
                credits = muscle_credits_per_set(definitions[ref])
                shared[ref] = shared_primary_contribution(credits, targets, 1) is not None
            if shared[ref]:
                costs[index] = costs.get(index, 0) + option['count'] * sessions[day]['timesCompletedInAWeek']
    return costs


def _direct_floor_tie(variables, rows, costs, options, sessions, definitions, targets, workload):
    """Maximize weakest split direct fraction before minimizing shared sets.

    Use a common exact integer denominator for the optional tie-break. An
    unsupported scale leaves the approved objectives and earlier tie intact.
    """
    from .muscle_roles import muscle_credits_per_set, split_direct_per_set

    contributions = {}
    credits = {}
    secondary = False
    for i, day, _, option in options:
        for item in option['items']:
            ref = item['definition_id']
            if ref not in credits:
                roles = muscle_credits_per_set(definitions[ref])
                secondary |= any(c.get('indirect') and (targets.get(m, {}).get('minimum') or 0) > 0
                                 for m, c in roles.items())
                credits[ref] = split_direct_per_set(roles, targets)
            for m, share in credits[ref].items():
                fraction = share / _rational(targets[m]['minimum'])
                contributions.setdefault(m, Counter())[i] += (
                    fraction * option['count'] * sessions[day]['timesCompletedInAWeek'])
    if not secondary or len(contributions) < 2:
        return 0
    scale = math.lcm(*(x.denominator for c in contributions.values() for x in c.values()))
    if scale > 1_000_000 or (workload + 1) ** 4 * (scale + 1) >= 2 ** 52:
        return 0
    floor = len(variables)
    variables.append({'lower': 0, 'upper': scale})
    # On a complete dose tie, avoid splitting sets into extra equipment
    # visits. Both shared sets and visits are bounded by weekly workload.
    radix = workload + 1
    for i, day, _, option in options:
        costs[i] = costs.get(i, 0) * radix + len(option['items']) * sessions[day]['timesCompletedInAWeek']
    costs[floor] = -(radix ** 2)
    for m, values in contributions.items():
        terms = {i: int(x * scale) for i, x in values.items()}
        rows.append((('split_direct_floor', m), 0, math.inf, 0, {**terms, floor: -1}))
    return scale


def _shared_concentration_tie(model, rows, costs, options, sessions, definitions, targets,
                              workload, scale, balance_goals):
    """Discourage reliance on one lift and stacking heavy lifts on the same day.

    Count each physical set once. Keep the existing split-credit objective
    below this tie and omit the extra scale if it would endanger integer precision.
    """
    from .muscle_roles import muscle_credits_per_set, shared_majority_limit, shared_primary_contribution

    if not scale or not any(b.get('minimumDirect') for b in targets.values()):
        return {}
    radix = workload + 1
    price = (scale + 1) * radix ** 2
    if 2 * price * radix ** (balance_goals + 1) >= 2 ** 52:
        return {}
    limits, terms, heavy = {}, {}, {}
    for i, day, _, option in options:
        for item in option['items']:
            ref = item['definition_id']
            if definitions[ref].get('exerciseCategory') == 'HEAVY_COMPOUND':
                heavy.setdefault(day, Counter())[i] += 1
            if ref not in limits:
                shared = shared_primary_contribution(muscle_credits_per_set(definitions[ref]), targets, 1)
                limits[ref] = (shared_majority_limit(shared['targets'], targets)
                               if shared else None)
            if limits[ref] is not None:
                terms.setdefault(ref, Counter())[i] += option['count'] * sessions[day]['timesCompletedInAWeek']
    # A heavy lift is an occurrence, not a set. Frequency weights make
    # repeated template days comparable with separately scheduled days.
    penalties = [('shared_excess', ref, limits[ref], coefficients, 1)
                 for ref, coefficients in terms.items()]
    penalties.extend(('heavy_overlap', day, 1, coefficients, sessions[day]['timesCompletedInAWeek'])
                     for day, coefficients in heavy.items())
    excess = {}
    for kind, key, limit, coefficients, frequency in penalties:
        index = len(model)
        model.append({'lower': 0, 'upper': workload})
        costs[index] = price * frequency
        rows.append(((kind, key), -math.inf, limit, 0, {**coefficients, index: -1}))
        excess[index] = (kind, limit, coefficients, frequency)
    return excess


def _spread_direct_work(chosen, variables, features, options, sessions, definitions, targets,
                        run_search, stage_limit, *, compare_equivalent_doses=False, comparison=None):
    """Refine placement under approved bounds and preserve fixed weekly work."""
    from .muscle_roles import direct_weekly_targets, muscle_credits_per_set

    from .review_subjects import requires_straight_clearance

    from .training_anatomy import REGIONAL_MUSCLE_PARENT
    regional, region_roles = {}, {}
    setup_definitions = {}
    weekly, direct, isolation, roles = {}, {}, {}, {}
    main, accessories, support, profiles = {}, {}, {}, {}
    exposures, setups, dose_keys = {}, {}, {}
    heavy_bracing, trunk_compounds, trunk_roles = {}, {}, {}
    grip = {}
    # Reviewed family hints can break placement ties, never establish credits.
    patterns = {'horizontal_press', 'vertical_press', 'row', 'vertical_pull',
                'squat', 'hinge', 'lunge', 'step'}
    for index, day, _, option in options:
        for item in option['items']:
            ref = item['definition_id']
            definition = definitions[ref]
            if ref not in roles:
                credits = muscle_credits_per_set(definition)
                roles[ref] = direct_weekly_targets(credits, targets)
                region_roles[ref] = [r for r, parent in REGIONAL_MUSCLE_PARENT.items()
                                     if parent in roles[ref] and credits.get(r, {}).get('direct')]
                profile = definition.get('planningProfile') or {}
                hints = profile.get('inferred', {}) if profile.get('review') == 'independent_pass' else {}
                execution = execution_interference_profile([definition], [1], [], {})
                # An inferred stabilizer can break placement ties against a documented
                # heavy exposure. It never grants muscle credit or establishes tolerance.
                documented = 'lowerBack' in execution['primary'] or 'lowerBack' in execution['supporting']
                trunk_roles[ref] = (documented and bool(execution['heavySets']),
                    execution['main_compound'] and (documented or 'lowerBack' in hints.get('stabilizers', [])))
                profiles[ref] = (execution['main_compound'] and bool(patterns.intersection(
                    hints.get('patterns', []))), execution['supporting'],
                    sorted(execution['primary'].keys() | execution['supporting'].keys()))
                # Before final count locking only, compare distributions across
                # main lifts with identical requested direct AND indirect roles.
                # Semantic membership and all original constraint rows still bind.
                dose_keys[ref] = definition['id']
                if compare_equivalent_doses and profiles[ref][0] and roles[ref]:
                    dose_keys[ref] = (definition['exerciseCategory'], tuple(
                        (m, credits[m]['direct'], credits[m]['indirect'])
                        for m in sorted(targets.keys() & credits.keys())))
            count = option['count']
            weekly.setdefault(dose_keys[ref], Counter())[index] += count * sessions[day]['timesCompletedInAWeek']
            if inferred_grip_demand(definition):
                grip.setdefault(day, Counter())[index] += count
            heavy, bracing = trunk_roles[ref]
            if heavy:
                heavy_bracing.setdefault(day, Counter())[index] += count
            if bracing:
                trunk_compounds.setdefault(day, Counter())[index] += count
            anchor, supporting, involved = profiles[ref]
            for muscle in involved:
                exposures.setdefault((day, muscle), Counter())[index] += 1
            if definition.get('equipmentId'):
                setup = (definition['equipmentId'], tuple(sorted(definition.get('requiredAccessoryEquipmentIds') or [])))
                setup_definitions[setup] = definition
                setups.setdefault((day, setup), Counter())[index] += 1
            if anchor and roles[ref]:
                main.setdefault(day, Counter())[index] += count
            for muscle in supporting:
                support.setdefault((day, muscle), Counter())[index] += count
            for region in region_roles[ref]:
                regional.setdefault((day, region), Counter())[index] += count
            for muscle in roles[ref]:
                if definition.get('exerciseCategory') == 'ISOLATION':
                    accessories.setdefault((day, muscle), Counter())[index] += count
                direct.setdefault((day, muscle), Counter())[index] += count
            if roles[ref] and definition.get('exerciseCategory') == 'ISOLATION':
                isolation.setdefault(day, Counter())[index] += count
    if not direct:
        return chosen, None

    # These auxiliary variables belong only to the optional placement search.
    model = [{**v, 'objectiveCost': 0} for v in variables]
    rows = list(features)
    total = 0
    for ref, coefficients in weekly.items():
        count = int(_exact_objective_value(chosen, coefficients))
        rows.append((('placement_weekly_sets', ref), count, count, 0, coefficients))
        total += count
    # Bound each lower-priority metric so no amount of overlap reduction
    # can displace an approved bound, main movement day or direct exposure.
    overlap = sorted(accessories.keys() & support.keys())
    frequencies = [day['timesCompletedInAWeek'] for day in sessions]
    # One physical appearance per selected item. Extra appearances of a
    # documented muscle count even when neither movement is an isolation.
    # A distinct declared setup is a lower bound on visits, not clearance.
    repeat_weight = total + 1
    if grip:
        grip_peak = len(model)
        model.append({'lower': 0, 'upper': total, 'objectiveCost': repeat_weight})
        for day, counts in grip.items():
            rows.append((('grip_hint_peak', day), -math.inf, 0, 0, {**counts, grip_peak: -1}))
        repeat_weight *= total + 1
    support_weight = repeat_weight * (1 + total * len({m for _, m in exposures}))
    support_bound = total * len({muscle for _, muscle in overlap})
    daily_weight = support_weight * (1 + support_bound)
    peak_weight = daily_weight * (1 + support_bound)
    brace_weight = (total + 1) * peak_weight
    direct_weight = (total + 1) * brace_weight if heavy_bracing else brace_weight
    if heavy_bracing:
        brace_peak = len(model)
        model.append({'lower': 0, 'upper': total, 'objectiveCost': brace_weight})
        for day, counts in heavy_bracing.items():
            active = len(model)
            model.append({'lower': 0, 'upper': 1, 'objectiveCost': 0})
            rows.append((('heavy_bracing', day), -math.inf, 0, 0, {**counts, active: -total}))
            rows.append((('bracing_peak', day), -math.inf, total, 0,
                         {**trunk_compounds[day], active: total, brace_peak: -1}))
    # Changing a shared accessory between different station footprints may
    # require a user decision. Prefer separating those setups on approved
    # ties. Only the emitted order and user evidence can establish clearance.
    conflicts = {}
    for first, second in itertools.combinations(setup_definitions, 2):
        if requires_straight_clearance(setup_definitions[first], setup_definitions[second]):
            for d in range(len(sessions)):
                if (d, first) in setups and (d, second) in setups:
                    conflicts.setdefault(d, []).append(((d, first), (d, second)))
    transition_weight = (1 + sum(frequencies[day] for day, _ in direct)) * direct_weight
    main_weight = (1 + sum(frequencies[d] for d in conflicts)) * transition_weight
    # A replacement is only useful if it can match the incumbent's placement.
    # Give the search those bounds up front instead of discarding a timed-out
    # placement that optimized a different tie-break.
    main_flags, direct_flags, repeat_terms, change_flags = {}, {}, {}, {}
    for day, coefficients in main.items():
        active = len(model)
        main_flags[active] = frequencies[day]
        model.append({'lower': 0, 'upper': 1, 'objectiveCost': -main_weight * frequencies[day]})
        rows.append((('main_day', day), 0, math.inf, 0, {**coefficients, active: -1}))
    for (day, muscle), coefficients in direct.items():
        active = len(model)
        direct_flags[active] = frequencies[day]
        model.append({'lower': 0, 'upper': 1, 'objectiveCost': -direct_weight * frequencies[day]})
        rows.append((('direct_day', day, muscle), 0, math.inf, 0, {**coefficients, active: -1}))
    peak = len(model)
    model.append({'lower': 0, 'upper': total, 'objectiveCost': peak_weight})
    for day, coefficients in isolation.items():
        rows.append((('isolation_peak', day), -math.inf, 0, 0, {**coefficients, peak: -1}))
    # Charge supporting sets once per muscle and day with direct isolation
    # work. These are execution signals, separate from effective-set credit.
    # Preserve the dose and frequency objectives. Avoid concentrating the
    # whole week's supporting work on one isolation day to save a few sets
    # in aggregate. These are counts of muscle involvements, not direct sets.
    daily_support = {}
    for key in overlap:
        active = len(model)
        model.append({'lower': 0, 'upper': 1, 'objectiveCost': 0})
        rows.append((('isolation_present', *key), -math.inf, 0, 0,
                     {**accessories[key], active: -total}))
        burden = len(model)
        daily_support.setdefault(key[0], {})[burden] = 1
        model.append({'lower': 0, 'upper': total, 'objectiveCost': support_weight * frequencies[key[0]]})
        rows.append((('support_overlap', *key), -math.inf, total, 0,
                     {**support[key], active: total, burden: -1}))

    if daily_support:
        daily_peak = len(model)
        model.append({'lower': 0, 'upper': support_bound, 'objectiveCost': daily_weight})
        for day, terms in daily_support.items():
            rows.append((('daily_support_peak', day), -math.inf, 0, 0, {**terms, daily_peak: -1}))

    for key, counts in exposures.items():
        excess = len(model)
        repeat_terms[excess] = frequencies[key[0]]
        model.append({'lower': 0, 'upper': total, 'objectiveCost': repeat_weight * frequencies[key[0]]})
        rows.append((('same_day_repeat', *key), -math.inf, 1, 0, {**counts, excess: -1}))
    setup_flags = {}
    for key, counts in setups.items():
        used = len(model)
        setup_flags[key] = used
        model.append({'lower': 0, 'upper': 1, 'objectiveCost': frequencies[key[0]]})
        rows.append((('session_setup', *key), -math.inf, 0, 0, {**counts, used: -total}))

    for day, pairs in conflicts.items():
        change = len(model)
        change_flags[change] = frequencies[day]
        model.append({'lower': 0, 'upper': 1, 'objectiveCost': transition_weight * frequencies[day]})
        for i, (first, second) in enumerate(pairs):
            rows.append((('shared_accessory_change', day, i), -math.inf, 1, 0,
                         {setup_flags[first]: 1, setup_flags[second]: 1, change: -1}))

    if comparison is not None:
        for metric, terms in [('mainMovementDays', main_flags), ('directMuscleDays', direct_flags)]:
            rows.append((('retain', metric), comparison[metric], math.inf, 0, terms))
        for metric, terms in [
                ('peakIsolationSets', {peak: 1}),
                ('peakSupportingSetsOnIsolationDay', {daily_peak: 1} if daily_support else {}),
                ('supportingSetsOnIsolationDays', {i: frequencies[d] for d, group in daily_support.items()
                                                   for i in group}),
                ('repeatedMuscleInvolvements', repeat_terms), ('sharedAccessoryChangeDays', change_flags)]:
            if terms:
                rows.append((('retain', metric), -math.inf, comparison[metric], 0, terms))

    # Last tie only. Preserve every existing placement priority and count
    # a region once per day, even with multiple movements for that region.
    regional_bound = sum(frequencies[d] for d, _ in regional)
    scale = regional_bound + 1
    if regional and scale * sum(abs(v['objectiveCost']) * v['upper'] for v in model) < 2 ** 60:
        for variable in model:
            variable['objectiveCost'] *= scale
        for (day, region), coefficients in regional.items():
            active = len(model)
            model.append({'lower': 0, 'upper': 1, 'objectiveCost': -frequencies[day]})
            rows.append((('regional_day', day, region), 0, math.inf, 0, {**coefficients, active: -1}))

    def measure(values):
        def count(coefficients):
            return int(_exact_objective_value(values, coefficients))

        main_days = sum(frequencies[d] for d, counts in main.items() if count(counts))
        days = sum(frequencies[d] for (d, _), counts in direct.items() if count(counts))
        peak_sets = max(map(count, isolation.values()), default=0)
        by_day = Counter()
        for key in overlap:
            if count(accessories[key]):
                by_day[key[0]] += count(support[key])
        overlapping = sum(frequencies[d] * n for d, n in by_day.items())
        repeats = sum(frequencies[d] * max(0, count(c) - 1) for (d, _), c in exposures.items())
        visits = sum(frequencies[d] for (d, _), c in setups.items() if count(c))
        change_days = sum(frequencies[d] for d, pairs in conflicts.items()
                          if any(count(setups[a]) and count(setups[b]) for a, b in pairs))
        bracing = max((count(trunk_compounds[d]) for d, c in heavy_bracing.items() if count(c)), default=0)
        region_days = sum(frequencies[d] for (d, _), c in regional.items() if count(c))
        return (-main_days, change_days, -days, bracing, peak_sets, max(by_day.values(), default=0),
                overlapping, repeats, max(map(count, grip.values()), default=0), visits, -region_days)

    before = measure(chosen)
    diagnostic = {'goal': 'direct_placement'}
    status, alternative = run_search(model, rows, diagnostics=diagnostic, incumbent=chosen,
                                     stage_limit=stage_limit)
    after = measure(alternative) if alternative is not None else before
    if comparison is not None and alternative is None:
        return chosen, None
    use_alternative = comparison is not None or after < before
    selected = after if use_alternative else before
    return (alternative[:len(variables)] if use_alternative else chosen), {
        'status': status, 'changed': use_alternative and alternative[:len(variables)] != chosen,
        'mainMovementDays': -selected[0],
        'sharedAccessoryChangeDays': selected[1],
        'directMuscleDays': -selected[2], 'peakLowerBackCompoundSetsOnHeavyBracingDay': selected[3],
        'peakDirectIsolationSets': selected[4], 'peakSupportingSetsOnIsolationDay': selected[5],
        'supportingSetsOnIsolationDays': selected[6], 'repeatedMuscleInvolvements': selected[7],
        'peakGripHintSets': selected[8],
        'distinctDeclaredSetupsAcrossSessions': selected[9], 'directRegionDays': -selected[10], 'solver': diagnostic}


def _lock_weekly_training_doses(features, chosen, option_variables, sessions, required_roles, muscles):
    """Settle training doses while leaving qualified exercise identities selectable."""
    physical = {index: option['count'] * len(option['items']) * sessions[day]['timesCompletedInAWeek']
        for index, day, _, option in option_variables}
    doses = {('physical_sets',): physical}
    doses.update({('coverage', role): coefficients for role, coefficients in
        _weekly_role_dose_coefficients(option_variables, sessions, required_roles).items()})
    for muscle in sorted(muscles):
        doses[('muscle', muscle)] = {index: option['volume'].get(muscle, {}).get('effective', 0)
            * sessions[day]['timesCompletedInAWeek'] for index, day, _, option in option_variables}
    for label, coefficients in doses.items():
        target = sum(value * chosen[index] for index, value in coefficients.items())
        features.append((('training_dose_conservation', *label), target, target, 0, coefficients))


def _lock_selected_weekly_membership(features, chosen, option_variables, definitions):
    by_definition = {}
    for index, _, _, option in option_variables:
        for item in option['items']:
            coefficients = by_definition.setdefault(definitions[item['definition_id']]['id'], {})
            coefficients[index] = coefficients.get(index, 0) + option['count']
    selected = []
    for identifier, coefficients in by_definition.items():
        present = any(chosen[index] and count for index, count in coefficients.items())
        features.append((('arrangement_selected_membership', identifier),
            1 if present else 0, math.inf if present else 0, 0, coefficients))
        if present:
            selected.append(identifier)
    return sorted(selected)


def _lock_source_balance_doses(features, chosen, option_variables, sessions, requirements, base_report):
    locked = []
    for component_index, component in enumerate(source_balance_dose_components(requirements)):
        roles, scope = component['roles'], component['scope']
        weekly = scope == 'weekly'
        combined = []
        for day_index in ([None] if weekly else range(len(sessions))):
            coefficients = {index: sum(option['coverage'].get(role, 0) for role in roles)
                * (sessions[day]['timesCompletedInAWeek'] if weekly else 1)
                for index, day, _, option in option_variables if weekly or day == day_index}
            target = sum(value * chosen[index] for index, value in coefficients.items())
            # Fixed physical workload may exchange isolation work for more balanced compounds.
            upper = math.inf if selection_precedes_execution(requirements) else target
            features.append((('source_balance_dose_conservation', component_index, day_index),
                target, upper, 0, coefficients))
            combined.append(target + (sum((base_report or {}).get('weeklyCoverageSets', {}).get(role, 0)
                for role in roles) if weekly else 0))
        locked.append({'scope': scope, 'roles': roles, 'combinedWorkingSetExposure': combined})
    return locked


def _lock_selected_session_work(features, chosen, option_variables, sessions, definitions):
    selected = []
    for day_index in range(len(sessions)):
        by_definition = {}
        for index, day, _, option in option_variables:
            if day != day_index:
                continue
            for item in option['items']:
                identifier = definitions[item['definition_id']]['id']
                coefficients = by_definition.setdefault(identifier, {})
                coefficients[index] = coefficients.get(index, 0) + option['count']
        counts = {}
        for identifier, coefficients in by_definition.items():
            target = sum(value * chosen[index] for index, value in coefficients.items())
            features.append((('execution_selected_work', day_index, identifier), target, target, 0, coefficients))
            if target:
                counts[identifier] = target
        selected.append(dict(sorted(counts.items())))
    return selected


def _demand_distribution_summary(workouts, fixed_workouts, demand_inputs, definitions,
                                 objective_stage=None, objective_requested=False,
                                 fixed_unavailable_groups=None):
    """Report verified set exposure without treating missing tags as zero."""
    id_by_reference = {reference: definition['id'] for reference, definition in definitions.items()}
    id_by_reference.update({definition['id']: definition['id'] for definition in definitions.values()})
    groups = []
    all_workouts = [*(fixed_workouts or []), *(workouts or [])]
    for key, group in sorted(demand_inputs.get('groups', {}).items()):
        present_ids = set(group.get('presentDefinitionIds', []))
        session_exposure = []
        for index, day in enumerate(all_workouts):
            sets = sum(item.get('numWorkSets', 0) for item in day.get('exercises', [])
                if id_by_reference.get(item.get('definition_id')) in present_ids)
            frequency = day.get('timesCompletedInAWeek', 1)
            session_exposure.append({'workoutIndex': index, 'sessionName': day.get('name'),
                'sessionExposureSets': sets, 'timesCompletedInAWeek': frequency,
                'weeklyExposureSets': sets * frequency})
        groups.append({'key': key, 'label': group.get('label'),
            'presentDefinitionIds': sorted(present_ids),
            'evidenceByDefinition': copy.deepcopy(group.get('evidenceByDefinition', {})),
            'sessionExposureSets': session_exposure,
            'weeklyExposureSets': sum(item['weeklyExposureSets'] for item in session_exposure),
            'peakSessionExposureSets': max((item['sessionExposureSets'] for item in session_exposure), default=0)})

    evidence_status = demand_inputs.get('status', 'unavailable')
    unavailable_groups = copy.deepcopy(demand_inputs.get('unavailableGroups', {}))
    fixed_unknown = bool(fixed_unavailable_groups)
    if fixed_unknown:
        status = 'partial_fixed_evidence'
    elif evidence_status == 'unavailable':
        status = 'unavailable'
    elif unavailable_groups:
        status = 'partial_evidence'
    elif objective_stage:
        status = objective_stage['status']
    elif objective_requested:
        status = 'no_positive_exposure'
    else:
        status = 'available_not_optimized'
    optimization_status = ((
        'optimal_for_known_fixed_exposure_with_fixed_unknowns'
        if fixed_unknown and objective_stage['status'] == 'optimal' else
        'feasible_for_known_fixed_exposure_with_fixed_unknowns'
        if fixed_unknown else objective_stage['status']) if objective_stage else
        'not_requested' if not objective_requested else
        'not_run_fixed_unknowns' if fixed_unknown else
        'unavailable_evidence' if evidence_status == 'unavailable' else 'no_positive_exposure')
    return {'status': status, 'evidenceStatus': evidence_status,
        'optimizationStatus': optimization_status, 'groups': groups,
        'unavailableGroups': unavailable_groups,
        'fixedUnavailableGroups': copy.deepcopy(fixed_unavailable_groups or {}),
        'fixedEvidenceStatus': 'partial' if fixed_unavailable_groups else 'available',
        'proofScope': ('Counts only the supplied candidate recipes and fixed existing workouts with reviewed library tags. '
            'Only demand groups fully classified across the selectable recipes enter the objective; when other groups are '
            'unknown, any solver optimum is conditional on the listed known groups and says nothing about the unknown groups. '
            'When fixed tags are unknown, the optimum applies only to known fixed exposure and is not a complete-week optimum; '
            'unknown fixed definitions are listed separately and do not disable the variable-menu evidence gate. '
            'Working-set exposure is not a fatigue score, tolerance estimate, or personal-suitability finding.')}


def joint_objective_input_fingerprint(sessions, requirements, equipment, history=None, messages=None,
                                      *, restriction_policy=None, allow_educated_load_guesses=True,
                                      preserve_source_selection=False, redistribution_constraints=None,
                                      source_working_set_budget=None,
                                      reviewed_baseline_workouts=None, semantic_selection=None,
                                      _infer_semantic_selection=True):
    """Bind reusable solver work to the prescription/objective, ignoring only within-session order and display metadata."""
    from .planning_tools import AUDIT_VERSION, library_fingerprint
    from .planning_decisions import _active_reusable_decision_state, resolved_decisions

    library_hash = library_fingerprint(equipment)
    canonical_sessions = []
    for day in sessions:
        blocks = [block for block in _blocks([day])]
        blocks.sort(key=lambda block: json.dumps(block, ensure_ascii=False, sort_keys=True, separators=(',', ':')))
        canonical_sessions.append({'timesCompletedInAWeek': day['timesCompletedInAWeek'],
            'blocks': blocks})
    payload = {'requirements': requirements, 'objectiveInput': canonical_sessions,
        'libraryFingerprint': library_hash, 'historyFingerprint': getattr(history, 'fingerprint', None),
        'recordedEvidencePolicyVersion': RECORDED_EVIDENCE_POLICY_VERSION,
        'recordedEvidence': _selected_recorded_evidence(
            messages or [], library_hash, getattr(history, 'fingerprint', None), equipment, sessions),
        'selectionPolicyVersion': SELECTION_POLICY_VERSION, 'auditVersion': AUDIT_VERSION,
        'jointPolicy': JOINT_POLICY_DESCRIPTOR,
        'exerciseFamilyEvidence': reviewed_exercise_family_evidence(equipment),
        'executionProperties': reviewed_execution_properties(equipment),
        'sourceWorkingSetBudget': _source_working_set_budget_identity(sessions, source_working_set_budget),
        'reviewedDoseReference': _reviewed_dose_reference_identity(reviewed_baseline_workouts),
        'preserveSourceSelection': bool(preserve_source_selection),
        'restrictionPolicy': restriction_policy,
        'allowEducatedLoadGuesses': allow_educated_load_guesses}
    decisions = _active_reusable_decision_state(resolved_decisions(messages or []))
    if _infer_semantic_selection and semantic_selection is None and messages:
        from .session_drafting import current_semantic_selection
        semantic_selection = current_semantic_selection(messages, equipment,
            history_fingerprint=getattr(history, 'fingerprint', None))
    if semantic_selection is not None:
        payload['semanticSelection'] = {'mode': 'selected_menu',
            'definitionIds': sorted(semantic_selection_ids(semantic_selection, equipment)),
            'fixedWorkoutCount': len(semantic_selection.get('fixedWorkouts', []))}
    if decisions:
        payload['resolvedPlanningDecisions'] = decisions
    if redistribution_constraints:
        payload['redistributionConstraints'] = copy.deepcopy(redistribution_constraints)
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

_DRAFT_VALIDATOR = Draft7Validator(_DRAFT_SCHEMA)


def _blocks(sessions, standalone=False):
    for block, _ in _blocks_with_source_positions(sessions, standalone=standalone):
        yield block


def _blocks_with_source_positions(sessions, standalone=False):
    seen = {}
    for workout_index, day in enumerate(sessions):
        occurrences = {}
        for _, members in itertools.groupby(enumerate(day['exercises']),
                lambda entry: ('group', entry[1]['superset']) if entry[1]['superset'] is not None
                    else ('single', entry[0])):
            entries = list(members)
            positions = [(workout_index, index) for index, _ in entries]
            block = copy.deepcopy([item for _, item in entries])
            for item in block:
                item['superset'] = 'RECIPE' if len(block) > 1 else None
            key = json.dumps(block, sort_keys=True)
            occurrences[key] = occurrences.get(key, 0) + 1
            if occurrences[key] <= seen.get(key, 0):
                continue
            seen[key] = occurrences[key]
            yield block, positions
            if standalone and len(block) > 1:
                # Proposed pairing is optional; retain round recovery before applying approved straight-set ranges.
                recovery = sum(item['restAfterSupersetExerciseSeconds'] for item in block)
                for item, position in zip(block, positions):
                    single = copy.deepcopy(item)
                    single.update(superset=None, restBetweenSetsSeconds=recovery,
                                  restAfterSupersetExerciseSeconds=0)
                    yield [single], [position]


def _schedule_patch(workout, before, after):
    for field in ('name', 'description', 'trainingDays', 'timesCompletedInAWeek'):
        path = f'/workouts/{workout}/{field}'
        if field not in after:
            if field in before:
                yield {'op': 'remove', 'path': path}
        elif field not in before or before[field] != after[field]:
            yield {'op': 'replace' if field in before else 'add', 'path': path,
                   'value': copy.deepcopy(after[field])}


def prescription_patch(before, after, occurrence_lineage=None):
    """Create a patch that reproduces the solver result."""
    if occurrence_lineage is not None:
        return _lineage_prescription_patch(before, after, occurrence_lineage)
    patch = []
    for day_index, (old, new) in enumerate(zip(before, after)):
        patch.extend(_schedule_patch(day_index, old, new))
        path = f'/workouts/{day_index}/exercises'
        if [e['definition_id'] for e in old['exercises']] != [e['definition_id'] for e in new['exercises']]:
            patch.extend({'op': 'remove', 'path': f'{path}/{i}'} for i in reversed(range(len(old['exercises']))))
            patch.extend({'op': 'add', 'path': path + '/-', 'value': copy.deepcopy(item)} for item in new['exercises'])
            continue
        for index, (a, b) in enumerate(zip(old['exercises'], new['exercises'])):
            for key in sorted(a.keys() | b.keys()):
                field = f'{path}/{index}/{key}'
                if key not in b:
                    patch.append({'op': 'remove', 'path': field})
                elif key not in a or a[key] != b[key]:
                    patch.append({'op': 'replace' if key in a else 'add', 'path': field, 'value': copy.deepcopy(b[key])})
    return patch


def _lineage_prescription_patch(before, after, occurrence_lineage):
    if len(after) != len(before) or len(occurrence_lineage) != len(after):
        raise ValueError('Solver occurrence lineage does not match the submitted workout schedule.')
    source_tokens = {(workout, exercise) for workout, day in enumerate(before)
                     for exercise in range(len(day['exercises']))}
    retained, patch = set(), []
    for workout, (day, solved, lineage) in enumerate(zip(before, after, occurrence_lineage)):
        if len(solved['exercises']) != len(lineage):
            raise ValueError('Solver occurrence lineage does not match the solved exercise list.')
        for solved_index, source in enumerate(lineage):
            if source is None:
                continue
            token = tuple(source)
            if token not in source_tokens or token in retained:
                raise ValueError('Solver occurrence lineage contains a missing or repeated source occurrence.')
            retained.add(token)
            source_workout, source_index = token
            original = before[source_workout]['exercises'][source_index]
            solved_item = solved['exercises'][solved_index]
            if original['definition_id'] != solved_item['definition_id']:
                raise ValueError('Solver occurrence lineage changes an exercise definition.')
            for key in sorted(original.keys() | solved_item.keys()):
                field = f'/workouts/{source_workout}/exercises/{source_index}/{key}'
                if key not in solved_item:
                    patch.append({'op': 'remove', 'path': field})
                elif key not in original or original[key] != solved_item[key]:
                    patch.append({'op': 'replace' if key in original else 'add', 'path': field,
                                  'value': copy.deepcopy(solved_item[key])})
        patch.extend(_schedule_patch(workout, day, solved))

    tokens_by_workout = [[(workout, index) for index in range(len(day['exercises']))]
                         for workout, day in enumerate(before)]
    for workout in range(len(tokens_by_workout)):
        for index in reversed(range(len(tokens_by_workout[workout]))):
            if tokens_by_workout[workout][index] not in retained:
                patch.append({'op': 'remove', 'path': f'/workouts/{workout}/exercises/{index}'})
                tokens_by_workout[workout].pop(index)

    for workout, (solved, lineage) in enumerate(zip(after, occurrence_lineage)):
        for index, source in enumerate(lineage):
            if source is None:
                patch.append({'op': 'add', 'path': f'/workouts/{workout}/exercises/{index}',
                              'value': copy.deepcopy(solved['exercises'][index])})
                tokens_by_workout[workout].insert(index, None)
                continue
            token = tuple(source)
            source_workout = next((i for i, tokens in enumerate(tokens_by_workout) if token in tokens), None)
            if source_workout is None:
                raise ValueError('Solver occurrence lineage lost a retained source occurrence.')
            source_index = tokens_by_workout[source_workout].index(token)
            if source_workout != workout or source_index != index:
                patch.append({'op': 'move', 'from': f'/workouts/{source_workout}/exercises/{source_index}',
                              'path': f'/workouts/{workout}/exercises/{index}'})
                tokens_by_workout[source_workout].pop(source_index)
                tokens_by_workout[workout].insert(index, token)
    return patch


def _rest_options(block, requirements, definitions, work_set_count):
    """Only explicit approved ranges authorize automatic rest changes."""
    from .programming_guidelines import block_recovery_bounds
    block = copy.deepcopy(block)
    recovery = block_recovery_bounds(block, requirements, definitions)
    if recovery:
        for item in block[:-1]:
            item['restAfterExerciseSeconds'] = 0
        block[-1]['restAfterExerciseSeconds'] = min(recovery[1], max(recovery[0],
            block[-1]['restAfterExerciseSeconds']))
    yield block
    minimum = copy.deepcopy(block)
    for index, item in enumerate(minimum):
        context = 'straightSets' if len(block) == 1 else (
            'supersetRound' if index == len(block) - 1 else 'supersetTransition')
        rules = [rule for rule in requirements.get('executionRules', []) if rule['kind'] == 'rest'
            and rule['context'] == context
            and (context == 'supersetTransition' or work_set_count > 1)
            and (rule['coverageKey'] is None or rule['coverageKey'] in item.get('satisfiesCoverage', []))
            and (not rule.get('exerciseCategory')
                 or rule['exerciseCategory'] == definitions[item['definition_id']].get('exerciseCategory'))]
        if rules:
            lower = max(rule['minimumSeconds'] for rule in rules)
            upper = min(rule['maximumSeconds'] for rule in rules)
            if lower > upper:
                return
            field = 'restBetweenSetsSeconds' if len(block) == 1 else 'restAfterSupersetExerciseSeconds'
            item[field] = lower
    if minimum != block:
        yield minimum


def _recipe_signature(block):
    return json.dumps([{key: value for key, value in item.items() if key not in ('numWorkSets', 'allocationBounds')}
                       for item in block], sort_keys=True)


def _superset_pair_rejection(first, second, definitions, requirements, equipment):
    first_definition = definitions[first['definition_id']]
    second_definition = definitions[second['definition_id']]
    first_roles = set(first.get('satisfiesCoverage', []))
    second_roles = set(second.get('satisfiesCoverage', []))
    families = {ref: definition.get('reviewedExerciseFamily', {}).get('exerciseFamilyId')
        for ref, definition in ((first['definition_id'], first_definition),
                                (second['definition_id'], second_definition))}
    execution = {ref: definition.get('reviewedExecution') or {}
        for ref, definition in ((first['definition_id'], first_definition),
                                (second['definition_id'], second_definition))}
    if overlapping_movement_pairs([first, second], families, execution):
        return 'shared_movement_role'
    setup = superset_setup_compatibility(first_definition, second_definition, requirements,
        first_roles, second_roles)
    if setup['status'] == 'incompatible':
        return setup.get('reason', 'shared_physical_station')
    if setup['status'] == 'unknown' and setup['confirmationRequired']:
        return 'simultaneous_access_unconfirmed'

    first_phase = execution_block_priority([first_definition], requirements)
    second_phase = execution_block_priority([second_definition], requirements)
    from .programming_policy import execution_order_phase
    if (3 in (first_phase, second_phase) and min(first_phase, second_phase) < 2
            and execution_order_phase(first_phase, requirements) != execution_order_phase(second_phase, requirements)):
        return 'main_work_core_order_conflict'

    for rule in requirements.get('executionRules', []):
        if rule.get('kind') != 'order':
            continue
        before, after = rule['before'], rule['after']
        if ((before in first_roles and after in second_roles)
                or (before in second_roles and after in first_roles)):
            return 'explicit_order_conflict'

    first_primary = {muscle for muscle, tags in MUSCLES.items()
        if tags & set(first_definition.get('muscleGroups', []))}
    second_primary = {muscle for muscle, tags in MUSCLES.items()
        if tags & set(second_definition.get('muscleGroups', []))}
    first_supporting = {muscle for muscle, tags in MUSCLES.items()
        if tags & set(first_definition.get('secondaryMuscleGroups', []))} - first_primary
    second_supporting = {muscle for muscle, tags in MUSCLES.items()
        if tags & set(second_definition.get('secondaryMuscleGroups', []))} - second_primary
    if not first_primary or not second_primary:
        return 'primary_muscle_evidence_unknown'
    if 'secondaryMuscleGroups' not in first_definition or 'secondaryMuscleGroups' not in second_definition:
        return 'supporting_muscle_evidence_unknown'
    if first_primary & second_primary:
        return 'shared_primary_muscle'
    if first_primary & second_supporting or second_primary & first_supporting:
        return 'primary_supporting_muscle_interference'

    equipment_by_id = {item.get('id'): item for item in equipment.get('equipments', [])}
    relation = superset_resource_relation(first_definition, second_definition, equipment_by_id)
    if relation in {'identity_unknown', 'potentially_shared_family', 'same_record'}:
        # Native calibration selects loads per exercise, so it cannot prove a
        # single usable setting for two exercises sharing physical equipment.
        if (first_definition.get('requiresLoadCalibration') or second_definition.get('requiresLoadCalibration')
                or first.get('requiresLoadCalibration') or second.get('requiresLoadCalibration')):
            return 'shared_equipment_load_unverified'
        first_targets = first.get('targetSetPrescriptions') or []
        second_targets = second.get('targetSetPrescriptions') or []
        if not first_targets or len(first_targets) != len(second_targets):
            return 'shared_equipment_load_unverified'
        for a, b in zip(first_targets, second_targets):
            first_load = next(((key, a[key]) for key in ('weight', 'additionalWeight') if key in a), None)
            second_load = next(((key, b[key]) for key in ('weight', 'additionalWeight') if key in b), None)
            if first_load is None or first_load != second_load:
                return 'shared_equipment_load_unverified'
    first_accessories = set(first_definition.get('requiredAccessoryEquipmentIds', []))
    second_accessories = set(second_definition.get('requiredAccessoryEquipmentIds', []))
    cross_member_resource_overlap = (
        first_accessories & second_accessories
        or first_accessories & {second_definition.get('equipmentId')}
        or second_accessories & {first_definition.get('equipmentId')})
    if cross_member_resource_overlap:
        return 'shared_accessory_configuration_unverified'

    return None


def _generated_superset_pair(first, second, requirements, definitions):
    # Outer exercise rest does not prescribe recovery between superset members.
    pair = [copy.deepcopy(first), copy.deepcopy(second)]
    for item in pair:
        item['superset'] = 'CODE_GENERATED'
    round_recovery = max(item['restBetweenSetsSeconds'] for item in pair)
    pair[0]['restAfterExerciseSeconds'] = 0
    pair[1]['restAfterSupersetExerciseSeconds'] = round_recovery
    for item in pair:
        item['restBetweenSetsSeconds'] = 0
    return list(_rest_options(pair, requirements, definitions,
        max(item['numWorkSets'] for item in pair)))[-1]


def overlapping_movement_pairs(items, family_by_reference=None, execution_by_reference=None):
    """Count documented same-family/form overlap once; unresolved pairs remain unpenalized."""
    return [tuple(pair['definitionReferences']) for pair in movement_pair_evidence(
        items, family_by_reference, execution_by_reference) if pair['status'] == 'documented_overlap']


def _protect_compounds_in_tied_order(order, blocks, requirements, chosen):
    """Protect demanding lifts on neutral sequence ties, allowing unrelated buffers."""
    goals = requirements.get('objectiveOrder') or []
    if (requirements.get('auditTargets', {}).get('maximumSessionSeconds')
            or len(order) < 2 or not goals or set(goals) - {'workload_economy', *SESSION_BALANCE_METRICS}
            or requirements.get('orderingPreferences') or requirements.get('objectiveTiers')
            or any(rule['kind'] == 'order' or rule.get('context') == 'exerciseTransition'
                   for rule in requirements.get('executionRules', []))
            or any(len(blocks[i]['recipe']['identity']) != 1 for i in order)):
        return order

    profiles = {i: blocks[i]['recipe']['interferencePerRound'] for i in order}
    priorities = {i: blocks[i]['recipe']['orderPriority'] for i in order}
    # Start with the category order, preserving the solver order within each
    # class. Never use an accessory to separate lifts it could pre-fatigue.
    result = sorted(order, key=priorities.get)
    if len(result) >= 3 and profiles[result[0]]['main_primary']:
        def protects_later_lifts(sequence):
            later_muscles = set()
            later_grip = False
            later_heavy = False
            unknown_main = False
            for i in reversed(sequence):
                profile = profiles[i]
                if priorities[i] == 1 and later_heavy:
                    return False
                if priorities[i] >= 2 and (later_muscles or unknown_main):
                    if (unknown_main or not profile['primaryKnown'] or priorities[i] != 2
                            or later_muscles.intersection(profile['primary'])
                            or later_muscles.intersection(profile['supporting'])
                            or (later_grip and profile.get('gripHintSets'))):
                        return False
                if profile['main_compound']:
                    unknown_main |= not profile['primaryKnown']
                    later_muscles.update(profile['main_primary'])
                    later_muscles.update(profile['main_supporting'])
                    later_grip |= bool(profile.get('gripHintSets'))
                    later_heavy |= bool(profile['heavySets'])
            return True

        from .programming_guidelines import execution_interference_score

        setups = {}
        grip_sets = {}
        for i in result:
            option = next((value for index, value in blocks[i].get('optionValues', {}).items()
                           if chosen[index]), None)
            grip_sets[i] = profiles[i].get('gripHintSets', 0) * (option or {}).get('count', 1)
            if option and option.get('setupProfiles'):
                setups[i] = option['setupProfiles'][0]
            if option and option.get('count', 1) > 1:
                profiles[i] = {**profiles[i], **{
                    name: {muscle: amount * option['count'] for muscle, amount in profiles[i][name].items()}
                    for name in ('primary', 'supporting')}}

        # Only break otherwise equal interference and grip scores. A
        # broad shoulder tag does not identify a particular deltoid action.
        local_overlap = {}
        for a in result:
            for b in result:
                if not profiles[a]['main_compound'] or priorities[b] != 2:
                    continue
                actions = set(profiles[a].get('localActionMuscles', ())).intersection(
                    profiles[b].get('localActionMuscles', ()))
                if actions:
                    local_overlap[a, b] = sum(profiles[a]['supporting'].get(m, 0)
                                              for m in actions if m in profiles[b]['primary'])

        def score(sequence):
            heavy_pairs = sum(bool(profiles[a]['heavySets'] and profiles[b]['heavySets'])
                              for a, b in zip(sequence, sequence[1:]))
            # Break interference ties with actual selected resource evidence.
            # Do not reward missing setup data or infer compatible loads.
            transition_cost = ()
            if len(setups) == len(sequence):
                edges = [_setup_resource_transition(setups[a], setups[b])
                         for a, b in zip(sequence, sequence[1:])]
                transition_cost = (sum(e['declaredResourceChange'] is True for e in edges),
                    sum(e['declaredResourceChange'] is None for e in edges),
                    sum(setups[a]['equipmentId'] != setups[b]['equipmentId']
                        for a, b in zip(sequence, sequence[1:])),
                    sum(len(e['addedResourceIds']) + len(e['removedResourceIds']) for e in edges))
            # A buffer breaks adjacency, not accumulated fatigue.
            peak = run = 0
            for i in sequence:
                run = run + grip_sets[i] if grip_sets[i] else 0
                peak = max(peak, run)
            # A station change alone cannot justify delaying a main lift.
            delayed = sum(pos for pos, i in enumerate(sequence) if profiles[i]['main_compound'])
            local = sum(local_overlap.get(edge, 0) for edge in zip(sequence, sequence[1:])) if local_overlap else 0
            return heavy_pairs, execution_interference_score(sequence, profiles), peak, (delayed, local, transition_cost)

        def shared_support(sequence):
            return sum(profiles[a]['supporting'][m]
                       for a, b in zip(sequence, sequence[1:])
                       for m in profiles[a]['supporting'].keys() & profiles[b]['supporting'].keys()
                       if m not in profiles[b]['primary'])

        alternatives = [result]
        for j in range(len(result) - 1):
            if j == 0 and not profiles[result[1]]['main_primary']:
                continue
            variant = result.copy()
            variant[j], variant[j + 1] = variant[j + 1], variant[j]
            # Preserve the selected compound order unless a swap reduces
            # exposure before heavy work, independently of accessory adjacency.
            if (profiles[result[j]]['main_compound'] and profiles[result[j + 1]]['main_compound']
                    and execution_interference_score(variant, profiles)[:4]
                    >= execution_interference_score(result, profiles)[:4]):
                continue
            if protects_later_lifts(variant):
                alternatives.append(variant)
        result = min(alternatives, key=score)
        from .programming_guidelines import EXACT_ORDER_BLOCK_LIMIT
        if 4 <= len(result) <= EXACT_ORDER_BLOCK_LIMIT and len(setups) == len(result):
            # A single swap can miss a buffer between two overlapping lifts.
            # Change compound order only for strictly better main-work protection.
            compounds = [i for i in result if profiles[i]['main_compound']]
            best = score(result)
            original_protection = best[1][:6]
            buffers = []
            for variant in itertools.permutations(result):
                if not profiles[variant[0]]['main_primary'] or not protects_later_lifts(variant):
                    continue
                candidate = score(variant)
                if candidate[1][:6] > original_protection:
                    continue
                if (candidate[1][:6] == original_protection
                        and [i for i in variant if profiles[i]['main_compound']] != compounds):
                    continue
                if candidate < best:
                    result, best = list(variant), candidate
                if candidate[2] < sum(grip_sets.values()):
                    buffers.append((candidate, variant))
            # Compare with the best interference-first order. Only trade secondary-on-secondary
            # adjacency for a shorter grip run, at most one involvement per set saved.
            if buffers and best[2] > max(grip_sets.values()):
                cross = best[1][7] - shared_support(result)
                eligible = [(peak, costs, interference[7], variant)
                            for (heavy, interference, peak, costs), variant in buffers
                            if heavy == best[0] and interference[:7] == best[1][:7]
                            and peak < best[2] and costs[1] <= best[3][1] and costs[2] <= best[3][2]
                            and interference[7] + peak <= best[1][7] + best[2]
                            and interference[7] - shared_support(variant) <= cross
                            and [i for i in variant if profiles[i]['main_compound']]
                            == [i for i in result if profiles[i]['main_compound']]]
                if eligible:
                    result = list(min(eligible)[-1])
    return result


def _execution_order(blocks, chosen, requirements):
    if blocks and 'sequenceArcs' in blocks[0]:
        successors = {tail: head for (tail, head), index in blocks[0]['sequenceArcs'].items()
            if tail != head and chosen[index]}
        order, node = [], successors.get(0, 0)
        while node:
            if node - 1 in order:
                raise ValueError('CP-SAT returned a cyclic execution path without the depot.')
            order.append(node - 1)
            node = successors[node]
        return _protect_compounds_in_tied_order(order, blocks, requirements, chosen)
    selected = [index for index, block in enumerate(blocks) if any(chosen[option] for option in block['options'])]
    profiles = None
    if 'movement_overlap' in (requirements.get('objectiveOrder') or []):
        profiles = []
        for index in selected:
            block = blocks[index]
            option = next(block['optionValues'][option] for option in block['options'] if chosen[option])
            profile = copy.deepcopy(block['recipe']['interferencePerRound'])
            for field in ('primary', 'supporting'):
                profile[field] = {muscle: count * option['count'] for muscle, count in profile[field].items()}
            profiles.append(profile)
    order = execution_order_indices([blocks[index]['recipe']['roles'] for index in selected],
        [_block_order_key(blocks, index, chosen, requirements) for index in selected], requirements,
        [blocks[index]['recipe'].get('setupResources', frozenset()) for index in selected], profiles,
        [next(blocks[index]['optionValues'][option]['setupProfiles']
            for option in blocks[index]['options'] if chosen[option]) for index in selected],
        [next(blocks[index]['optionValues'][option]['count']
            for option in blocks[index]['options'] if chosen[option]) for index in selected])
    return _protect_compounds_in_tied_order([selected[index] for index in order], blocks, requirements, chosen)


def _block_order_key(blocks, index, chosen=None, requirements=None):
    block = blocks[index]
    counts = None
    if chosen is not None and 'optionValues' in block:
        option = next(block['optionValues'][option_index] for option_index in block['options']
            if chosen[option_index])
        counts = [item['numWorkSets'] for item in option['items']]
    definitions = block['recipe'].get('definitionRecords') or [
        {'id': reference} for reference in sorted(block['recipe'].get('definitions', []))]
    return execution_block_order_key(definitions, counts, requirements)


def _minimum_block_work_sets(block):
    return {reference: min(sum(item['numWorkSets'] for item in option['items']
            if item['definition_id'] == reference) for option in block['optionValues'].values())
        for reference in block['recipe']['definitions']}


def _quotient_execution_blocks(blocks, session_caps):
    """Share a physical visit only when actual cap rows forbid selecting both variants."""
    groups, buckets = [], {}
    for original_index, block in enumerate(blocks):
        recipe = block['recipe']
        identity = (tuple(recipe['identity']), tuple(sorted(recipe['roles'])), recipe['orderPriority'],
            json.dumps(recipe['interferencePerRound'], sort_keys=True))
        minimum_sets = _minimum_block_work_sets(block)
        target = next((group for group in buckets.get(identity, [])
            if all(any(minimum_sets.get(reference, 0) + previous.get(reference, 0) > cap
                    for reference, cap in session_caps.items()) for previous in group['variantMinimumSets'])), None)
        if target is None:
            target = {**block, 'options': list(block['options']),
                'recipeIndexes': list(block['recipeIndexes']), 'optionValues': dict(block['optionValues']),
                'optionRecipes': dict(block['optionRecipes']), 'optionsByRecipe': dict(block['optionsByRecipe']),
                'sourceVariantIndexes': [original_index], 'variantMinimumSets': [minimum_sets]}
            groups.append(target)
            buckets.setdefault(identity, []).append(target)
        else:
            target['options'].extend(block['options'])
            target['recipeIndexes'].extend(block['recipeIndexes'])
            target['optionValues'].update(block['optionValues'])
            target['optionRecipes'].update(block['optionRecipes'])
            target['optionsByRecipe'].update(block['optionsByRecipe'])
            target['sourceVariantIndexes'].append(original_index)
            target['variantMinimumSets'].append(minimum_sets)
    return groups


def _add_selection_order_feasibility(blocks, requirements, variable, constraint, day_index):
    """Require an acyclic selected precedence graph without constructing execution pairs."""
    predecessors = execution_order_predecessors([block['recipe']['roles'] for block in blocks], requirements)
    if not any(predecessors.values()):
        return
    size = len(blocks)
    present, ranks = [], []
    for block_index, block in enumerate(blocks):
        presence = variable(domain_identity={'kind': 'execution_presence',
            'workoutIndex': day_index, 'blockIndex': block_index})
        rank = variable(upper=size, domain_identity={'kind': 'execution_rank',
            'workoutIndex': day_index, 'blockIndex': block_index})
        present.append(presence)
        ranks.append(rank)
        constraint(('execution_presence', day_index, block_index), 0, 0,
            {presence: 1, **dict.fromkeys(block['options'], -1)})
        constraint(('execution_rank_selected', day_index, block_index), -math.inf, 0,
            {rank: 1, presence: -size})
    for after, before_set in predecessors.items():
        for before in before_set:
            constraint(('execution_precedence', day_index, before, after), 1 - 2 * (size + 1), math.inf,
                {ranks[after]: 1, ranks[before]: -1,
                 present[before]: -size - 1, present[after]: -size - 1})


def _split_execution_goal(name):
    return name.startswith('ordering_') or name in (
        'execution_order', 'setup_economy_transitions', 'setup_economy_resource_switches')


def _session_balance_objectives(requirements):
    order = expand_goal_tiers(requirements, requirements.get('objectiveOrder') or [])
    balance = set(SESSION_BALANCE_METRICS)
    grouped = {f'goal_tier_{index}_{aggregation}'
        for index, tier in enumerate(requirements.get('objectiveTiers', []))
        if any(goal['metric'] in balance for goal in tier)
        for aggregation in ('worst', 'total')}
    return [name for name in order if name in balance | grouped
        and 'workload_economy' in order and order.index(name) > order.index('workload_economy')]


def _proven_menu_balance(candidate, requirements):
    """Check the realized week before retaining the original selected-menu proof."""
    order = requirements.get('objectiveOrder') or []
    sessions = candidate.get('sessions') or []
    if (candidate.get('status') != 'optimal' or not candidate.get('semanticSelection')
            or order[:1] != ['workload_economy'] or requirements.get('objectiveTiers')
            or set(order[1:]) - {'session_set_balance', 'session_exercise_balance'}
            or not sessions or candidate.get('audit', {}).get('errors')):
        return False
    sets = [session_balance_count(day['exercises'], {}, 'session_set_balance') for day in sessions]
    exercises = [len(day['exercises']) for day in sessions]
    realized = {'workload_economy': sum(count * day['timesCompletedInAWeek']
                    for day, count in zip(sessions, sets, strict=True)),
                'session_set_balance': max(sets) - min(sets),
                'session_exercise_balance': max(exercises) - min(exercises)}
    stages = candidate.get('objectiveProgress', [])
    return ([stage['goal'] for stage in stages] == order
        and all(stage.get('status') in ('optimal', 'optimal_zero_lower_bound')
                and stage.get('priorObjectiveBoundsProven') and stage.get('value') == realized[stage['goal']]
                for stage in stages))


def _needs_session_rebalancing(candidate, requirements, preserve_source_selection=False, equipment=None):
    # A nonzero spread can already be optimal (e.g. 25 sets over three days).
    # A narrower fixed-week polish would lose the full selection proof.
    if preserve_source_selection or _proven_menu_balance(candidate, requirements):
        return False
    stages = _session_balance_objectives(requirements)
    objectives = {name: 0 for name in stages if not name.startswith('goal_tier_')}
    for index, tier in enumerate(requirements.get('objectiveTiers', [])):
        if any(name.startswith(f'goal_tier_{index}_') for name in stages):
            objectives.update({goal['metric']: goal['target'] for goal in tier})
    definitions = {f'LIBRARY_{index}': definition for index, definition in enumerate(
        sorted((equipment or {}).get('exerciseDefinitions', []), key=lambda item: item['id']))}
    for metric in SESSION_BALANCE_METRICS:
        if metric not in objectives:
            continue
        counts = [session_balance_count(day['exercises'], definitions, metric)
            for day in candidate.get('sessions', [])]
        if counts and None not in counts and max(counts) - min(counts) > objectives[metric]:
            return True
    return False


def solve_prescribed_week(sessions, requirements, equipment, restriction_policy=None, existing=None,
                          allow_educated_load_guesses=True, *, training_history=None, messages=None, balance=False,
                          preserve_source_selection=False, redistribution_constraints=None,
                          source_working_set_budget=None, reviewed_baseline_workouts=None, progress=None,
                          search_deadline=None, semantic_selection=None, deterministic_recovery=False,
                          preserve_candidate=False):
    """Settle selection before execution when the approved policy supports that split."""
    if 'objectiveOrder' in requirements:
        objective_errors = list(Draft7Validator(
            _REQUIREMENTS['properties']['objectiveOrder']).iter_errors(requirements['objectiveOrder']))
        if objective_errors:
            message = f"Invalid objectiveOrder: {objective_errors[0].message}"
            if {'duration_balance', 'duration_economy'}.intersection(requirements['objectiveOrder']):
                # Saved approvals are tied to their exact text, so they cannot be silently rewritten.
                raise PlanningInputError('requirements_objective_retired', message
                    + '. This saved plan uses a session-duration goal that no longer exists. Record the requirements '
                      'again without it and ask the user to approve them.', '/objectiveOrder',
                    'Call set_workout_requirements without the retired goal.')
            raise ValueError(message)
    started = time.monotonic()
    if semantic_selection is None and messages:
        from .session_drafting import current_semantic_selection
        semantic_selection = current_semantic_selection(messages, equipment,
            history_fingerprint=getattr(training_history, 'fingerprint', None))
    semantic_selection_ids(semantic_selection, equipment)
    sessions, existing, return_fixed_prefix = _semantic_workout_scope(sessions, existing, semantic_selection)
    fixed_prefix = (existing or {}).get('workouts', [])
    if return_fixed_prefix and isinstance(reviewed_baseline_workouts, list):
        if reviewed_baseline_workouts[:len(fixed_prefix)] == fixed_prefix:
            reviewed_baseline_workouts = reviewed_baseline_workouts[len(fixed_prefix):]
    search_deadline = started + solver_search_seconds() if search_deadline is None else search_deadline
    refinement_reserve = max(0, search_deadline - started) / 3
    arguments = dict(restriction_policy=restriction_policy, existing=existing,
        allow_educated_load_guesses=allow_educated_load_guesses, training_history=training_history,
        messages=messages, balance=balance, preserve_source_selection=preserve_source_selection,
        redistribution_constraints=redistribution_constraints,
        source_working_set_budget=source_working_set_budget,
        reviewed_baseline_workouts=reviewed_baseline_workouts, progress=progress,
        search_deadline=search_deadline, _recipe_preparation={}, semantic_selection=semantic_selection)
    if deterministic_recovery:
        arguments['deterministic_recovery'] = True
    if preserve_candidate:
        arguments['preserve_candidate'] = True
    order = requirements.get('objectiveOrder') or []
    # Sequence-dependent setup cannot be frozen behind a cheaper selection-only bound.
    setup_needs_sequence = False
    if 'setup_economy' in order:
        from .planning_decisions import execution_decision_definitions
        overrides = execution_decision_definitions(messages or [], equipment)
        definitions = {f'LIBRARY_{index}': definition for index, definition in enumerate(
            sorted((overrides.get(item['id'], item) for item in equipment.get('exerciseDefinitions', [])),
                key=lambda item: item['id']))}
        for day in sessions:
            for item in day.get('exercises', []):
                profile = setup_resource_profile(definitions.get(item.get('definition_id'), {}), item)
                setup_needs_sequence |= bool(profile['physicalConfigurationFacts'] or profile['loadConfigurationKnown'])
    supported = (selection_precedes_execution(requirements) and order[-1] == 'execution_order'
        and not setup_needs_sequence
        and not any(rule.get('context') == 'exerciseTransition'
            for rule in requirements.get('executionRules', []))
        and not any(_split_execution_goal(goal['metric'])
            for tier in requirements.get('objectiveTiers', []) for goal in tier))
    if not supported:
        result = _solve_prescribed_week(sessions, requirements, equipment,
            **{**arguments, 'search_deadline': search_deadline - refinement_reserve})
        if not result.get('feasible') and result.get('status') == 'unproven' and time.monotonic() < search_deadline:
            result = _solve_prescribed_week(sessions, requirements, equipment, **arguments)
    else:
        selection = _solve_prescribed_week(sessions, requirements, equipment,
            **{**arguments, 'search_deadline': search_deadline - min(45, max(0, search_deadline - started) * 3 / 8)},
            _selection_only=True)
        prefix_bounds = selection.pop('_selectionPrefixBounds', {})
        if not selection.get('feasible'):
            return selection
        definitions = {f'LIBRARY_{index}': value for index, value in enumerate(
            sorted(equipment['exerciseDefinitions'], key=lambda item: item['id']))}
        selected_work = _selected_session_work(selection['sessions'], definitions)
        result = _solve_prescribed_week(sessions, requirements, equipment,
            **{**arguments, 'search_deadline': search_deadline - refinement_reserve},
            _fixed_session_work=selected_work,
            _selection_prefix_bounds=prefix_bounds,
            _selection_prefix_stages={stage['goal']: stage for stage in selection['objectiveProgress']},
            _prescription_seed=selection['sessions'])
        execution = {'status': result.get('status'), 'elapsedSeconds': result.get('elapsedSeconds')}
        execution_diagnostics = result.get('solverDiagnostics', [])
        if not result.get('feasible'):
            execution['instruction'] = result.get('instruction')
            result = selection
            for priority in result['priorityExecution']['approvedPriorities']:
                if priority['priority'] == 'execution_order':
                    priority.update(status='not_run_after_solver_stop', solverStage={
                        'status': execution['status'], 'scope': 'fixed_selected_work_execution_attempt'})
        result['splitArchitecture'] = {'selection': {'status': selection['status'],
            'elapsedSeconds': selection.get('elapsedSeconds'),
            'scope': selection.get('optimizationScope')},
            'execution': execution,
            'selectedSessionWork': selected_work,
            'scope': 'Audited prescriptions; execution is conditional on fixed per-session definition counts and attained selection-prefix bounds.'}
        result['solverDiagnostics'] = selection.get('solverDiagnostics', []) + execution_diagnostics
        result['elapsedSeconds'] = time.monotonic() - started
        result['searchBudget'] = {'limitSeconds': max(0, search_deadline - started),
            'remainingSeconds': max(0, search_deadline - time.monotonic()),
            'exhausted': time.monotonic() >= search_deadline,
            'scope': 'shared_selection_and_fixed_work_execution_search_including_model_preparation; final_audit_may_finish_after_deadline'}
        if result.get('feasible'):
            result['status'] = 'feasible'
            result['jointModelStatus'] = 'feasible'
            result['optimizationScope'] = ('Selection-prefix proof comes from the full recipe menu; execution proof is conditional '
                'on fixed per-session definition counts and attained prefix bounds. No joint global optimum is claimed.')
            result['arrangementRefinement']['scope'] = (
                'Execution grouping, allowed rests and ordering for fixed per-session definition counts under attained selection-prefix bounds.')
            for priority in result['priorityExecution']['approvedPriorities']:
                if priority['priority'] == 'execution_order':
                    priority['scope'] = 'fixed_per_session_definition_counts_and_attained_selection_prefix'
    if result.get('feasible'):
        from .candidate_refinement import refine_complete_candidate
        rebalance = _needs_session_rebalancing(result, requirements, preserve_source_selection, equipment)
        remaining = max(0, search_deadline - time.monotonic())
        ordering_reserve = (min(30, remaining * 2 / 3) if rebalance else
            min(20, remaining / 3) if 'execution_order' in order else 0)
        try:
            result = refine_complete_candidate(result, sessions, requirements, equipment,
                **{**arguments, 'search_deadline': search_deadline - ordering_reserve})
        except PlanningInputError as error:
            result = {**result, 'completeCandidateRefinement': {
                'status': 'retained_audited_seed_after_refinement_input_error',
                'error': {'code': error.code, 'message': str(error),
                    'path': error.path, 'repair': error.repair},
                'scope': 'Optional complete-candidate refinement stopped; the primary audited solve is retained.'}}
        coupled_execution = any(goal['metric'].startswith('ordering_')
            for tier in requirements.get('objectiveTiers', []) for goal in tier)
        if coupled_execution:
            result['finalOrdering'] = {
                'status': 'evaluated_in_shared_goal_tier',
                'scope': 'counts_placement_grouping_and_sequence_compared_at_explicitly_ranked_goal_tiers'}
        elif ('execution_order' in order
                or _needs_session_rebalancing(result, requirements, preserve_source_selection, equipment)):
            result = _polish_selected_execution(result, sessions, requirements, equipment, **arguments)
        if (semantic_selection and training_history
                and not (existing or preserve_source_selection or redistribution_constraints or reviewed_baseline_workouts)
                and order[:1] == ['workload_economy'] and not requirements.get('objectiveTiers')
                and not set(order[1:]) - {'session_set_balance', 'session_exercise_balance'}
                and result.get('directPlacement') and result.get('status') == 'optimal'):
            from .direct_distribution import refine_distribution
            from .recipe_contracts import library_definitions_by_reference
            result = refine_distribution(result, sessions, requirements, equipment,
                                         library_definitions_by_reference(equipment), arguments)
            if requirements.get('directWorkAllowance') in (1, 2):
                from .direct_work import improve_direct_work
                result = improve_direct_work(result, sessions, requirements, equipment, arguments)
        result['elapsedSeconds'] = time.monotonic() - started
        result['searchBudget'] = {'limitSeconds': max(0, search_deadline - started),
            'remainingSeconds': max(0, search_deadline - time.monotonic()),
            'exhausted': time.monotonic() >= search_deadline,
            'scope': 'shared_selection_execution_and_complete_candidate_refinement; final_audit_may_finish_after_deadline'}
    if return_fixed_prefix and result.get('feasible'):
        result['sessions'] = copy.deepcopy(fixed_prefix) + result['sessions']
        if 'occurrenceLineage' in result:
            result['occurrenceLineage'] = [
                [[day_index, index] for index, _ in enumerate(day['exercises'])]
                for day_index, day in enumerate(fixed_prefix)] + [
                [[position[0] + len(fixed_prefix), position[1]] if position is not None else None
                    for position in day] for day in result['occurrenceLineage']]
    return result


def _polish_selected_execution(seed, full_menu_sessions, requirements, equipment, *,
        search_deadline, context=None, **solve_arguments):
    """Finish selected-work execution without reopening dose or replacing its quality."""
    from .allocation import _joint_candidate_comparison_context
    from .programming_policy import execution_interference_metric_names

    started = time.monotonic()
    evidence = {'status': 'unproven', 'attempted': False,
        'scope': 'fixed_per_session_selected_work_under_attained_audited_quality_bounds'}

    def retained(reason):
        return {**seed, 'finalOrdering': {**evidence, 'reason': reason,
            'elapsedSeconds': time.monotonic() - started}}

    if not seed.get('feasible') or seed.get('audit', {}).get('errors'):
        return retained('no_audited_feasible_candidate')
    if search_deadline <= time.monotonic():
        return retained('shared_search_budget_exhausted')
    fixed = (solve_arguments.get('existing') or {}).get('workouts', [])
    messages = solve_arguments.get('messages') or []
    if context is None:
        context = _joint_candidate_comparison_context(fixed + seed['sessions'], fixed + full_menu_sessions,
            requirements, equipment, messages, solve_arguments.get('training_history'),
            solve_arguments.get('restriction_policy') or {}, solve_arguments.get('source_working_set_budget'))
    if context is None:
        return retained('missing_shared_qualification_context')
    baseline = {'workouts': fixed + seed['sessions'], 'audit': seed['audit']}
    costs = _joint_candidate_objective_costs(baseline, requirements, context)
    if costs is None:
        return retained('missing_audited_quality_evidence')
    ordered = _ordered_joint_objective_names(requirements, {
        name: value is not None for name, value in costs.items()})
    rebalance = _needs_session_rebalancing(seed, requirements, solve_arguments.get('preserve_source_selection', False), equipment)
    balance_objectives = _session_balance_objectives(requirements)
    protected = ([name for name in ordered[:ordered.index(balance_objectives[0])] if not _split_execution_goal(name)]
        if rebalance else [name for name in ordered if not _split_execution_goal(name)])
    if any(costs.get(name) is None for name in protected):
        return retained('missing_audited_quality_evidence')
    bounds = {name: _rational(costs[name]) for name in protected}
    # Fixed per-session counts already preserve dose-only objectives; their raw
    # solver epigraphs may use offsets that differ from the audited presentation.
    invariant = {'development_emphasis', 'development_exposure', 'preservation'}
    bounds = {name: value for name, value in bounds.items() if name not in invariant}
    prefix_stages = {name: {'goal': name, 'status': 'feasible', 'value': costs.get(name),
        'scope': 'retained_audited_candidate_bound', 'priorObjectiveBoundsProven': False}
        for name in [*protected, *invariant, 'neutral_preservation', 'dose_selection']}
    definitions = {f'LIBRARY_{index}': definition for index, definition in enumerate(
        sorted(equipment['exerciseDefinitions'], key=lambda item: item['id']))}
    selected_work = _selected_session_work(seed['sessions'], definitions)
    selected_ids = {identifier for day in selected_work for identifier, count in day.items() if count}
    evidence.update(attempted=True, selectedSessionWork=selected_work)
    weekly_work = _selected_weekly_work(seed['sessions'], definitions)
    if rebalance:
        evidence.update(scope='fixed_weekly_selected_work_with_open_session_placement',
            selectedWeeklyWork=weekly_work)
    proposal = _solve_prescribed_week(full_menu_sessions, requirements, equipment,
        **solve_arguments, search_deadline=search_deadline, _eligible_definition_ids=selected_ids,
        _fixed_session_work=None if rebalance else selected_work,
        _fixed_weekly_work=weekly_work if rebalance else None, _prescription_seed=seed['sessions'],
        _selection_prefix_bounds=bounds, _selection_prefix_stages=prefix_stages,
        _comparison_context=context)
    evidence['searchStatus'] = proposal.get('status')
    evidence['solverDiagnostics'] = proposal.get('solverDiagnostics', [])
    evidence['errors'] = copy.deepcopy(proposal.get('errors') or [])
    for key in ('instruction', 'userQuestion'):
        if key in proposal:
            evidence[key] = copy.deepcopy(proposal[key])
    planned = (['ordering_' + name for name in execution_interference_metric_names(requirements)]
        if 'execution_order' in (requirements.get('objectiveOrder') or []) else [])
    if rebalance:
        planned = balance_objectives + planned
    stages = [stage for stage in proposal.get('objectiveProgress', []) if stage.get('goal') in planned]
    evidence['stages'] = stages
    if (not proposal.get('feasible') or proposal.get('audit', {}).get('errors')
            or len(stages) != len(planned) or not planned
            or any(stage.get('value') is None or stage.get('status') not in (
                'optimal', 'optimal_zero_lower_bound', 'feasible') for stage in stages)):
        return retained('selected_work_ordering_not_completed')
    if (_selected_weekly_work(proposal['sessions'], definitions) != weekly_work
            or not rebalance and _selected_session_work(proposal['sessions'], definitions) != selected_work):
        return retained('selected_work_changed_during_ordering')
    finished = {'workouts': fixed + proposal['sessions'], 'audit': proposal['audit']}
    comparison = compare_audited_joint_candidates(baseline, finished, requirements=requirements, context=context)
    evidence['comparison'] = comparison
    if comparison['decision'] != 'promote_candidate' and comparison.get('reason') not in (
            'no_numeric_improvement_baseline_wins_tie', 'audited_preference_equivalent'):
        return retained('selected_work_ordering_not_preferred_under_approved_policy')
    return {**proposal, **({'doseWitness': seed['doseWitness']} if 'doseWitness' in seed else {}),
        'completeCandidateRefinement': seed.get('completeCandidateRefinement', {}),
        'finalOrdering': {**evidence, 'status': 'completed',
            **({'sessionExerciseCounts': [len(day['exercises']) for day in proposal['sessions']]} if rebalance else {}),
            'elapsedSeconds': time.monotonic() - started}}


def _add_execution_sequence(blocks, requirements, variable, constraint, day_index, frequency,
                            session_caps=None, warmup_definition=None):
    """Couple optional block selection, opener and exact ordered execution facts."""
    from .programming_guidelines import execution_order_phase, execution_interference_metric_names
    size = len(blocks)
    # Existing session caps already forbid these visits together, in any execution order.
    minimum_sets = [_minimum_block_work_sets(block) for block in blocks] if session_caps else []
    incompatible = {(before, after) for before, after in itertools.permutations(range(size), 2)
        if any(minimum_sets[before].get(reference, 0) + minimum_sets[after].get(reference, 0) > cap
            for reference, cap in session_caps.items())} if session_caps else set()
    predecessors = execution_order_predecessors([block['recipe']['roles'] for block in blocks], requirements)
    ranks, present, counts, arcs = [], [], [], {}
    costs = {name: {} for name in ('setup_economy_transitions', 'setup_economy_resource_switches')}
    metric_names = execution_interference_metric_names(requirements)
    known_anatomy = all(block['recipe']['interferencePerRound']['primaryKnown'] for block in blocks)
    phases = [execution_order_phase(block['recipe']['orderPriority'], requirements) for block in blocks]
    needs_rank = ('setup_economy' in (requirements.get('objectiveOrder') or [])
        or any(predecessors.values()) or len(set(phases)) > 1
        or 'execution_order' in (requirements.get('objectiveOrder') or [])
        and known_anatomy and any(not name.startswith('adjacent_') for name in metric_names))
    if 'execution_order' in (requirements.get('objectiveOrder') or []) and known_anatomy:
        costs.update({'ordering_' + name: {} for name in metric_names})

    def conjunction(indices, identity):
        result = variable(domain_identity={'kind': 'execution_conjunction', **identity})
        for index in indices:
            constraint(('execution_conjunction_upper', result, index), -math.inf, 0, {result: 1, index: -1})
        constraint(('execution_conjunction_lower', result), 1 - len(indices), math.inf,
            {result: 1, **dict.fromkeys(indices, -1)})
        return result

    def gated_count(flag, count, upper):
        result = variable(upper=upper, domain_identity={'kind': 'execution_gated_count',
            'workoutIndex': day_index, 'flag': flag, 'count': count})
        constraint(('execution_gated_count', result, 'flag'), -math.inf, 0, {result: 1, flag: -upper})
        constraint(('execution_gated_count', result, 'count'), -math.inf, 0, {result: 1, count: -1})
        constraint(('execution_gated_count', result, 'lower'), -upper, math.inf,
            {result: 1, count: -1, flag: -upper})
        return result

    for block_index, block in enumerate(blocks):
        presence = variable(domain_identity={'kind': 'execution_presence', 'workoutIndex': day_index,
            'blockIndex': block_index})
        present.append(presence)
        constraint(('execution_presence', day_index, block_index), 0, 0,
            {presence: 1, **dict.fromkeys(block['options'], -1)})
        rank = variable(upper=size, domain_identity={'kind': 'execution_rank',
            'workoutIndex': day_index, 'blockIndex': block_index})
        ranks.append(rank)
        constraint(('execution_rank_selected', day_index, block_index), -math.inf, 0,
            {rank: 1, presence: -size})
        count_upper = max(option['count'] for option in block['optionValues'].values())
        count = variable(upper=count_upper, domain_identity={'kind': 'execution_set_count',
            'workoutIndex': day_index, 'blockIndex': block_index})
        counts.append((count, count_upper))
        constraint(('execution_set_count', day_index, block_index), 0, 0,
            {count: 1, **{index: -option['count'] for index, option in block['optionValues'].items()}})
    for tail in range(size + 1):
        for head in range(size + 1):
            if tail == head == 0:
                continue
            if tail and head and (tail - 1, head - 1) in incompatible:
                continue
            arc = variable(domain_identity={'kind': 'execution_arc', 'workoutIndex': day_index,
                'tail': tail, 'head': head})
            arcs[tail, head] = arc
            if tail == head:
                constraint(('execution_absence_loop', day_index, tail), 1, 1, {arc: 1, present[tail - 1]: 1})
            elif tail == 0:
                constraint(('execution_first', day_index, head), 0, 0, {arc: 1, blocks[head - 1]['first']: -1})
            elif head and needs_rank:
                constraint(('execution_successor_rank', day_index, tail, head), 1 - size - 1, math.inf,
                    {ranks[head - 1]: 1, ranks[tail - 1]: -1, arc: -size - 1})
    if blocks:
        blocks[0]['sequenceArcs'] = arcs
    if limit := requirements.get('auditTargets', {}).get('maximumSessionSeconds'):
        from .session_estimates import SETUP_SECONDS, equipment_key
        seconds = {}
        for index, block in enumerate(blocks, 1):
            # Charge the chosen rest only when this block has a successor.
            for option_id, option in block['optionValues'].items():
                rest = option['transitionSeconds']
                seconds[option_id] = option['sessionSeconds'] + rest
                if rest:
                    last = conjunction([option_id, arcs[index, 0]],
                                       {'workoutIndex': day_index, 'terminalOption': option_id})
                    seconds[last] = -rest
        for (tail, head), arc in arcs.items():
            if head and tail != head and (tail or warmup_definition):
                before = blocks[tail - 1]['recipe']['definitionRecords'][-1] if tail else warmup_definition
                after = blocks[head - 1]['recipe']['definitionRecords'][0]
                if equipment_key(before) != equipment_key(after):
                    seconds[arc] = SETUP_SECONDS
        constraint(('session_seconds', day_index), 0, limit, seconds,
                   requirements.get('generalWarmupSeconds') or 0)
    for after, before_set in predecessors.items():
        for before in before_set:
            constraint(('execution_precedence', day_index, before, after), 1 - 2 * (size + 1), math.inf,
                {ranks[after]: 1, ranks[before]: -1,
                 present[before]: -size - 1, present[after]: -size - 1})
    before_variables = {}
    for before, after in (itertools.permutations(range(size), 2) if needs_rank else []):
        if (before, after) in incompatible:
            continue
        pair = variable(domain_identity={'kind': 'execution_before', 'workoutIndex': day_index,
            'before': before, 'after': after})
        before_variables[before, after] = pair
        for presence in (present[before], present[after]):
            constraint(('execution_before_presence', pair, presence), -math.inf, 0, {pair: 1, presence: -1})
        constraint(('execution_before_rank', pair), -size, math.inf,
            {ranks[after]: 1, ranks[before]: -1, pair: -size - 1})
        constraint(('execution_before_reverse', pair), -math.inf, 2 * (size + 1),
            {ranks[after]: 1, ranks[before]: -1, pair: -size - 1,
             present[before]: size + 1, present[after]: size + 1})
    for lower, higher in itertools.permutations(range(size), 2):
        if phases[lower] >= phases[higher] or (lower, higher) in incompatible:
            continue
        coefficients = {before_variables[lower, higher]: 1, present[lower]: -1, present[higher]: -1}
        constraint(('execution_phase_ready', day_index, lower, higher), -1, math.inf, coefficients)

    inventory_known = all(primary_inventory_key(profile) is not None
        for block in blocks for option in block['optionValues'].values() for profile in option['setupProfiles'])
    if 'setup_economy' in (requirements.get('objectiveOrder') or []) and inventory_known:
        switch_costs = costs['setup_economy_resource_switches']
        endpoints = []
        for block_index, block in enumerate(blocks):
            variants = {}
            for option_index, option in block['optionValues'].items():
                profiles = option['setupProfiles']
                internal = primary_inventory_switch_evidence([{'profiles': profiles, 'rounds': option['count']}])
                switch_costs[option_index] = frequency * internal['physicalPrimaryInventorySwitchCount']
                keys = (primary_inventory_key(profiles[0]), primary_inventory_key(profiles[-1]))
                variants.setdefault(keys, []).append(option_index)
            flags = {}
            for keys, options in variants.items():
                if len(variants) == 1:
                    flag = present[block_index]
                else:
                    flag = variable(domain_identity={'kind': 'execution_inventory',
                        'workoutIndex': day_index, 'blockIndex': block_index, 'keys': keys})
                    constraint(('execution_inventory', flag), 0, 0,
                        {flag: 1, **dict.fromkeys(options, -1)})
                flags[keys] = flag
            endpoints.append(flags)
        for (tail, head), arc in arcs.items():
            if not tail or not head or tail == head:
                continue
            for before, before_flag in endpoints[tail - 1].items():
                for after, after_flag in endpoints[head - 1].items():
                    if before[-1] == after[0]:
                        continue
                    flag = arc if len(endpoints[tail - 1]) == len(endpoints[head - 1]) == 1 else conjunction(
                        list(dict.fromkeys((arc, before_flag, after_flag))),
                        {'workoutIndex': day_index, 'tail': tail, 'head': head,
                         'beforeInventory': before, 'afterInventory': after})
                    switch_costs[flag] = frequency

    physical_evidence = {}
    resource_known = all(profile['resourceEvidence'] == 'declared_references'
        for block in blocks for option in block['optionValues'].values() for profile in option['setupProfiles'])
    if 'setup_economy' in (requirements.get('objectiveOrder') or []):
        physical_costs, physical_evidence = _add_physical_setup_sequence(
            blocks, requirements, variable, constraint, day_index, frequency,
            present, ranks, counts, before_variables, conjunction)
        costs.update({name: physical_costs[name] for name in ('setup_economy', 'setup_economy_transitions')})
        resource_known = physical_evidence['physicalSetupResourcesComplete']

    if 'execution_order' in (requirements.get('objectiveOrder') or []) and known_anatomy:
        profiles = [block['recipe']['interferencePerRound'] for block in blocks]
        base_metrics = [name for name in metric_names if not name.endswith('_total')]
        cumulative = {name: [{} for _ in blocks] for name in base_metrics if not name.startswith('adjacent_')}
        for before, after in itertools.permutations(range(size), 2):
            if (before, after) in incompatible:
                continue
            pair = before_variables.get((before, after))
            source, receiver = profiles[before], profiles[after]
            gated = adjacent = None
            for name in base_metrics:
                if name.startswith('priority_') and not receiver['priority']:
                    continue
                if name.startswith('heavy_') and not receiver['heavy_primary']:
                    continue
                if name.startswith('main_') and not receiver['main_primary']:
                    continue
                prefix = 'heavy' if name.startswith('heavy_') else 'main' if name.startswith('main_') else None
                direct = receiver[prefix + '_primary'] if prefix else receiver['primary']
                secondary = receiver[prefix + '_supporting'] if prefix else receiver['supporting']
                coefficient = (sum(source['primary'].get(muscle, 0) for muscle in direct)
                    if name.endswith('_direct') else
                    sum(source['supporting'].get(muscle, 0) for muscle in direct)
                    + sum(source['primary'].get(muscle, 0) + source['supporting'].get(muscle, 0)
                        for muscle in secondary if muscle not in direct))
                if not coefficient:
                    continue
                if name.startswith('adjacent_'):
                    if adjacent is None:
                        adjacent = gated_count(arcs[before + 1, after + 1], *counts[before])
                    costs['ordering_' + name][adjacent] = coefficient * frequency
                else:
                    if gated is None:
                        gated = gated_count(pair, *counts[before])
                    cumulative[name][after][gated] = coefficient
        for name, expressions in cumulative.items():
            total_name = 'ordering_' + name + ('_total' if name.startswith(('heavy_', 'main_')) else '')
            for expression in expressions:
                for index, coefficient in expression.items():
                    costs[total_name][index] = costs[total_name].get(index, 0) + coefficient * frequency
            if not name.startswith('priority_'):
                upper = sum(count[1] for count in counts) * max(1, max(
                    (sum(expression.values()) for expression in expressions), default=0))
                peak = variable(upper=upper, domain_identity={'kind': 'execution_exposure_peak',
                    'workoutIndex': day_index, 'metric': name})
                costs['ordering_' + name][peak] = frequency
                for after, expression in enumerate(expressions):
                    constraint(('execution_exposure_peak', day_index, name, after), -math.inf, 0,
                        {**expression, peak: -1})
    return costs, {'anatomyComplete': known_anatomy, 'setupTransitionsComplete': bool(resource_known),
        'resourceReferencesComplete': bool(resource_known),
        'primaryInventoryComplete': inventory_known,
        'executionSupportEvidence': [fact for block in blocks
            for fact in block['recipe']['interferencePerRound'].get('executionSupportEvidence', [])],
        'orderingSupportScope': 'Documented overlap lower bounds only; primary anatomy availability does not establish complete support or personal fatigue evidence.',
        **physical_evidence}


def refine_group_arrangements(sessions, requirements, equipment, restriction_policy=None,
                              allow_educated_load_guesses=True, *, source_sessions=None,
                              occurrence_lineage=None, existing=None, baseline_audit=None,
                              context, training_history=None, messages=None, execution_definitions=None):
    """Compare complete keep/split arrangements of an already selected weekly dose."""
    from .programming_guidelines import canonical_execution_order_draft
    from .training_history import apply_native_load_calibration_policy
    from .planning_decisions import execution_decision_definitions, confirmed_setup_access

    requirements = confirmed_setup_access(messages or [], equipment, requirements)['requirements']
    execution_definitions = (execution_decision_definitions(messages or [], equipment)
        if execution_definitions is None else execution_definitions)
    fixed = copy.deepcopy((existing or {}).get('workouts', []))
    definitions = {f'LIBRARY_{index}': execution_definitions.get(value['id'], value)
        for index, value in enumerate(
        sorted(equipment.get('exerciseDefinitions', []), key=lambda value: value['id']))}
    definitions.update({value['id']: value for value in definitions.values()})
    context = {**context, 'setupDefinitions': definitions}
    source_sessions = source_sessions if source_sessions is not None else sessions
    lineage = (copy.deepcopy(occurrence_lineage) if occurrence_lineage is not None else
        [[[day, index] for index in range(len(value['exercises']))]
            for day, value in enumerate(sessions)])
    if len(lineage) != len(sessions) or any(len(tokens) != len(day['exercises'])
            for tokens, day in zip(lineage, sessions)):
        raise ValueError('Arrangement refinement requires exact occurrence lineage.')
    stats = {'evaluatedSessionVariantCount': 0, 'fullWeekAuditCount': 0}
    validate_loads = None
    if training_history:
        validate_loads = (training_history.load_suitability_validator(messages, equipment)
            if hasattr(training_history, 'load_suitability_validator') else
            lambda plan: training_history.load_suitability_errors(plan, messages, equipment))

    def audit(workouts, *, session_only=False):
        draft = {'name': 'Joint arrangements', 'workouts': copy.deepcopy(workouts)}
        plan, report = _audit_raw(draft, equipment, requirements, restriction_policy,
            allow_educated_load_guesses, apply_family_bounds=not session_only,
            execution_definitions=execution_definitions)
        apply_native_load_calibration_policy(plan, messages or [], equipment,
            getattr(training_history, 'fingerprint', None),
            allow_educated_load_guesses=allow_educated_load_guesses)
        audit_execution_rules(draft, requirements, report, plan)
        audit_execution_details(draft, requirements, report)
        if validate_loads:
            report['errors'].extend(validate_loads(plan))
        stats['evaluatedSessionVariantCount' if session_only else 'fullWeekAuditCount'] += 1
        return report

    baseline_audit = copy.deepcopy(baseline_audit) if baseline_audit is not None else audit(fixed + sessions)
    baseline = {'workouts': fixed + copy.deepcopy(sessions), 'audit': baseline_audit,
        'searchStatus': 'selected_joint_week'}
    output = {'sessions': copy.deepcopy(sessions), 'audit': baseline_audit,
        'occurrenceLineage': lineage, 'status': 'not_requested', 'selectedMask': None,
        'comparisons': [], 'frontier': [], **stats,
        'scope': 'Keep/split choices for the selected groups at approved minimum rests and shared canonical ordering; selection and dose are fixed.'}
    if 'setup_economy' not in (requirements.get('objectiveOrder') or []):
        return output

    dose_fields = ('definition_id', 'minReps', 'maxReps', 'durationSeconds',
        'targetDistanceMeters', 'targetCalories', 'targetWeight', 'targetPaceSecondsPerKilometer',
        'lowerBoundMaxHRPercent', 'upperBoundMaxHRPercent',
        'workSetTemplate', 'targetSetPrescriptions', 'effortAcceptance',
        'requiresLoadCalibration', 'generateWarmUpSets', 'intraSetRestInSeconds', 'repCountingMode',
        'repDurationSeconds')

    def straight_source(item, token):
        if token is not None:
            day, index = token
            if 0 <= day < len(source_sessions) and 0 <= index < len(source_sessions[day]['exercises']):
                source = source_sessions[day]['exercises'][index]
                if source.get('superset') is None and all(
                        source.get(key) == item.get(key) for key in dose_fields):
                    return source
        candidates = [source for day in source_sessions for source in day['exercises']
            if source.get('superset') is None
            and all(source.get(key) == item.get(key) for key in dose_fields)]
        recovery_fields = ('restBetweenSetsSeconds', 'restAfterExerciseSeconds')
        if candidates and all(all(source.get(key) == candidates[0].get(key)
                for key in recovery_fields) for source in candidates):
            return candidates[0]
        return None

    groups_by_day = []
    for day_index, day in enumerate(sessions):
        groups = []
        for group, entries in itertools.groupby(enumerate(day['exercises']),
                lambda entry: entry[1].get('superset')):
            positions = [position for position, _ in entries]
            if group is not None and len(positions) > 1:
                sources = [straight_source(day['exercises'][position], lineage[day_index][position])
                    for position in positions]
                if all(source is not None for source in sources):
                    groups.append((group, positions, sources))
        groups_by_day.append(groups)
    if not any(groups_by_day):
        output['status'] = 'no_splittable_groups'
        return output
    # shortcut: enumerate at most eight arrangements per session, revisit for approved sessions above three groups.
    if any(len(groups) > 3 for groups in groups_by_day):
        output['status'] = 'not_searched_session_group_limit'
        return output

    variants_by_day = []
    rejected = Counter()
    for day_index, (day, groups) in enumerate(zip(sessions, groups_by_day)):
        variants = []
        for mask in itertools.product((False, True), repeat=len(groups)):
            variant = copy.deepcopy(day)
            for (_, positions, sources), split in zip(groups, mask):
                if split:
                    for position, source in zip(positions, sources):
                        item = variant['exercises'][position]
                        item.update(superset=None, restAfterSupersetExerciseSeconds=0)
                        for field in ('restBetweenSetsSeconds', 'restAfterExerciseSeconds'):
                            if field in source:
                                item[field] = copy.deepcopy(source[field])
                            else:
                                item.pop(field, None)
                        item.update(list(_rest_options([item], requirements, definitions,
                            item['numWorkSets']))[-1][0])
            for index, item in enumerate(variant['exercises']):
                item['_arrangementOccurrenceIndex'] = index
            ordered = canonical_execution_order_draft({'workouts': [variant]}, requirements, equipment)
            if ordered is None:
                rejected['canonical_order_unavailable'] += 1
                continue
            variant = ordered['workouts'][0]
            tokens = [lineage[day_index][item.pop('_arrangementOccurrenceIndex')]
                for item in variant['exercises']]
            try:
                report = audit([variant], session_only=True)
            except (ValueError, ValidationError):
                rejected['invalid_arrangement'] += 1
                continue
            blockers = [error for error in report['errors']
                if not error['code'].startswith('schedule_')
                and error.get('scope') != 'weekly'
                and error['code'] not in ('required_coverage_weekly_sets_below_minimum',
                    'required_coverage_sessions_below_minimum')]
            if blockers:
                rejected.update(error['code'] for error in blockers)
                continue
            variants.append({'session': variant, 'lineage': tokens,
                'audit': report['workouts'][0], 'mask': ''.join('1' if split else '0' for split in mask)})
        variants_by_day.append(variants)
    output.update(stats, rejectedSessionFindingCounts=dict(rejected))
    if any(not variants for variants in variants_by_day):
        output['status'] = 'no_valid_session_arrangement'
        return output

    combination_count = math.prod(len(variants) for variants in variants_by_day)
    # shortcut: bound the Cartesian comparison, revisit with a decomposed search for larger schedules.
    if combination_count > 4096:
        output.update(status='not_searched_weekly_combination_limit',
            availableWeeklyCombinationCount=combination_count, weeklyCombinationSearchLimit=4096)
        return output

    candidates = []
    variable_paths = tuple(f'/workouts/{index}' for index in range(len(fixed), len(fixed) + len(sessions)))
    invariant_errors = [error for error in baseline_audit.get('errors', [])
        if error['code'].startswith('schedule_') or not any(
            error.get('path') == path or error.get('path', '').startswith(path + '/')
            for path in variable_paths)]
    for combination in itertools.product(*variants_by_day):
        workouts = fixed + [variant['session'] for variant in combination]
        # Only execution grouping/order changes; dose aggregates remain the audited baseline's.
        report = {**baseline_audit, 'errors': invariant_errors,
            'workouts': baseline_audit['workouts'][:len(fixed)] + [variant['audit'] for variant in combination]}
        candidate = {'workouts': workouts, 'audit': report,
            'searchStatus': 'complete_group_arrangement_comparison'}
        mask = '/'.join(variant['mask'] for variant in combination)
        evaluation = evaluate_audited_execution(candidate, definitions, requirements)
        candidates.append({'candidate': candidate, 'combination': combination, 'mask': mask,
            'evaluation': {key: evaluation[key] for key in (
                'weeklyDeclaredResourceSwitches', 'weeklyPhysicalPrimaryInventorySwitches')}})

    remaining = list(candidates)
    selected = None
    while remaining:
        best_candidate, best = baseline, None
        for entry in remaining:
            comparison = compare_audited_joint_candidates(best_candidate, entry['candidate'],
                requirements=requirements, context=context)
            if comparison['decision'] == 'promote_candidate':
                best_candidate, best = entry['candidate'], entry
        if best is None:
            break
        final_report = audit(best_candidate['workouts'])
        for field in ('weeklyWorkingSets', 'weeklyVolume', 'weeklyCoverageSets'):
            if final_report.get(field) != baseline_audit.get(field):
                raise ValueError(f'Arrangement refinement changed the selected dose: {field}.')
        for before, after in zip(baseline_audit['workouts'], final_report['workouts'], strict=True):
            if any(before.get(field) != after.get(field)
                    for field in ('workingSets', 'volume', 'coverageSets')):
                raise ValueError('Arrangement refinement changed a selected session dose.')
        if not final_report['errors']:
            selected = best
            selected['candidate']['audit'] = final_report
            break
        remaining.remove(best)
        best['nativeErrors'] = [error['code'] for error in final_report['errors']]

    known = [entry for entry in candidates if not entry.get('nativeErrors')
        and entry['evaluation']['weeklyPhysicalPrimaryInventorySwitches'] is not None]
    def frontier_cost(entry):
        return (entry['evaluation']['weeklyPhysicalPrimaryInventorySwitches'],)
    frontier = [entry for entry in known if not any(
        all(a <= b for a, b in zip(frontier_cost(other), frontier_cost(entry)))
        and frontier_cost(other) != frontier_cost(entry) for other in known)]
    summaries = ([selected] if selected is not None else []) + sorted(frontier, key=frontier_cost)
    summarized = set()
    for entry in summaries:
        if entry['mask'] in summarized:
            continue
        summarized.add(entry['mask'])
        comparison = compare_audited_joint_candidates(baseline, entry['candidate'],
            requirements=requirements, context=context)
        output['comparisons'].append({'mask': entry['mask'], **entry['evaluation'],
            'decision': comparison['decision'], 'reason': comparison['reason'],
            'firstDifferingObjective': comparison['firstDifferingObjective']})
        if len(output['comparisons']) == 3:
            break
    output.update(frontier=[entry['mask'] for entry in sorted(frontier, key=frontier_cost)[:3]],
        frontierCount=len(frontier), fullyAuditedRejectedCombinationCount=sum(
            bool(entry.get('nativeErrors')) for entry in candidates))
    if selected is not None:
        output.update(sessions=copy.deepcopy(selected['candidate']['workouts'][len(fixed):]),
            audit=selected['candidate']['audit'], selectedMask=selected['mask'],
            occurrenceLineage=[copy.deepcopy(variant['lineage']) for variant in selected['combination']])
    output.update(stats, status='complete_group_arrangement_comparison',
        evaluatedWeeklyCombinationCount=len(candidates))
    return output


def _solve_prescribed_week(sessions, requirements, equipment, restriction_policy=None, existing=None,
                          allow_educated_load_guesses=True, *, training_history=None, messages=None, balance=False,
                          preserve_source_selection=False, redistribution_constraints=None,
                          source_working_set_budget=None, reviewed_baseline_workouts=None, progress=None,
                          search_deadline=None,
                          _selection_only=False, _fixed_session_work=None,
                          _selection_prefix_bounds=None, _selection_prefix_stages=None, _prescription_seed=None,
                          _eligible_definition_ids=None, _recipe_preparation=None, _comparison_context=None,
                          _fixed_weekly_work=None, semantic_selection=None, deterministic_recovery=False,
                          preserve_candidate=False):
    """Solve selection, placement, counts, grouping, allowed rests and ordering together.

    Options keep supported loads/reps, tempo, calibration and warm-ups intact.
    """
    started = time.monotonic()
    sessions = [_strip_legacy_calibration_fields(copy.deepcopy(day)) for day in sessions]
    existing = _strip_legacy_calibration_fields(copy.deepcopy(existing))
    semantic_ids = semantic_selection_ids(semantic_selection, equipment)
    if semantic_ids is not None:
        _eligible_definition_ids = semantic_ids if _eligible_definition_ids is None else semantic_ids & set(_eligible_definition_ids)
    search_deadline = started + solver_search_seconds() if search_deadline is None else search_deadline
    order = requirements.get('objectiveOrder') or []
    simple_menu = (semantic_ids is not None and order[:1] == ['workload_economy']
        and not set(order[1:]) - {'session_set_balance', 'session_exercise_balance'}
        and not requirements.get('objectiveTiers'))
    cp_session = SolverSession(stable_search=simple_menu)
    try:
        _DRAFT_VALIDATOR.validate({'requirementsId': 'recipes', 'name': 'Recipes', 'workouts': sessions})
    except ValidationError as error:
        return {'feasible': False, 'status': 'invalid_options', 'instruction': error.message}
    fixed_workouts = (existing or {}).get('workouts', [])
    sessions = complete_training_schedule(sessions, requirements, fixed_workouts)
    schedule_report = {'issues': [], 'errors': []}
    audit_training_schedule([*fixed_workouts, *sessions], requirements, schedule_report)
    if schedule_report['errors']:
        return {'feasible': False, 'status': 'invalid_schedule', 'errors': schedule_report['errors'],
            'instruction': 'Correct the calendar before solving; preserve qualified recipes and explicit user weekdays.'}
    try:
        normalized_source_budget = _source_working_set_budget_identity(sessions, source_working_set_budget)
        reviewed_dose_reference = _reviewed_dose_reference_identity(reviewed_baseline_workouts)
    except ValueError as error:
        return {'feasible': False, 'status': 'invalid_options', 'instruction': str(error)}
    if reviewed_dose_reference is not None and (
            reviewed_dose_reference['frequency'] != sum(day['timesCompletedInAWeek'] for day in sessions)):
        return {'feasible': False, 'status': 'invalid_options',
            'instruction': 'The reviewed dose reference does not match the current session schedule.'}
    proof = {'problemFingerprint': joint_problem_fingerprint(sessions, requirements, equipment,
        training_history, messages, restriction_policy=restriction_policy, existing=existing,
        allow_educated_load_guesses=allow_educated_load_guesses,
        preserve_source_selection=preserve_source_selection,
        redistribution_constraints=redistribution_constraints,
        source_working_set_budget=normalized_source_budget,
        reviewed_baseline_workouts=reviewed_baseline_workouts, semantic_selection=semantic_selection,
        _infer_semantic_selection=False),
        'sourceWorkingSetBudget': copy.deepcopy(normalized_source_budget),
        'reviewedDoseReference': copy.deepcopy(reviewed_dose_reference),
        'reviewedDoseReferenceAvailable': reviewed_dose_reference is not None}
    if semantic_selection is not None:
        proof['semanticSelection'] = {**copy.deepcopy(semantic_selection),
            'fixedWorkouts': copy.deepcopy((existing or {}).get('workouts', []))}
    from .planning_decisions import execution_decision_definitions, confirmed_setup_access
    approved_requirements = requirements
    setup_access = confirmed_setup_access(messages or [], equipment, requirements)
    requirements = setup_access['requirements']
    execution_definitions = execution_decision_definitions(messages or [], equipment)
    setup_groups = _setup_resource_groups(requirements)
    setup_equipment = {item['id']: item for key in ('equipments', 'accessoryEquipments')
        for item in equipment.get(key, [])}
    if setup_access['bindings']:
        proof['confirmedSetupAccess'] = setup_access['bindings']
    if execution_definitions:
        proof['executionPrescriptions'] = {identifier: definition['reviewedExecution']['setMode']
            for identifier, definition in execution_definitions.items()}
    frequency = sum(day['timesCompletedInAWeek'] for day in [*(existing or {}).get('workouts', []), *sessions])
    if requirements.get('sessionsPerWeek') is not None and frequency != requirements['sessionsPerWeek']:
        return {**proof, 'feasible': False, 'status': 'invalid_schedule',
                'instruction': 'The recipe schedule does not match the approved weekly frequency. Correct the schedule; do not relax requirements.'}
    definitions = {f'LIBRARY_{index}': execution_definitions.get(value['id'], value)
        for index, value in enumerate(
        sorted(equipment['exerciseDefinitions'], key=lambda item: item['id']))}
    unknown = {item['definition_id'] for day in sessions for item in day['exercises']} - definitions.keys()
    if unknown:
        return {**proof, 'feasible': False, 'status': 'invalid_options',
                'instruction': f'Unknown prescription library references: {sorted(unknown)}.'}
    fixed_source_workouts = (existing or {}).get('workouts', [])
    fixed_existing_working_sets = sum(item.get('numWorkSets', 0)
        * workout.get('timesCompletedInAWeek', 1)
        for workout in fixed_source_workouts for item in workout.get('exercises', []))
    submitted_variable_working_sets = sum(item.get('numWorkSets', 0)
        * day.get('timesCompletedInAWeek', 1)
        for day in sessions for item in day.get('exercises', []))
    variable_source_working_sets = normalized_source_budget['variableWeeklyWorkingSets']
    source_budget_source = normalized_source_budget['source']
    definitions_by_id = {definition['id']: definition for definition in definitions.values()}
    fixed_references = {item['definition_id'] for day in fixed_source_workouts
        for item in day.get('exercises', [])}
    fixed_unavailable_groups = {}
    fixed_present_ids = {}
    for key in ('unsupported_trunk', 'axial_loading', 'eccentric_emphasis'):
        unknown_ids, present_ids = [], []
        for reference in sorted(fixed_references):
            definition = definitions.get(reference) or definitions_by_id.get(reference)
            if definition is None:
                unknown_ids.append(reference)
                continue
            fact = definition_demand_facts(definition)[key]
            if fact['status'] == 'unknown':
                unknown_ids.append(definition['id'])
            elif fact['status'] == 'present':
                present_ids.append(definition['id'])
        if unknown_ids:
            fixed_unavailable_groups[key] = unknown_ids
        fixed_present_ids[key] = present_ids
    demand_inputs = {'groups': {}, 'unavailableGroups': {}, 'status': 'unavailable'}
    demand_present_refs = {}
    variables, constraints, recipes, rejected = [], [], [], []
    structure_limits = session_structure_limits(requirements)
    from .planning_tools import library_fingerprint
    from .training_history import apply_native_load_calibration_policy
    evidence = recorded_evidence(messages or [], library_fingerprint(equipment),
        getattr(training_history, 'fingerprint', None), equipment=equipment)
    capabilities = {ref: progression_capability(definition, equipment, evidence.get(definition['id']))
                    for ref, definition in definitions.items() if any(
                        item['definition_id'] == ref for day in sessions for item in day['exercises'])}
    source_blocks_by_identity = []
    source_blocks = []
    source_recipe_positions = []
    recipe_candidates = []
    superset_candidates = {'enabled': False, 'sourceGroupCount': 0, 'codeGeneratedCandidateCount': 0,
        'compiledCandidateCount': 0, 'compileCacheHits': 0, 'uniqueRecipeCompileCount': 0,
        'rejectionCounts': {}, 'rejectedCandidates': [],
        'selectedSourceGroupCount': 0, 'selectedCodeGeneratedGroupCount': 0}
    practical_objective = bool({'execution_order', 'setup_economy'} &
        set(requirements.get('objectiveOrder') or []))
    # A reviewed weekly-dose reference does not freeze execution grouping.
    generate_superset_candidates = not redistribution_constraints and practical_objective
    if generate_superset_candidates:
        superset_candidates['enabled'] = True
    elif redistribution_constraints:
        superset_candidates['disabledReason'] = 'targeted_redistribution'
    else:
        superset_candidates['disabledReason'] = 'no_execution_or_practical_objective'
    for workout_index, day in enumerate(sessions):
        occurrence_by_signature = Counter()
        indexed = {}
        for block, positions in _blocks_with_source_positions([day]):
            signature = _recipe_signature(block)
            occurrence = occurrence_by_signature[signature]
            occurrence_by_signature[signature] += 1
            indexed[(signature, occurrence)] = (block,
                [(workout_index, index) for _, index in positions])
        source_blocks.append(indexed)
    for workout_index, day in enumerate(sessions):
        occurrence_by_signature = Counter()
        indexed = {}
        day_candidates = [(block, [(workout_index, index) for _, index in positions], False)
            for block, positions in _blocks_with_source_positions([day], standalone=True)
            if _eligible_definition_ids is None or all(
                definitions[item['definition_id']]['id'] in _eligible_definition_ids for item in block)]
        superset_candidates['sourceGroupCount'] += sum(1 for block, _, _ in day_candidates
            if len(block) > 1 and any(item.get('superset') is not None for item in block))
        if generate_superset_candidates:
            singletons = [(block[0], positions[0][1]) for block, positions, _ in day_candidates if len(block) == 1]
            submitted_groups = {frozenset(index for _, index in positions)
                for block, positions, _ in day_candidates if len(block) > 1}
            for (first, first_position), (second, second_position) in itertools.combinations(singletons, 2):
                if first_position == second_position or frozenset((first_position, second_position)) in submitted_groups:
                    continue
                reason = _superset_pair_rejection(first, second, definitions, requirements, equipment)
                if reason:
                    superset_candidates['rejectionCounts'][reason] = (
                        superset_candidates['rejectionCounts'].get(reason, 0) + 1)
                    if len(superset_candidates['rejectedCandidates']) < 100:
                        superset_candidates['rejectedCandidates'].append({'workoutIndex': workout_index,
                            'sourcePositions': [[workout_index, first_position], [workout_index, second_position]],
                            'definitionIds': [first['definition_id'], second['definition_id']], 'reason': reason})
                    continue
                pair_positions = [(first, first_position), (second, second_position)]
                member_order = execution_member_order([definitions[item['definition_id']]
                    for item, _ in pair_positions], requirements)
                pair_positions = [pair_positions[index] for index in member_order]
                pair = _generated_superset_pair(pair_positions[0][0], pair_positions[1][0],
                    requirements, definitions)
                day_candidates.append((pair, [(workout_index, position)
                    for _, position in pair_positions], True))
                superset_candidates['codeGeneratedCandidateCount'] += 1
        recipe_candidates.append(day_candidates)
        for block, positions, _ in day_candidates:
            signature = _recipe_signature(block)
            occurrence = occurrence_by_signature[signature]
            occurrence_by_signature[signature] += 1
            indexed[(signature, occurrence)] = copy.deepcopy(positions)
        source_recipe_positions.append(indexed)
    for day in sessions:
        source_blocks_by_identity.append([
            tuple(item['definition_id'] for item in block) for block in _blocks([day])])
    recipe_occurrences = [{} for _ in sessions]
    validate_loads = None
    if training_history:
        validate_loads = (training_history.load_suitability_validator(messages, equipment)
            if hasattr(training_history, 'load_suitability_validator') else
            lambda plan: training_history.load_suitability_errors(plan, messages, equipment))

    def variable(upper=1, cost=0, domain_identity=None, lower=0, integer=True):
        index = len(variables)
        variables.append({'lower': lower, 'upper': upper, 'current': [], 'members': [],
                          'objectiveCost': cost, 'domainIdentity': domain_identity, 'integer': integer})
        return index

    def constraint(label, lower, upper, coefficients, intercept=0):
        constraints.append((label, lower, upper, intercept, coefficients))

    # The joint solve may replace or detach an unsafe submitted superset, but
    # that exact recipe must still fail per-recipe validation. Keep this
    # grouping-only error out of the recipe-local set of tolerated numeric
    # audit findings so an unusable source pair cannot enter the qualified domain.
    numeric_errors = JOINT_REPAIRABLE_AUDIT_ERRORS - {'execution_supersetNoReconfiguration'}
    targets = requirements['auditTargets']
    session_limit = targets.get('maximumSessionSeconds')
    warmup_definition = None
    if session_limit and requirements.get('generalWarmupSeconds'):
        warmup_definition = next((d for d in definitions.values()
                                  if d['id'] == requirements.get('generalWarmupDefinitionId')), None)
    rotation = targets.get('trainingRotation') or []
    if rotation:
        from .training_rotation import rotation_dose, validate_training_rotation
        aliases = {ref: definition['id'] for ref, definition in definitions.items()}
        rotation = validate_training_rotation(rotation, aliases)
    # Only this public solve's phases share preparation; every audit dependency stays unchanged.
    preparation = {} if _recipe_preparation is None else _recipe_preparation
    unknown_volume_preferences = preparation.setdefault('unknownVolumePreferences', set())
    unknown_relative_exposure = preparation.setdefault('unknownRelativeExposure', set())
    compiled_recipe_cache = preparation.setdefault('recipes', {})
    unresolved_execution = {}
    from .exercise_contracts import execution_semantics_problem
    # Audit one recipe once per count; those contributions are reusable in every session.
    for workout_index, day_candidates in enumerate(recipe_candidates):
        for block, source_positions, generated in day_candidates:
            execution_errors = []
            for item, (_, source_index) in zip(block, source_positions):
                problem = execution_semantics_problem(item, definitions[item['definition_id']])
                if problem:
                    error = {'code': 'execution_semantics_unresolved',
                        'definition_id': item['definition_id'],
                        'canonicalDefinitionId': definitions[item['definition_id']]['id'],
                        'path': f'/workouts/{workout_index}/exercises/{source_index}',
                        'message': problem, 'roles': item.get('satisfiesCoverage', [])}
                    unresolved_execution[item['definition_id']] = error
                    execution_errors.append(error)
            if execution_errors:
                rejected.extend(execution_errors)
                continue
            maximum_group_size = structure_limits.get('maximumSupersetSize')
            if (maximum_group_size is not None and len(block) > maximum_group_size
                    and any(item.get('superset') is not None for item in block)):
                rejected.append({'code': 'execution_sessionStructure', 'workoutIndex': workout_index,
                    'sourcePositions': copy.deepcopy(source_positions), 'limit': 'maximumSupersetSize',
                    'actual': len(block), 'maximum': maximum_group_size})
                continue
            signature = _recipe_signature(block)
            source_key = next((key for key, positions in source_recipe_positions[workout_index].items()
                if key[0] == signature and positions == source_positions), None)
            if source_key is None:
                return {**proof, 'feasible': False, 'status': 'invalid_options',
                    'errors': [{'code': 'recipe_source_identity_missing', 'workoutIndex': workout_index,
                        'sourcePositions': copy.deepcopy(source_positions)}],
                    'instruction': ('A submitted movement recipe could not be bound to its exact source occurrence. '
                        'Preserve the input; no infeasibility was established.')}
            source_signature_occurrence = source_key[1]
            member_order = execution_member_order([definitions[item['definition_id']] for item in block], requirements)
            rest_slots = [(item['restAfterSupersetExerciseSeconds'], item['restAfterExerciseSeconds']) for item in block]
            block = [copy.deepcopy(block[index]) for index in member_order]
            source_positions = [source_positions[index] for index in member_order]
            if member_order != list(range(len(block))):
                for item, (recovery, outer_rest) in zip(block, rest_slots):
                    item['restAfterSupersetExerciseSeconds'] = recovery
                    item['restAfterExerciseSeconds'] = outer_rest
            compiled_cache_key = json.dumps([simple_menu, block], sort_keys=True, separators=(',', ':'))
            recipe_identity = tuple(item['definition_id'] for item in block)
            recipe_occurrence = recipe_occurrences[workout_index].get(recipe_identity, 0)
            recipe_occurrences[workout_index][recipe_identity] = recipe_occurrence + 1
            cached_recipe = compiled_recipe_cache.get(compiled_cache_key)
            if cached_recipe is not None:
                recipe = copy.deepcopy(cached_recipe)
                recipe.update(sourceSignatureOccurrence=source_signature_occurrence,
                    sourcePositions=source_positions, memberOrder=member_order,
                    supersetOrigin='code_generated' if generated else 'source',
                    occurrence=recipe_occurrence)
                recipes.append(recipe)
                superset_candidates['compileCacheHits'] += 1
                if generated:
                    superset_candidates['compiledCandidateCount'] += 1
                continue
            superset_candidates['uniqueRecipeCompileCount'] += 1
            bounds = [approved_work_set_bounds(item, definitions[item['definition_id']], requirements) for item in block]
            lower, upper = max(b['minimum'] for b in bounds), min(b['maximum'] for b in bounds)
            exact = {item['numWorkSets'] for item in block if item.get('targetSetPrescriptions')}
            if exact:
                if len(exact) != 1:
                    rejected.append({'code': 'incompatible_exact_group_counts'})
                    continue
                lower, upper = max(lower, next(iter(exact))), min(upper, next(iter(exact)))
            options = []
            for count in range(lower, upper + 1):
                for variant in _rest_options(block, requirements, definitions, count):
                    items = copy.deepcopy(variant)
                    for item, bound in zip(items, bounds):
                        item.update(numWorkSets=count, allocationBounds=bound)
                    day = {'name': 'Recipe', 'description': 'Prescription option', 'timesCompletedInAWeek': 1,
                           'exercises': items}
                    draft = {'requirementsId': 'recipe', 'name': 'Recipe', 'workouts': [day]}
                    try:
                        _DRAFT_VALIDATOR.validate(draft)
                        plan, report = _audit_raw(draft, equipment, requirements, restriction_policy,
                            allow_educated_load_guesses, apply_family_bounds=False,
                            execution_definitions=execution_definitions, complete_session=False)
                        apply_native_load_calibration_policy(plan, messages or [], equipment,
                            getattr(training_history, 'fingerprint', None),
                            allow_educated_load_guesses=allow_educated_load_guesses)
                        audit_execution_rules(draft, requirements, report, plan)
                        # Only the complete week has a calendar. It is checked before solving and at export.
                    except (ValueError, ValidationError) as error:
                        rejected.append({'code': 'invalid_recipe', 'message': getattr(error, 'message', str(error))})
                        continue
                    # A single recipe supplies coverage contributions; the joint model and final
                    # audit enforce complete session/weekly coverage, not this recipe screen.
                    blockers = [error for error in report['errors']
                        if error['code'] not in numeric_errors and error['code'] not in (
                            'required_coverage_missing', 'required_coverage_weekly_sets_below_minimum',
                            'required_coverage_sessions_below_minimum')]
                    if blockers:
                        rejected.extend(blockers)
                        continue
                    if validate_loads:
                        load_errors = validate_loads(plan)
                        if load_errors:
                            rejected.extend(load_errors)
                            continue
                    unknown_volume_preferences.update(_unknown_volume_preference_targets(report, requirements))
                    unknown_relative_exposure.update(unknown_exposure_muscles(report, requirements))
                    workout = report['workouts'][0]
                    option = {'items': items, 'count': count, 'volume': workout['volume'],
                        'coverage': workout.get('coverageSets', {})}
                    if session_limit is not None:
                        option['sessionSeconds'] = workout['durationEstimate']['seconds']
                        option['transitionSeconds'] = plan['workouts'][0]['restToNextSeconds'][-1]
                    if rotation:
                        from .generation_audit import plan_audit_package
                        recipe_day = plan_audit_package(plan, allow_educated_load_guesses)['workouts'][0]
                        option['rotationDose'] = [rotation_dose(recipe_day, row, aliases) for row in rotation]
                    options.append(option)
                    # The first valid straight-set variant preserves the prescribed rest.
                    # Workload and balance are indifferent to rest. Avoid arbitrary ties
                    # with the rule minimum, retaining the fallback for invalid sources.
                    if simple_menu and len(block) == 1:
                        break
            if options:
                recipes.append({'options': options,
                    'signature': signature, 'sourceSignatureOccurrence': source_signature_occurrence,
                    'sourcePositions': source_positions, 'memberOrder': member_order,
                    'supersetOrigin': 'code_generated' if generated else 'source',
                    'identity': recipe_identity, 'occurrence': recipe_occurrence,
                    'roles': set().union(*(set(item.get('satisfiesCoverage', [])) for item in block)),
                    'orderPriority': execution_block_priority([definitions[item['definition_id']] for item in block], requirements),
                    'definitions': {item['definition_id'] for item in block},
                    'definitionRecords': [copy.deepcopy(definitions[item['definition_id']]) for item in block]})
                for option in recipes[-1]['options']:
                    option['setupProfiles'] = [setup_resource_profile(definitions[item['definition_id']], item,
                        setup_groups, setup_equipment)
                        for item in option['items']]
                    option['setupTaskKeys'] = frozenset(requirement['activationKey']
                        for profile in option['setupProfiles']
                        for requirement in physical_setup_requirements(profile))
                recipe_roles = recipes[-1]['roles']
                recipes[-1]['interferencePerRound'] = execution_interference_profile(
                    [definitions[item['definition_id']] for item in block], [1] * len(block), recipe_roles, requirements)
                recipes[-1]['setupResources'] = equipment_setup_resources(
                    [definitions[item['definition_id']] for item in block])
                compiled_recipe_cache[compiled_cache_key] = copy.deepcopy(recipes[-1])
                if generated:
                    superset_candidates['compiledCandidateCount'] += 1
            elif generated and len(superset_candidates['rejectedCandidates']) < 100:
                superset_candidates['rejectedCandidates'].append({'workoutIndex': workout_index,
                    'sourcePositions': copy.deepcopy(source_positions),
                    'definitionIds': [item['definition_id'] for item in block],
                    'reason': 'no_executable_prescription_option'})
    proof['supersetCandidates'] = copy.deepcopy(superset_candidates)
    setup_resources_complete = True
    menu_coverage = []
    if 'setup_economy' in (requirements.get('objectiveOrder') or []):
        coverage_by_option = []
        for recipe in recipes:
            for option in recipe['options']:
                evidence = _setup_evidence_for_blocks([{'profiles': option['setupProfiles'], 'rounds': 0,
                    'componentIndex': 0, 'exerciseRefs': [], 'kind': 'exercise'}], setup_groups)
                coverage_by_option.append(evidence['setupEvidenceCoverage'])
                setup_resources_complete &= evidence['resourceIdentityComplete']
        menu_coverage = list({json.dumps(row, sort_keys=True): row
            for coverage in coverage_by_option for row in coverage}.values())
    available_roles = {role for recipe in recipes for option in recipe['options']
        for role, exposure in option['coverage'].items() if exposure}
    available_roles.update(role for day in fixed_source_workouts for item in day.get('exercises', [])
        for role in item.get('satisfiesCoverage', []))
    missing_roles = {rule['key'] for rule in requirements.get('requiredCoverage', [])} - available_roles
    blocked_execution = [error for error in unresolved_execution.values()
        if not recipes or missing_roles & set(error['roles'])]
    if blocked_execution:
        return {**proof, 'feasible': False, 'status': 'execution_semantics_unresolved',
            'errors': blocked_execution, 'rejectedOptions': rejected[:20],
            'userQuestion': {
                'question': ('The required movement needs an explicit execution and rep/time counting basis. '
                    'Is a logged set one complete sequence with total reps/time, or is the prescription repeated per side/direction?'),
                'options': ['One complete sequence; reps/time are total',
                    'Repeat prescribed reps/time on each side or direction'],
                'executionChoices': [{'definition_id': error['definition_id'],
                    'canonicalDefinitionId': error['canonicalDefinitionId'], 'path': error['path']}
                    for error in blocked_execution]},
            'instruction': ('Resolve the qualitative execution choice through record_planning_decisions with source provenance; '
                'do not retry numeric prescriptions, assume personal capability, or claim the approved requirements are infeasible.')}
    if not recipes:
        return {**proof, 'feasible': False, 'status': 'invalid_options', 'rejectedOptions': rejected[:20],
                'instruction': 'No executable prescription options remain. Correct the supplied recipes; preserve approved requirements.'}

    # Demand properties inform selection only after each submitted recipe has at
    # least one executable prescription. Invalid or unusable menu entries cannot
    # disable the evidence gate for choices the solver can actually make.
    selectable_references = set().union(*(recipe['definitions'] for recipe in recipes))
    selectable_definitions = [definitions[reference] for reference in sorted(selectable_references)]
    demand_inputs = demand_distribution_inputs(selectable_definitions)
    for key, group in demand_inputs.get('groups', {}).items():
        merged_present_ids = set(group.get('presentDefinitionIds', [])) | set(fixed_present_ids.get(key, []))
        group['presentDefinitionIds'] = sorted(merged_present_ids)
        for reference, definition in definitions.items():
            if definition['id'] in fixed_present_ids.get(key, []):
                group.setdefault('evidenceByDefinition', {})[definition['id']] = \
                    definition_demand_facts(definition)[key]['source']
        demand_present_refs[key] = ({reference for reference, definition in definitions.items()
            if definition['id'] in merged_present_ids} | merged_present_ids)
    proof['demandDistribution'] = _demand_distribution_summary(
        [], fixed_source_workouts, demand_inputs, definitions,
        objective_requested='demand_distribution' in (requirements.get('objectiveOrder') or []),
        fixed_unavailable_groups=fixed_unavailable_groups)

    day_blocks, option_variables = [], []
    execution_costs, execution_evidence = {}, []
    for day_index, day in enumerate(sessions):
        blocks, blocks_by_source = [], {}
        for recipe_index, recipe in enumerate(recipes):
            if (preserve_source_selection and not redistribution_constraints
                    and any(position[0] != day_index for position in recipe['sourcePositions'])):
                continue
            allowed_options = recipe['options']
            if _fixed_session_work is not None:
                fixed_counts = _fixed_session_work[day_index]
                allowed_options = [option for option in allowed_options
                    if all(sum(item['numWorkSets'] for item in option['items']
                        if item['definition_id'] == reference) <= fixed_counts.get(definitions[reference]['id'], 0)
                        for reference in recipe['definitions'])]
            if not allowed_options:
                continue
            indices = []
            for option in allowed_options:
                index = variable(domain_identity={
                    'kind': 'recipe_option', 'workoutIndex': day_index,
                    'sourcePositions': recipe['sourcePositions'],
                    'definitionIds': list(recipe['identity']),
                    'workSetCount': option['count'], 'volume': option['volume'],
                    'coverage': option['coverage'],
                })
                indices.append(index)
                option_variables.append((index, day_index, recipe_index, option))
            constraint(('recipe_choice', day_index, recipe_index), 0, 1, dict.fromkeys(indices, 1))
            source_key = (recipe['signature'], recipe['sourceSignatureOccurrence'])
            block = blocks_by_source.get(source_key)
            if block is None:
                block = {'options': [], 'recipeIndexes': [], 'recipe': recipe}
                blocks_by_source[source_key] = block
                blocks.append(block)
            elif (block['recipe']['identity'] != recipe['identity']
                  or block['recipe']['roles'] != recipe['roles']
                  or block['recipe']['orderPriority'] != recipe['orderPriority']
                  or block['recipe']['definitions'] != recipe['definitions']):
                return {**proof, 'feasible': False, 'status': 'invalid_options',
                    'instruction': 'A physical source-block key merged incompatible movement, setup or role data. Preserve the input; no infeasibility was established.'}
            block['options'].extend(indices)
            block['recipeIndexes'].append(recipe_index)
            # Repeated count/rest alternatives share a single presence and first-use variable.
            block['optionsByRecipe'] = block.get('optionsByRecipe', {})
            block['optionsByRecipe'][recipe_index] = indices
            block['optionValues'] = block.get('optionValues', {})
            block['optionValues'].update(zip(indices, allowed_options))
            block.setdefault('optionRecipes', {}).update(dict.fromkeys(indices, recipe))
        missing_source_keys = set(source_blocks[day_index]) - set(blocks_by_source)
        if preserve_source_selection and missing_source_keys and _fixed_session_work is None:
            missing = [{'workoutIndex': day_index,
                'sourcePositions': copy.deepcopy(source_blocks[day_index][key][1])}
                for key in sorted(missing_source_keys)]
            return {**proof, 'feasible': False, 'status': 'invalid_options',
                'errors': [{'code': 'submitted_block_without_executable_options', **entry} for entry in missing],
                'instruction': ('At least one submitted movement block has no executable prescription option. '
                    'The preserved-selection solve did not omit or replace it; correct that block or request an explicit structural alternative.')}
        for block_index, block in enumerate(blocks):
            choice = {index: 1 for index in block['options']}
            source_key = (block['recipe']['signature'], block['recipe']['sourceSignatureOccurrence'])
            source_block = source_key in source_blocks[day_index]
            if preserve_source_selection and not redistribution_constraints:
                # Preserve source occurrences, while allowing compatible grouping to change.
                selected_bounds = (0, 1)
            elif preserve_source_selection:
                selected_bounds = (1, 1) if source_block else (0, 0)
            else:
                selected_bounds = (0, 1)
            constraint(('physical_block_choice', day_index, block_index), *selected_bounds, choice)
        positions_used = sorted({tuple(position) for block in blocks
            for position in block['recipe']['sourcePositions']})
        for source_position in positions_used:
            consuming_options = [option for block in blocks
                if source_position in {tuple(position) for position in block['recipe']['sourcePositions']}
                for option in block['options']]
            retained_occurrence = (preserve_source_selection and not redistribution_constraints
                and source_position[0] == day_index)
            constraint(('source_occurrence_use', day_index, *source_position),
                1 if retained_occurrence else -math.inf, 1,
                dict.fromkeys(consuming_options, 1))
        for reference in sorted(set().union(*(r['definitions'] for r in recipes))):
            inventory = max(sum(item['definition_id'] == reference for item in source['exercises']) for source in sessions)
            constraint(('movement_inventory', day_index, reference), 0, inventory,
                {i: 1 for b in blocks if reference in b['recipe']['definitions'] for i in b['options']})
        day_options = [(index, option) for index, option_day, _, option in option_variables
                       if option_day == day_index]
        for index, row in enumerate(rotation):
            if row.session != day['name']:
                continue
            doses = {i: option['rotationDose'][index] for i, option in day_options}
            constraint(('training_rotation', day_index, index), row.minimumSets, row.maximumSets or math.inf,
                       {i: dose[0] for i, dose in doses.items()})
            incompatible = {i: 1 for i, (_, outside, unbounded) in doses.items() if outside or unbounded}
            if incompatible:
                constraint(('rotation_excluded', day_index, index), 0, 0, incompatible)
        session_caps = session_work_set_caps(
                [item for _, option in day_options for item in option['items']],
                definitions, requirements)
        for reference, maximum in session_caps.items():
            coefficients = {index: sum(item['numWorkSets'] for item in option['items']
                                      if item['definition_id'] == reference)
                            for index, option in day_options
                            if any(item['definition_id'] == reference for item in option['items'])}
            constraint(('exercise_session_work_sets', day_index, reference),
                       -math.inf, maximum, coefficients)
        for limit_name, coefficient in (
                ('maximumExercises', lambda option: len(option['items'])),
                ('maximumSupersets', lambda option: int(len(option['items']) > 1))):
            limit = structure_limits.get(limit_name)
            if limit is not None:
                coefficients = {index: coefficient(option)
                    for index, option_day, _, option in option_variables
                    if option_day == day_index and coefficient(option)}
                constraint(('session_structure', limit_name, day_index), -math.inf, limit, coefficients)
        blocks = _quotient_execution_blocks(blocks, session_caps)
        day_blocks.append(blocks)
        if _fixed_session_work is not None:
            for canonical_id, count in _fixed_session_work[day_index].items():
                constraint(('execution_selected_work', day_index, canonical_id), count, count,
                    {index: sum(item['numWorkSets'] for item in option['items']
                        if definitions[item['definition_id']]['id'] == canonical_id)
                        for index, option_day, _, option in option_variables if option_day == day_index})
        # A time ceiling makes sequence-dependent recovery and setup part of feasibility.
        if _selection_only and session_limit is None:
            _add_selection_order_feasibility(blocks, requirements, variable, constraint, day_index)
            execution_evidence.append({'anatomyComplete': False,
                'setupTransitionsComplete': False, 'resourceReferencesComplete': False})
            continue
        for block_index, block in enumerate(blocks):
            block['first'] = variable(domain_identity={'kind': 'first_block', 'workoutIndex': day_index,
                'definitionIds': list(block['recipe']['identity']),
                'sourceVariantCount': len(block['sourceVariantIndexes']),
                'coverageRoles': sorted(block['recipe']['roles'])})
            constraint(('first_selected', day_index, block_index), -math.inf, 0,
                {block['first']: 1, **dict.fromkeys(block['options'], -1)})
        constraint(('first_block', day_index), 1, 1, {b['first']: 1 for b in blocks})
        sequence_costs, sequence_evidence = _add_execution_sequence(blocks, requirements,
            variable, constraint, day_index, day['timesCompletedInAWeek'], session_caps, warmup_definition)
        for name, coefficients in sequence_costs.items():
            execution_costs.setdefault(name, {}).update(coefficients)
        execution_evidence.append(sequence_evidence)

    base_report = None
    if existing:
        _, base_report = _audit_raw(existing, equipment, requirements, restriction_policy,
            allow_educated_load_guesses, execution_definitions=execution_definitions)
        unknown_volume_preferences.update(_unknown_volume_preference_targets(base_report, requirements))
    volume_target_evidence_status = 'unavailable_evidence' if unknown_volume_preferences else 'available'
    if 'volume_target' in (requirements.get('objectiveOrder') or []):
        proof['volumeTargetEvidence'] = {'status': volume_target_evidence_status,
            'unknownMuscles': sorted(unknown_volume_preferences),
            'scope': 'executable_candidate_menu_and_fixed_workouts'}
    targets = requirements['auditTargets']
    tier_metrics = {goal['metric'] for tier in requirements.get('objectiveTiers', []) for goal in tier}
    volume_target_costs = {}
    for scope, key in (('weekly', 'weeklyEffectiveSets'), ('session', 'perSessionEffectiveSets')):
        for muscle, bounds in targets.get(key, {}).items():
            for day_index in ([None] if scope == 'weekly' else range(len(sessions))):
                coefficients = {i: option['volume'][muscle]['effective'] * (
                    sessions[d]['timesCompletedInAWeek'] if day_index is None else 1)
                    for i, d, _, option in option_variables if day_index is None or d == day_index}
                intercept = base_report['weeklyVolume'][muscle]['effective'] if base_report and day_index is None else 0
                constraint((scope, day_index, muscle), *volume_target_bounds(bounds), coefficients, intercept)
                if day_index is None:
                    for role, low, high in _weekly_role_bounds(bounds):
                        role_credits = {i: option['volume'][muscle][role] * sessions[d]['timesCompletedInAWeek']
                                        for i, d, _, option in option_variables}
                        fixed = base_report['weeklyVolume'][muscle][role] if base_report else 0
                        constraint((scope, day_index, muscle, role), low, high, role_credits, fixed)
                if (('volume_target' in (requirements.get('objectiveOrder') or [])
                        or scope == 'weekly' and 'weekly_volume:' + muscle in tier_metrics)
                        and not unknown_volume_preferences
                        and 'preferredMinimum' in bounds):
                    for side, bound in zip(('minimum', 'maximum'), preferred_volume_target_bounds(bounds)):
                        if not math.isfinite(bound):
                            continue
                        sign = -1 if side == 'minimum' else 1
                        offset = sign * (intercept - bound)
                        upper = max(0, offset) + sum(max(0, sign * value) for value in coefficients.values())
                        deviation = variable(upper=upper, integer=False,
                            domain_identity={'kind': 'volume_target_deviation', 'scope': scope,
                                'workoutIndex': day_index, 'muscle': muscle, 'bound': side})
                        volume_target_costs[deviation] = 1
                        constraint(('volume_target', scope, day_index, muscle, side), -math.inf, 0,
                            {**{index: sign * value for index, value in coefficients.items()}, deviation: -1}, offset)
            if (scope == 'session' and base_report
                    and not unknown_volume_preferences
                    and 'volume_target' in (requirements.get('objectiveOrder') or [])
                    and 'preferredMinimum' in bounds):
                fixed_cost = sum(volume_preference_deviation(
                    day['volume'][muscle]['effective'], bounds) for day in base_report.get('workouts', []))
                if fixed_cost:
                    fixed_deviation = variable(lower=fixed_cost, upper=fixed_cost, integer=False,
                        domain_identity={'kind': 'fixed_volume_target_deviation', 'muscle': muscle})
                    volume_target_costs[fixed_deviation] = 1
    for rule in requirements.get('requiredCoverage', []):
        for day_index in ([None] if rule['scope'] == 'weekly' else range(len(sessions))):
            coefficients = {i: option['coverage'].get(rule['key'], 0) * (
                sessions[d]['timesCompletedInAWeek'] if day_index is None else 1)
                for i, d, _, option in option_variables if day_index is None or d == day_index}
            intercept = (base_report.get('weeklyCoverageSets', {}).get(rule['key'], 0)
                         if base_report and day_index is None else 0)
            constraint(('coverage', day_index, rule['key']), 1, math.inf, coefficients, intercept)
        weekly_minimum = rule.get('minimumWeeklySets')
        if weekly_minimum is not None:
            coefficients = {index: option['coverage'].get(rule['key'], 0)
                * sessions[day_index]['timesCompletedInAWeek']
                for index, day_index, _, option in option_variables
                if option['coverage'].get(rule['key'], 0)}
            intercept = (base_report or {}).get('weeklyCoverageSets', {}).get(rule['key'], 0)
            constraint(('coverage_minimum_weekly_sets', rule['key']), weekly_minimum,
                math.inf, coefficients, intercept)
        minimum_sessions = rule.get('minimumSessions')
        if minimum_sessions is not None:
            fixed_sessions = sum(workout.get('timesCompletedInAWeek', 1)
                for workout, audited in zip(fixed_source_workouts,
                    (base_report or {}).get('workouts', []))
                if audited.get('coverageSets', {}).get(rule['key'], 0) > 0)
            session_coefficients = {}
            for day_index, blocks in enumerate(day_blocks):
                covered_options = [index for block in blocks for index in block['options']
                    if block['optionValues'][index]['coverage'].get(rule['key'], 0)]
                covered_blocks = sum(any(block['optionValues'][index]['coverage'].get(rule['key'], 0)
                    for index in block['options']) for block in blocks)
                if not covered_options:
                    continue
                active = variable(domain_identity={'kind': 'coverage_session_active',
                    'role': rule['key'], 'workoutIndex': day_index})
                session_coefficients[active] = sessions[day_index]['timesCompletedInAWeek']
                constraint(('coverage_session_active_requires_selected', rule['key'], day_index),
                    0, math.inf, {**dict.fromkeys(covered_options, 1), active: -1})
                constraint(('coverage_session_active_requires_coverage', rule['key'], day_index),
                    -math.inf, 0, {**dict.fromkeys(covered_options, 1), active: -covered_blocks})
            constraint(('coverage_minimum_sessions', rule['key']),
                minimum_sessions, math.inf, session_coefficients, fixed_sessions)
    if _fixed_weekly_work is not None:
        canonical_ids = set(_fixed_weekly_work) | {definitions[item['definition_id']]['id']
            for _, _, _, option in option_variables for item in option['items']}
        for canonical_id in sorted(canonical_ids):
            count = _fixed_weekly_work.get(canonical_id, 0)
            constraint(('execution_selected_weekly_work', canonical_id), count, count,
                {index: sum(item['numWorkSets'] for item in option['items']
                    if definitions[item['definition_id']]['id'] == canonical_id) * sessions[day]['timesCompletedInAWeek']
                    for index, day, _, option in option_variables})
    session_balance_costs = {}
    for metric in SESSION_BALANCE_METRICS:
        if metric not in (requirements.get('objectiveOrder') or []):
            continue
        option_counts = {index: session_balance_count(option['items'], definitions, metric, option['count'])
            for index, _, _, option in option_variables}
        fixed_counts = [session_balance_count(day['exercises'], definitions, metric)
            for day in fixed_source_workouts]
        if None in option_counts.values() or None in fixed_counts:
            continue
        counts = [({index: option_counts[index]
            for index, option_day, _, option in option_variables if option_day == day}, 0)
            for day in range(len(sessions))]
        counts.extend(({}, count) for count in fixed_counts)
        if len(counts) > 1:
            spread = variable(upper=max(intercept + sum(values.values()) for values, intercept in counts),
                domain_identity={'kind': metric + '_deviation'})
            for first, (left, left_fixed) in enumerate(counts):
                for second, (right, right_fixed) in enumerate(counts):
                    if first == second:
                        continue
                    coefficients = {key: left.get(key, 0) - right.get(key, 0) for key in left.keys() | right.keys()}
                    constraint((metric, first, second), -math.inf, 0,
                        {**coefficients, spread: -1}, left_fixed - right_fixed)
            session_balance_costs[metric] = {spread: 1}
    # Distribution is concentration of effective muscle work across training
    # occasions, so splitting one session's dose across recipe variants must not
    # change its score. Fixed existing workouts contribute to both the weekly
    # average and its deviation cost when solving only the remaining sessions.
    distribution_costs = {}
    distribution_worst_costs = {}
    total_training_occurrences = frequency
    if total_training_occurrences:
        base_weekly_volume = (base_report or {}).get('weeklyVolume', {})
        fixed_workouts = (base_report or {}).get('workouts', [])
        absolute_muscles = set(targets.get('weeklyEffectiveSets', {})) | set(targets.get('perSessionEffectiveSets', {}))
        relative_muscles = (set(muscle_distribution_scope(requirements))
            if {'relative_distribution', 'relative_distribution_worst'} & (
                set(requirements.get('objectiveOrder') or []) | {goal['metric']
                    for tier in requirements.get('objectiveTiers', []) for goal in tier}) else set())
        for muscle in sorted(absolute_muscles | relative_muscles):
            weekly_intercept = base_weekly_volume.get(muscle, {}).get('effective', 0)
            # Scale by twice the weekly occurrence count. Effective-set credits
            # are integral or half-integral, so all solver coefficients remain
            # integral even though deviation variables use the integer domain.
            weekly_coefficients = {index: (sessions[day_index]['timesCompletedInAWeek']
                * option['volume'].get(muscle, {}).get('effective', 0))
                for index, day_index, _, option in option_variables}
            for day_index, day in enumerate(sessions):
                coefficients = {index: -2 * value for index, value in weekly_coefficients.items()}
                for index, option_day, _, option in option_variables:
                    if option_day == day_index:
                        coefficients[index] += 2 * total_training_occurrences * option['volume'].get(
                            muscle, {}).get('effective', 0)
                intercept = -2 * weekly_intercept
                upper = sum(abs(value) for value in coefficients.values()) + abs(intercept)
                deviation = variable(upper=upper, domain_identity={'kind': 'distribution_deviation',
                    'muscle': muscle, 'workoutIndex': day_index, 'fixed': False})
                if muscle in absolute_muscles:
                    distribution_costs[deviation] = day['timesCompletedInAWeek']
                for sign in (-1, 1):
                    constraint(('distribution_deviation', muscle, day_index, sign), -math.inf, 0,
                        {**{index: sign * value for index, value in coefficients.items()}, deviation: -1},
                        sign * intercept)
            for workout_index, workout in enumerate(fixed_workouts):
                session_volume = workout.get('volume', {}).get(muscle, {}).get('effective', 0)
                coefficients = {index: -2 * value for index, value in weekly_coefficients.items()}
                intercept = 2 * (total_training_occurrences * session_volume - weekly_intercept)
                upper = sum(abs(value) for value in coefficients.values()) + abs(intercept)
                deviation = variable(upper=upper, domain_identity={'kind': 'distribution_deviation',
                    'muscle': muscle, 'workoutIndex': workout_index, 'fixed': True})
                if muscle in absolute_muscles:
                    distribution_costs[deviation] = workout.get('timesCompletedInAWeek', 1)
                for sign in (-1, 1):
                    constraint(('distribution_deviation', muscle, 'fixed', workout_index, sign), -math.inf, 0,
                        {**{index: sign * value for index, value in coefficients.items()}, deviation: -1},
                        sign * intercept)
        if distribution_costs:
            worst = variable(upper=max(variables[index]['upper'] for index in distribution_costs),
                domain_identity={'kind': 'distribution_peak'})
            distribution_worst_costs[worst] = 1
            for deviation in distribution_costs:
                constraint(('distribution_peak', deviation), -math.inf, 0,
                    {deviation: 1, worst: -1})
    development_roles = sorted(rule['key'] for rule in requirements.get('requiredCoverage', [])
        if rule.get('intent') == 'development')
    development_emphasis_costs = {}
    development_exposure_costs = {}
    development_exposure_upper = None
    if development_roles:
        fixed_coverage = (base_report or {}).get('weeklyCoverageSets', {})
        maximum_by_role = {}
        for role in development_roles:
            maximum_by_role[role] = fixed_coverage.get(role, 0) + sum(
                max((block['optionValues'][index]['count']
                     * block['optionValues'][index]['coverage'].get(role, 0)
                     * sessions[day_index]['timesCompletedInAWeek']
                     for index in block['options']), default=0)
                for day_index, blocks in enumerate(day_blocks) for block in blocks)
        development_exposure_upper = min(maximum_by_role.values(), default=0)
        deficit = variable(upper=development_exposure_upper, lower=0,
            domain_identity={'kind': 'development_exposure_deficit', 'roleKeys': development_roles})
        development_emphasis_costs[deficit] = 1
        for role in development_roles:
            coefficients = {index: option['coverage'].get(role, 0)
                * sessions[day_index]['timesCompletedInAWeek']
                for index, day_index, _, option in option_variables
                if option['coverage'].get(role, 0)}
            constraint(('development_emphasis', role), development_exposure_upper, math.inf,
                {**coefficients, deficit: 1}, fixed_coverage.get(role, 0))
        for index, day_index, _, option in option_variables:
            combined_exposure = sum(option['coverage'].get(role, 0) for role in development_roles)
            if combined_exposure:
                development_exposure_costs[index] = (
                    -combined_exposure * sessions[day_index]['timesCompletedInAWeek'])
    demand_distribution_costs = {}
    fixed_demand_exposure = {key: [sum(item.get('numWorkSets', 0)
            for item in day.get('exercises', [])
            if item.get('definition_id') in refs)
        for day in fixed_source_workouts]
        for key, refs in demand_present_refs.items()}
    for key, refs in demand_present_refs.items():
        option_day_by_index = {index: day_index for index, day_index, _, _ in option_variables}
        option_exposures = {index: option['count'] * sum(
            item['definition_id'] in refs for item in option['items'])
            for index, _, _, option in option_variables
            if any(item['definition_id'] in refs for item in option['items'])}
        if not option_exposures:
            continue
        fixed_peak = max(fixed_demand_exposure[key], default=0)
        peak_upper = fixed_peak + sum(option_exposures.values())
        peak = variable(upper=peak_upper, lower=fixed_peak,
            domain_identity={'kind': 'demand_distribution_peak', 'group': key})
        demand_distribution_costs[peak] = 1
        for day_index in range(len(sessions)):
            coefficients = {index: exposure for index, exposure in option_exposures.items()
                if option_day_by_index[index] == day_index}
            if coefficients:
                constraint(('demand_distribution_peak', key, day_index), -math.inf, 0,
                    {**coefficients, peak: -1})
    balance_rules = [rule for rule in requirements.get('executionRules', []) if rule['kind'] == 'coverageBalance']
    balance_costs = {}
    for rule_index, rule in enumerate(balance_rules):
        for day_index in ([None] if rule['scope'] == 'weekly' else range(len(sessions))):
            coefficients = {i: (option['coverage'].get(rule['first'], 0) - option['coverage'].get(rule['second'], 0))
                * (sessions[d]['timesCompletedInAWeek'] if day_index is None else 1)
                for i, d, _, option in option_variables if day_index is None or d == day_index}
            intercept = ((base_report.get('weeklyCoverageSets', {}).get(rule['first'], 0)
                          - base_report.get('weeklyCoverageSets', {}).get(rule['second'], 0))
                         if base_report and day_index is None else 0)
            maximum = sum(abs(v) for v in coefficients.values()) + abs(intercept)
            deviation = variable(upper=maximum, domain_identity={'kind': 'coverage_balance_deviation',
                'ruleIndex': rule_index, 'scope': rule['scope'], 'workoutIndex': day_index,
                'first': rule['first'], 'second': rule['second']})
            balance_costs[deviation] = 1
            for sign in ((-1,) if rule.get('relationship') == 'first_not_less_than_second' else (-1, 1)):
                constraint(('coverage_balance', rule_index, day_index, sign), -math.inf, 0,
                           {**{i: sign * value for i, value in coefficients.items()}, deviation: -1}, sign * intercept)
    from .repair_contract import redistribution_recipe_signature, normalized_target_signature
    redistribution_peak_costs = {}
    for group_index, group in enumerate(redistribution_constraints or []):
        signature = group.get('recipeSignature')
        weekly_work_sets = group.get('weeklyWorkSets')
        if not isinstance(signature, str) or type(weekly_work_sets) is not int or weekly_work_sets < 1:
            return {**proof, 'feasible': False, 'status': 'invalid_options',
                'instruction': 'A typed redistribution constraint is malformed; preserve the candidate and report the constraint error.'}
        target_workouts = group.get('targetWorkoutIndexes')
        if (not isinstance(target_workouts, list)
                or any(type(index) is not int or index < 0 or index >= len(sessions)
                       for index in target_workouts)
                or len(set(target_workouts)) < 2):
            return {**proof, 'feasible': False, 'status': 'invalid_options',
                'instruction': 'A typed redistribution constraint has fewer than two distinct target sessions; preserve the repair evidence and revise the structural proposal.'}
        matching_options = [(index, day_index, option) for index, day_index, _, option in option_variables
            if len(option['items']) == 1
            and redistribution_recipe_signature(option['items'][0]) == signature]
        coefficients = {index: option['count'] * sessions[day_index]['timesCompletedInAWeek']
            for index, day_index, option in matching_options if day_index in target_workouts}
        if not coefficients:
            return {**proof, 'feasible': False, 'status': 'invalid_options',
                'instruction': 'A redistributed source recipe has no executable solver options; preserve the repair evidence and revise the structure.'}
        # The outcome contract covers the complete matching recipe family. A
        # target-only exact total is insufficient: a matching source occurrence
        # outside the explicit targets could otherwise survive unnoticed.
        outside_target_coefficients = {index: 1 for index, day_index, _ in matching_options
            if day_index not in target_workouts}
        if outside_target_coefficients:
            constraint(('redistribute_outside_targets', group_index), -math.inf, 0,
                outside_target_coefficients)
        constraint(('redistribute_work', group_index), weekly_work_sets, weekly_work_sets, coefficients)
        peak = variable(upper=weekly_work_sets, lower=1,
            domain_identity={'kind': 'redistribution_peak', 'groupIndex': group_index,
                'recipeSignature': signature, 'targetWorkoutIndexes': target_workouts})
        redistribution_peak_costs[peak] = 1
        for workout_index in target_workouts:
            session_coefficients = {index: option['count'] * len(option['items'])
                * sessions[day_index]['timesCompletedInAWeek']
                for index, day_index, recipe_index, option in option_variables
                if day_index == workout_index
                and len(option['items']) == 1
                and redistribution_recipe_signature(option['items'][0]) == signature}
            if session_coefficients:
                session_coefficients[peak] = -1
                constraint(('redistribute_peak', group_index, workout_index), -math.inf, 0,
                    session_coefficients)
        exact_targets = group.get('exactSetTargets')
        if exact_targets is not None:
            expected = Counter(normalized_target_signature(value) for value in exact_targets)
            for target_index, (target_value, target_count) in enumerate(sorted(expected.items())):
                target_coefficients = {}
                for index, day_index, recipe_index, option in option_variables:
                    if (day_index not in target_workouts or len(option['items']) != 1
                            or redistribution_recipe_signature(option['items'][0]) != signature):
                        continue
                    count = sum(
                        Counter(normalized_target_signature(value)
                            for value in (item.get('targetSetPrescriptions')
                                or [None] * item['numWorkSets']))[target_value]
                        for item in option['items'])
                    if count:
                        target_coefficients[index] = count
                constraint(('redistribute_target', group_index, target_index), target_count, target_count,
                    target_coefficients)
    required_roles = sorted({rule['key'] for rule in requirements.get('requiredCoverage', [])})
    role_intents = {rule['key']: rule.get('intent') for rule in requirements.get('requiredCoverage', [])}
    fixed_frequencies = [workout.get('timesCompletedInAWeek', 1) for workout in fixed_source_workouts]
    role_profiles, role_profile_index = [], {}
    for role in _role_concentration_keys(requirements):
        exposure_by_option = {index: option['coverage'].get(role, 0)
            for index, _, _, option in option_variables if option['coverage'].get(role, 0)}
        fixed_exposures = [sum(item.get('numWorkSets', 0) for item in workout.get('exercises', [])
            if role in item.get('satisfiesCoverage', [])) for workout in fixed_source_workouts]
        if not exposure_by_option and not any(fixed_exposures):
            continue
        qualified_definition_ids = tuple(sorted({item.get('definition_id')
            for _, _, _, option in option_variables for item in option['items']
            if role in item.get('satisfiesCoverage', [])} | {item.get('definition_id')
                for workout in fixed_source_workouts for item in workout.get('exercises', [])
                if role in item.get('satisfiesCoverage', [])}))
        signature = (qualified_definition_ids,
                     tuple(fixed_exposures), tuple(fixed_frequencies))
        if signature in role_profile_index:
            role_profiles[role_profile_index[signature]]['labels'].append(role)
            continue
        role_profile_index[signature] = len(role_profiles)
        role_profiles.append({'key': role, 'labels': [role], 'exposureByOption': exposure_by_option,
            'fixedExposures': fixed_exposures, 'fixedFrequencies': fixed_frequencies})
    role_concentration_costs = {}
    role_concentration_tiebreak_costs = {}
    role_profile_peaks = []
    role_peak = _add_peak_surplus_objective(variable, constraint, option_variables, sessions,
        role_profiles, 'role_concentration_peak')
    if role_peak is not None:
        role_concentration_costs[role_peak] = 1
        for profile_index, profile in enumerate(role_profiles):
            profile_peak = _add_peak_surplus_objective(variable, constraint, option_variables,
                sessions, [profile], 'role_concentration_profile_peak',
                profile_index_offset=profile_index)
            role_profile_peaks.append(profile_peak)
            if profile_peak is not None:
                role_concentration_tiebreak_costs[profile_peak] = 1
    unknown_relative_distribution_muscles = set(unknown_relative_exposure) | unknown_exposure_muscles(
        base_report or {}, requirements)
    relative_distribution_evidence_status = (
        'unavailable_evidence' if unknown_relative_distribution_muscles else 'available')
    relative_exposure_costs_by_metric = _add_relative_exposure_objectives(
        variable, constraint, variables, option_variables, sessions, day_blocks, base_report, fixed_source_workouts,
        role_profiles, role_profile_peaks, requirements, unknown_relative_distribution_muscles)

    exercise_distribution_requested = 'exercise_distribution' in (requirements.get('objectiveOrder') or [])
    executable_references = {item['definition_id'] for _, _, _, option in option_variables
        for item in option['items']} | {item['definition_id'] for workout in fixed_source_workouts
        for item in workout.get('exercises', [])}
    all_family_evidence = reviewed_exercise_family_evidence(equipment)
    id_to_reference = {definition['id']: reference for reference, definition in definitions.items()}
    family_evidence = {'familyByReference': {}, 'sourcesByReference': {}, 'unclassifiedReferences': []}
    for reference in sorted(executable_references):
        canonical = reference if reference in definitions else id_to_reference.get(reference)
        if canonical in all_family_evidence['familyByReference']:
            family_evidence['familyByReference'][reference] = all_family_evidence['familyByReference'][canonical]
            family_evidence['sourcesByReference'][reference] = all_family_evidence['sourcesByReference'][canonical]
        else:
            family_evidence['unclassifiedReferences'].append(reference)
    execution_reference_by_reference = {reference: (reference if reference in definitions
        else id_to_reference.get(reference)) for reference in executable_references}
    execution_library_references = sorted({reference for reference in execution_reference_by_reference.values()
        if reference in definitions})
    all_execution_evidence = reviewed_execution_properties(equipment, execution_library_references)
    execution_properties_by_canonical = all_execution_evidence.get('propertiesByReference') or {}
    execution_by_reference = {reference: execution_properties_by_canonical[canonical]
        for reference, canonical in execution_reference_by_reference.items()
        if canonical in execution_properties_by_canonical}
    execution_unclassified = sorted(reference for reference, canonical in execution_reference_by_reference.items()
        if canonical not in execution_properties_by_canonical)
    execution_complementarity_costs, execution_complementarity_inventory = {}, {
        'verifiedComplementaryPairs': [], 'documentedOverlapPairs': [], 'unresolvedPairs': []}
    if {'execution_complementarity', 'movement_overlap'} & set(requirements.get('objectiveOrder') or []):
        execution_complementarity_costs, execution_complementarity_inventory = (
            _add_execution_complementarity_objective(variable, constraint, option_variables,
                sessions, execution_by_reference, family_evidence['familyByReference']))
    balance_target_muscles = set((requirements.get('auditTargets') or {}).get('weeklyEffectiveSets', {}))
    balance_target_muscles.update((requirements.get('auditTargets') or {}).get('perSessionEffectiveSets', {}))
    def balance_eligible(item):
        definition = definitions.get(item.get('definition_id')) or definitions_by_id.get(item.get('definition_id'))
        muscles = {muscle for muscle, tags in MUSCLES.items()
            if definition and tags & set(definition.get('muscleGroups', []))}
        return bool(set(item.get('satisfiesCoverage', [])) & set(required_roles)
            or muscles & balance_target_muscles)

    balance_pool_references = {item['definition_id'] for _, _, _, option in option_variables
        for item in option['items'] if balance_eligible(item)}
    fixed_balance_pool_references = {item.get('definition_id') for workout in fixed_source_workouts
        for item in workout.get('exercises', []) if balance_eligible(item)}
    balance_control_references = {reference for reference in balance_pool_references
        if execution_by_reference.get(reference, {}).get('balanceControl') is True}
    fixed_balance_control_references = {reference for reference in fixed_balance_pool_references
        if execution_by_reference.get(reference, {}).get('balanceControl') is True}
    balance_control_unknown_references = sorted(reference for reference in
        balance_pool_references | fixed_balance_pool_references
        if 'balanceControl' not in execution_by_reference.get(reference, {}))
    balance_control_costs = {}
    if ('balance_control' in (requirements.get('objectiveOrder') or [])
            and not fixed_balance_control_references):
        balance_control_costs = _add_balance_control_objective(variable, constraint,
            option_variables, sessions, balance_control_references, fixed_source_workouts)
    proof['executionSelection'] = {
        'complementarity': {'status': ('available' if execution_complementarity_costs else
            'candidate_menu_has_verified_pair' if execution_complementarity_inventory['verifiedComplementaryPairs'] else
            'unavailable_evidence' if execution_unclassified or execution_complementarity_inventory['unresolvedPairs']
                else 'no_applicable_options'),
            'evidenceScope': 'executable_candidate_menu_not_selected_plan',
            'propertyScope': 'documented_same_family_and_limb_form_overlap_proxy_only; unknown_pairs_are_neutral; zero_cost_does_not_establish_selection_adequacy; ROM_muscle_length_joint_angle_and_fatigue_remain_unverified',
            **copy.deepcopy(execution_complementarity_inventory)},
        'sourcesByReference': {reference: copy.deepcopy(all_execution_evidence['sourcesByReference'][canonical])
            for reference, canonical in execution_reference_by_reference.items()
            if canonical in all_execution_evidence['sourcesByReference']},
        'balanceControl': {'status': ('satisfied_by_fixed_selection' if fixed_balance_control_references else
            'available' if balance_control_references else
            'unavailable_evidence' if balance_control_unknown_references else 'no_reviewed_eligible_candidates'),
            'eligibleDefinitionReferences': sorted(balance_control_references | fixed_balance_control_references),
            'unclassifiedDefinitionReferences': balance_control_unknown_references},
    }
    family_bound_errors = validate_family_set_bounds(
        requirements, all_family_evidence.get('familyByReference') or {})
    if family_bound_errors:
        return {**proof, 'feasible': False, 'status': 'invalid_options',
            'errors': family_bound_errors,
            'instruction': 'Approved family set bounds are invalid or refer to unreviewed families. Resolve the evidence or bounds before solving.'}
    family_bounds = requirements.get('familySetBounds') or []
    if family_bounds:
        fixed_family_sets = weekly_family_set_counts(
            fixed_source_workouts, family_evidence['familyByReference'])
        for bound in family_bounds:
            family = bound['exerciseFamilyId']
            coefficients = {index: option['count'] * sessions[day]['timesCompletedInAWeek']
                    * sum(family_evidence['familyByReference'].get(item['definition_id']) == family
                        for item in option['items'])
                for index, day, _, option in option_variables
                if any(family_evidence['familyByReference'].get(item['definition_id']) == family
                    for item in option['items'])}
            minimum = bound.get('minimumWeeklySets', 0)
            maximum = bound.get('maximumWeeklySets', math.inf)
            constraint(('family_weekly_sets', family), minimum, maximum, coefficients,
                fixed_family_sets.get(family, 0))
    exercise_exposure_rule = next((rule for rule in requirements.get('executionRules', [])
        if rule.get('kind') == 'exerciseExposure'), None)
    if exercise_exposure_rule:
        definition_id_by_reference = {reference: definition['id']
            for reference, definition in definitions.items()}
        definition_id_by_reference.update({definition['id']: definition['id']
            for definition in definitions.values()})
        executable_definition_ids = {definition_id_by_reference.get(item['definition_id'], item['definition_id'])
            for _, _, _, option in option_variables for item in option['items']}
        executable_definition_ids.update(definition_id_by_reference.get(item['definition_id'], item['definition_id'])
            for workout in fixed_source_workouts for item in workout.get('exercises', []))
        for definition_id in sorted(executable_definition_ids):
            if 'maximumWeeklySets' in exercise_exposure_rule:
                fixed_sets = sum(item.get('numWorkSets', 0)
                    * workout.get('timesCompletedInAWeek', 1)
                    for workout in fixed_source_workouts for item in workout.get('exercises', [])
                    if definition_id_by_reference.get(item.get('definition_id'), item.get('definition_id')) == definition_id)
                coefficients = {index: option['count'] * sessions[day_index]['timesCompletedInAWeek']
                    * sum(definition_id_by_reference.get(item['definition_id'], item['definition_id']) == definition_id
                        for item in option['items'])
                    for index, day_index, _, option in option_variables
                    if any(definition_id_by_reference.get(item['definition_id'], item['definition_id']) == definition_id
                        for item in option['items'])}
                constraint(('exercise_exposure_weekly_sets', definition_id), -math.inf,
                    exercise_exposure_rule['maximumWeeklySets'], coefficients, fixed_sets)
            if 'maximumSessionsPerWeek' in exercise_exposure_rule:
                fixed_sessions = sum(workout.get('timesCompletedInAWeek', 1)
                    for workout in fixed_source_workouts
                    if any(definition_id_by_reference.get(item.get('definition_id'), item.get('definition_id')) == definition_id
                        for item in workout.get('exercises', [])))
                session_coefficients = {}
                for day_index, day in enumerate(sessions):
                    matching_options = [index for index, option_day, _, option in option_variables
                        if option_day == day_index and any(
                            definition_id_by_reference.get(item['definition_id'], item['definition_id']) == definition_id
                            for item in option['items'])]
                    if not matching_options:
                        continue
                    active = variable(domain_identity={'kind': 'exercise_session_active',
                        'exerciseDefinitionId': definition_id, 'workoutIndex': day_index})
                    constraint(('exercise_session_active_requires_selected', definition_id, day_index),
                        -math.inf, 0, {active: 1, **{index: -1 for index in matching_options}})
                    constraint(('exercise_session_active_required_by_selected', definition_id, day_index),
                        -math.inf, 0, {**{index: 1 for index in matching_options}, active: -len(matching_options)})
                    session_coefficients[active] = day['timesCompletedInAWeek']
                constraint(('exercise_exposure_sessions', definition_id), -math.inf,
                    exercise_exposure_rule['maximumSessionsPerWeek'], session_coefficients, fixed_sessions)
    if exercise_distribution_requested:
        exercise_distribution_costs, exercise_distribution_profiles, exercise_distribution_peaks = (
            _add_exercise_distribution_objective(variable, constraint, option_variables, sessions,
                fixed_source_workouts, required_roles, family_evidence['familyByReference'], role_intents,
                profiles=(_qualified_exercise_distribution_profiles(requirements, _comparison_context)
                    if _comparison_context is not None else None)))
    else:
        exercise_distribution_costs, exercise_distribution_profiles, exercise_distribution_peaks = {}, [], []

    demand_union = demand_union_exposure_input(demand_inputs)
    demand_union_profile, demand_colocation_costs = None, {}
    if demand_union:
        union_ids = set(demand_union['presentDefinitionIds'])
        union_refs = {reference for reference, definition in definitions.items()
            if definition['id'] in union_ids} | union_ids
        exposure_by_option = {index: option['count'] * sum(
            item.get('definition_id') in union_refs for item in option['items'])
            for index, _, _, option in option_variables
            if any(item.get('definition_id') in union_refs for item in option['items'])}
        fixed_exposures = [sum(item.get('numWorkSets', 0) for item in workout.get('exercises', [])
            if item.get('definition_id') in union_refs) for workout in fixed_source_workouts]
        if exposure_by_option:
            demand_union_profile = {'key': 'verified_demand_union', 'exposureByOption': exposure_by_option,
                'fixedExposures': fixed_exposures, 'fixedFrequencies': fixed_frequencies}
            demand_peak = _add_peak_session_exposure_objective(variable, constraint, option_variables,
                sessions, demand_union_profile, 'demand_colocation_peak')
            if demand_peak is not None:
                demand_colocation_costs[demand_peak] = 1
    # Repairing with no goal to rank plans by: keep the submitted set counts rather than return any feasible plan.
    preserved_doses = reviewed_dose_reference
    if (preserved_doses is None and preserve_candidate and not requirements.get('objectiveTiers')
            and not requirements.get('objectiveOrder')):
        preserved_doses = _reviewed_dose_reference_identity(sessions)
    preferences, preservation_offset = _add_reviewed_dose_preservation_objective(
        variable, constraint, option_variables, sessions, preserved_doses)
    choices = resolve_exercise_choices(requirements, equipment)
    canonical = lambda definition: (definition.get('libraryDefinitionId') or definition.get('exerciseDefinitionId')
        or definition.get('definition_id') or definition.get('id'))
    fixed_ids = {canonical(definitions[item['definition_id']])
        for day in fixed_source_workouts for item in day.get('exercises', [])}
    active_by_definition = {}

    def definition_presence(identifier):
        if identifier not in active_by_definition:
            matching = [index for index, _, _, option in option_variables
                if any(canonical(definitions[item['definition_id']]) == identifier for item in option['items'])]
            active = variable(lower=int(identifier in fixed_ids),
                domain_identity={'kind': 'qualified_definition_active', 'definitionId': identifier})
            active_by_definition[identifier] = active
            for index in matching:
                constraint(('qualified_definition_active', identifier, index), -math.inf, 0, {index: 1, active: -1})
            if identifier not in fixed_ids:
                constraint(('qualified_definition_used', identifier), -math.inf, 0,
                    {active: 1, **dict.fromkeys(matching, -1)})
        return active_by_definition[identifier]

    for identifier in sorted(choices['required']):
        constraint(('required_exercise', identifier), 1, 1, {definition_presence(identifier): 1})
    for identifier in sorted(semantic_ids or []):
        matching = {index: 1 for index, _, _, option in option_variables
            if any(canonical(definitions[item['definition_id']]) == identifier for item in option['items'])}
        constraint(('semantic_menu_member', identifier), 1, math.inf, matching)
    exercise_preference_costs = {}
    if 'exercise_preference' in (requirements.get('objectiveOrder') or []):
        for role, preferred in choices['preferred'].items():
            nonpreferred = {canonical(definitions[item['definition_id']])
                for day in [*sessions, *fixed_source_workouts] for item in day.get('exercises', [])
                if role in item.get('satisfiesCoverage', [])
                and canonical(definitions[item['definition_id']]) not in preferred}
            for identifier in sorted(nonpreferred):
                active = definition_presence(identifier)
                exercise_preference_costs[active] = exercise_preference_costs.get(active, 0) + 1
    exercise_count_costs = {}
    exercise_count_evidence = {}
    if 'exercise_count' in (requirements.get('objectiveOrder') or []) and (requirements.get('exerciseSelection') or {}).get('muscles'):
        from .programming_policy import qualified_exercise_ids_by_muscle, exercise_count_preference_facts
        preference = requirements['exerciseSelection']
        domain_references = selectable_references | {item['definition_id']
            for day in fixed_source_workouts for item in day.get('exercises', [])}
        domain_definitions = [definitions[reference] for reference in domain_references]
        qualified = qualified_exercise_ids_by_muscle(domain_definitions)
        exercise_count_evidence = exercise_count_preference_facts(domain_definitions, requirements)
        for identifier in set().union(*(qualified.get(muscle, set()) for muscle in preference['muscles'])):
            definition_presence(identifier)
        for muscle in preference['muscles']:
            if exercise_count_evidence[muscle]['count'] is None:
                continue
            counts = {active_by_definition[identifier]: 1 for identifier in qualified.get(muscle, set())}
            for side, bound in (('minimum', preference['preferredMinimum']), ('maximum', preference['preferredMaximum'])):
                deviation = variable(upper=max(bound, len(counts)),
                    domain_identity={'kind': 'exercise_count_deviation', 'muscle': muscle, 'side': side})
                sign = -1 if side == 'minimum' else 1
                constraint(('exercise_count', muscle, side), -math.inf, sign * bound,
                    {**{index: sign for index in counts}, deviation: -1})
                exercise_count_costs[deviation] = 1
    features = constraints
    from .planning_tools import library_fingerprint
    library_hash = library_fingerprint(equipment)
    history_fingerprint = getattr(training_history, 'fingerprint', None)
    overlap_costs = {}
    if 'movement_overlap' in (requirements.get('objectiveOrder') or []):
        for day_index, day in enumerate(sessions):
            options = [(index, option) for index, option_day, _, option in option_variables
                       if option_day == day_index]
            pairs = overlapping_movement_pairs([item for _, option in options for item in option['items']],
                family_evidence['familyByReference'], execution_by_reference)
            active_by_reference = {}
            for reference in sorted({reference for pair in pairs for reference in pair}):
                matching = [index for index, option in options
                            if any(item['definition_id'] == reference for item in option['items'])]
                active = variable(domain_identity={'kind': 'movement_overlap_active',
                    'workoutIndex': day_index, 'definitionRef': reference})
                active_by_reference[reference] = active
                for index in matching:
                    constraint(('movement_overlap_active', day_index, reference, index),
                        -math.inf, 0, {index: 1, active: -1})
                constraint(('movement_overlap_used', day_index, reference),
                    -math.inf, 0, {active: 1, **dict.fromkeys(matching, -1)})
            for first, second in pairs:
                pair = variable(domain_identity={'kind': 'movement_overlap_pair',
                    'workoutIndex': day_index, 'definitionRefs': [first, second]})
                overlap_costs[pair] = day['timesCompletedInAWeek']
                constraint(('movement_overlap_pair', day_index, first, second),
                    -1, math.inf, {pair: 1, active_by_reference[first]: -1, active_by_reference[second]: -1})
                for reference in (first, second):
                    constraint(('movement_overlap_pair_selected', day_index, first, second, reference),
                        -math.inf, 0, {pair: 1, active_by_reference[reference]: -1})
    setup_costs = dict(execution_costs.get('setup_economy', {}))
    if _selection_only and 'setup_economy' in (requirements.get('objectiveOrder') or []):
        for day_index, blocks in enumerate(day_blocks):
            frequency = sessions[day_index]['timesCompletedInAWeek']
            tasks = sorted(set().union(*(option['setupTaskKeys']
                for block in blocks for option in block['optionValues'].values())))
            for task_key in tasks:
                options = [index for block in blocks for index, option in block['optionValues'].items()
                    if task_key in option['setupTaskKeys']]
                active = variable(domain_identity={'kind': 'preparation_task',
                    'workoutIndex': day_index, 'taskKey': json.loads(task_key)})
                setup_costs[active] = frequency
                for index in options:
                    constraint(('preparation_task', day_index, task_key, index),
                        -math.inf, 0, {index: 1, active: -1})
                constraint(('preparation_task_used', day_index, task_key),
                    -math.inf, 0, {active: 1, **dict.fromkeys(options, -1)})
    feasibility_domain_fingerprint = _joint_model_domain_fingerprint(
        variables, features, library_hash=library_hash, history_fingerprint=history_fingerprint,
        evidence=evidence, restriction_policy=restriction_policy,
        allow_educated_load_guesses=allow_educated_load_guesses,
        preserve_source_selection=preserve_source_selection)
    proof.update(feasibilityDomainFingerprint=feasibility_domain_fingerprint)
    known_infeasible = (None if rejected else _known_infeasible_repair_domain(
        messages, feasibility_domain_fingerprint, library_hash, history_fingerprint))
    if known_infeasible:
        previous = known_infeasible['receipt']
        return {**proof, 'feasible': False, 'status': 'infeasible',
            'knownPriorInfeasibility': True,
            'knownInfeasibleDomainMatch': known_infeasible['match'],
            'recipeCount': sum(len(recipe['options']) for recipe in recipes),
            'optionCount': len(option_variables),
            'consideredConstraints': copy.deepcopy(previous.get('consideredConstraints', [])),
            'objectiveProgress': copy.deepcopy(previous.get('objectiveProgress', [])),
            **({'redistributionOptimization': copy.deepcopy(previous.get('redistributionOptimization'))}
                if redistribution_constraints else {}),
            'preserveSourceSelection': bool(preserve_source_selection),
            'selectionPolicyVersion': SELECTION_POLICY_VERSION,
            'instruction': ('This exact exercise-prescription feasibility domain was already proven infeasible for this saved alternative. '
                'Changing non-fixed numWorkSets seeds, labels or coaching text does not change the domain. Make a structural or '
                'prescription-domain change that alters the executable options, or use the explicit validated trade-off route; '
                'do not submit another count-only repair or claim the approved requirements are globally impossible.')}
    workload_costs = {index: option['count'] * len(option['items'])
        * sessions[day_index]['timesCompletedInAWeek']
        for index, day_index, _, option in option_variables}
    heavy_workload_costs = {index: option['count'] * sessions[day]['timesCompletedInAWeek']
        * session_balance_count(option['items'], definitions, 'session_heavy_exercise_balance')
        for index, day, _, option in option_variables
        if session_balance_count(option['items'], definitions, 'session_heavy_exercise_balance') is not None}
    heavy_categories_known = all(session_balance_count(option['items'], definitions,
        'session_heavy_exercise_balance') is not None for _, _, _, option in option_variables)
    if any(not row['anatomyComplete'] for row in execution_evidence):
        execution_costs = {name: coefficients for name, coefficients in execution_costs.items()
            if not name.startswith('ordering_')}
    objective_costs = {**execution_costs, **relative_exposure_costs_by_metric, 'execution_order': {},
                       'execution_blocks': {index: sessions[day]['timesCompletedInAWeek']
                           for index, day, _, _ in option_variables},
                       'exercise_count': exercise_count_costs,
                       'exercise_preference': exercise_preference_costs,
                       'demand_distribution': demand_distribution_costs, **session_balance_costs,
                       'movement_overlap': overlap_costs,
                       'superset_lower_body_overlap': {index: sessions[day_index]['timesCompletedInAWeek']
                           * superset_lower_body_pair_sets([definitions[item['definition_id']]
                               for item in option['items']], [option['count']] * len(option['items']))
                           for index, day_index, _, option in option_variables},
                       'source_balance': balance_costs, 'distribution': distribution_costs,
                       'exercise_distribution': exercise_distribution_costs,
                       'execution_complementarity': execution_complementarity_costs,
                       'balance_control': balance_control_costs,
                       'development_emphasis': development_emphasis_costs,
                       'development_exposure': development_exposure_costs,
                       'role_concentration': role_concentration_costs,
                       'role_concentration_tiebreak': role_concentration_tiebreak_costs,
                       'setup_economy': setup_costs,
                       'workload_economy': workload_costs, 'heavy_workload_economy': heavy_workload_costs, 'volume_target': volume_target_costs, 'preservation': preferences,
                       'distribution_worst': distribution_worst_costs}
    approved_order = requirements.get('objectiveOrder')
    objective_order = (list(approved_order) if approved_order is not None else
        ['preservation'] if reviewed_dose_reference is not None else [])
    objective_available = {name: bool(values) for name, values in objective_costs.items()}
    objective_available.update({
        'heavy_workload_economy': heavy_categories_known and 'heavy_workload_economy' in objective_order,
        **{name: (name in objective_order or name in tier_metrics) and (name == 'relative_role_concentration'
            or relative_distribution_evidence_status == 'available')
            for name in relative_exposure_costs_by_metric},
        'setup_economy': (setup_resources_complete and 'setup_economy' in (requirements.get('objectiveOrder') or [])),
        'setup_economy_transitions': (setup_resources_complete and not _selection_only
            and 'setup_economy' in (requirements.get('objectiveOrder') or [])),
        'setup_economy_resource_switches': (not _selection_only
            and 'setup_economy' in (requirements.get('objectiveOrder') or [])
            and all(row['primaryInventoryComplete'] for row in execution_evidence)),
        'execution_order': ('execution_order' in (requirements.get('objectiveOrder') or [])
            and all(row['anatomyComplete'] for row in execution_evidence)),
        # This counts documented overlap only; unresolved pairs remain explicit in executionSelection.
        'movement_overlap': 'movement_overlap' in objective_order,
        'development_emphasis': bool(development_emphasis_costs),
        'development_exposure': bool(development_exposure_costs),
        'demand_colocation': bool(demand_colocation_costs),
        'role_concentration': bool(role_concentration_costs),
        'role_concentration_tiebreak': bool(role_concentration_tiebreak_costs),
        'exercise_distribution': bool(exercise_distribution_costs),
        'execution_complementarity': 'execution_complementarity' in objective_order,
        'balance_control': bool(balance_control_costs),
        'distribution_worst': bool(distribution_worst_costs),
    })
    if objective_available['execution_order']:
        from .programming_policy import execution_interference_metric_names
        objective_available.update({'ordering_' + name: True
            for name in execution_interference_metric_names(requirements)})
    development_family_costs = {peak: 1 for profile, peak in exercise_distribution_peaks
        if profile.get('intent') == 'development'}
    workload_precedes_family = ('workload_economy' in objective_order
        and 'exercise_distribution' in objective_order
        and objective_order.index('workload_economy') < objective_order.index('exercise_distribution'))
    goal_coefficients = {name: coefficients for name, coefficients in objective_costs.items()
        if objective_available.get(name)}
    goal_offsets = {}
    for rule in requirements.get('requiredCoverage', []):
        metric = 'coverage:' + rule['key']
        goal_coefficients[metric] = {index: -option['coverage'].get(rule['key'], 0)
            * sessions[day]['timesCompletedInAWeek'] for index, day, _, option in option_variables}
        goal_offsets[metric] = -(base_report or {}).get('weeklyCoverageSets', {}).get(rule['key'], 0)
    for muscle, bounds in targets.get('weeklyEffectiveSets', {}).items():
        if 'preferredMinimum' in bounds and muscle not in unknown_volume_preferences:
            goal_coefficients['weekly_effective_sets:' + muscle] = {
                index: -option['volume'][muscle]['effective'] * sessions[day]['timesCompletedInAWeek']
                for index, day, _, option in option_variables}
            goal_offsets['weekly_effective_sets:' + muscle] = -(base_report or {}).get(
                'weeklyVolume', {}).get(muscle, {}).get('effective', 0)
            goal_coefficients['weekly_volume:' + muscle] = {index: 1 for index, item in enumerate(variables)
                if (item.get('domainIdentity') or {}).get('kind') == 'volume_target_deviation'
                and item['domainIdentity'].get('scope') == 'weekly'
                and item['domainIdentity'].get('muscle') == muscle}
    if unknown_volume_preferences:
        goal_coefficients.pop('volume_target', None)
    try:
        tier_goals = _goal_programming_objectives(variable, constraint, variables,
            requirements, goal_coefficients, goal_offsets)
    except ValueError as error:
        return {**proof, 'feasible': False, 'status': 'goal_evidence_unavailable',
            'instruction': str(error), 'userQuestion': {'question': str(error), 'options': []}}
    objective_costs.update(dict(tier_goals))
    objective_available.update({name: True for name, _ in tier_goals})
    ordered_names = _ordered_joint_objective_names(requirements, objective_available)
    ordered_goals = []
    for name in ordered_names:
        if name == 'exercise_distribution' and development_family_costs:
            ordered_goals.append(('exercise_distribution_development', development_family_costs))
        ordered_goals.append((name, objective_costs.get(name, {})))
    goals = ([('redistribution_spread', redistribution_peak_costs)] if redistribution_peak_costs else []) + ordered_goals
    preservation_is_approved = approved_order is None or 'preservation' in objective_order
    role_concentration_planned = any(name == 'role_concentration' for name, _ in goals)
    if preferences and approved_order is not None and not preservation_is_approved:
        if role_concentration_planned:
            role_position = next(index for index, (name, _) in enumerate(goals)
                if name == 'role_concentration')
            goals.insert(role_position, ('dose_selection', preferences))
        else:
            goals.append(('neutral_preservation', preferences))
    elif preferences and reviewed_dose_reference is None and not goals:
        goals.append(('neutral_preservation', preferences))
    if _selection_only:
        goals = list(itertools.takewhile(lambda goal: not _split_execution_goal(goal[0]),
            (goal for goal in goals if goal[0] != 'neutral_preservation')))
    # Grouped metrics still need tight derived values, without adding solve stages.
    canonical_goals = goals + [(goal['metric'], goal_coefficients[goal['metric']])
        for tier in requirements.get('objectiveTiers', []) for goal in tier]
    if any(relative_exposure_costs_by_metric.values()):
        # Tighten the underlying absolute deviations before reconstructing their
        # rounded shares. This changes only slack, never selected training dose.
        canonical_goals.append(('relative_exposure_evidence', {
            index: 1 for index, item in enumerate(variables)
            if (item.get('domainIdentity') or {}).get('kind') in (
                'distribution_deviation', 'role_concentration_profile_peak',
                'relative_share', 'relative_exposure_peak')}))
    for name, costs in goals:
        if _selection_prefix_bounds is not None and name in _selection_prefix_bounds:
            # Both producers carry complete metric values. Convert at the row
            # boundary using this model's exact offset, including fixed work.
            bound = _selection_prefix_bounds[name]
            bound = (bound if isinstance(bound, Fraction) else _rational(bound)) - _rational(goal_offsets.get(name, 0))
            lattice = math.lcm(bound.denominator, *(_rational(cost).denominator for cost in costs.values()))
            features.append((('selection_prefix_bound', name), -math.inf,
                int(bound * lattice), 0,
                {index: int(_rational(cost) * lattice) for index, cost in costs.items()}))
    chosen, stages, status = None, [], 'unproven'
    solver_diagnostics = []
    search_budget = {'limitSeconds': max(0, search_deadline - started),
        'scope': 'shared_search_including_model_preparation; final_audit_may_finish_after_deadline'}
    proof['searchBudget'] = search_budget

    def run_search(current, rows, *, diagnostics, incumbent=None, preserve_current=False,
                   stage_limit=_SOLVER_STAGE_SECONDS):
        remaining = max(0, search_deadline - time.monotonic())
        search_budget.update(remainingSeconds=remaining, exhausted=remaining <= 0)
        diagnostics['sharedBudgetRemainingSeconds'] = remaining
        if remaining <= 0:
            diagnostics.update(terminationStatus='NOT_RUN', returnReason='search_budget_exhausted',
                requestedBudgetSeconds=0, searchBudgetSeconds=0)
            return 'unproven', None
        return _cp_solve(current, rows, timeout_seconds=min(stage_limit, remaining),
            preserve_current=preserve_current, diagnostics=diagnostics,
            incumbent=incumbent, session=cp_session)

    def publish_progress(phase, objective):
        if progress is not None:
            progress({'status': 'optimizing', 'feasible': False, 'phase': phase,
                'activeObjective': objective, 'problemFingerprint': proof['problemFingerprint'],
                'jointModelFeasibleIncumbentAvailable': chosen is not None,
                'productionAuditPending': True, 'elapsedSeconds': time.monotonic() - started,
                'objectiveProgress': copy.deepcopy(stages),
                'solverDiagnostics': copy.deepcopy(solver_diagnostics)})

    def audit_hint(workouts):
        draft = {'name': 'Retained prescription hint', 'workouts': copy.deepcopy(fixed_source_workouts) + workouts}
        try:
            plan, report = _audit_raw(draft, equipment, requirements, restriction_policy,
                allow_educated_load_guesses, execution_definitions=execution_definitions)
            audit_execution_rules(draft, requirements, report, plan)
            audit_execution_details(draft, requirements, report)
            return not report['errors'] and (not validate_loads or not validate_loads(plan))
        except (ValueError, ValidationError):
            return False

    prescription_hint = partial_hint = None
    candidates = ([_prescription_seed] if _prescription_seed is not None else []) + (
        [reviewed_baseline_workouts] if reviewed_baseline_workouts is not None else [])
    for candidate in itertools.chain(candidates, _saved_prescription_seeds(messages), [sessions]):
        prescription_hint = _prescription_decision_hint(
            candidate, sessions, day_blocks, variables, requirements, audit_hint)
        if prescription_hint is not None:
            break
        if partial_hint is None and candidate is not sessions:
            partial_hint = _prescription_decision_hint(candidate, sessions, day_blocks, variables,
                requirements, audit_hint, allow_partial=True)
    hint_audited = prescription_hint is not None
    if prescription_hint is None:
        if partial_hint is None:
            prepared_seed = _prepared_selection_seed(messages, equipment, training_history, sessions, definitions)
            if prepared_seed is not None:
                partial_hint = _prescription_decision_hint(prepared_seed, sessions, day_blocks, variables,
                    requirements, audit_hint, allow_partial=True)
        prescription_hint = partial_hint
    proof['prescriptionWarmStart'] = {'status': 'native_audited_recipe_decision_hint'
        if hint_audited else ('partial_recipe_decision_hint' if prescription_hint else 'no_matching_native_audited_source'),
        'decisionCount': len(prescription_hint or {}), 'selectionFixed': _fixed_session_work is not None,
        'solverFeasibilityEstablished': False}

    development_budget = None
    if development_roles or variable_source_working_sets is not None:
        development_budget = {
            'status': 'applied' if variable_source_working_sets is not None else 'unbounded_by_user',
            'source': source_budget_source,
            'variableSourceWorkingSets': variable_source_working_sets,
            'fixedExistingWorkingSets': fixed_existing_working_sets,
            'sourceBudgetWeeklyWorkingSets': (variable_source_working_sets + fixed_existing_working_sets
                if variable_source_working_sets is not None else None),
            'variableMenuCapWorkingSets': variable_source_working_sets,
        }
    if variable_source_working_sets is not None:
        uncapped_features = features
        features = list(features)
        features.append((('development_source_budget', source_budget_source),
            -math.inf, variable_source_working_sets, 0, workload_costs))
        feasibility_variables = [{**variable, 'objectiveCost': 0} for variable in variables]
        diagnostic = {'goal': 'development_budget_feasibility'}
        publish_progress('stage_started', diagnostic['goal'])
        capped_status, capped_candidate = run_search(feasibility_variables, features,
            diagnostics=diagnostic, incumbent=prescription_hint)
        solver_diagnostics.append(diagnostic)
        stages.append({'goal': 'development_budget_feasibility', 'status': capped_status})
        publish_progress('stage_completed', diagnostic['goal'])
        if capped_candidate is None:
            diagnostic = {'goal': 'uncapped_hard_feasibility_diagnostic'}
            publish_progress('stage_started', diagnostic['goal'])
            uncapped_status, uncapped_candidate = run_search(feasibility_variables, uncapped_features,
                diagnostics=diagnostic, incumbent=prescription_hint)
            solver_diagnostics.append(diagnostic)
            stages.append({'goal': 'uncapped_hard_feasibility_diagnostic', 'status': uncapped_status,
                           'diagnosticOnly': True})
            publish_progress('stage_completed', diagnostic['goal'])
            if uncapped_candidate is not None:
                budget_status = ('source_budget_conflict_requires_review' if capped_status == 'infeasible'
                                 else 'source_budget_unproven_requires_review')
                instruction = ('The explicit weekly working-set limit has no verified feasible candidate. '
                    'An uncapped hard-feasible candidate is diagnostic only; obtain approval before changing the limit.')
            else:
                budget_status = 'infeasible' if uncapped_status == 'infeasible' else 'unproven'
                instruction = ('No combination in the supplied executable pool satisfies the hard model.'
                    if uncapped_status == 'infeasible' else
                    'The bounded solve did not establish hard feasibility or infeasibility.')
            development_budget['status'] = budget_status
            return {**proof, 'feasible': False, 'status': budget_status,
                'recipeCount': sum(len(recipe['options']) for recipe in recipes),
                'optionCount': len(option_variables), 'rejectedOptions': rejected[:20],
                'objectiveProgress': stages, 'solverDiagnostics': solver_diagnostics,
                'priorityExecution': _priority_execution(approved_order, objective_costs, stages,
                    [name for name, _ in goals], balance_rules,
                    demand_inputs.get('status', 'unavailable'), development_roles, development_budget,
                    proof.get('executionSelection'), volume_target_evidence_status,
                    relative_distribution_evidence_status),
                'sourceBudgetDiagnostic': {'cappedStatus': capped_status,
                    'uncappedHardFeasibilityStatus': uncapped_status, 'diagnosticOnly': True},
                'instruction': instruction}
        chosen = capped_candidate
    order_policy = {'policy': JOINT_POLICY_DESCRIPTOR['candidateOrdering'],
                    'mode': ('cp_sat_selection_with_canonical_audited_execution' if _selection_only else
                        'cp_sat_optional_block_circuit_joint_selection_and_sequence'), 'reviewRequired': False}
    if not goals:
        current = [{**variable, 'objectiveCost': 0} for variable in variables]
        diagnostic = {'goal': 'feasibility'}
        stage_status, chosen = run_search(current, features, diagnostics=diagnostic,
            incumbent=prescription_hint)
        solver_diagnostics.append(diagnostic)
        if chosen is None:
            status = stage_status
        else:
            status = 'optimal' if stage_status == 'optimal' else 'feasible'
    doses_locked = _fixed_weekly_work is not None
    arrangement_stages = settled_dose_goal_stages(requirements)
    arrangement_membership = None
    selected_work_locked = _fixed_session_work is not None
    selected_work = copy.deepcopy(_fixed_session_work)
    selection_before_sequence = selection_precedes_execution(requirements)
    dose_locking_processed = False
    development_role_set = {rule['key'] for rule in requirements.get('requiredCoverage', [])
        if rule.get('intent') == 'development'}
    inclusion_roles = sorted(set(required_roles) - development_role_set)
    exercise_distribution_dose_locking = {
        'scope': 'not_applied', 'roleWeeklyWorkingSets': {}, 'unlockedInclusionRoles': inclusion_roles}
    for position, (name, costs) in enumerate(goals):
        if _selection_prefix_stages is not None and name in _selection_prefix_stages:
            stages.append({**copy.deepcopy(_selection_prefix_stages[name]),
                'scope': 'full_recipe_menu_selection_prefix_before_fixed_work_execution'})
            continue
        if time.monotonic() >= search_deadline:
            solver_diagnostics.append({'goal': name, 'terminationStatus': 'NOT_RUN',
                'returnReason': 'search_budget_exhausted', 'sharedBudgetRemainingSeconds': 0})
            break
        publish_progress('stage_started', name)
        if chosen is not None and name in arrangement_stages and arrangement_membership is None:
            arrangement_membership = _lock_selected_weekly_membership(
                features, chosen, option_variables, definitions)
        if (chosen is not None and not selected_work_locked and name.startswith('ordering_')
                and any(goal in ('volume_target', 'workload_economy', 'source_balance',
                    'role_concentration', 'distribution', 'exercise_count') for goal, _ in goals[:position])):
            selected_work = _lock_selected_session_work(features, chosen,
                option_variables, sessions, definitions)
            selected_work_locked = True
        source_balance_doses = (_lock_source_balance_doses(features, chosen, option_variables,
            sessions, requirements, base_report) if name == 'source_balance' and chosen is not None else [])
        if (chosen is not None and not dose_locking_processed
                and workload_precedes_family
                and name in ('exercise_distribution_development', 'exercise_distribution')):
            dose_locking_processed = True
            locked_roles = sorted(development_role_set)
            locked_doses = (_lock_weekly_role_doses(features, chosen,
                _weekly_role_dose_coefficients(option_variables, sessions, locked_roles), locked_roles)
                if locked_roles else {})
            fixed_coverage = (base_report or {}).get('weeklyCoverageSets', {})
            exercise_distribution_dose_locking = {
                'scope': ('development_role_weekly_totals_after_workload_economy'
                    if locked_roles else 'no_development_roles_to_lock'),
                'applied': bool(locked_roles),
                'roleWeeklyWorkingSets': {role: fixed_coverage.get(role, 0) + locked_doses.get(role, 0)
                    for role in locked_roles},
                'unlockedInclusionRoles': inclusion_roles,
            }
        settled_dose_session_balance = (name in SESSION_BALANCE_METRICS
            and any(goal == 'workload_economy' for goal, _ in goals[:position]))
        if chosen is not None and not doses_locked and (
                name in arrangement_objectives or settled_dose_session_balance or name in arrangement_stages):
            _lock_weekly_training_doses(features, chosen, option_variables, sessions, conserved_coverage_roles(requirements),
                set(targets.get('weeklyEffectiveSets', {})) | set(targets.get('perSessionEffectiveSets', {})))
            doses_locked = True
        if chosen is not None and not doses_locked and not selection_before_sequence and (name in ('role_concentration',
                'movement_overlap', 'execution_complementarity', 'balance_control')
                or name in ('distribution_worst', 'distribution')
                and 'workload_economy' in [goal for goal, _ in goals[:position]]):
            _lock_weekly_training_doses(features, chosen, option_variables, sessions, conserved_coverage_roles(requirements),
                set(targets.get('weeklyEffectiveSets', {})) | set(targets.get('perSessionEffectiveSets', {})))
            doses_locked = True
        current = [{**variable, 'objectiveCost': costs.get(index, 0)} for index, variable in enumerate(variables)]
        preservation_stage = name in ('preservation', 'neutral_preservation', 'dose_selection')
        score_offset = preservation_offset if preservation_stage else 0
        score_bound = _objective_variable_bound(variables, costs, score_offset, exact=True)
        incumbent_score = (_exact_objective_value(chosen, costs, score_offset)
            if chosen is not None else None)
        incumbent_proves_bound = (incumbent_score is not None and score_bound is not None
            and incumbent_score == score_bound)
        if incumbent_proves_bound:
            stage_status = ('optimal_zero_lower_bound' if score_bound == 0 else 'optimal')
            candidate = chosen
        else:
            diagnostic = {'goal': name}
            stage_limit = (min(_SOLVER_STAGE_SECONDS, max(0, search_deadline - time.monotonic()) / 3)
                if name.startswith('goal_tier_') and name.endswith('_worst')
                else _SOLVER_STAGE_SECONDS if name.startswith('goal_tier_') or chosen is None
                else _SOLVER_REFINEMENT_SECONDS)
            if chosen is not None:
                pending_searches = _pending_search_blocks(goals, position, _selection_prefix_stages)
                stage_limit = min(stage_limit,
                    max(0, search_deadline - time.monotonic()) / max(1, pending_searches))
            stage_status, candidate = run_search(current, features,
                stage_limit=stage_limit,
                preserve_current=preservation_stage, diagnostics=diagnostic,
                incumbent=chosen if chosen is not None else prescription_hint)
            solver_diagnostics.append(diagnostic)
        prior_bounds_proven = all(stage['status'] in ('optimal', 'optimal_zero_lower_bound')
            for stage in stages if not stage.get('diagnosticOnly'))
        conditional_optimal = (stage_status in ('optimal', 'optimal_zero_lower_bound')
            and not prior_bounds_proven)
        stages.append({'goal': name, 'status': stage_status,
            'priorObjectiveBoundsProven': prior_bounds_proven,
            **({'status': 'feasible', 'conditionalOptimal': True,
                'conditionalSolverStatus': stage_status,
                'optimalityScope': 'attained_unproven_prior_objective_upper_bounds'}
                if conditional_optimal else {}),
            **({'selectedSessionWork': selected_work,
                'selectionFixed': selected_work_locked,
                'scope': 'sequence_and_compatible_grouping_for_selected_per_session_definition_counts'}
                if name.startswith('ordering_') else {}),
            **({'combinedRoleDoseConservation': source_balance_doses,
                'doseLockScope': ('connected_approved_balance_role_minimum_exposure; physical_workload_and_prior_objectives_remain_fixed'
                    if selection_before_sequence else
                    'connected_approved_balance_roles_only; individual_role_doses_remain_selectable')}
                if name == 'source_balance' else {}),
            **({'globalVariableBound': float(score_bound),
                'boundWitness': 'feasible_incumbent'} if incumbent_proves_bound else {}),
            **({'weeklyDosesLocked': doses_locked,
                'physicalWeeklyWorkloadFixed': selection_before_sequence
                    and any(goal == 'workload_economy' for goal, _ in goals[:position]),
                'doseLockScope': ('physical_weekly_workload_and_prior_objective_faces; muscle_and_role_totals_remain_selectable'
                    if selection_before_sequence else
                    'weekly_physical_sets_effective_muscle_and_qualified_role_totals; exercise_identities_remain_selectable')}
                if name in ('distribution', 'movement_overlap', 'execution_complementarity', 'balance_control') else {}),
            **({'weeklyDosesLocked': doses_locked,
                'doseLockScope': 'audited_weekly_muscle_and_qualified_role_totals; placement_and_exercise_identities_remain_selectable'}
                if name in arrangement_objectives or settled_dose_session_balance else {}),
            **({'weeklyDosesLocked': doses_locked,
                'selectedDefinitionIds': arrangement_membership,
                'sessionFrequencies': [day['timesCompletedInAWeek'] for day in sessions],
                'doseLockScope': 'weekly_physical_sets_targeted_muscle_and_required_role_doses_and_selected_exercise_membership; session_placement_remains_selectable'}
                if name in arrangement_stages else {})})
        if candidate is None:
            if chosen is None:
                status = stage_status
            publish_progress('stage_completed', name)
            break
        candidate = _canonicalize_objective_epigraphs(variables, features, candidate, canonical_goals,
            auxiliary_lattice=cp_session.auxiliary_lattice)
        chosen = candidate
        exact_score = _exact_objective_value(chosen, costs)
        score = float(exact_score)
        if preservation_stage:
            stages[-1]['value'] = score + preservation_offset
        elif name.startswith('relative_'):
            stages[-1].update(value=score, unit='normalized_exposure_share',
                resolution=1 / RELATIVE_SHARE_UNITS)
        elif name == 'role_concentration':
            total_frequency = sum(day.get('timesCompletedInAWeek', 1) for day in sessions) + sum(fixed_frequencies)
            peak_value = chosen[next(iter(costs))]
            stages[-1]['value'] = float(peak_value / total_frequency) if total_frequency else None
            stages[-1]['unit'] = 'sets_above_frequency_weighted_mean_per_training_occurrence'
            stages[-1]['solverObjectiveValue'] = score
        elif name == 'role_concentration_tiebreak':
            total_frequency = sum(day.get('timesCompletedInAWeek', 1) for day in sessions) + sum(fixed_frequencies)
            stages[-1]['value'] = score / total_frequency if total_frequency else None
            stages[-1]['unit'] = 'sum_of_deduplicated_role_profile_peak_surpluses_per_occurrence'
            stages[-1]['solverObjectiveValue'] = score
        elif name == 'superset_lower_body_overlap':
            stages[-1]['value'] = score
            stages[-1]['unit'] = 'weekly_paired_major_lower_body_sets'
            stages[-1]['interpretation'] = 'Raw repeated paired-set exposure, not predicted fatigue or personal tolerance.'
        elif name in ('movement_overlap', 'execution_complementarity'):
            stages[-1]['value'] = score
            stages[-1]['unit'] = 'documented_same_family_and_limb_form_overlap_pairs_per_week'
            stages[-1]['candidateMenuUnresolvedPairCount'] = len(execution_complementarity_inventory['unresolvedPairs'])
            stages[-1]['evidenceScope'] = 'selected_plan_pair_cost; unresolved_count_describes_candidate_menu'
        elif name == 'balance_control':
            stages[-1]['value'] = 1 - score
            stages[-1]['unit'] = 'verified_weekly_balance_control_presence'
        elif name == 'volume_target':
            stages[-1]['value'] = score
            stages[-1]['unit'] = 'effective_sets_outside_preferred_ranges'
        elif name == 'demand_colocation':
            stages[-1]['value'] = float(chosen[next(iter(costs))])
            stages[-1]['unit'] = 'unique_working_sets_per_training_occurrence'
        elif name == 'distribution_worst':
            stage_value = chosen[next(iter(costs))]
            stages[-1]['value'] = stage_value / (2 * total_training_occurrences)
            stages[-1]['unit'] = 'effective_sets_from_weekly_mean'
            stages[-1]['solverObjectiveValue'] = stage_value
        elif name == 'development_emphasis':
            fixed_coverage = (base_report or {}).get('weeklyCoverageSets', {})
            role_totals = {role: fixed_coverage.get(role, 0) + sum(
                option['coverage'].get(role, 0) * sessions[day_index]['timesCompletedInAWeek']
                * chosen[index]
                for index, day_index, _, option in option_variables)
                for role in development_roles}
            stages[-1]['value'] = min(role_totals.values(), default=0)
            stages[-1]['objectiveValue'] = score
            stages[-1]['roleWeeklyWorkingSets'] = role_totals
        elif name == 'development_exposure':
            fixed_coverage = (base_report or {}).get('weeklyCoverageSets', {})
            role_totals = {role: fixed_coverage.get(role, 0) + sum(
                option['coverage'].get(role, 0) * sessions[day_index]['timesCompletedInAWeek']
                * chosen[index]
                for index, day_index, _, option in option_variables)
                for role in development_roles}
            stages[-1]['value'] = sum(role_totals.values())
            stages[-1]['unit'] = 'sum_of_weekly_qualified_role_working_sets'
            stages[-1]['objectiveValue'] = score
            stages[-1]['roleWeeklyWorkingSets'] = role_totals
        else:
            stages[-1]['value'] = score
        # Dose selection precedes role placement but is deliberately not a final
        # preservation lock; its weekly quantities are locked by role polish.
        if name == 'dose_selection':
            stages[-1]['scope'] = 'weekly_dose_selection_before_role_placement'
            stages[-1]['finalScoreLocked'] = False
        else:
            features.append((('objective', name),
                exact_score if name == 'workload_economy' and selection_before_sequence else -math.inf,
                exact_score, 0, costs))
            stages[-1]['retainedObjectiveBound'] = {'value': score,
                'relation': ('equal' if name == 'workload_economy' and selection_before_sequence else 'at_most'),
                'provenOptimal': prior_bounds_proven and stage_status in ('optimal', 'optimal_zero_lower_bound')}
        # Choose the dose witness before arrangement freezes its totals. For a
        # complete week each count spread and shared-set count is at most W,
        # so radix W+1 preserves the exact approved order even on a one-unit tie.
        if (simple_menu and name == 'workload_economy' and not doses_locked
                and not selected_work_locked and not fixed_source_workouts and not preferences
                and not redistribution_constraints and not preserve_source_selection
                and [goal for goal, _ in goals] == order and exact_score > 0):
            shared = _shared_primary_costs(option_variables, sessions, definitions,
                targets.get('weeklyEffectiveSets', {}))
            weekly_sets = int(exact_score)
            tie_costs = dict(shared)
            model = list(variables)
            floor_rows = []
            scale = _direct_floor_tie(model, floor_rows, tie_costs, option_variables, sessions,
                                      definitions, targets.get('weeklyEffectiveSets', {}), weekly_sets)
            if tie_costs:
                radix = weekly_sets + 1
                excess = _shared_concentration_tie(model, floor_rows, tie_costs, option_variables,
                    sessions, definitions, targets.get('weeklyEffectiveSets', {}), weekly_sets, scale, len(order) - 1)
                for power, metric in enumerate(reversed(order[1:]), 1 + bool(excess)):
                    for index, weight in session_balance_costs[metric].items():
                        tie_costs[index] = weight * (2 if excess else 1) * radix ** power * (scale + 1) * (radix if scale else 1)
                priority = [*order[1:], *(['sharedAndHeavyConcentration'] if excess else []),
                            *(['weakestSplitDirectCoverage', 'sharedPrimarySets',
                                           'exerciseOccurrences'] if scale else ['sharedPrimarySets'])]
                diagnostic = {'goal': 'dose_witness', 'priority': priority}
                witness_status, witness = run_search(
                    [{**v, 'objectiveCost': tie_costs.get(i, 0)} for i, v in enumerate(model)],
                    [*features, *floor_rows, (('dose_witness_workload',), exact_score, exact_score, 0, workload_costs)],
                    diagnostics=diagnostic, incumbent=chosen,
                    stage_limit=min(_SOLVER_REFINEMENT_SECONDS, max(0, search_deadline - time.monotonic()) / 4))
                solver_diagnostics.append(diagnostic)
                if witness_status == 'optimal' and witness is not None:
                    chosen = witness[:len(variables)]
                    shared_count = _exact_objective_value(chosen, shared)
                    if shared:
                        features.append((('shared_primary_tie',), -math.inf, shared_count, 0, shared))
                    if scale:
                        visits = {i: len(option['items']) * sessions[d]['timesCompletedInAWeek']
                                  for i, d, _, option in option_variables}
                        features.append((('dose_occurrences',), -math.inf,
                                         _exact_objective_value(chosen, visits), 0, visits))
                    # Project the witness back onto the original decision variables.
                    # Later placement cannot spend a saved excess on another lift.
                    for i, (kind, limit, coefficients, _) in excess.items():
                        features.append(((kind + '_tie', i), -math.inf, limit + witness[i], 0, coefficients))
                    for label, _, high, fixed, terms in floor_rows:
                        if label[0] != 'split_direct_floor':
                            continue
                        features.append((label, witness[len(variables)], high, fixed,
                                         {i: c for i, c in terms.items() if i < len(variables)}))
                    proof['doseWitness'] = {'weeklySets': int(exact_score),
                        'sharedPrimarySets': int(shared_count), 'priority': diagnostic['priority'],
                        'scope': 'selected_menu_at_attained_workload'}
                    if excess:
                        proof['doseWitness']['sharedAndHeavyConcentration'] = sum(
                            int(witness[i]) * freq for i, (_, _, _, freq) in excess.items())
                    if scale:
                        proof['doseWitness']['weakestSplitDirectCoverage'] = str(Fraction(int(witness[len(variables)]), scale))
        publish_progress('stage_completed', name)
    if chosen is not None and goals:
        goal_stages = [stage for stage in stages if stage.get('goal') in {name for name, _ in goals}]
        status = ('optimal' if len(goal_stages) == len(goals)
                  and all(stage['status'] in ('optimal', 'optimal_zero_lower_bound')
                          for stage in goal_stages) else 'feasible')
    if (simple_menu and chosen is not None and len(sessions) > 1
            and (not selected_work_locked or requirements.get('directWorkAllowance'))
            and not fixed_source_workouts and not preferences and not redistribution_constraints
            and not preserve_source_selection and [stage['goal'] for stage in stages] == order
            and all(stage.get('value') is not None for stage in stages)):
        chosen, placement = _spread_direct_work(chosen, variables, features, option_variables,
            sessions, definitions, targets.get('weeklyEffectiveSets', {}), run_search,
            min(_SOLVER_REFINEMENT_SECONDS, max(0, search_deadline - time.monotonic()) / 4),
            compare_equivalent_doses=(_fixed_weekly_work is None and not requirements.get('requiredCoverage')
                and not requirements.get('exerciseSelection') and not reviewed_baseline_workouts))
        if placement:
            proof['directPlacement'] = placement
    if chosen is not None and unknown_volume_preferences and 'volume_target' in objective_order:
        status = 'feasible'
    dose_selection_stage = next((stage for stage in stages if stage.get('goal') == 'dose_selection'), None)
    if chosen is not None and dose_selection_stage:
        dose_selection_stage['finalCandidateValue'] = sum(
            value * chosen[index] for index, value in preferences.items()) + preservation_offset
    proof['prescriptionWarmStart']['solverFeasibilityEstablished'] = chosen is not None
    remaining = max(0, search_deadline - time.monotonic())
    search_budget.update(remainingSeconds=remaining, exhausted=remaining <= 0)
    receipt = {**proof, 'feasible': chosen is not None, 'status': status,
               'solverBackend': 'ortools_cp_sat',
               'optimizationScope': ('Finite qualified recipe selection prefix; canonical execution is audited, not optimized.'
                   if _selection_only else
                   'Finite qualified recipe menu, including optional grouping and full session execution circuits; optimality is conditional on attained earlier objective stages.'),
               'recipeCount': sum(len(recipe['options']) for recipe in recipes),
               'optionCount': len(option_variables), 'rejectedOptions': rejected[:20],
               'physicalBlockCount': sum(len(blocks) for blocks in day_blocks),
               'physicalVisitQuotient': {'unmergedSourceVariantCount': sum(
                   len(block['sourceVariantIndexes']) for blocks in day_blocks for block in blocks),
                   'physicalVisitCount': sum(len(blocks) for blocks in day_blocks),
                   'proof': 'Every merged pair has equal ordered members, roles, category and interference facts, and selecting both violates an unchanged per-definition session set-cap row.'},
               'firstVariableCount': sum(len(blocks) for blocks in day_blocks),
               'sourceOrderConstraintCount': sum(label[0] == 'first_respects_source_order'
                   for label, _, _, _, _ in features),
               'orderingConstraintCount': sum(label[0].startswith('execution_')
                   for label, _, _, _, _ in features),
               'executionSequenceEvidence': execution_evidence,
               'exerciseCountEvidence': exercise_count_evidence,
               'objectiveProgress': stages,
               'solverDiagnostics': solver_diagnostics,
               'priorityExecution': _priority_execution(approved_order, objective_costs, stages,
                   [name for name, _ in goals], balance_rules, demand_inputs.get('status', 'unavailable'),
                   development_roles, development_budget, proof.get('executionSelection'), volume_target_evidence_status,
                   relative_distribution_evidence_status,
                   {goal['metric'] for tier in requirements.get('objectiveTiers', []) for goal in tier}),
               'objectiveOrderUsed': _attempted_objective_order(
                   approved_order, stages, objective_order),
               'neutralTieBreak': (('weekly_dose_selection_before_role_placement'
                                    if role_concentration_planned else 'preservation')
                                   if preferences and approved_order is not None
                                   and not preservation_is_approved else None),
               'approvedObjectiveOrder': approved_order,
               'preserveSourceSelection': bool(preserve_source_selection),
               **({'redistributionOptimization': {
                   'goal': 'minimize_total_peak_work_sets_across_target_sessions',
                   'status': next((stage['status'] for stage in stages
                       if stage.get('goal') == 'redistribution_spread'), 'not_run'),
                   'optimal': next((stage['status'] for stage in stages
                       if stage.get('goal') == 'redistribution_spread'), None)
                       in ('optimal', 'optimal_zero_lower_bound'),
                   'totalPeakWorkSets': next((stage.get('value') for stage in stages
                       if stage.get('goal') == 'redistribution_spread'), None),
               }} if redistribution_constraints else {}),
               'objectiveInputFingerprint': joint_objective_input_fingerprint(sessions, approved_requirements, equipment,
                   training_history, messages, restriction_policy=restriction_policy,
                   allow_educated_load_guesses=allow_educated_load_guesses,
                   preserve_source_selection=preserve_source_selection,
                   redistribution_constraints=redistribution_constraints,
                   source_working_set_budget=normalized_source_budget,
                   reviewed_baseline_workouts=reviewed_baseline_workouts,
                   semantic_selection=proof.get('semanticSelection'), _infer_semantic_selection=False),
               'candidateOrderPolicy': order_policy,
               'jointPolicy': copy.deepcopy(JOINT_POLICY_DESCRIPTOR),
               'jointModelStatus': status,
               'objectivePolicy': 'approved' if approved_order is not None else 'preserve_candidate_only',
               'legacyBalanceHintApplied': False, 'selectionPolicyVersion': SELECTION_POLICY_VERSION}
    if (chosen is not None and receipt['status'] == 'optimal'
            and any(entry['owner'] == 'joint_solver' and entry['status'] == 'unavailable_evidence'
                for entry in receipt['priorityExecution']['approvedPriorities'])):
        receipt['status'] = 'feasible'
    if chosen is None:
        # Diagnose approved constraints together; never spend unbounded time minimizing a conflict.
        receipt['consideredConstraints'] = [str(label) for label, _, _, _, _ in features
            if label[0] in ('weekly', 'session', 'coverage', 'approved_order',
                'exercise_exposure_weekly_sets', 'exercise_exposure_sessions')]
        receipt['instruction'] = ('No combination in the supplied prescription menu satisfies the joint model.'
            if status == 'infeasible' else 'The bounded joint solve did not prove feasibility or infeasibility.') + (
            ' Preserve all approved targets. Add or correct substantive prescription/movement options; '
            'do not repeat count-only allocation or claim every possible workout is infeasible.')
        return receipt
    result = copy.deepcopy(sessions)
    occurrence_lineage = [[] for _ in sessions]
    lineage_claims = []
    candidate_order_changes = []
    selected_superset_origins = []
    for day_index, blocks in enumerate(day_blocks):
        items = []
        execution_order = _execution_order(blocks, chosen, requirements)
        submitted_blocks = source_blocks_by_identity[day_index]
        solved_blocks = [blocks[index]['recipe']['identity'] for index in execution_order]
        submitted_counts, solved_counts = Counter(submitted_blocks), Counter(solved_blocks)
        removed_blocks = submitted_counts - solved_counts
        added_blocks = solved_counts - submitted_counts
        submitted_occurrences, solved_occurrences = {}, {}
        submitted_tokens, solved_tokens = [], []
        for identity in submitted_blocks:
            occurrence = submitted_occurrences.get(identity, 0)
            submitted_occurrences[identity] = occurrence + 1
            submitted_tokens.append((identity, occurrence))
        for identity in solved_blocks:
            occurrence = solved_occurrences.get(identity, 0)
            solved_occurrences[identity] = occurrence + 1
            solved_tokens.append((identity, occurrence))
        common_tokens = set(submitted_tokens) & set(solved_tokens)
        retained_submitted = [token for token in submitted_tokens if token in common_tokens]
        retained_solved = [token for token in solved_tokens if token in common_tokens]
        reordered = retained_submitted != retained_solved
        if removed_blocks or added_blocks or reordered:
            reasons = []
            if reordered:
                reasons.append('reordered retained blocks')
            if removed_blocks or added_blocks:
                reasons.append('changed session block selection or placement')
            candidate_order_changes.append({
                'workoutIndex': day_index,
                'submittedOrder': [list(identity) for identity in submitted_blocks],
                'solvedOrder': [list(identity) for identity in solved_blocks],
                'removedBlocks': [list(identity) for identity, count in removed_blocks.items() for _ in range(count)],
                'addedBlocks': [list(identity) for identity, count in added_blocks.items() for _ in range(count)],
                'retainedOrderChanged': reordered,
                'reason': 'The solver ' + ' and '.join(reasons)
                          + '; independent session review should reassess the candidate arrangement.',
            })
        for block_index in execution_order:
            block = blocks[block_index]
            selected_indices = [index for index in block['options'] if chosen[index]]
            selected = [block['optionValues'][index] for index in selected_indices]
            if selected:
                selected_recipe = block['optionRecipes'][selected_indices[0]]
                if len(selected[0]['items']) > 1:
                    selected_superset_origins.append(selected_recipe['supersetOrigin'])
                lineage_start = len(items)
                for item in copy.deepcopy(selected[0]['items']):
                    item['superset'] = f'JOINT_{day_index}_{block_index}' if item['superset'] is not None else None
                    items.append(item)
                    occurrence_lineage[day_index].append(None)
                source_key = (selected_recipe['signature'], selected_recipe['sourceSignatureOccurrence'])
                local_positions = source_recipe_positions[day_index].get(source_key)
                if local_positions is not None:
                    local_positions = [local_positions[index] for index in selected_recipe['memberOrder']]
                lineage_claims.append((source_key, day_index, lineage_start,
                    copy.deepcopy(local_positions), copy.deepcopy(selected_recipe['sourcePositions'])))
        result[day_index]['exercises'] = items
        if deterministic_recovery:
            from .prescription_choices import apply_transition_recovery
            apply_transition_recovery(items, definitions, requirements)
        if items and any(rule.get('context') == 'exerciseTransition'
                for rule in requirements.get('executionRules', [])):
            items[-1]['restAfterExerciseSeconds'] = 0
    assigned_source_positions = set()
    pending_claims = []
    for claim in lineage_claims:
        _, workout, start, local_positions, origin_positions = claim
        if local_positions is None:
            pending_claims.append(claim)
            continue
        positions = local_positions
        if start + len(positions) > len(result[workout]['exercises']):
            return {**receipt, 'feasible': False, 'status': 'unverified',
                'errors': [{'code': 'invalid_occurrence_lineage', 'workoutIndex': workout}],
                'instruction': 'The solver recipe lost its source occurrence mapping; preserve the candidate and report the lineage validation failure.'}
        mapped_positions = []
        for position in positions:
            token = tuple(position)
            if token in assigned_source_positions:
                return {**receipt, 'feasible': False, 'status': 'unverified',
                    'errors': [{'code': 'duplicate_source_lineage', 'sourceOccurrence': list(token)}],
                    'instruction': 'A submitted occurrence was assigned to multiple solved movements; preserve the candidate and report the lineage validation failure.'}
            mapped_positions.append(list(position))
            assigned_source_positions.add(token)
        occurrence_lineage[workout][start:start + len(positions)] = mapped_positions
    for _, workout, start, local_positions, origin_positions in pending_claims:
        if start + len(origin_positions) > len(result[workout]['exercises']):
            return {**receipt, 'feasible': False, 'status': 'unverified',
                'errors': [{'code': 'invalid_occurrence_lineage', 'workoutIndex': workout}],
                'instruction': 'The solver recipe lost its source occurrence mapping; preserve the candidate and report the lineage validation failure.'}
        mapped_positions = []
        for position in origin_positions:
            token = tuple(position)
            mapped_positions.append(list(position) if token not in assigned_source_positions else None)
            assigned_source_positions.add(token)
        occurrence_lineage[workout][start:start + len(origin_positions)] = mapped_positions
    draft = {'name': 'Joint week', 'workouts': copy.deepcopy((existing or {}).get('workouts', [])) + result}
    plan, report = _audit_raw(draft, equipment, requirements, restriction_policy,
        allow_educated_load_guesses, execution_definitions=execution_definitions)
    apply_native_load_calibration_policy(plan, messages or [], equipment,
        getattr(training_history, 'fingerprint', None),
        allow_educated_load_guesses=allow_educated_load_guesses)
    audit_execution_rules(draft, requirements, report, plan)
    audit_execution_details(draft, requirements, report)
    from .generation_audit import audit_semantic_selection
    audit_semantic_selection(report, draft, proof.get('semanticSelection'), equipment)
    if validate_loads:
        report['errors'].extend(validate_loads(plan))
    if report['errors']:
        return {**receipt, 'feasible': False, 'status': 'unverified', 'errors': report['errors'],
                'failedCandidateDraft': copy.deepcopy(draft),
                'nativeAuditReport': copy.deepcopy(report),
                'instruction': 'The assembled week failed the production audit. Preserve recipes and report this joint-planning validation failure; do not export or enter count-only repair.'}
    receipt['arrangementRefinement'] = {'status': ('canonical_audited_selection_candidate'
        if _selection_only else 'integrated_in_cp_sat'),
        'scope': ('Selection prefix uses audited prescriptions; canonical execution passed the production audit.'
            if _selection_only else
            'Selection, prescriptions, grouping and full execution sequence share the same bounded recipe model.')}
    _finalize_development_exposure(receipt['priorityExecution'], report.get('weeklyCoverageSets', {}))
    if any(name.startswith('relative_') for name in objective_order):
        receipt['priorityExecution']['relativeExposure'] = {
            'unit': 'normalized_exposure_share', 'resolution': 1 / RELATIVE_SHARE_UNITS,
            'muscles': muscle_distribution_scope(requirements),
            'costs': relative_exposure_costs(draft['workouts'], report, requirements),
            'scope': 'All supported aggregate muscle groups participate independently of volume bounds; explicitly targeted regions replace their parent aggregate. Placement shares preserve proportional dose changes; dose adequacy is assessed separately.'}
    if requirements.get('objectiveTiers'):
        grouped = {goal['metric'] for tier in requirements['objectiveTiers'] for goal in tier}
        receipt['priorityExecution']['goalPolicy'] = {
            'tiers': copy.deepcopy(requirements['objectiveTiers']),
            'goalAggregation': requirements.get('goalAggregation', 'worst_then_total'),
            'stageOrder': [name for name, _ in goals if name.startswith('goal_tier_')],
            'stages': [copy.deepcopy(stage) for stage in stages if stage['goal'].startswith('goal_tier_')],
            'scope': 'Shared normalized target misses; individual metrics are not independently minimized. Targets do not establish physiological adequacy.'}
        for priority in receipt['priorityExecution']['approvedPriorities']:
            if priority['priority'] in grouped:
                tier_index = next(index for index, tier in enumerate(requirements['objectiveTiers'])
                    if any(goal['metric'] == priority['priority'] for goal in tier))
                grouped_stages = [stage for stage in stages if stage['goal'].startswith(f'goal_tier_{tier_index}_')]
                completed = len(grouped_stages) == 2 and all(stage.get('value') is not None
                    and stage['status'] in ('optimal', 'optimal_zero_lower_bound', 'feasible')
                    for stage in grouped_stages)
                priority.update(status='feasible' if completed else 'not_run_after_solver_stop',
                    optimizationMode='shared_goal_tier', individualOptimumClaimed=False,
                    solverStage={'goals': [stage['goal'] for stage in grouped_stages],
                        'stages': copy.deepcopy(grouped_stages)})
    balance_stage = next((stage for stage in stages if stage['goal'] == 'source_balance'), None)
    demand_stage = next((stage for stage in stages if stage['goal'] == 'demand_distribution'), None)
    balance_priority_status = next((item['status'] for item in receipt['priorityExecution']['approvedPriorities']
        if item['priority'] == 'source_balance'), None)
    balance_prefix_proven = balance_priority_status in ('optimal', 'optimal_zero_lower_bound')
    balance_scope = ('Supplied executable recipes, hard constraints and attained preceding objectives only; '
        'not all eligible library exercises or personal suitability. A later-stage optimum is conditional on '
        'the scores attained at preceding priorities; if any preceding approved solver priority is only feasible, '
        'unavailable, or not run, this residual is not proven minimal across the full approved priority order.')
    tradeoffs = []
    for rule in balance_rules:
        scopes = [(None, report.get('weeklyCoverageSets', {}))] if rule['scope'] == 'weekly' else [
            (index, day.get('coverageSets', {})) for index, day in enumerate(report['workouts'])]
        for workout_index, counts in scopes:
            first, second = counts.get(rule['first'], 0), counts.get(rule['second'], 0)
            deviation = (max(0, second - first) if rule.get('relationship') == 'first_not_less_than_second'
                         else abs(first - second))
            if deviation:
                tradeoffs.append({'first': rule['first'], 'second': rule['second'],
                    'relationship': rule.get('relationship', 'balanced'), 'scope': rule['scope'],
                    'workoutIndex': workout_index, 'firstSets': first, 'secondSets': second,
                    'deviation': deviation,
                    'status': ('residual_at_approved_optimum' if balance_stage and balance_prefix_proven
                               else 'residual_not_proven_minimal'),
                    'scopeOfProof': balance_scope})
    receipt['priorityTradeoffs'] = tradeoffs
    receipt['demandDistribution'] = _demand_distribution_summary(
        result, fixed_source_workouts, demand_inputs, definitions, demand_stage,
        objective_requested='demand_distribution' in objective_order,
        fixed_unavailable_groups=fixed_unavailable_groups)
    role_stage = next((stage for stage in stages if stage.get('goal') == 'role_concentration'), None)
    demand_colocation_stage = next((stage for stage in stages if stage.get('goal') == 'demand_colocation'), None)
    role_stage_planned = any(name == 'role_concentration' for name, _ in goals)
    demand_colocation_planned = any(name == 'demand_colocation' for name, _ in goals)
    if role_stage_planned and role_stage is None:
        role_stage = {'goal': 'role_concentration', 'status': 'not_run_after_solver_stop', 'planned': True}
    if demand_colocation_planned and demand_colocation_stage is None:
        demand_colocation_stage = {'goal': 'demand_colocation',
            'status': 'not_run_after_solver_stop', 'planned': True}
    role_tiebreak_stage = next((stage for stage in stages
        if stage.get('goal') == 'role_concentration_tiebreak'), None)
    if role_stage_planned and role_tiebreak_stage is None:
        role_tiebreak_stage = {'goal': 'role_concentration_tiebreak',
            'status': 'not_run_after_solver_stop', 'planned': True}
    if role_stage and role_stage.get('status') in ('optimal', 'optimal_zero_lower_bound'):
        role_solver_status = role_stage['status']
        role_stage = {**role_stage, 'solverStatus': role_solver_status}
    if demand_colocation_stage and demand_colocation_stage.get('status') in ('optimal', 'optimal_zero_lower_bound'):
        demand_solver_status = demand_colocation_stage['status']
        demand_colocation_stage = {**demand_colocation_stage, 'solverStatus': demand_solver_status,
            'status': effective_concentration_status(receipt['priorityExecution'], 'demand_distribution',
                demand_solver_status)}
    role_priority = next((entry for entry in receipt['priorityExecution'].get('approvedPriorities', [])
        if entry.get('priority') == 'role_concentration'), None)
    role_stage_statuses = [(role_stage or {}).get('status'),
        (role_tiebreak_stage or {}).get('status')]
    role_solver_status = ('optimal' if role_stage_statuses
        and all(value in ('optimal', 'optimal_zero_lower_bound') for value in role_stage_statuses)
        else next((value for value in role_stage_statuses
            if value not in ('optimal', 'optimal_zero_lower_bound')), 'not_run_after_solver_stop'))
    role_status = (role_priority.get('status') if role_priority else
        'no_applicable_options' if 'role_concentration' in objective_order and not role_profiles else
        'not_requested')
    _attach_concentration_substage(receipt['priorityExecution'], 'demand_distribution', demand_colocation_stage)
    role_exposure = []
    for profile in role_profiles:
        weekly = sum(exposure * frequency for exposure, frequency in zip(
            profile['fixedExposures'], profile['fixedFrequencies'])) + sum(
                sessions[day].get('timesCompletedInAWeek', 1)
                * profile['exposureByOption'].get(index, 0) * chosen[index]
                for index, day, _, _ in option_variables)
        session_sets = [sum(profile['exposureByOption'].get(index, 0) * chosen[index]
            for index, day, _, _ in option_variables if day == session_index)
            for session_index in range(len(sessions))]
        role_exposure.append({'roles': profile['labels'], 'weeklyWorkingSets': weekly,
            'variableSessionSets': session_sets,
            'fixedSessionSets': list(profile['fixedExposures']),
            'peakSurplusPerOccurrence': _peak_surplus_value(chosen, profile, option_variables, sessions)})
    role_peak_sum = sum(profile['peakSurplusPerOccurrence'] for profile in role_exposure)
    if demand_colocation_stage:
        demand_union_status = demand_colocation_stage['status']
    elif 'demand_distribution' not in objective_order:
        demand_union_status = 'not_requested'
    elif demand_union is None:
        demand_union_status = ('unavailable_evidence' if demand_inputs.get('status') != 'available'
            else 'redundant_or_no_additional_union')
    elif demand_union_profile is None:
        demand_union_status = 'no_selectable_exposure'
    else:
        demand_union_status = 'not_run_after_solver_stop'
    demand_union_summary = ({**copy.deepcopy(demand_union),
        'optimizationStatus': demand_union_status,
        'stage': copy.deepcopy(demand_colocation_stage),
        'peakSessionExposureSets': (_peak_session_exposure_value(chosen, demand_union_profile,
            option_variables, sessions) if demand_union_profile else None)} if demand_union else {
        'optimizationStatus': demand_union_status, 'status': demand_inputs.get('status'),
        'unavailableGroups': copy.deepcopy(demand_inputs.get('unavailableGroups', {}))})
    if not role_stage_planned and 'distribution' in objective_order and not role_profiles:
        role_status = 'no_qualified_variable_roles'
    receipt['priorityExecution']['structuralConcentration'] = {
        'policy': JOINT_POLICY_DESCRIPTOR['structuralConcentration'],
        'rolePlacement': {'status': role_status,
            'solverStatus': role_solver_status if role_stage_planned else role_status,
            'unit': 'sets_above_frequency_weighted_mean_per_training_occurrence',
            'profiles': role_exposure,
            'profilePeakSurplusSumPerOccurrence': role_peak_sum,
            'sumTieBreakStatus': (role_tiebreak_stage or {}).get('status',
                'not_run_after_solver_stop' if role_stage_planned else 'not_requested')},
        'verifiedDemandUnion': demand_union_summary,
    }
    exercise_distribution_stage = next((stage for stage in stages
        if stage.get('goal') == 'exercise_distribution'), None)
    exercise_distribution_development_stage = next((stage for stage in stages
        if stage.get('goal') == 'exercise_distribution_development'), None)
    dose_locking = copy.deepcopy(exercise_distribution_dose_locking)
    if dose_locking.get('applied'):
        final_role_totals = (report or {}).get('weeklyCoverageSets', {})
        dose_locking['finalWeeklyWorkingSetsByRole'] = {
            role: final_role_totals.get(role, 0) for role in dose_locking['roleWeeklyWorkingSets']}
        dose_locking['matchesLockedDose'] = all(
            dose_locking['roleWeeklyWorkingSets'].get(role, 0)
            == dose_locking['finalWeeklyWorkingSetsByRole'].get(role, 0)
            for role in dose_locking['roleWeeklyWorkingSets'])
    receipt['exerciseDistribution'] = _exercise_distribution_summary(
        draft['workouts'], exercise_distribution_profiles, exercise_distribution_stage,
        requested='exercise_distribution' in objective_order, family_evidence=family_evidence,
        development_stage=exercise_distribution_development_stage, dose_locking=dose_locking)
    if 'jointModelStatus' in receipt:
        distribution = receipt['exerciseDistribution']
        for summary in (distribution, distribution['developmentPriority']):
            if summary.get('status') in ('optimal', 'optimal_zero_lower_bound'):
                summary.update(status='feasible',
                    solverStageScope='joint_model_before_complete_arrangement_comparison')
        role_placement = receipt['priorityExecution']['structuralConcentration']['rolePlacement']
        if role_placement['sumTieBreakStatus'] in ('optimal', 'optimal_zero_lower_bound'):
            role_placement.update(sumTieBreakStatus='feasible',
                solverStageScope='joint_model_before_complete_arrangement_comparison')
    receipt['priorityExecution']['exerciseDistribution'] = copy.deepcopy(receipt['exerciseDistribution'])
    superset_candidates['selectedSourceGroupCount'] = selected_superset_origins.count('source')
    superset_candidates['selectedCodeGeneratedGroupCount'] = selected_superset_origins.count('code_generated')
    receipt['supersetCandidates'] = copy.deepcopy(superset_candidates)
    if _selection_only:
        receipt['_selectionPrefixBounds'] = {name: _exact_objective_value(chosen, costs, goal_offsets.get(name, 0))
            for name, costs in goals if any(stage['goal'] == name and 'value' in stage for stage in stages)}
    receipt['executionEvaluation'] = evaluate_audited_execution(
        {'workouts': draft['workouts'], 'audit': report},
        {**definitions_by_id, **definitions}, requirements, setup_equipment)
    receipt['setupEvidenceGaps'] = _selected_setup_evidence_gaps(menu_coverage,
        receipt['executionEvaluation']['sessions'][len(fixed_source_workouts):]) if menu_coverage else []
    setup_gaps = []
    if 'setup_economy' in (requirements.get('objectiveOrder') or []):
        setup_gaps.extend({'workoutIndex': row['workoutIndex'], 'missingPrimaryInventory': True}
            for row in receipt['executionEvaluation']['sessions'][len(fixed_source_workouts):]
            if row['setup'].get('physicalPrimaryInventorySwitchCount') is None)
    if setup_gaps:
        return {**receipt, 'feasible': False, 'status': 'goal_evidence_unavailable',
            'failedCandidateDraft': copy.deepcopy(draft), 'nativeAuditReport': copy.deepcopy(report),
            'setupEvidenceLoss': setup_gaps, 'elapsedSeconds': time.monotonic() - started,
            'instruction': 'The selected candidate lacks primary physical inventory identity. '
                'Clarify the selected resources before ranking inventory switches; unknown is not zero setup.',
            'userQuestion': {'question': 'Which physical inventory do the listed selected exercises use?',
                'options': []}}
    return {**receipt, 'objectiveInputFingerprint': joint_objective_input_fingerprint(result, approved_requirements, equipment,
                training_history, messages, restriction_policy=restriction_policy,
                allow_educated_load_guesses=allow_educated_load_guesses,
                preserve_source_selection=preserve_source_selection,
                redistribution_constraints=redistribution_constraints,
                source_working_set_budget=normalized_source_budget,
                reviewed_baseline_workouts=reviewed_baseline_workouts,
                semantic_selection=proof.get('semanticSelection'), _infer_semantic_selection=False),
            'candidateOrderPolicy': {**order_policy,
                'reviewRequired': bool(candidate_order_changes)},
            'sessions': result, 'occurrenceLineage': occurrence_lineage,
            'audit': report, 'elapsedSeconds': time.monotonic() - started,
            'candidateOrderChanges': candidate_order_changes,
            'candidateOrderReviewRequired': bool(candidate_order_changes),
            'solvedPrescriptionHash': prescription_fingerprint(draft['workouts']),
            'progressionMargins': [{'definition_id': item['definition_id'],
                **progression_margin(item, capabilities[item['definition_id']])} for day in result for item in day['exercises']],
            'coverageBalance': [{'first': rule['first'], 'second': rule['second'], 'scope': rule['scope'],
                'authority': 'Source-approved qualitative goal; no hard numerical tolerance was invented.'}
                for rule in balance_rules]}


def _add_physical_setup_sequence(blocks, requirements, variable, constraint, day_index, frequency,
                                present, ranks, counts, before_variables, conjunction):
    """Follow each conflict domain's selected visits in the existing execution order."""
    from .generation_audit import physical_setup_requirements, physical_setup_bundle_transition

    groups = [group for rule in requirements.get('executionRules', [])
        if rule.get('kind') == 'supersetNoReconfiguration'
        for group in rule.get('sharedResourceGroups', [])]
    changes, activations, unknowns = {}, {}, {}
    domain_blocks, resource_options = {}, {}
    resources_complete = True

    def add(costs, index, value):
        if value:
            costs[index] = costs.get(index, 0) + frequency * value

    for block_index, block in enumerate(blocks):
        summaries = {}
        for option_index, option in block['optionValues'].items():
            events = {}
            for round_index in range(option['count']):
                for profile in option['setupProfiles']:
                    required = physical_setup_requirements(_setup_profile_at_set(profile, round_index), groups)
                    resources_complete &= bool(required)
                    if not required:
                        add(unknowns, option_index, 1)
                    bundles = {}
                    for requirement in required:
                        domain = tuple(requirement['conflictDomain'])
                        bundles.setdefault(domain, []).append(requirement)
                        resource_options.setdefault(requirement['activationKey'], set()).add(option_index)
                    for domain, bundle in bundles.items():
                        events.setdefault(domain, []).append(bundle)
            for domain, bundles in events.items():
                for before, after in zip(bundles, bundles[1:]):
                    comparison = physical_setup_bundle_transition(before, after)
                    add(changes, option_index, comparison['requiredChangeCount'])
                    add(unknowns, option_index, comparison['unknownConfigurationCount'])
                key = json.dumps([bundles[0], bundles[-1]], sort_keys=True)
                summaries.setdefault(domain, {}).setdefault(key, {
                    'first': bundles[0], 'last': bundles[-1], 'options': []})['options'].append(option_index)
        for domain, variants in summaries.items():
            touched = sorted(index for variant in variants.values() for index in variant['options'])
            active = (present[block_index] if len(touched) == len(block['optionValues']) else
                variable(domain_identity={'kind': 'physical_setup_domain_presence',
                    'workoutIndex': day_index, 'blockIndex': block_index, 'domain': list(domain)}))
            if active != present[block_index]:
                constraint(('physical_setup_domain_presence', day_index, block_index, domain), 0, 0,
                    {active: 1, **dict.fromkeys(touched, -1)})
            for variant in variants.values():
                variant['active'] = (active if len(variants) == 1 else variable(domain_identity={
                    'kind': 'physical_setup_domain_variant', 'workoutIndex': day_index,
                    'blockIndex': block_index, 'domain': list(domain)}))
                if len(variants) > 1:
                    constraint(('physical_setup_domain_variant', variant['active']), 0, 0,
                        {variant['active']: 1, **dict.fromkeys(variant['options'], -1)})
            domain_blocks.setdefault(domain, {})[block_index] = {
                'active': active, 'variants': list(variants.values())}

    for activation_key, options in sorted(resource_options.items()):
        active = variable(domain_identity={'kind': 'physical_setup_resource_activation',
            'workoutIndex': day_index, 'activationKey': activation_key})
        for option_index in sorted(options):
            constraint(('physical_setup_resource_activation', active, option_index), -math.inf, 0,
                {option_index: 1, active: -1})
        constraint(('physical_setup_resource_used', active), -math.inf, 0,
            {active: 1, **dict.fromkeys(sorted(options), -1)})
        add(activations, active, 1)

    edge_count = 0
    for domain, visits in sorted(domain_blocks.items()):
        starts, ends, arcs = {}, {}, {}
        for block_index in visits:
            for kind, flags in (('first', starts), ('last', ends)):
                flags[block_index] = variable(domain_identity={'kind': 'physical_setup_domain_' + kind,
                    'workoutIndex': day_index, 'blockIndex': block_index, 'domain': list(domain)})
        for before, after in itertools.permutations(visits, 2):
            precedes = before_variables.get((before, after))
            if precedes is None:
                continue
            arc = variable(domain_identity={'kind': 'physical_setup_domain_arc',
                'workoutIndex': day_index, 'domain': list(domain), 'tail': before, 'head': after})
            arcs[before, after] = arc
            edge_count += 1
            constraint(('physical_setup_domain_arc_order', arc), -math.inf, 0, {arc: 1, precedes: -1})
            first_variants, second_variants = visits[before]['variants'], visits[after]['variants']
            for first, second in itertools.product(first_variants, second_variants):
                comparison = physical_setup_bundle_transition(first['last'], second['first'])
                if not comparison['requiredChangeCount'] and not comparison['unknownConfigurationCount']:
                    continue
                edge = (arc if len(first_variants) == len(second_variants) == 1 else conjunction(
                    [arc, first['active'], second['active']], {'workoutIndex': day_index,
                        'physicalSetupDomain': list(domain), 'tail': before, 'head': after}))
                add(changes, edge, comparison['requiredChangeCount'])
                add(unknowns, edge, comparison['unknownConfigurationCount'])
        for block_index, visit in visits.items():
            constraint(('physical_setup_domain_incoming', day_index, domain, block_index), 0, 0,
                {visit['active']: -1, starts[block_index]: 1,
                    **{arc: 1 for (before, after), arc in arcs.items() if after == block_index}})
            constraint(('physical_setup_domain_outgoing', day_index, domain, block_index), 0, 0,
                {visit['active']: -1, ends[block_index]: 1,
                    **{arc: 1 for (before, after), arc in arcs.items() if before == block_index}})
            for variant in visit['variants']:
                initial = physical_setup_bundle_transition([], variant['first'])
                if initial['unknownConfigurationCount']:
                    first = (starts[block_index] if len(visit['variants']) == 1 else conjunction(
                        [starts[block_index], variant['active']], {'workoutIndex': day_index,
                            'physicalSetupDomain': list(domain), 'firstBlock': block_index}))
                    add(unknowns, first, initial['unknownConfigurationCount'])
        # Global precedence makes these paths acyclic; one start selects the exact domain subsequence.
        constraint(('physical_setup_domain_first', day_index, domain), 0, 1, dict.fromkeys(starts.values(), 1))
        constraint(('physical_setup_domain_last', day_index, domain), 0, 1, dict.fromkeys(ends.values(), 1))

    preparation = dict(activations)
    for index, value in changes.items():
        preparation[index] = preparation.get(index, 0) + value
    return {'setup_economy': preparation, 'setup_economy_transitions': changes,
        'physicalPreparationCount': preparation, 'initialResourceActivationCount': activations,
        'unknownPhysicalPreparationCount': unknowns}, {
        'physicalSetupResourcesComplete': bool(resources_complete),
        'physicalSetupDomainCount': len(domain_blocks), 'physicalSetupDomainArcCount': edge_count,
        'physicalSetupScoring': 'initial_exact_resource_activations_plus_known_required_changes; unknown_dimensions_explicit'}
