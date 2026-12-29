"""Plan contract validation for generation stages."""

from __future__ import annotations

from dataclasses import dataclass, replace
import copy
import math
import re
from typing import Any, Dict, List, Optional, Tuple

from .exercise_naming import movement_variant
from .interval_targets import heart_rate_target, running_target, timed_cues
from .exercise_contracts import execution_set_mode, execution_semantics_problem, rep_counting_mode
from .muscle_roles import project_training_muscles
from .prescribed_recurrence import recurring_prescription_issues
from .domain_ops import (
    get_selectable_weights_for_exercise,
    pair_implement_total_for,
    resolve_library_category,
    superset_rest_map,
    validate_equipment_exercise_type_compatibility,
    validate_exercise_type_profile,
)


LIBRARY_DEFINITION_OWNED_FIELDS = (
    "name",
    "exerciseType",
    "equipmentId",
    "bodyWeightPercentage",
    "muscleGroups",
    "secondaryMuscleGroups",
    "trainingMuscles",
    "requiredAccessoryEquipmentIds",
    "exerciseCategory",
    "movementRef",
    "reviewedExecution",
)


def library_exercise_fields(definition):
    """Project library-owned fields with the plan compiler's nullable and empty defaults."""
    fields = {key: copy.deepcopy(definition[key]) for key in LIBRARY_DEFINITION_OWNED_FIELDS
              if key in definition}
    fields['exerciseCategory'] = resolve_library_category(definition)
    for key in ('equipmentId', 'bodyWeightPercentage'):
        fields.setdefault(key, None)
    for key in ('requiredAccessoryEquipmentIds', 'secondaryMuscleGroups'):
        fields.setdefault(key, [])
    return fields


def hydrate_plan_index_from_exercise_library(
    plan_index: Dict[str, Any],
    exercise_definitions: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Resolve planner selections to immutable library-owned definition fields."""
    if not exercise_definitions:
        return plan_index

    definitions_by_id = {
        definition.get("id"): project_training_muscles(copy.deepcopy(definition))
        for definition in exercise_definitions
        if isinstance(definition, dict) and definition.get("id")
    }
    for exercise in plan_index.get("exercises", []) or []:
        if not isinstance(exercise, dict):
            continue
        definition_id = exercise.get("libraryDefinitionId")
        definition = definitions_by_id.get(definition_id)
        if definition is None:
            continue  # Contract validation reports the precise selection error.
        for field in LIBRARY_DEFINITION_OWNED_FIELDS:
            exercise.pop(field, None)
        exercise.update(library_exercise_fields(definition))
    for day in plan_index.get('workouts', []):
        selected = day.get('generalWarmupDefinition')
        if isinstance(selected, dict) and selected.get('id') in definitions_by_id:
            definition = definitions_by_id[selected['id']]
            day['generalWarmupDefinition'] = {'id': selected['id'], **{
                field: copy.deepcopy(definition[field]) for field in LIBRARY_DEFINITION_OWNED_FIELDS
                if field in definition}}
    return plan_index


class ContractValidationError(ValueError):
    """Raised when stage artifacts violate the canonical plan contract."""

    def __init__(self, message, issues=None):
        super().__init__(message)
        self.issues = issues or []


@dataclass(frozen=True)
class ContractIssue:
    code: str
    message: str
    exercise_id: Optional[str] = None
    field: Optional[str] = None
    work_set_index: Optional[int] = None


CANONICAL_PLAN_ID_PATTERNS = {
    "equipment": re.compile(r"^EQUIPMENT_\d+$"),
    "accessory": re.compile(r"^ACCESSORY_\d+$"),
    "exercise": re.compile(r"^EXERCISE_\d+$"),
    "workout": re.compile(r"^WORKOUT_\d+$"),
    "set": re.compile(r"^SET_\d+$"),
}


def _is_canonical_plan_placeholder(value: Any, kind: str) -> bool:
    if not isinstance(value, str):
        return False
    if kind == "exercise" and value == "EXERCISE_WARMUP":
        return True
    if kind == "set" and value == "SET_WARMUP":
        return True
    pattern = CANONICAL_PLAN_ID_PATTERNS[kind]
    return bool(pattern.match(value))


def _has_percentage_semantics(body_weight_percentage: Any) -> bool:
    if not isinstance(body_weight_percentage, (int, float)):
        return False
    if body_weight_percentage <= 0:
        return False
    # The runtime consumes this field as a percent, not a unit fraction.
    # Values like 1.0 silently become 1% bodyweight instead of 100%.
    return body_weight_percentage > 1.0


def _validate_set_text_overrides(value: Any, ex_name: str, work_set_count: Any) -> List[ContractIssue]:
    issues: List[ContractIssue] = []
    if not isinstance(value, list):
        return [ContractIssue("invalid_set_text_overrides", f"Exercise '{ex_name}' setTextOverrides must be a list.")]
    seen = set()
    for index, override in enumerate(value):
        if not isinstance(override, dict):
            issues.append(ContractIssue("invalid_set_text_override", f"Exercise '{ex_name}' setTextOverrides[{index}] must be an object."))
            continue
        work_index = override.get("workSetIndex")
        if (not isinstance(work_index, int) or isinstance(work_index, bool) or work_index < 0
                or not isinstance(work_set_count, int) or work_index >= work_set_count or work_index in seen):
            issues.append(ContractIssue("invalid_set_text_override_index",
                f"Exercise '{ex_name}' setTextOverrides[{index}] requires a unique in-range zero-based workSetIndex."))
        else:
            seen.add(work_index)
        if set(override) - {"workSetIndex", "shortCue", "fullNote"} or len(override) < 2:
            issues.append(ContractIssue("invalid_set_text_override_fields",
                f"Exercise '{ex_name}' setTextOverrides[{index}] requires shortCue or fullNote and no other fields."))
        for field in ("shortCue", "fullNote"):
            if field in override and override[field] is not None and not isinstance(override[field], str):
                issues.append(ContractIssue("invalid_set_text_override_value",
                    f"Exercise '{ex_name}' setTextOverrides[{index}].{field} must be a string or null."))
    return issues


def _work_set_type_for_exercise_type(exercise_type: str) -> Optional[str]:
    mapping = {
        "WEIGHT": "WeightSet",
        "BODY_WEIGHT": "BodyWeightSet",
        "COUNTDOWN": "TimedDurationSet",
        "COUNTUP": "EnduranceSet",
        "RUNNING": "RunningSet",
    }
    return mapping.get(exercise_type)


def _load_field_for_exercise_type(exercise_type: str) -> Optional[str]:
    mapping = {
        "WEIGHT": "weight",
        "BODY_WEIGHT": "additionalWeight",
    }
    return mapping.get(exercise_type)


def _normalize_unilateral_text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    normalized = value.lower()
    normalized = normalized.replace("—", "-").replace("–", "-")
    normalized = normalized.replace("/", " ")
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


def _exercise_requires_unilateral_rest(exercise: Dict[str, Any], definition: Optional[Dict[str, Any]] = None) -> bool:
    if not isinstance(exercise, dict):
        return False

    set_mode = execution_set_mode(exercise, definition)
    if set_mode is not None:
        return set_mode == 'paired_sides'
    reviewed_execution = (definition if definition is not None else exercise).get('reviewedExecution')
    if isinstance(reviewed_execution, dict) and 'limbMode' in reviewed_execution:
        return reviewed_execution.get('limbMode') == 'unilateral'

    # Technique notes describe how to perform the movement; they do not define
    # whether both sides work together. For example, "stop if one arm lags"
    # is a bilateral symmetry cue, not unilateral execution.
    combined = _normalize_unilateral_text(exercise.get("name"))
    if not combined:
        return False

    hint_tokens = (
        "single arm",
        "single-arm",
        "1-arm",
        "1 arm",
        "one arm",
        "single leg",
        "single-leg",
        "1-leg",
        "1 leg",
        "one leg",
        "per leg",
        "per side",
        "each side",
        "each leg",
        "each arm",
        "between sides",
        "side-to-side",
        "side to side",
        "bulgarian split squat",
        "split squat",
        "step-up",
        "step up",
        "lunge",
    )
    return any(token in combined for token in hint_tokens)


def generated_counting(candidate):
    """Resolve the unit for new strength work before choosing rep ranges.

    A required side switch establishes paired work. Otherwise only use the
    latest exact setup with a consistent unit and the same single execution.
    A single implement, an inferred profile or a related lift cannot establish
    how many reps the athlete logs per side.
    """
    if candidate.get('exerciseType') not in ('WEIGHT', 'BODY_WEIGHT'):
        return {}
    if _exercise_requires_unilateral_rest(candidate):
        return {'repCountingMode': 'PER_SIDE'}
    evidence = candidate.get('trainingEvidence') or {}
    if evidence.get('status') != 'comparable_records' or evidence.get('sessionOffset', 0):
        return {}
    latest = evidence.get('latestComparableSession') or next(iter(evidence.get('sessions') or []), {})
    performances = latest.get('performances') or []
    if not performances or any(p.get('intraSetRestInSeconds') is not None for p in performances):
        return {}
    unit = performances[0].get('repCountingMode')
    if unit in ('TOTAL', 'PER_SIDE') and all(p.get('repCountingMode') == unit for p in performances):
        return {'repCountingMode': unit}
    return {}


def _is_valid_prescribed_load(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0:
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _equipment_ids_matching_bodyweight_targets(
    equipment_lookup: Dict[str, Dict[str, Any]],
    target_set_prescriptions: Any,
) -> List[str]:
    if not isinstance(target_set_prescriptions, list) or not target_set_prescriptions:
        return []
    positive_additional_loads = {
        float(item.get("additionalWeight"))
        for item in target_set_prescriptions
        if isinstance(item, dict)
        and _is_valid_prescribed_load(item.get("additionalWeight"))
        and item['additionalWeight'] > 0
    }
    if not positive_additional_loads:
        return []

    matching_ids: List[str] = []
    for equipment_id, equipment in equipment_lookup.items():
        if not isinstance(equipment, dict):
            continue
        selectable = get_selectable_weights_for_exercise("BODY_WEIGHT", equipment)
        if positive_additional_loads.issubset(selectable):
            matching_ids.append(equipment_id)
    return sorted(matching_ids)


def _alternate_load_field(expected_load_field: str) -> Optional[str]:
    mapping = {
        "weight": "additionalWeight",
        "additionalWeight": "weight",
    }
    return mapping.get(expected_load_field)


def normalize_dumbbell_pair_prescription_loads(plan_index: Dict[str, Any]) -> List[str]:
    """Rewrite per-implement loads in targetSetPrescriptions to pair totals.

    Pair-implement equipment (see PAIR_IMPLEMENT_EQUIPMENT_TYPES — dumbbell
    pairs) stores selectable loads as per-pair totals while coach-authored
    loads name one implement. A prescription value that is NOT selectable as
    written but IS selectable when doubled is a per-implement reading:
    normalize it deterministically instead of failing the contract and relying
    on the model to double it during repair. Canonical values and ambiguous
    values (both the value and its double selectable) are left untouched.
    """
    rewrites: List[str] = []
    equipments = {
        eq.get("id"): eq
        for eq in plan_index.get("equipments", []) or []
        if isinstance(eq, dict) and eq.get("id")
    }
    for ex in plan_index.get("exercises", []) or []:
        if not isinstance(ex, dict):
            continue
        expected_load_field = _load_field_for_exercise_type(ex.get("exerciseType"))
        if expected_load_field is None:
            continue
        prescriptions = ex.get("targetSetPrescriptions")
        if not isinstance(prescriptions, list):
            continue
        equipment = equipments.get(ex.get("equipmentId"))
        if not isinstance(equipment, dict):
            continue
        selectable = get_selectable_weights_for_exercise(ex.get("exerciseType"), equipment)
        if not selectable:
            continue
        ex_name = ex.get("name", ex.get("id", "Unknown"))
        for idx, item in enumerate(prescriptions):
            if not isinstance(item, dict):
                continue
            load_value = item.get(expected_load_field)
            if not isinstance(load_value, (int, float)) or isinstance(load_value, bool):
                continue
            if any(abs(load_value - valid) < 0.01 for valid in selectable):
                continue
            doubled = pair_implement_total_for(
                str(equipment.get("type", "")).upper(), load_value, selectable
            )
            if doubled is None:
                continue
            item[expected_load_field] = doubled
            rewrites.append(
                f"Exercise '{ex_name}' targetSetPrescriptions[{idx}]: normalized per-implement "
                f"{expected_load_field} {load_value} to pair total {doubled}"
            )
    return rewrites


def _normalize_target_set_prescriptions(
    target_set_prescriptions: Any,
    ex_name: str,
    expected_load_field: str,
    allow_missing_load: bool = False,
) -> Tuple[List[Dict[str, Any]], List[ContractIssue]]:
    issues: List[ContractIssue] = []
    normalized_items: List[Dict[str, Any]] = []
    seen_indexes: set[int] = set()
    alternate_load_field = _alternate_load_field(expected_load_field)
    reps_only_calibration = allow_missing_load and all(
        isinstance(item, dict) and expected_load_field not in item
        and (alternate_load_field is None or alternate_load_field not in item)
        for item in target_set_prescriptions
    )

    for idx, item in enumerate(target_set_prescriptions):
        if not isinstance(item, dict):
            issues.append(
                ContractIssue(
                    "invalid_target_set_prescription_item",
                    f"Exercise '{ex_name}' targetSetPrescriptions[{idx}] is not an object.",
                )
            )
            continue

        work_set_index = item.get("workSetIndex")
        reps = item.get("reps")
        load_value = item.get(expected_load_field)
        alternate_load_field = _alternate_load_field(expected_load_field)
        alternate_load_value = item.get(alternate_load_field) if alternate_load_field else None
        item_is_valid = True

        if not isinstance(work_set_index, int) or work_set_index < 0:
            issues.append(
                ContractIssue(
                    "invalid_target_set_prescription_work_set_index",
                    f"Exercise '{ex_name}' targetSetPrescriptions[{idx}] is missing non-negative integer workSetIndex.",
                )
            )
            item_is_valid = False
        elif work_set_index in seen_indexes:
            issues.append(
                ContractIssue(
                    "duplicate_target_set_prescription_work_set_index",
                    f"Exercise '{ex_name}' targetSetPrescriptions reuses workSetIndex={work_set_index}.",
                )
            )
            item_is_valid = False
        else:
            seen_indexes.add(work_set_index)

        if not isinstance(reps, int) or isinstance(reps, bool) or reps <= 0:
            issues.append(
                ContractIssue(
                    "invalid_target_set_prescription_reps",
                    f"Exercise '{ex_name}' targetSetPrescriptions[{idx}] requires positive integer reps.",
                )
            )
            item_is_valid = False

        if reps_only_calibration and expected_load_field not in item:
            pass
        elif not _is_valid_prescribed_load(load_value):
            if not isinstance(load_value, (int, float)) and isinstance(alternate_load_value, (int, float)):
                issues.append(
                    ContractIssue(
                        "mismatched_target_set_prescription_load_field",
                        f"Exercise '{ex_name}' targetSetPrescriptions[{idx}] uses {alternate_load_field}, which does not match this exerciseType. Expected {expected_load_field} instead.",
                    )
                )
            else:
                issues.append(
                    ContractIssue(
                        "invalid_target_set_prescription_load",
                        f"Exercise '{ex_name}' targetSetPrescriptions[{idx}] requires finite non-negative numeric {expected_load_field}.",
                    )
                )

            item_is_valid = False

        if item_is_valid:
                normalized_items.append(item)

    if normalized_items:
        sorted_indexes = sorted(item["workSetIndex"] for item in normalized_items)
        expected_indexes = list(range(len(normalized_items)))
        if sorted_indexes != expected_indexes:
            issues.append(
                ContractIssue(
                    "non_contiguous_target_set_prescription_work_set_indexes",
                    f"Exercise '{ex_name}' targetSetPrescriptions workSetIndex values must be contiguous 0-based indexes; got {sorted_indexes}.",
                )
            )

    return normalized_items, issues


def _format_contract_weight(value: float) -> str:
    if float(value).is_integer():
        return f"{float(value):.1f}"
    return f"{float(value):g}"


def _build_equipment_lookup(
    plan_index: Dict[str, Any],
    provided_equipment: Optional[Dict[str, Any]] = None,
) -> Dict[str, Dict[str, Any]]:
    equipment_lookup: Dict[str, Dict[str, Any]] = {}

    if isinstance(provided_equipment, dict):
        for eq in provided_equipment.get("equipments", []) or []:
            if isinstance(eq, dict) and eq.get("id"):
                equipment_lookup[eq["id"]] = eq

    for eq in plan_index.get("equipments", []) or []:
        if isinstance(eq, dict) and eq.get("id") and eq["id"] not in equipment_lookup:
            equipment_lookup[eq["id"]] = eq

    return equipment_lookup


def _collect_contract_issues_plan_index(
    plan_index: Dict[str, Any],
    provided_equipment: Optional[Dict[str, Any]] = None,
) -> List[ContractIssue]:
    issues: List[ContractIssue] = []
    equipment_lookup = _build_equipment_lookup(plan_index, provided_equipment)
    library_definitions = (
        provided_equipment.get("exerciseDefinitions", [])
        if isinstance(provided_equipment, dict)
        else []
    )
    library_definition_ids = {
        definition.get("id")
        for definition in library_definitions
        if isinstance(definition, dict) and definition.get("id")
    }
    library_definitions_by_id = {definition.get('id'): project_training_muscles(copy.deepcopy(definition)) for definition in library_definitions
        if isinstance(definition, dict) and definition.get('id')}
    for day in plan_index.get('workouts', []):
        if not day.get('generalWarmupSeconds'):
            continue
        definition = day.get('generalWarmupDefinition') or {}
        source = library_definitions_by_id.get(definition.get('id'))
        if (not source or source.get('exerciseType') != 'COUNTDOWN'
                or any(definition.get(field) != source.get(field) for field in LIBRARY_DEFINITION_OWNED_FIELDS)
                or source.get('equipmentId') is not None and source['equipmentId'] not in equipment_lookup
                or any(key not in equipment_lookup for key in source.get('requiredAccessoryEquipmentIds', []))):
            issues.append(ContractIssue('general_warmup_definition_mismatch',
                'General warm-up must use an available selected COUNTDOWN library definition and its equipment.'))
    if library_definition_ids:
        provided_equipment_ids = {
            item.get("id")
            for item in provided_equipment.get("equipments", []) or []
            if isinstance(item, dict) and item.get("id")
        }
        provided_accessory_ids = {
            item.get("id")
            for item in provided_equipment.get("accessoryEquipments", []) or []
            if isinstance(item, dict) and item.get("id")
        }
        new_equipment_ids = {
            item.get("id")
            for item in plan_index.get("equipments", []) or []
            if isinstance(item, dict) and item.get("id") and item.get("id") not in provided_equipment_ids
        }
        new_accessory_ids = {
            item.get("id")
            for item in plan_index.get("accessoryEquipments", []) or []
            if isinstance(item, dict) and item.get("id") and item.get("id") not in provided_accessory_ids
        }
        if new_equipment_ids or new_accessory_ids:
            issues.append(
                ContractIssue(
                    "library_mode_created_gear",
                    "Strict exercise-library mode cannot create equipment or accessories; "
                    f"new equipment={sorted(new_equipment_ids)}, new accessories={sorted(new_accessory_ids)}.",
                )
            )

    plan_name = plan_index.get("planName")
    if not isinstance(plan_name, str) or not plan_name.strip():
        issues.append(ContractIssue("missing_plan_name", "PlanIndex is missing a non-empty planName."))

    exercises = plan_index.get("exercises", []) or []
    workouts = plan_index.get("workouts", []) or []

    for eq in plan_index.get("equipments", []) or []:
        if isinstance(eq, dict) and eq.get("id") and not _is_canonical_plan_placeholder(eq.get("id"), "equipment"):
            issues.append(
                ContractIssue("invalid_equipment_placeholder", f"Equipment id '{eq.get('id')}' is not a canonical EQUIPMENT_<number> placeholder.")
            )

    for acc in plan_index.get("accessoryEquipments", []) or []:
        if isinstance(acc, dict) and acc.get("id") and not _is_canonical_plan_placeholder(acc.get("id"), "accessory"):
            issues.append(
                ContractIssue("invalid_accessory_placeholder", f"Accessory id '{acc.get('id')}' is not a canonical ACCESSORY_<number> placeholder.")
            )

    exercise_ids: List[str] = [ex.get("id") for ex in exercises if isinstance(ex, dict) and ex.get("id")]
    if len(exercise_ids) != len(set(exercise_ids)):
        issues.append(ContractIssue("duplicate_exercise_ids", "PlanIndex has duplicate exercise IDs."))

    exercise_id_set = set(exercise_ids)

    selected_ids = (provided_equipment or {}).get("selectedExerciseDefinitionIds") or []
    if selected_ids:
        actual_ids = {exercise.get("libraryDefinitionId") for exercise in exercises if isinstance(exercise, dict)}
        if actual_ids != set(selected_ids):
            names_by_id = {
                definition["id"]: definition.get("name", "Unnamed exercise")
                for definition in library_definitions if isinstance(definition, dict) and definition.get("id")
            }
            corrections = []
            for definition_id in sorted(set(selected_ids) - actual_ids):
                corrections.append(
                    f"Missing selected exercise: {names_by_id.get(definition_id, 'Unknown exercise')} "
                    f"(libraryDefinitionId={definition_id!r}). Restore its occurrences and prescriptions from the confirmed preview."
                )
            unexpected_ids = actual_ids - set(selected_ids)
            for exercise in exercises:
                if not isinstance(exercise, dict) or exercise.get("libraryDefinitionId") not in unexpected_ids:
                    continue
                exercise_id = exercise.get("id")
                locations = [
                    workout.get("name", workout.get("id")) for workout in workouts
                    if isinstance(workout, dict) and exercise_id in (workout.get("exerciseIds") or [])
                ]
                corrections.append(
                    f"Unexpected exercise: {exercise_id!r} / {exercise.get('name', 'Unnamed exercise')} "
                    f"(libraryDefinitionId={exercise.get('libraryDefinitionId')!r}, workouts={locations}). "
                    "Correct this entry to the exercise specified at that position in the confirmed preview, "
                    "or remove it if the preview has no such occurrence; do not invent a substitution."
                )
            issues.append(ContractIssue(
                "confirmed_library_selection_mismatch",
                "PlanIndex must use exactly the selected library definitions. " + " ".join(corrections),
            ))

    for ex in exercises:
        if not isinstance(ex, dict):
            issues.append(ContractIssue("invalid_exercise_entry", "PlanIndex contains a non-object exercise entry."))
            continue
        exercise_issue_start = len(issues)
        if library_definition_ids:
            library_definition_id = ex.get("libraryDefinitionId")
            if library_definition_id not in library_definition_ids:
                issues.append(
                    ContractIssue(
                        "invalid_library_definition_reference",
                        f"Exercise '{ex.get('id') or ex.get('name') or 'Unknown'}' must select one supplied libraryDefinitionId; got {library_definition_id!r}.",
                    )
                )

        ex_id = ex.get("id")
        ex_name = ex.get("name", "Unknown")
        if ex.get("nameOverride") is not None and not isinstance(ex["nameOverride"], str):
            issues.append(ContractIssue("invalid_exercise_name_override",
                f"Exercise '{ex_name}' nameOverride must be a string or null."))
        if "shortCue" in ex and ex["shortCue"] is not None and not isinstance(ex["shortCue"], str):
            issues.append(ContractIssue("invalid_exercise_short_cue",
                f"Exercise '{ex_name}' shortCue must be a string or null."))
        if "setTextOverrides" in ex:
            issues.extend(_validate_set_text_overrides(ex["setTextOverrides"], ex_name, ex.get("numWorkSets")))
        ex_type = ex.get("exerciseType")
        try:
            timed_cues(ex)
        except ValueError as error:
            issues.append(ContractIssue("invalid_timed_cues", f"Exercise '{ex_name}': {error}"))
        try:
            heart_rate_target(ex)
        except ValueError as error:
            issues.append(ContractIssue("invalid_heart_rate_target", f"Exercise '{ex_name}': {error}"))
        if ex_type == "RUNNING":
            try:
                if not running_target(ex):
                    issues.append(ContractIssue("missing_running_target", f"Exercise '{ex_name}' requires a distance or duration."))
            except ValueError as error:
                issues.append(ContractIssue("invalid_running_target", f"Exercise '{ex_name}': {error}"))
        elif ex.get('targetPaceSecondsPerKilometer') is not None or ex.get('runningPrescription') is not None:
            issues.append(ContractIssue("invalid_running_target", f"Exercise '{ex_name}' is not a run."))
        if not ex_id:
            issues.append(ContractIssue("missing_exercise_id", f"Exercise '{ex_name}' is missing id."))
        elif not _is_canonical_plan_placeholder(ex_id, "exercise"):
            issues.append(
                ContractIssue("invalid_exercise_placeholder", f"Exercise id '{ex_id}' is not a canonical EXERCISE_<number> placeholder.")
            )
        if not ex_type:
            issues.append(ContractIssue("missing_exercise_type", f"Exercise '{ex_name}' is missing exerciseType."))
        if not ex.get("name"):
            issues.append(ContractIssue("missing_exercise_name", f"Exercise '{ex_id or 'Unknown'}' is missing name."))
        try:
            rep_counting_mode(ex)
        except ValueError as exc:
            issues.append(ContractIssue('invalid_rep_counting_mode', str(exc),
                                        exercise_id=ex_id, field='repCountingMode'))
        intra_set_rest_in_seconds = ex.get("intraSetRestInSeconds")
        definition = library_definitions_by_id.get(ex.get('libraryDefinitionId'))
        # Check the catalog, not just the (possibly edited) display name.
        canonical_name = (definition or {}).get("name") or ex_name
        for field in ("name", "nameOverride"):
            try:
                mismatch = movement_variant(canonical_name, ex.get(field))
            except ValueError as exc:
                mismatch = str(exc)
            if mismatch:
                issues.append(ContractIssue(
                    "exercise_variant_mismatch",
                    f"{ex_id}: {field} requires {mismatch}, not {canonical_name}. Select a distinct exercise definition.",
                    exercise_id=ex_id, field=field))
                break
        execution_problem = execution_semantics_problem(ex, definition)
        if execution_problem:
            issues.append(ContractIssue('execution_semantics_unresolved',
                f"Exercise '{ex_name}': {execution_problem}", exercise_id=ex_id,
                field='reviewedExecution'))
        if execution_set_mode(ex, definition) == 'single_sequence' and intra_set_rest_in_seconds is not None:
            issues.append(ContractIssue('execution_set_mode_mismatch',
                f"Exercise '{ex_name}' single_sequence execution must use null intraSetRestInSeconds; a value repeats the entire set on both sides.",
                exercise_id=ex_id, field='intraSetRestInSeconds'))
        if intra_set_rest_in_seconds is not None:
            if type(intra_set_rest_in_seconds) is not int or intra_set_rest_in_seconds < 0:
                issues.append(
                    ContractIssue(
                        "invalid_intra_set_rest",
                        f"Exercise '{ex_name}' must use a non-negative integer intraSetRestInSeconds when provided.",
                        field="intraSetRestInSeconds",
                    )
                )
        if _exercise_requires_unilateral_rest(ex, definition) and not (
            type(intra_set_rest_in_seconds) is int and intra_set_rest_in_seconds >= 0
        ):
            issues.append(
                ContractIssue(
                    "missing_unilateral_intra_set_rest",
                    f"Exercise '{ex_name}' is paired-side work and must include a non-negative intraSetRestInSeconds in the PlanIndex.",
                    field="intraSetRestInSeconds",
                )
            )
        equipment_id = ex.get("equipmentId")
        if equipment_id is not None and not _is_canonical_plan_placeholder(equipment_id, "equipment"):
            issues.append(
                ContractIssue("invalid_equipment_reference", f"Exercise '{ex_id or ex_name}' references non-canonical equipmentId '{equipment_id}'.")
            )
        is_compatible, compatibility_error = validate_equipment_exercise_type_compatibility(
            ex,
            equipment_lookup,
        )
        if not is_compatible:
            issues.append(
                ContractIssue("incompatible_equipment_exercise_type", compatibility_error)
            )
        if ex_type == "BODY_WEIGHT":
            body_weight_percentage = ex.get("bodyWeightPercentage")
            if not _has_percentage_semantics(body_weight_percentage):
                issues.append(
                    ContractIssue(
                        "missing_plan_body_weight_percentage",
                        f"Exercise '{ex_name}' must include a positive numeric bodyWeightPercentage in percentage form in the PlanIndex for BODY_WEIGHT exercises (for example 100.0, not 1.0).",
                    )
                )
            matching_equipment_ids = _equipment_ids_matching_bodyweight_targets(
                equipment_lookup,
                ex.get("targetSetPrescriptions"),
            )
            targets = ex.get('targetSetPrescriptions')
            has_added_load = isinstance(targets, list) and any(isinstance(target, dict)
                and _is_valid_prescribed_load(target.get('additionalWeight')) and target['additionalWeight'] > 0
                for target in targets)
            if has_added_load and equipment_id is None:
                issues.append(
                    ContractIssue(
                        "missing_plan_bodyweight_equipment_id",
                        f"Exercise '{ex_id}' ({ex_name}) has positive BODY_WEIGHT additionalWeight targets but no load-bearing equipment. "
                        f"Matching provided equipment: {matching_equipment_ids}. Choose a supported loadable library variant, or prescribe zero added load; "
                        "do not alter library-owned equipment fields or invent equipment.",
                    )
                )
            elif equipment_id is not None and matching_equipment_ids and equipment_id not in matching_equipment_ids:
                issues.append(
                    ContractIssue(
                        "bodyweight_equipment_id_target_mismatch",
                        f"Exercise '{ex_name}' equipmentId '{equipment_id}' does not match BODY_WEIGHT additionalWeight targets; expected one of {matching_equipment_ids}.",
                    )
                )
        elif ex_type in ("WEIGHT", "COUNTUP", "COUNTDOWN"):
            if ex.get("bodyWeightPercentage") is not None:
                issues.append(
                    ContractIssue(
                        "unexpected_plan_body_weight_percentage",
                        f"Exercise '{ex_name}' must set bodyWeightPercentage to null in the PlanIndex for non-BODY_WEIGHT exercises.",
                    )
                )
        for acc_id in ex.get("requiredAccessoryEquipmentIds") or []:
            if not _is_canonical_plan_placeholder(acc_id, "accessory"):
                issues.append(
                    ContractIssue("invalid_accessory_reference", f"Exercise '{ex_id or ex_name}' references non-canonical accessory id '{acc_id}'.")
                )

        if ex_type not in ("COUNTDOWN", "COUNTUP"):
            min_reps = ex.get("minReps")
            max_reps = ex.get("maxReps")
            if min_reps is not None and max_reps is not None and min_reps > max_reps:
                issues.append(
                    ContractIssue(
                        "invalid_rep_range",
                        f"Exercise '{ex_name}' has minReps={min_reps} greater than maxReps={max_reps}.",
                    )
                )
        else:
            expected_work_sets = ex.get("numWorkSets")
            if expected_work_sets is not None:
                if not isinstance(expected_work_sets, int) or expected_work_sets <= 0:
                    issues.append(
                        ContractIssue(
                            "invalid_timed_num_work_sets",
                            f"Exercise '{ex_name}' must use a positive integer numWorkSets for timed exercises when numWorkSets is provided.",
                        )
                    )
            rest_between_sets_seconds = ex.get("restBetweenSetsSeconds")
            if rest_between_sets_seconds is not None:
                if not isinstance(rest_between_sets_seconds, int) or rest_between_sets_seconds < 0:
                    issues.append(
                        ContractIssue(
                            "invalid_timed_rest_between_sets",
                            f"Exercise '{ex_name}' must use a non-negative integer restBetweenSetsSeconds for timed exercises when restBetweenSetsSeconds is provided.",
                        )
                    )

        target_set_prescriptions = ex.get("targetSetPrescriptions")
        expected_load_field = _load_field_for_exercise_type(ex_type)
        if target_set_prescriptions in (None, []):
            target_set_prescriptions = None
        if target_set_prescriptions is not None:
            if not isinstance(target_set_prescriptions, list):
                issues.append(
                    ContractIssue(
                        "invalid_target_set_prescriptions",
                        f"Exercise '{ex_name}' has invalid targetSetPrescriptions; expected a list of indexed work-set targets.",
                    )
                )
            elif expected_load_field is None:
                issues.append(
                    ContractIssue(
                        "unsupported_target_set_prescriptions",
                        f"Exercise '{ex_name}' uses targetSetPrescriptions but exerciseType '{ex_type}' does not support load targets.",
                    )
                )
            else:
                normalized_targets, target_issues = _normalize_target_set_prescriptions(
                    target_set_prescriptions,
                    ex_name,
                    expected_load_field,
                    allow_missing_load=(ex.get("requiresLoadCalibration") is True and (
                        ex_type == "WEIGHT" or (ex_type == "BODY_WEIGHT" and equipment_id is not None))),
                )
                issues.extend(target_issues)
                for item in normalized_targets:
                    reps = item['reps']
                    lower, upper = ex.get('minReps'), ex.get('maxReps')
                    if ((isinstance(lower, int) and reps < lower) or (isinstance(upper, int) and reps > upper)):
                        issues.append(ContractIssue('target_set_prescription_outside_rep_range',
                            f"Exercise '{ex_id}' ({ex_name}) targetSetPrescriptions workSetIndex={item['workSetIndex']} "
                            f"prescribes {reps} reps outside minReps={lower}, maxReps={upper}. "
                            'Keep each target inside the prescribed range; do not fabricate rep drop-off or silently change an agreed range.',
                            work_set_index=item['workSetIndex']))

                expected_work_sets = ex.get("numWorkSets")
                if isinstance(expected_work_sets, int) and len(target_set_prescriptions) != expected_work_sets:
                    issues.append(
                        ContractIssue(
                            "target_set_prescription_count_mismatch",
                            f"Exercise '{ex_name}' has {len(target_set_prescriptions)} targetSetPrescriptions but numWorkSets={expected_work_sets}.",
                        )
                    )

                equipment = equipment_lookup.get(equipment_id) if equipment_id else None
                if equipment and isinstance(equipment.get("type"), str):
                    selectable_weights = get_selectable_weights_for_exercise(ex_type, equipment)
                    if selectable_weights:
                        equipment_name = equipment.get("name", equipment_id)
                        equipment_type = equipment.get("type")
                        for idx, item in enumerate(normalized_targets):
                            if expected_load_field not in item:
                                continue
                            target_load = float(item[expected_load_field])
                            if target_load in selectable_weights:
                                continue
                            # Coach loads on pair-implement equipment name one
                            # implement; point the repair at the doubled total
                            # instead of the nearest unrelated total.
                            pair_total = pair_implement_total_for(
                                str(equipment_type).upper(),
                                target_load,
                                selectable_weights,
                            )
                            if pair_total is not None:
                                issues.append(
                                    ContractIssue(
                                        "unselectable_target_set_prescription_load",
                                        f"Exercise '{ex_name}' targetSetPrescriptions[{idx}] {expected_load_field}="
                                        f"{_format_contract_weight(target_load)} is a per-implement weight. Pair loads "
                                        f"are PER-PAIR TOTALS: prescribe {expected_load_field}="
                                        f"{_format_contract_weight(pair_total)} (= 2 x {_format_contract_weight(target_load)}; "
                                        f"the app displays it as '{_format_contract_weight(target_load)} x 2').",
                                    )
                                )
                                continue
                            nearest = min(selectable_weights, key=lambda val: abs(val - target_load))
                            issues.append(
                                ContractIssue(
                                    "unselectable_target_set_prescription_load",
                                    f"Exercise '{ex_name}' targetSetPrescriptions[{idx}] {expected_load_field}={_format_contract_weight(target_load)} "
                                    f"is not selectable for equipment '{equipment_name}' ({equipment_type}); nearest selectable "
                                    f"{expected_load_field} is {_format_contract_weight(nearest)}.",
                                )
                            )

        # Preserve occurrence identity for every issue, including nested target validation.
        issues[exercise_issue_start:] = [replace(issue, exercise_id=ex_id)
                                         for issue in issues[exercise_issue_start:]]

    workout_ids: List[str] = [wo.get("id") for wo in workouts if isinstance(wo, dict) and wo.get("id")]
    if len(workout_ids) != len(set(workout_ids)):
        issues.append(ContractIssue("duplicate_workout_ids", "PlanIndex has duplicate workout IDs."))

    prescription_reference_locations: Dict[str, List[str]] = {}
    for wo in workouts:
        if not isinstance(wo, dict):
            issues.append(ContractIssue("invalid_workout_entry", "PlanIndex contains a non-object workout entry."))
            continue

        wo_name = wo.get("name", "Unknown")
        wo_id = wo.get("id")
        if not wo_id:
            issues.append(ContractIssue("missing_workout_id", f"Workout '{wo_name}' is missing id."))
        elif not _is_canonical_plan_placeholder(wo_id, "workout"):
            issues.append(
                ContractIssue("invalid_workout_placeholder", f"Workout id '{wo_id}' is not a canonical WORKOUT_<number> placeholder.")
            )
        if not isinstance(wo.get("name"), str) or not str(wo.get("name")).strip():
            issues.append(
                ContractIssue(
                    "missing_workout_name",
                    f"Workout '{wo_id or 'Unknown'}' must include a non-empty name string in the PlanIndex.",
                )
            )
        exercise_ids_in_workout = wo.get("exerciseIds", []) or []
        rest_to_next = wo.get("restToNextSeconds")
        superset_groups = wo.get("supersetGroups")

        for ex_id in exercise_ids_in_workout:
            prescription_reference_locations.setdefault(ex_id, []).append(str(wo_name))
            if not _is_canonical_plan_placeholder(ex_id, "exercise"):
                issues.append(
                    ContractIssue("invalid_workout_exercise_placeholder", f"Workout '{wo_name}' references non-canonical exercise id '{ex_id}'.")
                )
            if ex_id not in exercise_id_set:
                issues.append(
                    ContractIssue(
                        "workout_references_unknown_exercise",
                        f"Workout '{wo_name}' references unknown exercise id '{ex_id}'.",
                    )
                )

        if isinstance(rest_to_next, list) and len(rest_to_next) != len(exercise_ids_in_workout):
            issues.append(
                ContractIssue(
                    "rest_to_next_length_mismatch",
                    f"Workout '{wo_name}' has restToNextSeconds length {len(rest_to_next)} but exerciseIds length {len(exercise_ids_in_workout)}.",
                )
            )

        if isinstance(rest_to_next, list):
            for idx, value in enumerate(rest_to_next):
                if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                    issues.append(
                        ContractIssue(
                            "invalid_rest_to_next_value",
                            f"Workout '{wo_name}' restToNextSeconds[{idx}] must be a non-negative integer in seconds.",
                        )
                    )

        normalized_superset_groups, superset_issues = _normalize_superset_groups(
            superset_groups,
            wo_name,
            exercise_id_set,
        )
        issues.extend(superset_issues)
        if normalized_superset_groups and not (
            isinstance(rest_to_next, list)
            and len(rest_to_next) == len(exercise_ids_in_workout)
        ):
            issues.append(
                ContractIssue(
                    "missing_superset_rest_contract",
                    f"Workout '{wo_name}' must provide one restToNextSeconds value per exercise when supersetGroups is used.",
                )
            )
        for group in normalized_superset_groups:
            start_idx = _find_subsequence(exercise_ids_in_workout, group)
            if start_idx is None:
                issues.append(
                    ContractIssue(
                        "non_contiguous_superset_group",
                        f"Workout '{wo_name}' superset group {group} must appear as a contiguous subsequence of exerciseIds.",
                    )
                )

    for exercise_id, workout_names in prescription_reference_locations.items():
        if len(workout_names) > 1:
            issues.append(
                ContractIssue(
                    "reused_exercise_prescription",
                    f"Exercise prescription '{exercise_id}' is referenced {len(workout_names)} times "
                    f"across workout occurrences {workout_names}. Emit a distinct EXERCISE_X entry "
                    "for every occurrence, including periodized phases and repeats.",
                )
            )

    for issue in recurring_prescription_issues(plan_index):
        issues.append(ContractIssue(
            issue.code,
            issue.message,
            exercise_id=issue.exercise_id,
        ))

    return issues


def validate_plan_index_contract(
    plan_index: Dict[str, Any],
    provided_equipment: Optional[Dict[str, Any]] = None,
) -> None:
    issues = _collect_contract_issues_plan_index(plan_index, provided_equipment)
    if issues:
        lines = [f"- [{it.code}] {it.message}" for it in issues]
        raise ContractValidationError("Plan contract validation failed at Step 1:\n" + "\n".join(lines), issues=issues)


def _count_work_sets(exercise: Dict[str, Any]) -> Tuple[int, List[int]]:
    exercise_type = exercise.get("exerciseType")
    target_set_type = _work_set_type_for_exercise_type(exercise_type)
    work_set_types = {target_set_type}
    if exercise_type in ("WEIGHT", "BODY_WEIGHT", "COUNTDOWN"):
        # Weighted distance-goal sets materialize as WeightedEffortSet under these types.
        work_set_types.add("WeightedEffortSet")
    sets = exercise.get("sets", []) or []

    if target_set_type is None:
        return 0, []

    work_count = 0
    rest_durations: List[int] = []

    for set_item in sets:
        if not isinstance(set_item, dict):
            continue
        set_type = set_item.get("type")
        if set_type in work_set_types:
            work_count += 1
        elif set_type == "RestSet":
            time_s = set_item.get("timeInSeconds")
            if isinstance(time_s, int):
                rest_durations.append(time_s)

    return work_count, rest_durations


def _normalize_superset_groups(
    superset_groups: Any,
    wo_name: str,
    exercise_id_set: set[str],
) -> Tuple[List[List[str]], List[ContractIssue]]:
    issues: List[ContractIssue] = []
    normalized_groups: List[List[str]] = []
    seen_members: set[str] = set()

    if superset_groups in (None, []):
        return normalized_groups, issues

    if not isinstance(superset_groups, list):
        issues.append(
            ContractIssue(
                "invalid_superset_groups",
                f"Workout '{wo_name}' supersetGroups must be a list when present.",
            )
        )
        return normalized_groups, issues

    for idx, group in enumerate(superset_groups):
        if not isinstance(group, dict):
            issues.append(
                ContractIssue(
                    "invalid_superset_group_entry",
                    f"Workout '{wo_name}' supersetGroups[{idx}] must be an object with exerciseIds.",
                )
            )
            continue
        exercise_ids = group.get("exerciseIds")
        if not isinstance(exercise_ids, list) or len(exercise_ids) < 2:
            issues.append(
                ContractIssue(
                    "invalid_superset_group_size",
                    f"Workout '{wo_name}' supersetGroups[{idx}] must contain at least two exerciseIds.",
                )
            )
            continue

        if "restSecondsByExercise" in group:
            rest_map = group["restSecondsByExercise"]
            if (
                not isinstance(rest_map, dict) or set(rest_map) != set(exercise_ids)
                or any(not isinstance(value, int) or isinstance(value, bool) or value < 0 for value in rest_map.values())
            ):
                issues.append(ContractIssue(
                    "invalid_superset_round_rest_map",
                    f"Workout '{wo_name}' supersetGroups[{idx}] must provide one non-negative integer round rest per exercise ID.",
                ))

        for key in ("roundDurationSeconds", "timeCapSeconds"):
            value = group.get(key)
            if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 1):
                issues.append(ContractIssue(
                    f"invalid_superset_{key}",
                    f"Workout '{wo_name}' supersetGroups[{idx}].{key} must be a positive integer when present.",
                ))
        cadence_mode = group.get("cadenceMode")
        if cadence_mode is not None and cadence_mode not in ("ROUND", "MEMBER"):
            issues.append(ContractIssue(
                "invalid_superset_cadence_mode",
                f"Workout '{wo_name}' supersetGroups[{idx}].cadenceMode must be ROUND or MEMBER.",
            ))
        if cadence_mode == "MEMBER" and group.get("roundDurationSeconds") is None:
            issues.append(ContractIssue(
                "superset_mode_requires_cadence",
                f"Workout '{wo_name}' supersetGroups[{idx}] uses MEMBER cadence without roundDurationSeconds.",
            ))
        if group.get("roundDurationSeconds") is not None and group.get("timeCapSeconds") is not None:
            issues.append(ContractIssue(
                "superset_mode_conflict",
                f"Workout '{wo_name}' supersetGroups[{idx}] carries both roundDurationSeconds and timeCapSeconds.",
            ))
        if group.get("amrap") and group.get("timeCapSeconds") is None:
            issues.append(ContractIssue(
                "superset_mode_amrap_requires_cap",
                f"Workout '{wo_name}' supersetGroups[{idx}] is AMRAP without timeCapSeconds.",
            ))

        normalized_group: List[str] = []
        for member in exercise_ids:
            if not _is_canonical_plan_placeholder(member, "exercise"):
                issues.append(
                    ContractIssue(
                        "invalid_superset_group_exercise_placeholder",
                        f"Workout '{wo_name}' supersetGroups[{idx}] contains non-canonical exercise id '{member}'.",
                    )
                )
                continue
            if member not in exercise_id_set:
                issues.append(
                    ContractIssue(
                        "superset_group_references_unknown_exercise",
                        f"Workout '{wo_name}' supersetGroups[{idx}] references unknown exercise id '{member}'.",
                    )
                )
                continue
            if member in seen_members:
                issues.append(
                    ContractIssue(
                        "duplicate_superset_group_member",
                        f"Workout '{wo_name}' supersetGroups reuses exercise id '{member}' across groups.",
                    )
                )
                continue
            seen_members.add(member)
            normalized_group.append(member)

        if len(normalized_group) >= 2:
            normalized_groups.append(normalized_group)

    return normalized_groups, issues


def _find_subsequence(sequence: List[str], subsequence: List[str]) -> Optional[int]:
    if not subsequence or len(subsequence) > len(sequence):
        return None
    limit = len(sequence) - len(subsequence) + 1
    for start in range(limit):
        if sequence[start:start + len(subsequence)] == subsequence:
            return start
    return None


def validate_exercise_definitions_contract(plan_index: Dict[str, Any], exercise_definitions: Dict[str, Dict[str, Any]]) -> None:
    issues: List[ContractIssue] = []

    plan_exercises = [ex for ex in (plan_index.get("exercises", []) or []) if isinstance(ex, dict)]

    for plan_ex in plan_exercises:
        ex_id = plan_ex.get("id")
        if not ex_id:
            continue

        actual = exercise_definitions.get(ex_id)
        if not isinstance(actual, dict):
            issues.append(ContractIssue("missing_exercise_definition", f"Missing emitted exercise definition for '{ex_id}'."))
            continue

        issues.extend(_collect_contract_issues_for_exercise(plan_ex, actual))

    if issues:
        lines = [f"- [{it.code}] {it.message}" for it in issues]
        raise ContractValidationError("Plan contract validation failed at Step 3:\n" + "\n".join(lines), issues=issues)


def _collect_contract_issues_for_exercise(plan_ex: Dict[str, Any], actual: Dict[str, Any]) -> List[ContractIssue]:
    issues: List[ContractIssue] = []
    ex_id = plan_ex.get("id")
    if not ex_id:
        return issues

    actual_id = actual.get("id")
    if actual_id != ex_id:
        issues.append(
            ContractIssue(
                "exercise_id_mismatch",
                f"Exercise '{ex_id}' emitted object id '{actual_id}' instead of the required '{ex_id}'.",
            )
        )

    plan_name = plan_ex.get("name")
    actual_name = actual.get("name")
    if plan_name and actual_name != plan_name:
        issues.append(
            ContractIssue(
                "exercise_name_mismatch",
                f"Exercise '{ex_id}' name mismatch: expected '{plan_name}', got '{actual_name}'.",
            )
        )

    plan_type = plan_ex.get("exerciseType")
    actual_type = actual.get("exerciseType")
    if plan_type and actual_type != plan_type:
        issues.append(
            ContractIssue(
                "exercise_type_mismatch",
                f"Exercise '{ex_id}' type mismatch: expected '{plan_type}', got '{actual_type}' (name: '{actual_name}').",
            )
        )

    try:
        if heart_rate_target(plan_ex) != heart_rate_target(actual):
            issues.append(ContractIssue("heart_rate_target_mismatch",
                f"Exercise '{ex_id}' must preserve the approved heart-rate reserve range."))
    except ValueError as error:
        issues.append(ContractIssue("invalid_heart_rate_target", str(error)))

    if plan_type == "RUNNING" and actual.get("runningPrescription") != running_target(plan_ex):
        issues.append(ContractIssue("running_prescription_mismatch",
                                    f"Exercise '{ex_id}' must preserve the approved running goal and pace."))

    progression_mode = actual.get("progressionMode")
    if progression_mode not in ("OFF", "AUTO_REGULATION", "DOUBLE_PROGRESSION"):
        issues.append(
            ContractIssue(
                "invalid_progression_mode",
                f"Exercise '{ex_id}' progressionMode must be OFF, AUTO_REGULATION or DOUBLE_PROGRESSION, got '{progression_mode}' (name: '{actual_name}').",
            )
        )

    if plan_type == "BODY_WEIGHT":
        planned_body_weight_percentage = plan_ex.get("bodyWeightPercentage")
        body_weight_percentage = actual.get("bodyWeightPercentage")
        if not _has_percentage_semantics(body_weight_percentage):
            issues.append(
                ContractIssue(
                    "missing_body_weight_percentage",
                    f"Exercise '{ex_id}' must include a positive numeric bodyWeightPercentage in percentage form for BODY_WEIGHT exercises, got {body_weight_percentage!r} (name: '{actual_name}'; use 100.0 for full bodyweight, not 1.0).",
                )
            )
        elif (
            planned_body_weight_percentage is not None
            and body_weight_percentage != planned_body_weight_percentage
        ):
            issues.append(
                ContractIssue(
                    "body_weight_percentage_mismatch",
                    f"Exercise '{ex_id}' bodyWeightPercentage mismatch: expected {planned_body_weight_percentage}, got {body_weight_percentage} (name: '{actual_name}').",
                )
            )
    else:
        if actual.get("bodyWeightPercentage") is not None:
            issues.append(
                ContractIssue(
                    "unexpected_body_weight_percentage",
                    f"Exercise '{ex_id}' must set bodyWeightPercentage to null for non-BODY_WEIGHT exercises, got {actual.get('bodyWeightPercentage')!r} (name: '{actual_name}').",
                )
            )

    try:
        if rep_counting_mode(plan_ex) != rep_counting_mode(actual):
            issues.append(ContractIssue('rep_counting_mode_mismatch',
                f"Exercise '{ex_id}' must preserve the prescribed rep unit.",
                exercise_id=ex_id, field='repCountingMode'))
    except ValueError as exc:
        issues.append(ContractIssue('invalid_rep_counting_mode', str(exc),
                                    exercise_id=ex_id, field='repCountingMode'))
    planned_intra_set_rest = plan_ex.get("intraSetRestInSeconds")
    actual_intra_set_rest = actual.get("intraSetRestInSeconds")
    execution_problem = execution_semantics_problem(plan_ex)
    if execution_problem:
        issues.append(ContractIssue('execution_semantics_unresolved',
            f"Exercise '{ex_id}': {execution_problem}", exercise_id=ex_id, field='reviewedExecution'))
    if execution_set_mode(plan_ex) == 'single_sequence' and actual_intra_set_rest is not None:
        issues.append(ContractIssue('execution_set_mode_mismatch',
            f"Exercise '{ex_id}' single_sequence execution must emit null intraSetRestInSeconds.",
            exercise_id=ex_id, field='intraSetRestInSeconds'))
    if "intraSetRestInSeconds" in plan_ex and actual_intra_set_rest != planned_intra_set_rest:
        issues.append(
            ContractIssue(
                "intra_set_rest_mismatch",
                f"Exercise '{ex_id}' intraSetRestInSeconds mismatch: expected {planned_intra_set_rest!r}, got {actual_intra_set_rest!r} (name: '{actual_name}').",
            )
        )
    if _exercise_requires_unilateral_rest(plan_ex) and not (
        type(actual_intra_set_rest) is int and actual_intra_set_rest >= 0
    ):
        issues.append(
            ContractIssue(
                "missing_unilateral_intra_set_rest",
                f"Exercise '{ex_id}' is paired-side work and must emit a non-negative intraSetRestInSeconds (name: '{actual_name}').",
            )
        )

    actual_work_sets, actual_rest_sets = _count_work_sets(actual)
    actual_sets = actual.get("sets", []) or []
    overrides = plan_ex.get("setTextOverrides")
    if isinstance(overrides, list):
        emitted_work_sets = [item for item in actual_sets if isinstance(item, dict) and item.get("type") != "RestSet"]
        for override in overrides:
            if not isinstance(override, dict):
                continue
            index = override.get("workSetIndex")
            if type(index) is not int or index < 0 or index >= len(emitted_work_sets):
                issues.append(ContractIssue("set_text_override_missing_work_set",
                    f"Exercise '{ex_id}' has no emitted work set at index {index!r} for its text override."))
                continue
            for field in ("shortCue", "fullNote"):
                if field in override and emitted_work_sets[index].get(field) != override[field]:
                    issues.append(ContractIssue("set_text_override_mismatch",
                        f"Exercise '{ex_id}' workSetIndex {index} {field} does not match the plan."))
    for profile_error in validate_exercise_type_profile(actual, plan_entry=plan_ex, require_full_shape=True):
        issues.append(ContractIssue("exercise_type_profile_mismatch", profile_error))
    seen_set_ids_in_exercise: set[str] = set()
    for idx, set_item in enumerate(actual_sets):
        if not isinstance(set_item, dict):
            continue
        set_id = set_item.get("id")
        if not _is_canonical_plan_placeholder(set_id, "set"):
            issues.append(
                ContractIssue(
                    "invalid_set_placeholder",
                    f"Exercise '{ex_id}' has non-canonical set id '{set_id}' at sets[{idx}].",
                )
            )
        elif set_id in seen_set_ids_in_exercise:
            issues.append(
                ContractIssue(
                    "duplicate_set_placeholder",
                    f"Exercise '{ex_id}' reuses set id '{set_id}' within the same exercise.",
                )
            )
        else:
            seen_set_ids_in_exercise.add(set_id)

    if plan_type not in ("COUNTDOWN", "COUNTUP"):
        plan_min = plan_ex.get("minReps")
        plan_max = plan_ex.get("maxReps")
        if plan_min is not None and actual.get("minReps") != plan_min:
            issues.append(
                ContractIssue(
                    "min_reps_mismatch",
                    f"Exercise '{ex_id}' minReps mismatch: expected {plan_min}, got {actual.get('minReps')} (name: '{actual_name}').",
                )
            )
        if plan_max is not None and actual.get("maxReps") != plan_max:
            issues.append(
                ContractIssue(
                    "max_reps_mismatch",
                    f"Exercise '{ex_id}' maxReps mismatch: expected {plan_max}, got {actual.get('maxReps')} (name: '{actual_name}').",
                )
            )

    plan_equipment_id = plan_ex.get("equipmentId")
    for field in ("nameOverride", "notes", "generateWarmUpSets", "progressionMode", "requiresLoadCalibration", "shortCue", "timedCues"):
        if field in plan_ex and actual.get(field) != plan_ex[field]:
            issues.append(ContractIssue(
                "exercise_guidance_mismatch",
                f"Exercise '{ex_id}' {field} must preserve the plan value {plan_ex[field]!r}.",
            ))
    if "equipmentId" in plan_ex and actual.get("equipmentId") != plan_equipment_id:
        issues.append(
            ContractIssue(
                "equipment_id_mismatch",
                f"Exercise '{ex_id}' equipmentId mismatch: expected {plan_equipment_id!r}, got {actual.get('equipmentId')!r} (name: '{actual_name}').",
            )
        )

    plan_accessory = plan_ex.get("requiredAccessoryEquipmentIds")
    if isinstance(plan_accessory, list):
        actual_accessory = actual.get("requiredAccessoryEquipmentIds") or []
        if sorted(actual_accessory) != sorted(plan_accessory):
            issues.append(
                ContractIssue(
                    "required_accessory_mismatch",
                    f"Exercise '{ex_id}' requiredAccessoryEquipmentIds mismatch: expected {plan_accessory}, got {actual_accessory} (name: '{actual_name}').",
                )
            )

    if "exerciseCategory" in plan_ex and actual.get("exerciseCategory") != plan_ex.get("exerciseCategory"):
        issues.append(
            ContractIssue(
                "exercise_category_mismatch",
                f"Exercise '{ex_id}' exerciseCategory mismatch: expected {plan_ex.get('exerciseCategory')!r}, got {actual.get('exerciseCategory')!r} (name: '{actual_name}').",
            )
        )

    if isinstance(plan_ex.get("muscleGroups"), list):
        actual_muscle_groups = actual.get("muscleGroups")
        if actual_muscle_groups != plan_ex.get("muscleGroups"):
            issues.append(
                ContractIssue(
                    "muscle_groups_mismatch",
                    f"Exercise '{ex_id}' muscleGroups mismatch: expected {plan_ex.get('muscleGroups')}, got {actual_muscle_groups} (name: '{actual_name}').",
                )
            )

    if isinstance(plan_ex.get("secondaryMuscleGroups"), list):
        actual_secondary_muscle_groups = actual.get("secondaryMuscleGroups")
        if actual_secondary_muscle_groups != plan_ex.get("secondaryMuscleGroups"):
            issues.append(
                ContractIssue(
                    "secondary_muscle_groups_mismatch",
                    f"Exercise '{ex_id}' secondaryMuscleGroups mismatch: expected {plan_ex.get('secondaryMuscleGroups')}, got {actual_secondary_muscle_groups} (name: '{actual_name}').",
                )
            )

    expected_work_sets = plan_ex.get("numWorkSets")
    expected_rest_between = plan_ex.get("restBetweenSetsSeconds")
    expected_load_field = _load_field_for_exercise_type(plan_type)

    target_set_prescriptions = plan_ex.get("targetSetPrescriptions")
    if isinstance(target_set_prescriptions, list) and target_set_prescriptions and expected_load_field is not None:
        target_set_type = _work_set_type_for_exercise_type(plan_type)
        normalized_targets, target_issues = _normalize_target_set_prescriptions(
            target_set_prescriptions,
            ex_id,
            expected_load_field,
            allow_missing_load=(plan_ex.get("requiresLoadCalibration") is True and (
                plan_type == "WEIGHT" or (plan_type == "BODY_WEIGHT" and plan_equipment_id is not None))),
        )
        issues.extend(target_issues)
        actual_work_set_items = [
            set_item for set_item in actual_sets
            if isinstance(set_item, dict) and set_item.get("type") == target_set_type
        ]
        if len(actual_work_set_items) != len(target_set_prescriptions):
            issues.append(
                ContractIssue(
                    "target_set_prescription_emit_count_mismatch",
                    f"Exercise '{ex_id}' emitted {len(actual_work_set_items)} work sets but plan targetSetPrescriptions has {len(target_set_prescriptions)} items.",
                )
            )
        elif not target_issues:
            actual_work_set_by_index = {
                idx: set_item for idx, set_item in enumerate(actual_work_set_items)
            }
            for target_item in sorted(normalized_targets, key=lambda item: item["workSetIndex"]):
                work_set_index = target_item["workSetIndex"]
                actual_set = actual_work_set_by_index.get(work_set_index)
                if actual_set is None:
                    issues.append(
                        ContractIssue(
                            "target_set_prescription_missing_work_set_index",
                            f"Exercise '{ex_id}' is missing emitted work set for workSetIndex {work_set_index}.",
                        )
                    )
                    continue
                if actual_set.get("reps") != target_item.get("reps"):
                    issues.append(
                        ContractIssue(
                            "target_set_prescription_reps_mismatch",
                            f"Exercise '{ex_id}' workSetIndex {work_set_index} reps mismatch: expected {target_item.get('reps')}, got {actual_set.get('reps')} (name: '{actual_name}').",
                        )
                    )
                for field in ("shortCue", "fullNote"):
                    if field in target_item and actual_set.get(field) != target_item[field]:
                        issues.append(ContractIssue("target_set_text_mismatch",
                            f"Exercise '{ex_id}' workSetIndex {work_set_index} {field} mismatch."))
                if expected_load_field not in target_item:
                    if plan_ex.get("requiresLoadCalibration") is not True or actual_set.get(expected_load_field) != 0:
                        issues.append(ContractIssue(
                            "calibration_placeholder_mismatch",
                            f"Exercise '{ex_id}' workSetIndex {work_set_index} must use the app's zero placeholder under native load calibration.",
                        ))
                    continue
                actual_load = actual_set.get(expected_load_field)
                expected_load = target_item.get(expected_load_field)
                if actual_load != expected_load:
                    issues.append(
                        ContractIssue(
                            "target_set_prescription_load_mismatch",
                            f"Exercise '{ex_id}' workSetIndex {work_set_index} {expected_load_field} mismatch: expected {expected_load}, got {actual_load} (name: '{actual_name}').",
                        )
                    )

    if isinstance(expected_work_sets, int) and expected_work_sets >= 0:
        if actual_work_sets != expected_work_sets:
            issues.append(
                ContractIssue(
                    "work_set_count_mismatch",
                    f"Exercise '{ex_id}' work set count mismatch: expected {expected_work_sets}, got {actual_work_sets} (name: '{actual_name}').",
                )
            )

    if isinstance(expected_rest_between, int) and actual_work_sets > 1:
        expected_rest_count = actual_work_sets - 1
        if len(actual_rest_sets) != expected_rest_count:
            issues.append(
                ContractIssue(
                    "rest_between_sets_count_mismatch",
                    f"Exercise '{ex_id}' must emit exactly {expected_rest_count} RestSet entries for {actual_work_sets} work sets, got {len(actual_rest_sets)} (name: '{actual_name}').",
                )
            )
        else:
            invalid = [x for x in actual_rest_sets if x != expected_rest_between]
            if invalid:
                issues.append(
                    ContractIssue(
                        "rest_between_sets_mismatch",
                        f"Exercise '{ex_id}' has restSet values {actual_rest_sets}, expected all {expected_rest_between} (name: '{actual_name}').",
                    )
                )

    return issues


def validate_single_exercise_definition_contract(plan_entry: Dict[str, Any], exercise_definition: Dict[str, Any]) -> None:
    issues = _collect_contract_issues_for_exercise(plan_entry, exercise_definition)
    if issues:
        lines = [f"- [{it.code}] {it.message}" for it in issues]
        raise ContractValidationError("Plan contract validation failed at Step 3:\n" + "\n".join(lines), issues=issues)


def _collect_referenced_exercise_ids_from_structure(workout_structure: Dict[str, Any]) -> List[str]:
    refs: List[str] = []
    for component in (workout_structure.get("workoutComponents", []) or []):
        if not isinstance(component, dict):
            continue
        ctype = component.get("componentType")
        if ctype == "Exercise":
            ex_id = component.get("exerciseId")
            if ex_id:
                refs.append(ex_id)
        elif ctype == "Superset":
            for ex_id in (component.get("exerciseIds", []) or []):
                if ex_id:
                    refs.append(ex_id)
    return refs


def _extract_superset_groups_from_structure(workout_structure: Dict[str, Any]) -> List[List[str]]:
    groups: List[List[str]] = []
    for component in (workout_structure.get("workoutComponents", []) or []):
        if not isinstance(component, dict):
            continue
        if component.get("componentType") != "Superset":
            continue
        exercise_ids = [
            ex_id for ex_id in (component.get("exerciseIds", []) or [])
            if isinstance(ex_id, str) and ex_id
        ]
        if exercise_ids:
            groups.append(exercise_ids)
    return groups


def _extract_superset_rest_maps_from_structure(
    workout_structure: Dict[str, Any],
) -> Dict[Tuple[str, ...], Any]:
    rest_maps: Dict[Tuple[str, ...], Any] = {}
    for component in (workout_structure.get("workoutComponents", []) or []):
        if not isinstance(component, dict) or component.get("componentType") != "Superset":
            continue
        exercise_ids = component.get("exerciseIds", []) or []
        if all(isinstance(ex_id, str) and ex_id for ex_id in exercise_ids):
            rest_maps[tuple(exercise_ids)] = component.get("restSecondsByExercise")
    return rest_maps


def _extract_superset_modes_from_structure(
    workout_structure: Dict[str, Any],
) -> Dict[Tuple[str, ...], Any]:
    modes: Dict[Tuple[str, ...], Any] = {}
    for component in (workout_structure.get("workoutComponents", []) or []):
        if not isinstance(component, dict) or component.get("componentType") != "Superset":
            continue
        exercise_ids = component.get("exerciseIds", []) or []
        if all(isinstance(ex_id, str) and ex_id for ex_id in exercise_ids):
            modes[tuple(exercise_ids)] = component.get("cadenceMode")
    return modes


def validate_workout_structures_contract(
    plan_index: Dict[str, Any],
    workout_structures: Dict[str, Dict[str, Any]],
    exercise_definitions: Dict[str, Dict[str, Any]],
) -> None:
    issues: List[ContractIssue] = []

    known_exercise_ids = set(exercise_definitions.keys())
    workouts = [wo for wo in (plan_index.get("workouts", []) or []) if isinstance(wo, dict)]

    for wo in workouts:
        wo_id = wo.get("id")
        wo_name = wo.get("name", wo_id or "Unknown")
        if not wo_id:
            continue

        structure = workout_structures.get(wo_id)
        if not isinstance(structure, dict):
            issues.append(
                ContractIssue(
                    "missing_workout_structure",
                    f"Missing emitted workout structure for workout '{wo_name}' ({wo_id}).",
                )
            )
            continue

        if "workoutMetadata" not in structure or "workoutComponents" not in structure:
            issues.append(
                ContractIssue(
                    "invalid_workout_structure_shape",
                    f"Workout '{wo_name}' ({wo_id}) must include workoutMetadata and workoutComponents.",
                )
            )
            continue
        metadata = structure.get("workoutMetadata", {})
        metadata_name = metadata.get("name") if isinstance(metadata, dict) else None
        if wo_name and metadata_name != wo_name:
            issues.append(
                ContractIssue(
                    "workout_name_mismatch",
                    f"Workout '{wo_name}' ({wo_id}) metadata name mismatch: expected '{wo_name}', got '{metadata_name}'.",
                )
            )

        refs = _collect_referenced_exercise_ids_from_structure(structure)
        expected = [x for x in (wo.get("exerciseIds", []) or []) if x]
        expected_superset_groups, superset_issues = _normalize_superset_groups(
            wo.get("supersetGroups"),
            wo_name,
            set(expected),
        )
        issues.extend(superset_issues)

        missing = sorted(set(expected) - set(refs))
        extra = sorted(set(refs) - set(expected))
        if missing:
            issues.append(
                ContractIssue(
                    "workout_structure_missing_exercise_refs",
                    f"Workout '{wo_name}' ({wo_id}) missing exercise refs: {missing}.",
                )
            )
        if extra:
            issues.append(
                ContractIssue(
                    "workout_structure_extra_exercise_refs",
                    f"Workout '{wo_name}' ({wo_id}) has unexpected exercise refs: {extra}.",
                )
            )

        ordered_refs = [x for x in refs if x in expected]
        if ordered_refs != expected:
            issues.append(
                ContractIssue(
                    "workout_exercise_order_mismatch",
                    f"Workout '{wo_name}' ({wo_id}) exercise order mismatch: expected {expected}, got {ordered_refs}.",
                )
            )

        actual_superset_groups = _extract_superset_groups_from_structure(structure)
        if actual_superset_groups != expected_superset_groups:
            issues.append(
                ContractIssue(
                    "workout_superset_group_mismatch",
                    f"Workout '{wo_name}' ({wo_id}) superset groups mismatch: expected {expected_superset_groups}, got {actual_superset_groups}.",
                )
            )

        actual_modes = _extract_superset_modes_from_structure(structure)
        for group_spec in wo.get("supersetGroups", []) or []:
            if not isinstance(group_spec, dict) or group_spec.get("cadenceMode") is None:
                continue
            group = group_spec.get("exerciseIds", []) or []
            actual_mode = actual_modes.get(tuple(group))
            if actual_mode != group_spec["cadenceMode"]:
                issues.append(
                    ContractIssue(
                        "workout_superset_cadence_mode_mismatch",
                        f"Workout '{wo_name}' ({wo_id}) superset {group} cadence mode mismatch: "
                        f"expected {group_spec['cadenceMode']}, got {actual_mode}.",
                    )
                )

        rest_to_next = wo.get("restToNextSeconds")
        if (
            expected_superset_groups
            and not superset_issues
            and isinstance(rest_to_next, list)
            and len(rest_to_next) == len(expected)
        ):
            actual_rest_maps = _extract_superset_rest_maps_from_structure(structure)
            for group_spec in wo.get("supersetGroups", []):
                group = group_spec["exerciseIds"]
                expected_rest_map = superset_rest_map(wo, group_spec)
                actual_rest_map = actual_rest_maps.get(tuple(group))
                if actual_rest_map != expected_rest_map:
                    issues.append(
                        ContractIssue(
                            "workout_superset_rest_mismatch",
                            f"Workout '{wo_name}' ({wo_id}) superset {group} rest map mismatch: expected {expected_rest_map}, got {actual_rest_map}.",
                        )
                    )

        if (
            isinstance(rest_to_next, list) and len(rest_to_next) == len(expected)
            and all(isinstance(value, int) and not isinstance(value, bool) and value >= 0 for value in rest_to_next)
            and not superset_issues
            and all(_find_subsequence(expected, group) is not None for group in expected_superset_groups)
        ):
            groups_by_first = {
                group["exerciseIds"][0]: group
                for group in wo.get("supersetGroups", []) or []
                if isinstance(group, dict) and group.get("exerciseIds")
            }
            expected_components = []
            index = 0
            while index < len(expected):
                group = groups_by_first.get(expected[index])
                if group:
                    members = group["exerciseIds"]
                    expected_components.append(("Superset", tuple(members)))
                    index += len(members)
                    # Legacy plans used this value only for round recovery.
                    outer_rest = rest_to_next[index - 1] if "restSecondsByExercise" in group else 0
                else:
                    expected_components.append(("Exercise", expected[index]))
                    outer_rest = rest_to_next[index]
                    index += 1
                if outer_rest > 0 and index < len(expected):
                    expected_components.append(("Rest", outer_rest))
            actual_components = []
            for component in structure.get("workoutComponents", []):
                kind = component.get("componentType")
                value = (
                    tuple(component.get("exerciseIds", [])) if kind == "Superset"
                    else component.get("exerciseId") if kind == "Exercise"
                    else component.get("timeInSeconds")
                )
                actual_components.append((kind, value))
            if actual_components != expected_components:
                issues.append(ContractIssue(
                    "workout_transition_rest_mismatch",
                    f"Workout '{wo_name}' ({wo_id}) components/rest placement mismatch: expected {expected_components}, got {actual_components}.",
                ))

        for ex_id in refs:
            if ex_id not in known_exercise_ids:
                issues.append(
                    ContractIssue(
                        "workout_references_unknown_emitted_exercise",
                        f"Workout '{wo_name}' ({wo_id}) references unknown emitted exercise '{ex_id}'.",
                    )
                )

    if issues:
        lines = [f"- [{it.code}] {it.message}" for it in issues]
        raise ContractValidationError("Plan contract validation failed at Step 4:\n" + "\n".join(lines))


def validate_assembled_workout_contract(plan_index, workout_store):
    """Recheck prescriptions and component placement after JSON repair."""
    from .domain_ops import general_warmup_exercises, general_warmup_matches
    warmups = general_warmup_exercises(plan_index)
    exercises = {}
    structures = {}
    for workout in workout_store.get("workouts", []):
        components = []
        emitted_components = workout.get('workoutComponents', [])
        warmup = warmups.get(workout['id'])
        if warmup:
            seconds = warmup['sets'][0]['timeInMillis'] // 1000
            definition = next(day['generalWarmupDefinition'] for day in plan_index['workouts'] if day['id'] == workout['id'])
            if (not emitted_components or not general_warmup_matches(
                    emitted_components[0], warmup['id'], seconds, definition,
                    warmup['sets'][0]['autoStart'])
                    or len(emitted_components) > 1 and emitted_components[1].get('type') == 'Rest'):
                raise ContractValidationError('General warm-up must match the approved first timer with no following rest.')
            emitted_components = emitted_components[1:]
        for component in emitted_components:
            kind = component.get("type")
            if kind == "Exercise":
                exercises[component["id"]] = component
                components.append({"componentType": kind, "exerciseId": component["id"]})
            elif kind == "Superset":
                members = component.get("exercises", [])
                exercises.update({exercise["id"]: exercise for exercise in members})
                components.append({
                    "componentType": kind, "exerciseIds": [exercise["id"] for exercise in members],
                    "restSecondsByExercise": component.get("restSecondsByExercise"),
                    "cadenceMode": component.get("cadenceMode"),
                })
            else:
                components.append({"componentType": kind, "timeInSeconds": component.get("timeInSeconds")})
        structures[workout["id"]] = {
            "workoutMetadata": {"name": workout.get("name")}, "workoutComponents": components,
        }
    validate_exercise_definitions_contract(plan_index, exercises)
    validate_workout_structures_contract(plan_index, structures, exercises)


def _canonicalize_ids_for_parity(value: Any, key: Optional[str] = None) -> Any:
    id_keys = {
        "id",
        "equipmentId",
        "exerciseId",
        "previousVersionId",
        "nextVersionId",
        "polarDeviceId",
        "workoutPlanId",
        "recurringSessionId",
        "recurringExerciseId",
    }
    id_list_keys = {
        "requiredAccessoryEquipmentIds",
        "exerciseIds",
        "workoutIds",
        "includedWorkoutGlobalIds",
    }

    if isinstance(value, dict):
        if key == "restSecondsByExercise":
            return {
                "__id_map_values__": sorted(
                    [_canonicalize_ids_for_parity(v) for _, v in value.items()],
                    key=lambda x: str(x),
                )
            }
        out: Dict[str, Any] = {}
        for k, v in value.items():
            if k in id_keys:
                out[k] = "__ID__" if v is not None else None
            elif k == "globalId":
                out[k] = "__GLOBAL_ID__" if v is not None else None
            elif k in id_list_keys and isinstance(v, list):
                out[k] = ["__ID__" for _ in v]
            else:
                out[k] = _canonicalize_ids_for_parity(v, key=k)
        return out

    if isinstance(value, list):
        return [_canonicalize_ids_for_parity(v, key=key) for v in value]

    return value


def validate_uuid_conversion_parity(placeholder_store: Dict[str, Any], uuid_store: Dict[str, Any]) -> None:
    before = _canonicalize_ids_for_parity(placeholder_store)
    after = _canonicalize_ids_for_parity(uuid_store)
    if before != after:
        raise ContractValidationError(
            "Plan contract validation failed at Step 7:\n"
            "- [uuid_conversion_parity_mismatch] Non-ID fields changed during placeholder->UUID conversion."
        )
