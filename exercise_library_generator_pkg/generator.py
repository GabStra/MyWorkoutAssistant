from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
from datetime import datetime
from pathlib import Path
from threading import BoundedSemaphore, Event
from typing import Any, Callable

import httpx
from jsonschema import ValidationError as JsonSchemaValidationError
from jsonschema import validate as validate_json_schema
from openai import OpenAI

from .inventory_cache import InventoryCache, _digest, scoped_equipment
from workout_generator_pkg.exercise_naming import contains_programming, definition_name
from workout_generator_pkg.api_client import (
    json_call_chat_max_with_loading,
    json_call_reasoner_only_with_loading,
)
from workout_generator_pkg.cli import load_equipment_from_file, test_connection
from workout_generator_pkg.constants import DEEPSEEK_MODEL
from workout_generator_pkg.muscle_roles import AGGREGATE_MUSCLE_TAGS, MUSCLE_ROLE_GUIDANCE
from workout_generator_pkg.domain_ops import (
    build_exercise_definition_id,
    fix_muscle_groups,
    format_equipment_for_llm,
)
from workout_generator_pkg.interactive_shell import _resolve_api_key
from workout_generator_pkg.llm_config import llm_session_headers, resolve_llm_endpoint
from workout_generator_pkg.json_patching import (
    apply_json_patch,
    collect_changed_json_paths,
    validate_changed_paths_scope,
    validate_patch_operations_scope,
)


def _completed_futures(futures, stage: str):
    pending = set(futures)
    total = len(pending)
    started = time.monotonic()
    while pending:
        completed, pending = wait(pending, timeout=30.0, return_when=FIRST_COMPLETED)
        if not completed:
            print(
                f"{stage}: waiting; {total - len(pending)}/{total} complete, "
                f"{len(pending)} remaining, elapsed {time.monotonic() - started:.0f}s.",
                flush=True,
            )
        yield from completed

EXERCISE_TYPES = {"WEIGHT", "BODY_WEIGHT", "COUNTDOWN", "COUNTUP"}
LIBRARY_REVIEW_BATCH_SIZE = 20
CandidateKey = tuple[str, str, str | None, tuple[str, ...]]
EXERCISE_CATEGORIES = {"HEAVY_COMPOUND", "MODERATE_COMPOUND", "ISOLATION"}
EXECUTION_MODES = {"REPETITIONS", "TARGET_DURATION", "OPEN_DURATION"}
RESISTANCE_MODES = {"BODY_WEIGHT", "EXTERNAL_LOAD", "BODY_WEIGHT_PLUS_LOAD"}
JOINT_DEMANDS = {"SINGLE_JOINT", "MULTI_JOINT", "STATIC_OR_CYCLIC"}
LOADING_DEMANDS = {"LOW", "MODERATE", "HIGH"}
INVENTORY_CANDIDATE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "name",
        "exerciseType",
        "equipmentId",
        "bodyWeightPercentage",
        "requiredAccessoryEquipmentIds",
        "executionMode",
        "resistanceMode",
        "movementKey",
        "exerciseCategory",
        "requiredCapabilities",
        "implementUsage",
        "jointDemand",
        "loadingDemand",
        "warmupDemand",
    ],
    "properties": {
        "name": {"type": "string", "minLength": 1},
        "exerciseType": {"type": "string", "enum": sorted(EXERCISE_TYPES)},
        "equipmentId": {"type": ["string", "null"]},
        "bodyWeightPercentage": {
            "type": ["number", "null"],
            "exclusiveMinimum": 1,
            "maximum": 100,
        },
        "requiredAccessoryEquipmentIds": {
            "type": "array",
            "items": {"type": "string"},
            "uniqueItems": True,
        },
        "executionMode": {"type": "string", "enum": sorted(EXECUTION_MODES)},
        "resistanceMode": {"type": "string", "enum": sorted(RESISTANCE_MODES)},
        "movementKey": {"type": "string", "minLength": 1},
        "exerciseCategory": {
            "type": ["string", "null"],
            "enum": sorted(EXERCISE_CATEGORIES) + [None],
        },
        "requiredCapabilities": {
            "type": "array",
            "items": {"type": "string", "minLength": 1},
            "uniqueItems": True,
        },
        "implementUsage": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["equipmentId", "quantity"],
                "properties": {
                    "equipmentId": {"type": "string", "minLength": 1},
                    "quantity": {"type": "integer", "minimum": 1},
                },
            },
        },
        "jointDemand": {"type": "string", "enum": sorted(JOINT_DEMANDS)},
        "loadingDemand": {"type": "string", "enum": sorted(LOADING_DEMANDS)},
        "warmupDemand": {"type": "string", "enum": sorted(LOADING_DEMANDS)},
    },
}
MUSCLE_GROUPS = {
    "FRONT_ABS", "FRONT_ADDUCTORS", "FRONT_ANKLES", "FRONT_BICEPS",
    "FRONT_CALVES", "FRONT_CHEST", "FRONT_DELTOIDS", "FRONT_FEET",
    "FRONT_FOREARM", "FRONT_HANDS", "FRONT_KNEES", "FRONT_NECK",
    "FRONT_OBLIQUES", "FRONT_QUADRICEPS", "FRONT_TIBIALIS",
    "FRONT_TRAPEZIUS", "FRONT_TRICEPS", "BACK_ADDUCTORS", "BACK_ANKLES",
    "BACK_CALVES", "BACK_DELTOIDS", "BACK_FEET", "BACK_FOREARM",
    "BACK_GLUTEAL", "BACK_HAMSTRING", "BACK_HANDS", "BACK_LOWER_BACK",
    "BACK_NECK", "BACK_TRAPEZIUS", "BACK_TRICEPS", "BACK_UPPER_BACK",
}

INVENTORY_SYSTEM_PROMPT = """You are the exercise-inventory planner used by MyWorkoutAssistant.
Enumerate a comprehensive library of distinct, practical exercises possible with the supplied
equipment and accessories. Do not include exercises that require none of the supplied equipment
or accessories. Do not invent equipment. Do not multiply entries for tempo, rep scheme, load,
stance width, minor grip changes,
or arbitrary renaming. Create a separate entry when the movement, exerciseType, or primary
equipment genuinely changes. Accessories belong in requiredAccessoryEquipmentIds, never in
equipmentId. Return JSON only as {"exercises": [...]}. Each entry must contain name,
exerciseType, equipmentId, bodyWeightPercentage, and requiredAccessoryEquipmentIds. Use exact
equipment IDs. WEIGHT uses bodyWeightPercentage null. BODY_WEIGHT uses a movement-specific
estimate from greater than 1 through 100 of the user's body mass that acts as effective resistance.
Do not default every movement to 100: use 100 only when substantially the entire body mass is
supported against gravity, and lower values when limbs or external supports bear part of the mass.
Estimate each distinct movement independently. BODY_WEIGHT normally uses null equipmentId unless
the equipment is the primary
load-bearing implement. `Dumbbell Pair` always means two dumbbells and `Single Dumbbell` always
means exactly one; never use the ambiguous equipment label `Dumbbells`. Also return executionMode
(REPETITIONS, TARGET_DURATION, or OPEN_DURATION),
resistanceMode (BODY_WEIGHT, EXTERNAL_LOAD, or BODY_WEIGHT_PLUS_LOAD), a stable descriptive
movementKey shared only by biomechanically equivalent movements, and exerciseCategory using the
allowed app enum or null for timed activities. Derive physical requirements from the actual
execution setup, support contacts, and resistance path, not individual words in the name.
Declare every mandatory requiredCapability even when unavailable; never omit a requirement
to make a candidate fit the inventory. Also declare requiredCapabilities, implementUsage
with exact equipment/accessory IDs and physical quantity, jointDemand, loadingDemand, and
warmupDemand using the supplied closed enums. Every physical implement or special capability
needed for safe execution must be declared. Omit an exercise if any requirement is unavailable.
COUNTDOWN and COUNTUP are only for genuinely time-based activities.
Inventory compatibility rule: CARDIO_MACHINE is primary equipment for COUNTUP/COUNTDOWN only.
Other load-bearing primary equipment types are valid for WEIGHT/BODY_WEIGHT and for externally
loaded COUNTUP/COUNTDOWN movements. Cardio machines are not accessories and must never appear in
requiredAccessoryEquipmentIds. A WEIGHTVEST may appear there as additional load on another
primary movement."""

AUDIT_SYSTEM_PROMPT = """Audit an exercise inventory for material omissions. Return JSON only as
{"exercises": [...]}, containing only missing distinct exercises that are possible with the
supplied equipment. Follow the same structural fields and exact IDs. Do not return duplicates,
cosmetic variations, programming variants, or exercises requiring unavailable equipment."""

DEFINITION_SYSTEM_PROMPT = """Emit one canonical MyWorkoutAssistant ExerciseDefinition as JSON.
Preserve name, exerciseType, equipmentId, bodyWeightPercentage, and
requiredAccessoryEquipmentIds exactly from the candidate. Add a non-empty muscleGroups array.
Include all directly trained target regions and meaningfully loaded secondaryMuscleGroups; use
an empty array when no additional region is materially trained. Core bracing, posture, grip, and
balance alone do not make a region primary or secondary. Do not list joints, hands, feet, or
generic contact points as muscles. FRONT_ and BACK_ identify regions on the app's front/back
anatomical maps; select only regions genuinely trained by the movement and never pad an array
with incidental regions. Add
exerciseCategory. exerciseCategory must be exactly HEAVY_COMPOUND,
MODERATE_COMPOUND, or ISOLATION for WEIGHT/BODY_WEIGHT and null for COUNTUP/COUNTDOWN. The exact
primary-muscle property name is muscleGroups, not primaryMuscleGroups. Do not include instructions,
notes, sets, reps, loads, rests, progression, placement notes, or workout programming. Use only
valid muscle enum values supplied by the user. Return the definition object directly, without an
exerciseDefinition or exerciseDefinitions wrapper.""" + "\n" + MUSCLE_ROLE_GUIDANCE

MUSCLE_PATCH_PATHS = {"/muscleGroups", "/secondaryMuscleGroups"}
CONTENT_AUTHORITY_PATCH_PATHS = {
    "/muscleGroups",
    "/secondaryMuscleGroups",
    "/exerciseCategory",
}
CONTENT_AUTHORITY_VERSION = 11
CONTENT_AUTHORITY_BATCH_SIZE = 3
DEFINITION_EMISSION_BATCH_SIZE = 4
CONTENT_AUTHORITY_CHECKS = {
    "movementIdentity",
    "primaryMuscles",
    "secondaryMuscles",
    "exerciseCategory",
}
NON_MUSCLE_PRIMARY_GROUPS = {
    "FRONT_ANKLES", "BACK_ANKLES", "FRONT_FEET", "BACK_FEET",
    "FRONT_HANDS", "BACK_HANDS", "FRONT_KNEES",
}
SEMANTIC_REVIEW_PATCH_PATHS = {
    "/name",
    "/muscleGroups",
    "/secondaryMuscleGroups",
}
SEMANTIC_REVIEW_BATCH_SIZE = 20
MAX_SEMANTIC_DISCARD_FRACTION = 0.50
CAPABILITY_CONFIDENCE_LEVELS = {"HIGH", "MEDIUM", "LOW"}
CAPABILITY_NAME_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]*$")
EQUIPMENT_CAPABILITY_CATALOG = {
    "ADJUSTABLE_BENCH", "ADJUSTABLE_PULLEY", "ADJUSTABLE_WEIGHT",
    "ANKLE_STRAP_ATTACHMENT", "BENCH", "CARDIO_STATIONARY", "CORE_ROLLER",
    "DECLINE_BENCH", "DIP_HANDLES", "FLAT_BENCH", "GYMNASTIC_RINGS",
    "HIGH_PULLEY", "INCLINE_BENCH", "LOADABLE_BAR", "LOADABLE_PLATES",
    "LOW_PULLEY", "MUSCLE_UP_CLEARANCE", "NORDIC_CURL_SUPPORT", "PULL_UP_BAR",
    "RACKED_BAR_SUPPORT", "ROPE_ATTACHMENT", "ROW_FOOT_BRACE",
    "SINGLE_HANDLE_ATTACHMENT", "STRAIGHT_BAR_ATTACHMENT", "SUPPORTS_PLATES",
    "THIGH_HOLD_DOWN", "ANKLE_RESTRAINT", "HUMAN_HANDOFF_SUPPORT",
    "OVER_IMPLEMENT_TRANSITION_CLEARANCE", "WIDE_BAR_ATTACHMENT",
    "SECOND_CABLE_STATION", "DUAL_HANDLE_SUPPLY",
    "IMPACT_RATED_PLATFORM", "ROLLER_FOOT_STRAPS",
    "STANDING_RATED_PLATFORM", "LANDMINE_ATTACHMENT", "UPPER_ARM_PAD",
}
PULLEY_POSITION_CAPABILITIES = {"HIGH_PULLEY", "LOW_PULLEY", "ADJUSTABLE_PULLEY"}
CABLE_ATTACHMENT_CAPABILITIES = {
    "SINGLE_HANDLE_ATTACHMENT",
    "ROPE_ATTACHMENT",
    "STRAIGHT_BAR_ATTACHMENT",
    "WIDE_BAR_ATTACHMENT",
    "ANKLE_STRAP_ATTACHMENT",
}
ADDITIONAL_LOAD_EQUIPMENT_TYPES = {"WEIGHTVEST"}
CAPABILITY_IMPLICATIONS = {
    "LOADABLE_BAR": {"ADJUSTABLE_WEIGHT"},
    "SUPPORTS_PLATES": {"ADJUSTABLE_WEIGHT"},
    "ADJUSTABLE_BENCH": {"FLAT_BENCH", "INCLINE_BENCH"},
    "NORDIC_CURL_SUPPORT": {"ANKLE_RESTRAINT", "THIGH_HOLD_DOWN"},
    "MUSCLE_UP_CLEARANCE": {"OVER_IMPLEMENT_TRANSITION_CLEARANCE"},
}

# These describe how resistance can be changed, not equipment required to execute
# one occurrence of an exercise. They must never make a definition infeasible.
PROGRAMMING_ONLY_CAPABILITIES = {
    "ADJUSTABLE_WEIGHT",
    "LOADABLE_BAR",
    "LOADABLE_PLATES",
    "SUPPORTS_PLATES",
}

CAPABILITY_SEMANTICS = {
    "ADJUSTABLE_PULLEY": "Variable height. High and low endpoints require separate evidence.",
    "ADJUSTABLE_WEIGHT": "Programming convenience only; never mandatory to execute one set.",
    "LOADABLE_BAR": "The implement accepts external load; never itself an execution prerequisite.",
    "LOADABLE_PLATES": "The implement can be plate-loaded; never itself an execution prerequisite.",
    "SUPPORTS_PLATES": "The implement accepts plates; never itself an execution prerequisite.",
    "RACKED_BAR_SUPPORT": "Supports a loaded bar at the required start/end height. Mandatory only when the movement cannot be safely set up from the floor or by the athlete without a rack.",
    "HUMAN_HANDOFF_SUPPORT": "A second person must hand the implement to or receive it from the athlete; do not require merely because a spotter could be useful.",
    "MUSCLE_UP_CLEARANCE": "Space above and around the support for an actual muscle-up transition; ordinary hanging, pulling, rowing, pushing, or support holds do not require it.",
    "OVER_IMPLEMENT_TRANSITION_CLEARANCE": "Space to move the torso from below to above an implement; do not require when the torso stays on one side.",
    "SINGLE_HANDLE_ATTACHMENT": "A one-hand cable attachment, not a generic one-handed grip and never a dumbbell requirement.",
}

CAPABILITY_GENERATION_SYSTEM_PROMPT = """You identify physical exercise capabilities of supplied
equipment and accessories. Return JSON only as {"suggestions": [...]}. Each suggestion must have
exactly equipmentId, capability, reason, and confidence. equipmentId must be copied exactly from
the supplied list. capability must be a concise UPPER_SNAKE_CASE physical feature such as
ADJUSTABLE_BENCH, HIGH_PULLEY, PULL_UP_BAR, or SUPPORTS_PLATES. confidence must be HIGH, MEDIUM,
or LOW. Explain the visible data that supports the suggestion. Never assume an optional attachment
is present merely because equipment could support one. Do not emit USE_EQUIPMENT capabilities.
When evidence is uncertain, use LOW confidence rather than inventing certainty."""


class DefinitionValidationError(ValueError):
    def __init__(self, message: str, repair_paths: set[str] | None = None):
        super().__init__(message)
        self.repair_paths = repair_paths or set()


def _validate_primary_equipment_compatibility(
    exercise: dict[str, Any],
    equipment: dict[str, Any],
) -> None:
    equipment_id = exercise.get("equipmentId")
    if equipment_id is None:
        return
    equipment_item = _equipment_by_id(equipment).get(equipment_id)
    if equipment_item is None:
        return  # Unknown IDs are reported by the owning validation path.

    exercise_type = exercise.get("exerciseType")
    equipment_type = str(equipment_item.get("type", "")).upper()
    compatible = (
        exercise_type in {"COUNTUP", "COUNTDOWN"}
        if equipment_type == "CARDIO_MACHINE"
        else equipment_type != "ACCESSORY"
        and exercise_type in {"WEIGHT", "BODY_WEIGHT", "COUNTUP", "COUNTDOWN"}
    )
    if not compatible:
        raise ValueError(
            f"{exercise.get('name', 'Unknown')}: equipment type {equipment_type} "
            f"is incompatible with exerciseType {exercise_type}"
        )


def _validate_reviewed_definition(
    definition: dict[str, Any],
    equipment: dict[str, Any],
) -> dict[str, Any]:
    primary_ids, _accessory_ids = _equipment_ids(equipment)
    if definition.get("exerciseType") not in EXERCISE_TYPES:
        raise ValueError("semantic review produced an invalid exerciseType")
    if definition.get("equipmentId") is not None and definition["equipmentId"] not in primary_ids:
        raise ValueError("semantic review introduced an unknown equipmentId")
    _validate_primary_equipment_compatibility(definition, equipment)
    accessories = definition.get("requiredAccessoryEquipmentIds")
    if not isinstance(accessories, list) or set(accessories) - _accepted_support_ids(equipment):
        raise ValueError("semantic review introduced unknown accessory IDs")
    if definition["exerciseType"] == "BODY_WEIGHT":
        percentage = definition.get("bodyWeightPercentage")
        if (
            not isinstance(percentage, (int, float))
            or isinstance(percentage, bool)
            or not 1 < percentage <= 100
        ):
            raise ValueError("reviewed BODY_WEIGHT definition needs percentage semantics")
    elif definition.get("bodyWeightPercentage") is not None:
        raise ValueError("reviewed non-BODY_WEIGHT definition must have null bodyWeightPercentage")
    category = definition.get("exerciseCategory")
    if definition["exerciseType"] in {"COUNTUP", "COUNTDOWN"}:
        if category is not None:
            raise ValueError("reviewed timed definition must have null exerciseCategory")
    elif category not in EXERCISE_CATEGORIES:
        raise ValueError("reviewed repetition definition has an invalid exerciseCategory")
    for field in ("name",):
        if not isinstance(definition.get(field), str) or not definition[field].strip():
            raise ValueError(f"reviewed definition has invalid {field}")
    reviewed = copy.deepcopy(definition)
    reviewed.pop("instructions", None)
    reviewed.pop("instructionEquipmentIds", None)
    for field in ("muscleGroups", "secondaryMuscleGroups"):
        values = reviewed.get(field)
        if not isinstance(values, list) or (field == "muscleGroups" and not values):
            raise ValueError(f"reviewed definition has invalid {field}")
        if any(not isinstance(value, str) or not fix_muscle_groups([value]) for value in values):
            raise ValueError(f"reviewed definition has unknown values in {field}")
        normalized_values = list(dict.fromkeys(fix_muscle_groups(values)))
        reviewed[field] = normalized_values
    reviewed["secondaryMuscleGroups"] = [
        muscle
        for muscle in reviewed["secondaryMuscleGroups"]
        if muscle not in reviewed["muscleGroups"]
    ]
    reviewed.pop("id", None)
    reviewed["id"] = build_exercise_definition_id(reviewed)
    return reviewed


def _apply_semantic_review_payload(
    payload: dict[str, Any],
    definitions: list[dict[str, Any]],
    equipment: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[str]]:
    reviews = payload.get("reviews")
    if not isinstance(reviews, list):
        raise ValueError("Semantic review must contain a reviews array")
    definitions_by_id = {definition["id"]: definition for definition in definitions}
    reviewed_ids = [review.get("id") for review in reviews if isinstance(review, dict)]
    if len(reviews) != len(definitions) or set(reviewed_ids) != set(definitions_by_id):
        raise ValueError("Semantic review did not return exactly one result for every definition")
    kept = []
    discards = []
    known_equipment_ids = set(_all_equipment_items(equipment))
    for review in reviews:
        definition = definitions_by_id[review["id"]]
        issues = review.get("issues")
        patch_operations = review.get("patch")
        required_equipment_ids = review.get("requiredEquipmentIds")
        requirement_clauses = review.get("requirementClauses")
        missing_equipment = review.get("missingEquipment")
        if (
            not isinstance(issues, list)
            or not isinstance(required_equipment_ids, list)
            or any(not isinstance(value, str) for value in required_equipment_ids)
            or not isinstance(requirement_clauses, list)
            or any(
                not isinstance(clause, dict)
                or set(clause) != {"anyOf"}
                or not isinstance(clause["anyOf"], list)
                or not clause["anyOf"]
                or any(not isinstance(value, str) for value in clause["anyOf"])
                for clause in requirement_clauses
            )
            or not isinstance(missing_equipment, list)
            or any(not isinstance(value, str) or not value.strip() for value in missing_equipment)
        ):
            raise ValueError(f"Invalid semantic review for {definition['name']}")
        if set(required_equipment_ids) - known_equipment_ids:
            raise ValueError(f"Semantic review used unknown equipment IDs for {definition['name']}")
        required_capability_values = {
            value for clause in requirement_clauses for value in clause["anyOf"]
        }
        unknown_capabilities = required_capability_values - EQUIPMENT_CAPABILITY_CATALOG
        if unknown_capabilities:
            raise ValueError(
                f"Semantic review used unknown capabilities for {definition['name']}: "
                f"{sorted(unknown_capabilities)}"
            )
        requirement_clauses = [
            {"anyOf": [
                capability
                for capability in clause["anyOf"]
                if capability not in PROGRAMMING_ONLY_CAPABILITIES
            ]}
            for clause in requirement_clauses
        ]
        requirement_clauses = [clause for clause in requirement_clauses if clause["anyOf"]]
        declared_ids = {
            value for value in [
                definition.get("equipmentId"),
                *definition.get("requiredAccessoryEquipmentIds", []),
            ] if value is not None
        }
        undeclared_ids = set(required_equipment_ids) - declared_ids
        available_capabilities = _capabilities_for_equipment_ids(equipment, declared_ids)
        unsatisfied_clauses = [
            clause["anyOf"]
            for clause in requirement_clauses
            if not set(clause["anyOf"]).intersection(available_capabilities)
        ]
        computed_issues = list(map(str, issues))
        if undeclared_ids:
            computed_issues.append(f"requires unlinked equipment IDs {sorted(undeclared_ids)}")
        if unsatisfied_clauses:
            computed_issues.append(
                f"has unsatisfied capability alternatives {unsatisfied_clauses}"
            )
        if missing_equipment:
            computed_issues.append(
                "requires unavailable equipment "
                + ", ".join(value.strip() for value in missing_equipment)
            )
        if undeclared_ids or unsatisfied_clauses or missing_equipment:
            discards.append(
                f"{definition['name']}: " + ("; ".join(computed_issues) or "infeasible")
            )
            continue
        if not isinstance(patch_operations, list):
            raise ValueError(f"Semantic review lacks a patch array for {definition['name']}")
        validate_patch_operations_scope(
            patch_operations,
            SEMANTIC_REVIEW_PATCH_PATHS,
            SEMANTIC_REVIEW_PATCH_PATHS,
        )
        patched = apply_json_patch(definition, patch_operations)
        changed_paths = collect_changed_json_paths(definition, patched)
        validate_changed_paths_scope(
            changed_paths,
            SEMANTIC_REVIEW_PATCH_PATHS,
            SEMANTIC_REVIEW_PATCH_PATHS,
        )
        kept.append(_validate_reviewed_definition(patched, equipment))
    return kept, discards


def _requirement_signature(review: dict[str, Any]) -> tuple[Any, ...]:
    equipment_ids = review.get("requiredEquipmentIds")
    clauses = review.get("requirementClauses")
    missing = review.get("missingEquipment")
    if (
        not isinstance(equipment_ids, list)
        or any(not isinstance(value, str) for value in equipment_ids)
        or not isinstance(clauses, list)
        or any(
            not isinstance(clause, dict)
            or set(clause) != {"anyOf"}
            or not isinstance(clause["anyOf"], list)
            or not clause["anyOf"]
            or any(not isinstance(value, str) for value in clause["anyOf"])
            for clause in clauses
        )
        or not isinstance(missing, list)
        or any(not isinstance(value, str) or not value.strip() for value in missing)
    ):
        raise ValueError("Invalid structured physical requirements")
    normalized_clauses = tuple(
        sorted(tuple(sorted(set(clause["anyOf"]))) for clause in clauses)
    )
    return (
        tuple(sorted(set(equipment_ids))),
        normalized_clauses,
        tuple(sorted({value.strip().casefold() for value in missing})),
    )


def _reviews_by_id(
    payload: dict[str, Any],
    definitions: list[dict[str, Any]],
    known_equipment_ids: set[str] | None = None,
    equipment_reference_ids: dict[str, str] | None = None,
) -> dict[str, dict[str, Any]]:
    reviews = payload.get("reviews")
    if not isinstance(reviews, list):
        list_candidates = [
            value
            for value in payload.values()
            if isinstance(value, list)
            and all(isinstance(item, dict) for item in value)
        ]
        object_candidates = [
            value
            for value in payload.values()
            if isinstance(value, dict) and isinstance(value.get("id"), str)
        ]
        if len(list_candidates) == 1:
            reviews = list_candidates[0]
        elif len(object_candidates) == 1:
            reviews = [object_candidates[0]]
        elif isinstance(payload.get("id"), str):
            reviews = [payload]
    if not isinstance(reviews, list) or any(not isinstance(review, dict) for review in reviews):
        raise ValueError("Requirement extraction must contain a reviews array")
    expected_ids = {definition["id"] for definition in definitions}
    relevant_reviews = [review for review in reviews if review.get("id") in expected_ids]
    reviewed_ids = [review.get("id") for review in relevant_reviews]
    by_id = {review["id"]: review for review in relevant_reviews}
    if len(reviewed_ids) != len(set(reviewed_ids)):
        raise ValueError("Requirement extraction duplicated a requested definition ID")
    if set(by_id) != expected_ids:
        raise ValueError("Requirement extraction did not cover every definition exactly once")
    equipment_reference_ids = equipment_reference_ids or {}
    for review in reviews:
        if known_equipment_ids:
            clauses = review.get("requirementClauses")
            required_ids = review.get("requiredEquipmentIds")
            if isinstance(clauses, list) and isinstance(required_ids, list):
                normalized_required_ids = []
                moved_capabilities = []
                for value in required_ids:
                    normalized_value = _normalize_equipment_reference_token(
                        value, equipment_reference_ids
                    )
                    if isinstance(normalized_value, str) and normalized_value in known_equipment_ids:
                        normalized_required_ids.append(normalized_value)
                    elif (
                        isinstance(normalized_value, str)
                        and normalized_value in EQUIPMENT_CAPABILITY_CATALOG
                    ):
                        moved_capabilities.append({"anyOf": [normalized_value]})
                    else:
                        normalized_required_ids.append(value)
                normalized_clauses = []
                for clause in clauses:
                    alternatives = clause.get("anyOf") if isinstance(clause, dict) else None
                    normalized_alternatives = [
                        _normalize_equipment_reference_token(value, equipment_reference_ids)
                        for value in alternatives
                    ] if isinstance(alternatives, list) else alternatives
                    equipment_alternatives = (
                        [
                            value
                            for value in normalized_alternatives
                            if isinstance(value, str) and value in known_equipment_ids
                        ]
                        if isinstance(normalized_alternatives, list)
                        else []
                    )
                    if equipment_alternatives:
                        # An equipment reference is never a capability. The supplied item is
                        # available, so recover the reference as a concrete requirement and
                        # discard the malformed mixed clause rather than aborting the batch.
                        normalized_required_ids.append(equipment_alternatives[0])
                    else:
                        normalized_clauses.append(
                            {"anyOf": normalized_alternatives}
                            if isinstance(normalized_alternatives, list)
                            else clause
                        )
                review["requiredEquipmentIds"] = (
                    list(dict.fromkeys(normalized_required_ids))
                    if all(isinstance(value, str) for value in normalized_required_ids)
                    else normalized_required_ids
                )
                review["requirementClauses"] = normalized_clauses + moved_capabilities
        missing = review.get("missingEquipment")
        if isinstance(missing, list):
            normalized_missing = []
            for value in missing:
                if not isinstance(value, str):
                    normalized_missing.append(value)
                    continue
                if value.strip().casefold() in {
                    "none", "n/a", "na", "not applicable", "nothing", "no missing equipment"
                }:
                    continue
                normalized_value = _normalize_equipment_reference_token(
                    value, equipment_reference_ids
                )
                if (
                    known_equipment_ids
                    and isinstance(normalized_value, str)
                    and normalized_value in known_equipment_ids
                ):
                    review.setdefault("requiredEquipmentIds", []).append(normalized_value)
                elif (
                    isinstance(normalized_value, str)
                    and normalized_value in EQUIPMENT_CAPABILITY_CATALOG
                ):
                    review.setdefault("requirementClauses", []).append(
                        {"anyOf": [normalized_value]}
                    )
                else:
                    normalized_missing.append(value)
            required_equipment_ids = review.get("requiredEquipmentIds", [])
            if all(isinstance(value, str) for value in required_equipment_ids):
                review["requiredEquipmentIds"] = list(dict.fromkeys(required_equipment_ids))
            review["missingEquipment"] = normalized_missing
        _requirement_signature(review)
        unknown_capabilities = {
            capability
            for clause in review["requirementClauses"]
            for capability in clause["anyOf"]
            if capability not in EQUIPMENT_CAPABILITY_CATALOG
        }
        if unknown_capabilities:
            raise ValueError(
                f"Requirement extraction used unknown capabilities: {sorted(unknown_capabilities)}"
            )
    return by_id


def _normalize_equipment_reference_token(
    value: Any,
    equipment_reference_ids: dict[str, str],
) -> Any:
    if not isinstance(value, str):
        return value
    normalized = re.sub(r"[^A-Z0-9]+", "_", value.strip().upper()).strip("_")
    return equipment_reference_ids.get(normalized, value)


def _equipment_reference_ids(equipment: dict[str, Any]) -> dict[str, str]:
    candidates: dict[str, set[str]] = {}
    for equipment_id, item in _all_equipment_items(equipment).items():
        for value in (item.get("name"), item.get("type")):
            if not isinstance(value, str) or not value.strip():
                continue
            normalized = re.sub(r"[^A-Z0-9]+", "_", value.strip().upper()).strip("_")
            candidates.setdefault(normalized, set()).add(equipment_id)
    return {
        token: next(iter(ids))
        for token, ids in candidates.items()
        if len(ids) == 1
    }


def _review_equipment_context(
    equipment: dict[str, Any],
) -> tuple[str, dict[str, str], dict[str, str]]:
    referenced_equipment = copy.deepcopy(equipment)
    reference_to_id: dict[str, str] = {}
    id_to_reference: dict[str, str] = {}
    for collection_name, prefix in (
        ("equipments", "PRIMARY"),
        ("accessoryEquipments", "ACCESSORY"),
    ):
        for index, item in enumerate(referenced_equipment.get(collection_name, []), start=1):
            equipment_id = item.get("id")
            if not isinstance(equipment_id, str):
                continue
            semantic_name = re.sub(
                r"[^A-Z0-9]+",
                "_",
                str(item.get("name") or item.get("type") or "ITEM").strip().upper(),
            ).strip("_")
            reference = f"{prefix}_{semantic_name}_{index}"
            reference_to_id[reference] = equipment_id
            id_to_reference[equipment_id] = reference
            item["id"] = reference
    return _format_equipment_context(referenced_equipment), reference_to_id, id_to_reference


def _definitions_with_equipment_references(
    definitions: list[dict[str, Any]], id_to_reference: dict[str, str]
) -> list[dict[str, Any]]:
    referenced = copy.deepcopy(definitions)
    for definition in referenced:
        equipment_id = definition.get("equipmentId")
        if equipment_id in id_to_reference:
            definition["equipmentId"] = id_to_reference[equipment_id]
        definition["requiredAccessoryEquipmentIds"] = [
            id_to_reference.get(value, value)
            for value in definition.get("requiredAccessoryEquipmentIds", [])
        ]
    return referenced


def _review_payload_with_equipment_references(
    payload: dict[str, Any], id_to_reference: dict[str, str]
) -> dict[str, Any]:
    referenced = copy.deepcopy(payload)
    reviews = referenced.get("reviews")
    if not isinstance(reviews, list):
        return referenced
    for review in reviews:
        if not isinstance(review, dict):
            continue
        review["requiredEquipmentIds"] = [
            id_to_reference.get(value, value)
            for value in review.get("requiredEquipmentIds", [])
        ]
        for clause in review.get("requirementClauses", []):
            if isinstance(clause, dict) and isinstance(clause.get("anyOf"), list):
                clause["anyOf"] = [
                    id_to_reference.get(value, value) for value in clause["anyOf"]
                ]
        review["missingEquipment"] = [
            id_to_reference.get(value, value)
            for value in review.get("missingEquipment", [])
        ]
    return referenced


def _repair_review_payload_with_json_patch(
    client: Any,
    payload: dict[str, Any],
    validation_error: Exception,
    definitions: list[dict[str, Any]],
    equipment: dict[str, Any],
    call_json: Callable[..., str | None],
    stage_label: str,
    equipment_reference_ids: dict[str, str] | None = None,
) -> dict[str, Any]:
    messages = [
        {
            "role": "system",
            "content": (
                "Return JSON only as {\"patch\":[RFC 6902 operations]}. Repair the structured "
                "exercise requirement review. Every operation path must be /reviews or a "
                "descendant of /reviews. Do not modify unrelated top-level data. The repaired "
                "reviews must contain exactly one entry per supplied definition ID, with "
                "requiredEquipmentIds, requirementClauses containing non-empty anyOf arrays, "
                "and missingEquipment. Semantic-review payloads must also retain issues and patch."
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {
                    "stage": stage_label,
                    "validationError": str(validation_error),
                    "expectedDefinitionIds": [definition["id"] for definition in definitions],
                    "knownEquipmentReferences": sorted(
                        equipment_reference_ids or _all_equipment_items(equipment)
                    ),
                    "allowedCapabilities": sorted(EQUIPMENT_CAPABILITY_CATALOG),
                    "payload": payload,
                },
                ensure_ascii=False,
            ),
        },
    ]
    content = call_json(
        client,
        messages,
        f"Repairing {stage_label} JSON",
        show_loading=False,
    )
    patch_payload = _json_object(content, f"{stage_label} JSON Patch")
    operations = patch_payload.get("patch")
    if not isinstance(operations, list):
        raise ValueError(f"{stage_label} repair did not return a JSON Patch array")
    for operation in operations:
        if not isinstance(operation, dict):
            raise ValueError(f"{stage_label} repair contains a non-object JSON Patch operation")
        path = operation.get("path")
        if not isinstance(path, str) or not (path == "/reviews" or path.startswith("/reviews/")):
            raise ValueError(f"{stage_label} repair attempted an out-of-scope path {path!r}")
    repaired = apply_json_patch(payload, operations)
    if not isinstance(repaired, dict):
        raise ValueError(f"{stage_label} JSON Patch produced a non-object")
    return repaired


def _parse_or_patch_requirement_reviews(
    client: Any,
    payload: dict[str, Any],
    definitions: list[dict[str, Any]],
    equipment: dict[str, Any],
    call_json: Callable[..., str | None],
    stage_label: str,
    additional_equipment_reference_ids: dict[str, str] | None = None,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    known_equipment_ids = set(_all_equipment_items(equipment))
    equipment_reference_ids = {
        **_equipment_reference_ids(equipment),
        **(additional_equipment_reference_ids or {}),
    }
    try:
        return payload, _reviews_by_id(
            payload, definitions, known_equipment_ids, equipment_reference_ids
        )
    except ValueError as error:
        repaired = _repair_review_payload_with_json_patch(
            client,
            payload,
            error,
            definitions,
            equipment,
            call_json,
            stage_label,
            equipment_reference_ids,
        )
        return repaired, _reviews_by_id(
            repaired, definitions, known_equipment_ids, equipment_reference_ids
        )


def _apply_requirement_verification_patch(
    payload: dict[str, Any],
    patch_payload: dict[str, Any],
    definitions: list[dict[str, Any]],
    known_equipment_ids: set[str],
    equipment_reference_ids: dict[str, str],
) -> dict[str, Any]:
    operations = patch_payload.get("patch")
    if not isinstance(operations, list):
        # Backward-compatible recovery: older or non-compliant model responses may
        # return a complete reviews envelope. Validate it, then deterministically
        # turn only its requirement fields into the scoped patch we requested.
        verification_reviews = _reviews_by_id(
            patch_payload, definitions, known_equipment_ids, equipment_reference_ids
        )
        primary_reviews = _reviews_by_id(
            payload, definitions, known_equipment_ids, equipment_reference_ids
        )
        operations = []
        for index, definition in enumerate(definitions):
            definition_id = definition["id"]
            for field in (
                "requiredEquipmentIds",
                "requirementClauses",
                "missingEquipment",
            ):
                verified_value = verification_reviews[definition_id][field]
                if primary_reviews[definition_id][field] != verified_value:
                    operations.append(
                        {
                            "op": "replace",
                            "path": f"/reviews/{index}/{field}",
                            "value": verified_value,
                        }
                    )
    if not isinstance(operations, list):
        raise ValueError("Requirement verification must return a JSON Patch array")
    allowed_field_pattern = re.compile(
        r"^/reviews/\d+/(?:requiredEquipmentIds|requirementClauses|missingEquipment)(?:/.*)?$"
    )
    definition_indexes = {
        definition["id"]: index for index, definition in enumerate(definitions)
    }
    for operation in operations:
        if not isinstance(operation, dict):
            raise ValueError("Requirement verification contains a non-object JSON Patch operation")
        path = operation.get("path")
        if isinstance(path, str):
            path_parts = path.split("/")
            if (
                len(path_parts) >= 4
                and path_parts[1] == "reviews"
                and path_parts[2] in definition_indexes
            ):
                path_parts[2] = str(definition_indexes[path_parts[2]])
                path = "/".join(path_parts)
                operation["path"] = path
        if not isinstance(path, str) or not allowed_field_pattern.fullmatch(path):
            raise ValueError(f"Requirement verification attempted an out-of-scope path {path!r}")
    patched = apply_json_patch(payload, operations)
    if not isinstance(patched, dict):
        raise ValueError("Requirement verification JSON Patch produced a non-object")
    return patched


def _review_definition_batch(
    client: Any,
    definitions: list[dict[str, Any]],
    equipment: dict[str, Any],
    call_json: Callable[..., str | None],
    batch_label: str = "",
) -> tuple[list[dict[str, Any]], list[str]]:
    equipment_context, review_reference_ids, id_to_review_reference = (
        _review_equipment_context(equipment)
    )
    referenced_definitions = _definitions_with_equipment_references(
        definitions, id_to_review_reference
    )
    messages = [
        {
            "role": "system",
            "content": (
                "You are an independent semantic verifier for ExerciseDefinitions. Do not trust "
                "the generator's equipment claims. Interpret the complete movement and its "
                "execution setup, support contacts, and resistance path, not isolated name tokens. "
                "identify every physical implement and capability required to execute it, and "
                "report those requirements; application code decides feasibility. Infer the "
                "minimum conventional setup implied by the movement's name. requiredEquipmentIds "
                "contains supplied semantic equipment references "
                "actually needed, "
                "requirementClauses contains all mandatory capability requirements as objects "
                "with anyOf alternatives selected only from the supplied catalog, and "
                "missingEquipment names required implements absent from the supplied list. Never "
                "place an equipment reference in requirementClauses, and never place a capability "
                "name in requiredEquipmentIds or missingEquipment. Do "
                "not report optional alternatives, skill, comfort, or ordinary floor/wall access "
                "as requirements. Wording changes must never hide a real requirement. Provide an RFC 6902 "
                "patch correcting only its name or muscles. Structural type, "
                "category, equipment references, and body-weight semantics were derived and "
                "validated from a separate structured contract and must not be changed. Every "
                "muscle value must be one of these: "
                + ", ".join(sorted(MUSCLE_GROUPS))
                + ". Allowed capability values are: "
                + ", ".join(sorted(EQUIPMENT_CAPABILITY_CATALOG))
                + ". Capability semantics and limits: "
                + json.dumps(CAPABILITY_SEMANTICS, ensure_ascii=False)
                + ". Categories are HEAVY_COMPOUND, MODERATE_COMPOUND, or ISOLATION; timed "
                "activities use null. Return JSON only as {\"reviews\":[{\"id\":string,"
                "\"requiredEquipmentIds\":[string],"
                "\"requirementClauses\":[{\"anyOf\":[string]}],"
                "\"missingEquipment\":[string],\"issues\":[string],"
                "\"patch\":[RFC6902 operations]}]}. Return exactly one review for every "
                "supplied ID."
            ),
        },
        {
            "role": "user",
            "content": (
                equipment_context
                + "\n\nDefinitions to independently verify:\n"
                + json.dumps(referenced_definitions, indent=2, ensure_ascii=False)
            ),
        },
    ]
    verification_messages = [
        {
            "role": "system",
            "content": (
                "Return JSON only as {\"patch\":[RFC 6902 operations]}. Independently verify "
                "the physical requirements in the supplied semantic review against the definitions "
                "and equipment. Correct only requiredEquipmentIds, requirementClauses, and "
                "missingEquipment. Every path must be under /reviews/<index>/ followed by one of "
                "those fields. Return an empty patch when no correction is needed. Use exact "
                "supplied semantic equipment references, never UUIDs, and only these capabilities: "
                + ", ".join(sorted(EQUIPMENT_CAPABILITY_CATALOG))
                + ". Apply these capability meanings exactly: "
                + json.dumps(CAPABILITY_SEMANTICS, ensure_ascii=False)
                + ". Include setup requirements conventionally necessary even when only the "
                "movement name is supplied. Exclude optional alternatives and ordinary floor/wall access."
            ),
        },
    ]
    last_error = None
    for attempt in range(1, 4):
        content = call_json(client, messages, "Reviewing exercise semantics", show_loading=False)
        try:
            payload = _json_object(content, "semantic review")
            payload, _ = _parse_or_patch_requirement_reviews(
                client,
                payload,
                definitions,
                equipment,
                call_json,
                "semantic review",
                review_reference_ids,
            )
            verification_messages_with_payload = verification_messages + [
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "equipment": equipment_context,
                            "definitions": referenced_definitions,
                            "semanticReview": _review_payload_with_equipment_references(
                                payload, id_to_review_reference
                            ),
                        },
                        ensure_ascii=False,
                    ),
                }
            ]
            verification_content = call_json(
                client,
                verification_messages_with_payload,
                "Verifying physical requirements",
                show_loading=False,
            )
            verification_patch = _json_object(
                verification_content, "requirement verification JSON Patch"
            )
            known_equipment_ids = set(_all_equipment_items(equipment))
            equipment_reference_ids = {
                **_equipment_reference_ids(equipment),
                **review_reference_ids,
            }
            payload = _apply_requirement_verification_patch(
                payload,
                verification_patch,
                definitions,
                known_equipment_ids,
                equipment_reference_ids,
            )
            _reviews_by_id(
                payload, definitions, known_equipment_ids, equipment_reference_ids
            )
            try:
                reviewed_result = _apply_semantic_review_payload(
                    payload, definitions, equipment
                )
                if reviewed_result[1]:
                    adjudication_messages = [
                        {
                            "role": "system",
                            "content": (
                                "You are the final physical-feasibility adjudicator. Return JSON "
                                "only as {\"patch\":[RFC 6902 operations]}. Re-evaluate every "
                                "proposed discard from first principles: required start setup, the "
                                "complete movement, and safe finish/unloading. Correct only "
                                "requiredEquipmentIds, requirementClauses, and missingEquipment. "
                                "A requirement must be physically mandatory, not helpful, optional, "
                                "a programming convenience, or merely conventional. Never infer a "
                                "cable attachment from one-arm wording. Use semantic equipment "
                                "references and these capability meanings exactly: "
                                + json.dumps(CAPABILITY_SEMANTICS, ensure_ascii=False)
                            ),
                        },
                        {
                            "role": "user",
                            "content": json.dumps(
                                {
                                    "equipment": equipment_context,
                                    "definitions": referenced_definitions,
                                    "semanticReview": _review_payload_with_equipment_references(
                                        payload, id_to_review_reference
                                    ),
                                    "proposedDiscards": reviewed_result[1],
                                },
                                ensure_ascii=False,
                            ),
                        },
                    ]
                    adjudication_content = call_json(
                        client,
                        adjudication_messages,
                        "Adjudicating proposed infeasibility",
                        show_loading=False,
                    )
                    adjudication_patch = _json_object(
                        adjudication_content, "infeasibility adjudication JSON Patch"
                    )
                    payload = _apply_requirement_verification_patch(
                        payload,
                        adjudication_patch,
                        definitions,
                        known_equipment_ids,
                        equipment_reference_ids,
                    )
                    _reviews_by_id(
                        payload, definitions, known_equipment_ids, equipment_reference_ids
                    )
                    return _apply_semantic_review_payload(payload, definitions, equipment)
                return reviewed_result
            except ValueError as error:
                payload = _repair_review_payload_with_json_patch(
                    client,
                    payload,
                    error,
                    definitions,
                    equipment,
                    call_json,
                    "semantic review",
                    equipment_reference_ids,
                )
                return _apply_semantic_review_payload(payload, definitions, equipment)
        except (ValueError, json.JSONDecodeError) as error:
            last_error = error
            if attempt == 3:
                break
            prefix = f"{batch_label}: " if batch_label else ""
            print(
                f"{prefix}structured response could not be repaired ({str(error)[:160]}); "
                f"retrying batch ({attempt + 1}/3).",
                flush=True,
            )
            messages.append({"role": "assistant", "content": content or ""})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"Review validation failed: {error}. Return a corrected complete reviews "
                        "object for the same definition IDs. Fix only the invalid review patches; "
                        "do not omit successful reviews."
                    ),
                }
            )
    raise ValueError(f"Could not produce a valid semantic review after 3 attempts: {last_error}")


def _review_definition_batch_resilient(
    client: Any,
    definitions: list[dict[str, Any]],
    equipment: dict[str, Any],
    call_json: Callable[..., str | None],
    batch_label: str = "",
) -> tuple[list[dict[str, Any]], list[str]]:
    try:
        return _review_definition_batch(
            client, definitions, equipment, call_json, batch_label=batch_label
        )
    except ValueError as batch_error:
        if len(definitions) <= 1:
            raise
        midpoint = len(definitions) // 2
        print(
            f"{batch_label or 'Review batch'} remained structurally invalid; splitting "
            f"{len(definitions)} definitions into {midpoint} and {len(definitions) - midpoint}.",
            flush=True,
        )
        left_kept, left_discards = _review_definition_batch_resilient(
            client,
            definitions[:midpoint],
            equipment,
            call_json,
            batch_label=f"{batch_label}a" if batch_label else "Review split A",
        )
        right_kept, right_discards = _review_definition_batch_resilient(
            client,
            definitions[midpoint:],
            equipment,
            call_json,
            batch_label=f"{batch_label}b" if batch_label else "Review split B",
        )
        return left_kept + right_kept, left_discards + right_discards


def _deduplicate_reviewed_definitions(
    definitions: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    kept = []
    discarded = []
    seen_ids = set()
    seen_names = set()
    for definition in definitions:
        definition_id = definition["id"]
        normalized_name = definition["name"].strip().casefold()
        if definition_id in seen_ids:
            discarded.append(
                f"{definition['name']}: semantic review produced duplicate definition content"
            )
            continue
        if normalized_name in seen_names:
            discarded.append(
                f"{definition['name']}: semantic review produced an ambiguous duplicate name"
            )
            continue
        seen_ids.add(definition_id)
        seen_names.add(normalized_name)
        kept.append(definition)
    return kept, discarded


def _equipment_by_id(equipment: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        item["id"]: item
        for item in equipment.get("equipments", [])
        if isinstance(item, dict) and item.get("id")
    }


def _all_equipment_items(equipment: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        item["id"]: item
        for item in (
            list(equipment.get("equipments", []))
            + list(equipment.get("accessoryEquipments", []))
        )
        if isinstance(item, dict) and item.get("id")
    }


def _canonical_equipment_name(item: dict[str, Any]) -> str:
    return {
        "DUMBBELLS": "Dumbbell Pair",
        "DUMBBELL": "Single Dumbbell",
    }.get(item.get("type"), str(item.get("name") or item.get("id") or "Equipment"))


def _equipment_context_lists(
    equipment: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    def canonicalized(items: list[Any]) -> list[dict[str, Any]]:
        result = []
        for raw_item in items:
            if not isinstance(raw_item, dict):
                continue
            item = copy.deepcopy(raw_item)
            item["name"] = _canonical_equipment_name(item)
            result.append(item)
        return result

    return (
        canonicalized(equipment.get("equipments", [])),
        canonicalized(equipment.get("accessoryEquipments", [])),
    )


def _format_equipment_context(equipment: dict[str, Any]) -> str:
    primary, accessories = _equipment_context_lists(equipment)
    context = format_equipment_for_llm(primary, accessories)
    by_item = {}
    for key in _all_equipment_items(equipment):
        capabilities = _capabilities_for_equipment_ids(equipment, {key}) - {f"USE_EQUIPMENT:{key}"}
        if capabilities:
            by_item[key] = sorted(capabilities)
    if by_item:
        context += "\nCapabilities by equipment reference:\n" + json.dumps(by_item, ensure_ascii=False)
    return context


def _format_candidate_equipment_context(
    candidate: dict[str, Any],
    equipment: dict[str, Any],
) -> str:
    linked_ids = {
        item_id
        for item_id in [
            candidate.get("equipmentId"),
            *candidate.get("requiredAccessoryEquipmentIds", []),
        ]
        if isinstance(item_id, str)
    }
    scoped_equipment = {
        "equipments": [
            item
            for item in equipment.get("equipments", [])
            if isinstance(item, dict) and item.get("id") in linked_ids
        ],
        "accessoryEquipments": [
            item
            for item in equipment.get("accessoryEquipments", [])
            if isinstance(item, dict) and item.get("id") in linked_ids
        ],
    }
    return _format_equipment_context(scoped_equipment)


def _available_capabilities(equipment: dict[str, Any]) -> set[str]:
    return _capabilities_for_equipment_ids(equipment, set(_all_equipment_items(equipment)))


def _capabilities_for_equipment_ids(
    equipment: dict[str, Any], equipment_ids: set[str]
) -> set[str]:
    items = _all_equipment_items(equipment)
    capabilities = {f"USE_EQUIPMENT:{item_id}" for item_id in equipment_ids}
    for item_id in equipment_ids:
        declared = items.get(item_id, {}).get("capabilities", [])
        if isinstance(declared, list):
            capabilities.update(
                value.strip()
                for value in declared
                if isinstance(value, str) and value.strip()
            )
    pending = list(capabilities)
    while pending:
        capability = pending.pop()
        for implied in CAPABILITY_IMPLICATIONS.get(capability, set()):
            if implied not in capabilities:
                capabilities.add(implied)
                pending.append(implied)
    return capabilities


def _linked_equipment_ids(definition: dict[str, Any]) -> set[str]:
    accessories = definition.get("requiredAccessoryEquipmentIds")
    if not isinstance(accessories, list):
        accessories = []
    return {
        value
        for value in [definition.get("equipmentId"), *accessories]
        if value is not None
    }


def _validate_equipment_family_capabilities(
    candidate: dict[str, Any], equipment: dict[str, Any]
) -> None:
    equipment_id = candidate.get("equipmentId")
    item = _all_equipment_items(equipment).get(equipment_id, {})
    required = set(candidate.get("requiredCapabilities", []))
    if item.get("type") == "PLATELOADEDCABLE":
        if not required.intersection(PULLEY_POSITION_CAPABILITIES):
            raise ValueError(
                f"{candidate.get('name')}: cable exercise must declare an available pulley-position capability"
            )
        if not required.intersection(CABLE_ATTACHMENT_CAPABILITIES):
            raise ValueError(
                f"{candidate.get('name')}: cable exercise must declare an available attachment capability"
            )


def _derive_exercise_category(candidate: dict[str, Any]) -> str | None:
    if candidate["exerciseType"] in {"COUNTUP", "COUNTDOWN"}:
        return None
    if candidate.get("jointDemand") == "SINGLE_JOINT":
        return "ISOLATION"
    if (
        candidate.get("jointDemand") == "MULTI_JOINT"
        and candidate.get("loadingDemand") == "HIGH"
        and candidate.get("warmupDemand") == "HIGH"
    ):
        return "HEAVY_COMPOUND"
    return "MODERATE_COMPOUND"


def _body_weight_percentage_issue(definition: dict[str, Any]) -> str | None:
    percentage = definition.get("bodyWeightPercentage")
    if definition.get("exerciseType") == "BODY_WEIGHT":
        if (
            not isinstance(percentage, (int, float))
            or isinstance(percentage, bool)
            or not 1 < percentage <= 100
        ):
            return "BODY_WEIGHT requires a movement-specific bodyWeightPercentage in (1, 100]"
    elif percentage is not None:
        return "non-BODY_WEIGHT bodyWeightPercentage must be null"
    return None


NAME_QUALIFIER_SYNONYM_GROUPS = (
    (re.compile(r"\bsingle[-\s]?arm\b", re.I), re.compile(r"\bone[-\s]?arm\b", re.I)),
    (re.compile(r"\bsingle[-\s]?leg\b", re.I), re.compile(r"\bone[-\s]?leg\b", re.I)),
)


def _strip_redundant_name_qualifiers(name: str) -> str:
    """Collapse synonymous movement qualifiers so only one survives.

    Models occasionally emit names like "Single-Arm Dumbbell One-Arm Row", where
    two members of one synonym group describe the same qualifier.
    """
    normalized = name
    for primary, synonym in NAME_QUALIFIER_SYNONYM_GROUPS:
        if primary.search(normalized) and synonym.search(normalized):
            normalized = synonym.sub("", normalized)
    return re.sub(r"\s{2,}", " ", normalized).strip()


def _normalize_candidate_semantics(
    candidate: dict[str, Any],
    equipment: dict[str, Any],
) -> dict[str, Any]:
    normalized = copy.deepcopy(candidate)
    normalized["name"] = definition_name(_strip_redundant_name_qualifiers(str(normalized.get("name") or "")))
    execution_mode = candidate.get("executionMode")
    resistance_mode = candidate.get("resistanceMode")
    if execution_mode is None:
        execution_mode = {
            "COUNTDOWN": "TARGET_DURATION",
            "COUNTUP": "OPEN_DURATION",
        }.get(candidate.get("exerciseType"), "REPETITIONS")
    if resistance_mode is None:
        resistance_mode = (
            "BODY_WEIGHT"
            if candidate.get("exerciseType") == "BODY_WEIGHT"
            else "EXTERNAL_LOAD"
        )
    if execution_mode == "TARGET_DURATION":
        normalized["exerciseType"] = "COUNTDOWN"
        normalized["bodyWeightPercentage"] = None
    elif execution_mode == "OPEN_DURATION":
        normalized["exerciseType"] = "COUNTUP"
        normalized["bodyWeightPercentage"] = None
    elif resistance_mode in {"BODY_WEIGHT", "BODY_WEIGHT_PLUS_LOAD"}:
        normalized["exerciseType"] = "BODY_WEIGHT"
        normalized["bodyWeightPercentage"] = candidate.get("bodyWeightPercentage")
    else:
        normalized["exerciseType"] = "WEIGHT"
        normalized["bodyWeightPercentage"] = None
    normalized["executionMode"] = execution_mode
    normalized["resistanceMode"] = resistance_mode
    normalized["movementKey"] = (
        str(candidate.get("movementKey") or candidate["name"]).strip().casefold()
    )
    return normalized


def _movement_fingerprint(candidate: dict[str, Any]) -> tuple[Any, ...]:
    return (
        candidate["movementKey"],
        candidate.get("equipmentId"),
        tuple(sorted(candidate.get("requiredAccessoryEquipmentIds", []))),
        candidate["executionMode"],
        candidate["resistanceMode"],
    )


def _normalize_and_filter_candidates(
    candidates: list[dict[str, Any]],
    equipment: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[str]]:
    filtered_reasons = []
    retained_by_fingerprint: dict[tuple[Any, ...], dict[str, Any]] = {}
    for candidate in candidates:
        normalized = _normalize_candidate_semantics(candidate, equipment)
        fingerprint = _movement_fingerprint(normalized)
        if fingerprint in retained_by_fingerprint:
            filtered_reasons.append(
                f"{normalized['name']}: duplicate semantic movement fingerprint"
            )
            continue
        retained_by_fingerprint[fingerprint] = normalized

    retained = list(retained_by_fingerprint.values())
    by_label = {}
    for item in retained:
        by_label.setdefault(item["name"].strip().casefold(), []).append(item)
    equipment_items = _equipment_by_id(equipment)
    accessory_items = _all_equipment_items(equipment)
    # Distinguish multiple instances of one implement, including identically named stations.
    def equipment_label(key):
        item = accessory_items[key]
        label = item.get("name") or _canonical_equipment_name(item)
        same = sorted(k for k, other in accessory_items.items()
                      if (other.get("name") or _canonical_equipment_name(other)).casefold() == label.casefold())
        return label if len(same) == 1 else f"{label} {same.index(key) + 1}"

    for peers in by_label.values():
        if len(peers) == 1:
            continue
        # A vest changes loading even when every variant uses it.
        implement_counts = Counter(item.get("equipmentId") for item in peers)
        kinds = Counter(equipment_items[key].get("type") for key in implement_counts if key in equipment_items)
        shared = set.intersection(*(set(item.get("requiredAccessoryEquipmentIds", [])) for item in peers))
        for candidate in peers:
            primary = candidate.get("equipmentId")
            vest = equipment_items.get(primary, {}).get("type") == "WEIGHTVEST"
            repeated = primary in equipment_items and kinds[equipment_items[primary].get("type")] > 1
            if repeated:
                candidate["name"] += f" ({equipment_label(primary)})"
            elif len(implement_counts) > 1 and primary in equipment_items and not vest:
                implement = _canonical_equipment_name(equipment_items[primary])
                candidate["name"] = definition_name(f"{candidate['name']} ({implement})")
            if implement_counts[primary] > 1 or vest:
                extra = set(candidate.get("requiredAccessoryEquipmentIds", [])) - shared
                labels = [equipment_label(key) for key in sorted(extra) if key in accessory_items]
                if vest and not repeated and "vest" not in candidate["name"].casefold().split():
                    labels.insert(0, _canonical_equipment_name(equipment_items[primary]))
                if labels:
                    candidate["name"] += f" ({', '.join(labels)})"
    return (
        sorted(retained, key=lambda item: item["name"].casefold()),
        filtered_reasons,
    )


def _validate_final_definition_semantics(
    definitions: list[dict[str, Any]],
    equipment: dict[str, Any],
) -> None:
    names = [definition["name"].strip().casefold() for definition in definitions]
    duplicate_names = sorted(name for name, count in Counter(names).items() if count > 1)
    if duplicate_names:
        raise ValueError(
            "Generated library contains ambiguous duplicate names: "
            + ", ".join(duplicate_names[:10])
        )
    for definition in definitions:
        percentage_issue = _body_weight_percentage_issue(definition)
        if percentage_issue:
            raise ValueError(f"{definition['name']}: {percentage_issue}")
        expected = _normalize_candidate_semantics(definition, equipment)
        if definition["exerciseType"] != expected["exerciseType"]:
            raise ValueError(
                f"{definition['name']}: exerciseType violates semantic normalization"
            )


def _json_object(content: str | None, label: str) -> dict[str, Any]:
    if not content:
        raise ValueError(f"Model returned empty {label} response")
    try:
        payload = json.loads(content)
    except json.JSONDecodeError as error:
        raise ValueError(f"Model returned invalid JSON for {label}: {error}") from error
    if not isinstance(payload, dict):
        raise ValueError(f"Model returned a non-object for {label}")
    return payload


def _equipment_ids(equipment: dict[str, Any]) -> tuple[set[str], set[str]]:
    primary = {
        item.get("id") for item in equipment.get("equipments", [])
        if isinstance(item, dict) and item.get("id")
    }
    accessories = {
        item.get("id") for item in equipment.get("accessoryEquipments", [])
        if isinstance(item, dict) and item.get("id")
    }
    return primary, accessories


def _additional_load_equipment_ids(equipment: dict[str, Any]) -> set[str]:
    primary_ids, _accessory_ids = _equipment_ids(equipment)
    items = _all_equipment_items(equipment)
    return {
        item_id
        for item_id in primary_ids
        if items.get(item_id, {}).get("type") in ADDITIONAL_LOAD_EQUIPMENT_TYPES
    }


def _accepted_support_ids(equipment: dict[str, Any]) -> set[str]:
    _primary_ids, accessory_ids = _equipment_ids(equipment)
    return accessory_ids | _additional_load_equipment_ids(equipment)


class InventoryCandidateError(ValueError):
    def __init__(
        self,
        message: str,
        errors: list[dict[str, Any]],
        candidate: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.errors = errors
        self.candidate = candidate


def _validate_candidate(
    candidate: Any,
    equipment: dict[str, Any],
    allowed_equipment_ids: set[str] | None = None,
    require_any_accessory: bool = False,
) -> dict[str, Any]:
    if not isinstance(candidate, dict):
        raise ValueError("Exercise candidate must be an object")
    candidate = copy.deepcopy(candidate)
    candidate.setdefault(
        "executionMode",
        {"COUNTDOWN": "TARGET_DURATION", "COUNTUP": "OPEN_DURATION"}.get(
            candidate.get("exerciseType"), "REPETITIONS"
        ),
    )
    candidate.setdefault(
        "resistanceMode",
        "BODY_WEIGHT" if candidate.get("exerciseType") == "BODY_WEIGHT" else "EXTERNAL_LOAD",
    )
    candidate.setdefault("movementKey", str(candidate.get("name") or "").strip().casefold())
    candidate.setdefault(
        "exerciseCategory",
        None
        if candidate.get("exerciseType") in {"COUNTUP", "COUNTDOWN"}
        else "MODERATE_COMPOUND",
    )
    declared_equipment_ids = [
        item
        for item in [
            candidate.get("equipmentId"),
            *candidate.get("requiredAccessoryEquipmentIds", []),
        ]
        if item is not None
    ]
    candidate.setdefault(
        "requiredCapabilities",
        [f"USE_EQUIPMENT:{item_id}" for item_id in declared_equipment_ids],
    )
    candidate.setdefault(
        "implementUsage",
        [
            {
                "equipmentId": item_id,
                "quantity": {
                    "DUMBBELL": 1,
                    "DUMBBELLS": 2,
                }.get(_all_equipment_items(equipment).get(item_id, {}).get("type"), 1),
            }
            for item_id in declared_equipment_ids
        ],
    )
    existing_category = candidate.get("exerciseCategory")
    candidate.setdefault(
        "jointDemand",
        "SINGLE_JOINT" if existing_category == "ISOLATION" else "MULTI_JOINT",
    )
    candidate.setdefault(
        "loadingDemand",
        "HIGH" if existing_category == "HEAVY_COMPOUND" else "MODERATE",
    )
    candidate.setdefault(
        "warmupDemand",
        "HIGH" if existing_category == "HEAVY_COMPOUND" else "MODERATE",
    )
    try:
        validate_json_schema(candidate, INVENTORY_CANDIDATE_SCHEMA)
    except JsonSchemaValidationError as error:
        json_path = (
            "/" + "/".join(str(part) for part in error.absolute_path)
            if error.absolute_path
            else None
        )
        raise InventoryCandidateError(
            f"Candidate does not match the inventory schema: {error.message}",
            [{"path": json_path, "code": "INVALID_SCHEMA", "message": error.message}],
            candidate=candidate,
        ) from error
    candidate = _normalize_candidate_semantics(candidate, equipment)
    primary_ids, accessory_ids = _equipment_ids(equipment)
    name = candidate.get("name")
    exercise_type = candidate.get("exerciseType")
    equipment_id = candidate.get("equipmentId")
    body_weight_percentage = candidate.get("bodyWeightPercentage")
    required_accessories = candidate.get("requiredAccessoryEquipmentIds")
    errors: list[dict[str, Any]] = []

    def add(path: str | None, code: str, message: str) -> None:
        errors.append({"path": path, "code": code, "message": message})

    if not isinstance(name, str) or not name.strip():
        add("/name", "INVALID_NAME", "Exercise candidate is missing a name")
        name = name if isinstance(name, str) else "Unknown"
    elif contains_programming(name):
        add("/name", "INVALID_NAME", "Keep sets, loads, tempo and effort in the prescription, not the exercise name")
    if exercise_type not in EXERCISE_TYPES:
        add(
            "/exerciseType",
            "INVALID_EXERCISE_TYPE",
            f"{name}: invalid exerciseType {exercise_type!r}",
        )
    if equipment_id is not None and equipment_id not in primary_ids:
        add(
            "/equipmentId" if equipment_id in accessory_ids else None,
            "UNKNOWN_PRIMARY_EQUIPMENT",
            f"{name}: unknown equipmentId {equipment_id!r}",
        )
    try:
        _validate_primary_equipment_compatibility(candidate, equipment)
    except ValueError as error:
        add("/exerciseType", "EQUIPMENT_TYPE_MISMATCH", str(error))
    equipment_is_outside_batch = (
        allowed_equipment_ids is not None
        and (
            (not allowed_equipment_ids and equipment_id is not None)
            or (bool(allowed_equipment_ids) and equipment_id not in allowed_equipment_ids)
        )
    )
    if equipment_is_outside_batch:
        allowed_text = sorted(allowed_equipment_ids) if allowed_equipment_ids else [None]
        add(
            None,
            "OUTSIDE_BATCH",
            f"{name}: equipmentId {equipment_id!r} is outside this batch; allowed {allowed_text}",
        )
    if not isinstance(required_accessories, list):
        add(
            "/requiredAccessoryEquipmentIds",
            "INVALID_ACCESSORIES",
            f"{name}: requiredAccessoryEquipmentIds must be an array",
        )
        required_accessories = []
    if len(required_accessories) != len(set(required_accessories)):
        add(
            "/requiredAccessoryEquipmentIds",
            "DUPLICATE_ACCESSORY",
            f"{name}: duplicate accessory IDs",
        )
    unknown_accessories = set(required_accessories) - _accepted_support_ids(equipment)
    if unknown_accessories:
        add(
            "/requiredAccessoryEquipmentIds"
            if unknown_accessories <= (primary_ids - _additional_load_equipment_ids(equipment))
            else None,
            "UNKNOWN_ACCESSORY",
            f"{name}: unknown accessory IDs {sorted(unknown_accessories)}",
        )
    if require_any_accessory and not required_accessories:
        add(
            "/requiredAccessoryEquipmentIds",
            "MISSING_ACCESSORY",
            f"{name}: this batch requires at least one listed accessory",
        )
    linked_ids = {
        item for item in [equipment_id, *required_accessories] if item is not None
    }
    unavailable_capabilities = set(candidate["requiredCapabilities"]) - _capabilities_for_equipment_ids(
        equipment, linked_ids
    )
    if unavailable_capabilities:
        add(
            "/requiredCapabilities",
            "UNAVAILABLE_CAPABILITY",
            f"{name}: requires unavailable capabilities {sorted(unavailable_capabilities)}",
        )
    try:
        _validate_equipment_family_capabilities(candidate, equipment)
    except ValueError as error:
        add("/requiredCapabilities", "CABLE_FAMILY", str(error))
    all_items = _all_equipment_items(equipment)
    usage_ids = [usage["equipmentId"] for usage in candidate["implementUsage"]]
    declared_ids = {
        item for item in [equipment_id, *required_accessories] if item is not None
    }
    if set(usage_ids) != declared_ids or len(usage_ids) != len(set(usage_ids)):
        add(
            "/implementUsage",
            "IMPLEMENT_USAGE",
            f"{name}: implementUsage must declare every and only linked equipment ID once",
        )
    for usage in candidate["implementUsage"]:
        item = all_items.get(usage["equipmentId"])
        if item is None:
            add(
                "/implementUsage",
                "IMPLEMENT_USAGE",
                f"{name}: implementUsage contains an unknown equipment ID",
            )
            break
        expected_quantity = {"DUMBBELL": 1, "DUMBBELLS": 2}.get(item.get("type"))
        if expected_quantity is not None and usage["quantity"] != expected_quantity:
            add(
                "/implementUsage",
                "IMPLEMENT_USAGE",
                f"{name}: {item.get('name', item['id'])} requires quantity "
                f"{expected_quantity}, got {usage['quantity']}",
            )
    percentage_issue = _body_weight_percentage_issue(candidate)
    if percentage_issue:
        add(
            "/bodyWeightPercentage",
            "BODY_WEIGHT_PERCENTAGE",
            f"{name}: {percentage_issue}",
        )
    if errors:
        raise InventoryCandidateError(str(errors[0]["message"]), errors, candidate=candidate)

    return {
        "name": name.strip(),
        "exerciseType": exercise_type,
        "equipmentId": equipment_id,
        "bodyWeightPercentage": body_weight_percentage,
        "requiredAccessoryEquipmentIds": list(required_accessories),
        **(
            {"executionMode": candidate["executionMode"]}
            if candidate.get("executionMode") in EXECUTION_MODES
            else {}
        ),
        **(
            {"resistanceMode": candidate["resistanceMode"]}
            if candidate.get("resistanceMode") in RESISTANCE_MODES
            else {}
        ),
        **(
            {"movementKey": candidate["movementKey"].strip()}
            if isinstance(candidate.get("movementKey"), str)
            and candidate["movementKey"].strip()
            else {}
        ),
        "exerciseCategory": _derive_exercise_category(candidate),
        "requiredCapabilities": list(candidate["requiredCapabilities"]),
        "implementUsage": copy.deepcopy(candidate["implementUsage"]),
        "jointDemand": candidate["jointDemand"],
        "loadingDemand": candidate["loadingDemand"],
        "warmupDemand": candidate["warmupDemand"],
    }


def _candidate_key(candidate: dict[str, Any]) -> CandidateKey:
    return (
        candidate["name"].strip().casefold(),
        candidate["exerciseType"],
        candidate.get("equipmentId"),
        tuple(sorted(candidate.get("requiredAccessoryEquipmentIds", []))),
    )


def _expand_candidate_repair_paths(error_paths: set[str]) -> set[str]:
    allowed = {path for path in error_paths if path and path != "/name"}
    type_group = {
        "/bodyWeightPercentage",
        "/exerciseType",
        "/resistanceMode",
        "/executionMode",
        "/exerciseCategory",
    }
    link_group = {"/equipmentId", "/requiredAccessoryEquipmentIds", "/implementUsage"}
    if allowed.intersection(type_group):
        allowed.update(type_group)
    if allowed.intersection(link_group):
        allowed.update(link_group)
        allowed.update(
            {
                "/requiredCapabilities",
                "/exerciseType",
                "/resistanceMode",
                "/executionMode",
                "/bodyWeightPercentage",
                "/exerciseCategory",
            }
        )
    return allowed


def _candidate_errors_are_repairable(errors: list[dict[str, Any]]) -> bool:
    return bool(errors) and all(
        isinstance(error.get("path"), str) and error["path"] not in {"", "/name"}
        for error in errors
    )


def _repair_inventory_candidates(
    client: Any,
    items: list[tuple[dict[str, Any], list[dict[str, Any]]]],
    equipment: dict[str, Any],
    caller: Callable[..., str | None],
    *,
    allowed_equipment_ids: set[str] | None = None,
    require_any_accessory: bool = False,
) -> tuple[list[dict[str, Any]], list[str]]:
    if not items:
        return [], []
    payload_items = []
    allowed_by_index: dict[int, set[str]] = {}
    for index, (candidate, errors) in enumerate(items):
        allowed_paths = _expand_candidate_repair_paths(
            {str(error.get("path")) for error in errors}
        )
        allowed_by_index[index] = allowed_paths
        payload_items.append(
            {
                "index": index,
                "candidate": candidate,
                "validationErrors": errors,
                "allowedPatchPaths": sorted(allowed_paths),
            }
        )
    messages = [
        {
            "role": "system",
            "content": (
                "Repair inventory exercise candidates using RFC 6902 JSON Patch. Return JSON only "
                "as {\"patches\":[{\"index\":0,\"patch\":[...]}]}. Fix only the supplied field "
                "errors. Never change /name. Never invent equipment IDs. Cardio machines must not "
                "appear in requiredAccessoryEquipmentIds. A WEIGHTVEST may stay there as additional "
                "load on another primary movement. Other primary equipment IDs must not appear in "
                "requiredAccessoryEquipmentIds; drop them or switch equipmentId if the true "
                "primary implement was mis-assigned. BODY_WEIGHT needs bodyWeightPercentage in "
                "(1, 100]. Weighted calisthenics stay BODY_WEIGHT with a percentage. Keep "
                "implementUsage aligned with linked equipment IDs."
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {
                    "candidates": payload_items,
                    "equipment": {
                        "equipments": equipment.get("equipments", []),
                        "accessoryEquipments": equipment.get("accessoryEquipments", []),
                    },
                    "availableCapabilities": sorted(_available_capabilities(equipment)),
                },
                ensure_ascii=False,
            ),
        },
    ]
    content = caller(
        client,
        messages,
        f"Repairing {len(items)} inventory candidate(s)",
        show_loading=False,
    )
    payload = _json_object(content, "inventory candidate repair")
    patches = payload.get("patches")
    if not isinstance(patches, list):
        raise ValueError("inventory candidate repair must contain a patches array")
    repaired: list[dict[str, Any]] = []
    rejected: list[str] = []
    repaired_indexes: set[int] = set()
    for entry in patches:
        if not isinstance(entry, dict):
            continue
        try:
            index = int(entry["index"])
        except (KeyError, TypeError, ValueError):
            continue
        if index in repaired_indexes or index not in allowed_by_index:
            continue
        operations = entry.get("patch")
        if not isinstance(operations, list):
            continue
        candidate, _errors = items[index]
        allowed_paths = allowed_by_index[index]
        try:
            validate_patch_operations_scope(operations, allowed_paths, allowed_paths)
            patched = apply_json_patch(candidate, operations)
            validate_changed_paths_scope(
                collect_changed_json_paths(candidate, patched),
                allowed_paths,
                allowed_paths,
            )
            repaired.append(
                _validate_candidate(
                    patched,
                    equipment,
                    allowed_equipment_ids=allowed_equipment_ids,
                    require_any_accessory=require_any_accessory,
                )
            )
            repaired_indexes.add(index)
        except (IndexError, KeyError, TypeError, ValueError) as error:
            rejected.append(f"{candidate.get('name', 'Unknown')}: {error}")
            repaired_indexes.add(index)
    for index, (candidate, errors) in enumerate(items):
        if index in repaired_indexes:
            continue
        rejected.append(str(errors[0]["message"]))
    return repaired, rejected


def _parse_inventory(
    content: str | None,
    equipment: dict[str, Any],
    allowed_equipment_ids: set[str] | None = None,
    recover_all_invalid: bool = False,
    require_any_accessory: bool = False,
    repair_client: Any | None = None,
    repair_caller: Callable[..., str | None] | None = None,
    log_prefix: str = "Inventory",
    rejections: list[str] | None = None,
) -> list[dict[str, Any]]:
    payload = _json_object(content, "exercise inventory")
    raw_exercises = payload.get("exercises")
    if not isinstance(raw_exercises, list):
        raise ValueError("Exercise inventory must contain an exercises array")
    exercises: list[dict[str, Any]] = []
    seen = set()
    rejected: list[str] = []
    pending_repair: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []

    def retain(candidate: dict[str, Any]) -> None:
        key = _candidate_key(candidate)
        if key not in seen:
            seen.add(key)
            exercises.append(candidate)

    for raw_candidate in raw_exercises:
        try:
            retain(
                _validate_candidate(
                    raw_candidate,
                    equipment,
                    allowed_equipment_ids=allowed_equipment_ids,
                    require_any_accessory=require_any_accessory,
                )
            )
        except InventoryCandidateError as error:
            if (
                repair_client is not None
                and repair_caller is not None
                and isinstance(error.candidate, dict)
                and _candidate_errors_are_repairable(error.errors)
                and _expand_candidate_repair_paths(
                    {str(item.get("path")) for item in error.errors}
                )
            ):
                pending_repair.append((error.candidate, error.errors))
            else:
                rejected.append(str(error))
        except ValueError as error:
            rejected.append(str(error))
    if pending_repair:
        try:
            repaired, repair_rejected = _repair_inventory_candidates(
                repair_client,
                pending_repair,
                equipment,
                repair_caller,
                allowed_equipment_ids=allowed_equipment_ids,
                require_any_accessory=require_any_accessory,
            )
        except ValueError as error:
            repaired = []
            repair_rejected = [
                str(errors[0]["message"]) for _candidate, errors in pending_repair
            ]
            repair_rejected.append(str(error))
        if repaired:
            print(
                f"{log_prefix}: validation repaired {len(repaired)} candidate(s).\n"
                + "\n".join(f"  - {candidate['name']}" for candidate in repaired[:5])
                + (f"\n  ... {len(repaired) - 5} more repaired." if len(repaired) > 5 else ""),
                flush=True,
            )
            for candidate in repaired:
                retain(candidate)
        rejected.extend(repair_rejected)
    if rejected:
        if rejections is not None:
            rejections.extend(rejected)
        print(
            f"{log_prefix}: validation rejected {len(rejected)} candidate(s).\n"
            + "\n".join(f"  - {error}" for error in rejected[:5])
            + (f"\n  ... {len(rejected) - 5} more rejected." if len(rejected) > 5 else ""),
            flush=True,
        )
    if raw_exercises and not exercises and not recover_all_invalid:
        raise ValueError(
            "Every inventory candidate was invalid. First errors: " + "; ".join(rejected[:3])
        )
    body_weight_values = [
        float(exercise["bodyWeightPercentage"])
        for exercise in exercises
        if exercise["exerciseType"] == "BODY_WEIGHT"
    ]
    if len(body_weight_values) >= 8:
        most_common_count = Counter(body_weight_values).most_common(1)[0][1]
        if most_common_count / len(body_weight_values) >= 0.9:
            raise ValueError(
                "BODY_WEIGHT estimates are implausibly uniform; estimate the effective body-mass "
                "percentage independently for each movement instead of using one default"
            )
    return exercises


def _call_inventory(
    client: Any,
    equipment: dict[str, Any],
    request: str,
    *,
    audit_existing: list[dict[str, Any]] | None = None,
    scope_description: str | None = None,
    allowed_equipment_ids: set[str] | None = None,
    require_any_accessory: bool = False,
    show_loading: bool = True,
    call_json: Callable[..., str | None] = json_call_reasoner_only_with_loading,
    retry_call: Callable[..., str | None] | None = None,
    log_prefix: str = "Inventory",
    rejections: list[str] | None = None,
) -> list[dict[str, Any]]:
    equipment = scoped_equipment(equipment, allowed_equipment_ids)
    equipment_context = _format_equipment_context(equipment)
    system_prompt = AUDIT_SYSTEM_PROMPT if audit_existing is not None else INVENTORY_SYSTEM_PROMPT
    user_parts = [equipment_context, f"User scope request:\n{request.strip() or 'No additional restrictions.'}"]
    user_parts.append(
        "Available capability enum values (requiredCapabilities may contain only these):\n"
        + json.dumps(sorted(_available_capabilities(equipment)), ensure_ascii=False)
    )
    example_primary_id = (
        next(iter(allowed_equipment_ids), None)
        if allowed_equipment_ids is not None
        else None
    )
    example_timed = _all_equipment_items(equipment).get(example_primary_id, {}).get("type") == "CARDIO_MACHINE"
    example_accessory_ids = (
        [next(iter(sorted(_equipment_ids(equipment)[1])))]
        if require_any_accessory and _equipment_ids(equipment)[1]
        else []
    )
    example_usage_ids = [
        item_id for item_id in [example_primary_id, *example_accessory_ids] if item_id is not None
    ]
    user_parts.append(
        "Required JSON candidate schema (every item must match exactly; no extra properties):\n"
        + json.dumps(INVENTORY_CANDIDATE_SCHEMA, indent=2)
        + "\nExample JSON output:\n"
        + json.dumps(
            {
                "exercises": [
                    {
                        "name": "Example Exercise",
                        "exerciseType": (
                            "COUNTUP" if example_timed else
                            "BODY_WEIGHT" if allowed_equipment_ids == set() else "WEIGHT"
                        ),
                        "equipmentId": example_primary_id,
                        "bodyWeightPercentage": (
                            100.0 if allowed_equipment_ids == set() else None
                        ),
                        "requiredAccessoryEquipmentIds": example_accessory_ids,
                        "executionMode": "OPEN_DURATION" if example_timed else "REPETITIONS",
                        "resistanceMode": (
                            "BODY_WEIGHT" if allowed_equipment_ids == set() else "EXTERNAL_LOAD"
                        ),
                        "movementKey": "example-exercise",
                        "exerciseCategory": None if example_timed else "MODERATE_COMPOUND",
                        "requiredCapabilities": [
                            f"USE_EQUIPMENT:{item_id}" for item_id in example_usage_ids
                        ],
                        "implementUsage": [
                            {
                                "equipmentId": item_id,
                                "quantity": {
                                    "DUMBBELL": 1,
                                    "DUMBBELLS": 2,
                                }.get(
                                    _all_equipment_items(equipment)
                                    .get(item_id, {})
                                    .get("type"),
                                    1,
                                ),
                            }
                            for item_id in example_usage_ids
                        ],
                        "jointDemand": "MULTI_JOINT",
                        "loadingDemand": "MODERATE",
                        "warmupDemand": "MODERATE",
                    }
                ]
            },
            indent=2,
        )
    )
    if scope_description:
        user_parts.append(
            "This request is one bounded inventory batch. Return exercises only for this scope:\n"
            + scope_description
        )
    if audit_existing is not None:
        user_parts.append(
            "Existing inventory to audit:\n" + json.dumps(audit_existing, ensure_ascii=False)
        )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]
    loading_message = (
        "Auditing exercise coverage" if audit_existing is not None else "Enumerating exercises"
    )
    loading_message = f"{log_prefix} / {loading_message}"
    last_error = None
    for attempt in range(1, 4):
        print(f"{loading_message}: request started (attempt {attempt}/3).", flush=True)
        caller = retry_call if attempt > 1 and retry_call else call_json
        content = caller(
            client,
            messages,
            loading_message,
            **({"show_loading": False} if not show_loading else {}),
        )
        try:
            parsed = _parse_inventory(
                content,
                equipment,
                allowed_equipment_ids=allowed_equipment_ids,
                recover_all_invalid=audit_existing is not None,
                rejections=rejections,
                require_any_accessory=require_any_accessory,
                repair_client=client,
                repair_caller=retry_call or call_json,
                log_prefix=loading_message,
            )
            print(
                f"{loading_message}: received {len(parsed)} valid distinct candidate(s).",
                flush=True,
            )
            return parsed
        except ValueError as error:
            last_error = error
            messages.append({"role": "assistant", "content": content or ""})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"Validation failed: {error}. Correct the inventory and return the "
                        "complete JSON object only."
                    ),
                }
            )
    raise ValueError(f"Could not produce a valid exercise inventory: {last_error}")


def _unwrap_definition_object(raw_definition: Any) -> dict[str, Any]:
    if not isinstance(raw_definition, dict):
        raise ValueError("Exercise definition must be an object")
    if isinstance(raw_definition.get("exerciseDefinition"), dict):
        return raw_definition["exerciseDefinition"]
    elif isinstance(raw_definition.get("definition"), dict):
        return raw_definition["definition"]
    elif (
        isinstance(raw_definition.get("exerciseDefinitions"), list)
        and len(raw_definition["exerciseDefinitions"]) == 1
        and isinstance(raw_definition["exerciseDefinitions"][0], dict)
    ):
        return raw_definition["exerciseDefinitions"][0]
    return raw_definition


def _validate_definition(
    raw_definition: Any,
    candidate: dict[str, Any],
    equipment: dict[str, Any] | None = None,
) -> dict[str, Any]:
    raw_definition = _unwrap_definition_object(raw_definition)
    percentage_issue = _body_weight_percentage_issue(candidate)
    if percentage_issue:
        raise DefinitionValidationError(percentage_issue, {"/bodyWeightPercentage"})

    definition = {
        field: copy.deepcopy(candidate.get(field))
        for field in (
            "name",
            "exerciseType",
            "equipmentId",
            "bodyWeightPercentage",
            "requiredAccessoryEquipmentIds",
        )
    }
    for field in (
        "name", "exerciseType", "equipmentId", "bodyWeightPercentage",
        "requiredAccessoryEquipmentIds",
    ):
        if raw_definition.get(field) != candidate.get(field):
            raise DefinitionValidationError(
                f"Definition changed candidate-owned field {field}",
                {f"/{field}"},
            )

    primary_muscles = raw_definition.get("muscleGroups")
    if primary_muscles is None:
        primary_muscles = raw_definition.get("primaryMuscleGroups")
    if primary_muscles is None:
        primary_muscles = raw_definition.get("primaryMuscles")
    secondary_muscles = raw_definition.get("secondaryMuscleGroups")
    if secondary_muscles is None:
        secondary_muscles = []
    category = raw_definition.get("exerciseCategory")
    if not isinstance(primary_muscles, list) or not primary_muscles:
        raise DefinitionValidationError(
            "Definition requires at least one primary muscle group",
            {"/muscleGroups"},
        )
    if not isinstance(secondary_muscles, list):
        raise DefinitionValidationError(
            "Definition secondaryMuscleGroups must be an array",
            {"/secondaryMuscleGroups"},
        )
    invalid_primary_muscles = [
        muscle
        for muscle in primary_muscles
        if not isinstance(muscle, str) or not fix_muscle_groups([muscle])
    ]
    invalid_secondary_muscles = [
        muscle
        for muscle in secondary_muscles
        if not isinstance(muscle, str) or not fix_muscle_groups([muscle])
    ]
    if invalid_primary_muscles or invalid_secondary_muscles:
        invalid_details = []
        if invalid_primary_muscles:
            invalid_details.append(f"/muscleGroups: {invalid_primary_muscles!r}")
        if invalid_secondary_muscles:
            invalid_details.append(
                f"/secondaryMuscleGroups: {invalid_secondary_muscles!r}"
            )
        repair_paths = set()
        if invalid_primary_muscles:
            repair_paths.add("/muscleGroups")
        if invalid_secondary_muscles:
            repair_paths.add("/secondaryMuscleGroups")
        raise DefinitionValidationError(
            "Definition contains muscle groups outside the allowed enum list at "
            + "; ".join(invalid_details),
            repair_paths,
        )

    primary_muscles = list(dict.fromkeys(fix_muscle_groups(primary_muscles)))
    secondary_muscles = list(dict.fromkeys(fix_muscle_groups(secondary_muscles)))
    secondary_muscles = [muscle for muscle in secondary_muscles if muscle not in primary_muscles]
    if not primary_muscles:
        raise DefinitionValidationError(
            "Definition requires at least one valid primary muscle group",
            {"/muscleGroups"},
        )
    invalid_primary_regions = [
        muscle for muscle in primary_muscles if muscle in NON_MUSCLE_PRIMARY_GROUPS
    ]
    if invalid_primary_regions:
        raise DefinitionValidationError(
            f"Definition primary muscles contain joints or contact regions: {invalid_primary_regions}",
            {"/muscleGroups"},
        )

    if candidate["exerciseType"] in {"COUNTUP", "COUNTDOWN"}:
        category = None
    else:
        category = candidate.get("exerciseCategory") or category
        if category not in EXERCISE_CATEGORIES:
            raise DefinitionValidationError(
                "Definition exerciseCategory must use an allowed app enum",
                {"/exerciseCategory"},
            )

    definition.update(
        muscleGroups=primary_muscles,
        secondaryMuscleGroups=secondary_muscles,
        exerciseCategory=category,
    )
    definition["id"] = build_exercise_definition_id(definition)
    return definition


def _repair_definition_with_json_patch(
    client: Any,
    definition: dict[str, Any],
    candidate: dict[str, Any],
    validation_error: DefinitionValidationError,
    caller: Callable[..., str | None],
) -> dict[str, Any]:
    allowed_paths = validation_error.repair_paths
    if not allowed_paths:
        raise ValueError("Definition validation error has no patchable paths")
    messages = [
        {
            "role": "system",
            "content": (
                "You repair an ExerciseDefinition using JSON Patch (RFC 6902). Return JSON "
                "only as {\"patch\": [...]}. Change only the explicitly allowed paths. "
                "Every muscle value must be selected exactly from the supplied allowed enum "
                "list. Candidate-owned fields must exactly match the supplied candidate. "
                "Do not change any unrelated field."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Validation error:\n{validation_error}\n\n"
                "Allowed patch paths:\n"
                + ", ".join(sorted(allowed_paths))
                + "\n\nCandidate-owned values:\n"
                + json.dumps(candidate, indent=2, ensure_ascii=False)
                + "\n\n"
                "Allowed muscle enum values:\n"
                + ", ".join(sorted(MUSCLE_GROUPS))
                + "\n\nDefinition to patch:\n"
                + json.dumps(definition, indent=2, ensure_ascii=False)
            ),
        },
    ]
    content = caller(client, messages, "", show_loading=False)
    payload = json.loads(content or "")
    if isinstance(payload, list):
        patch_operations = payload
    elif isinstance(payload, dict) and isinstance(payload.get("patch"), list):
        patch_operations = payload["patch"]
    else:
        raise ValueError("Definition repair must return an RFC 6902 patch array")

    validate_patch_operations_scope(
        patch_operations,
        allowed_paths,
        allowed_paths,
    )
    repaired = apply_json_patch(definition, patch_operations)
    changed_paths = collect_changed_json_paths(definition, repaired)
    validate_changed_paths_scope(
        changed_paths,
        allowed_paths,
        allowed_paths,
    )
    return repaired


def _repair_definition_muscles_with_json_patch(
    client: Any,
    definition: dict[str, Any],
    validation_error: ValueError,
    caller: Callable[..., str | None],
) -> dict[str, Any]:
    """Compatibility wrapper for the focused muscle-repair entry point."""
    scoped_error = DefinitionValidationError(str(validation_error), MUSCLE_PATCH_PATHS)
    candidate = {
        field: definition.get(field)
        for field in (
            "name",
            "exerciseType",
            "equipmentId",
            "bodyWeightPercentage",
            "requiredAccessoryEquipmentIds",
        )
    }
    return _repair_definition_with_json_patch(
        client,
        definition,
        candidate,
        scoped_error,
        caller,
    )


def _definition_emitter_messages(
    candidate: dict[str, Any],
    equipment: dict[str, Any] | None,
) -> list[dict[str, str]]:
    equipment_context = (
        _format_candidate_equipment_context(candidate, equipment)
        if equipment is not None
        else ""
    )
    user_content = (
        "Valid muscle enum values:\n"
        + ", ".join(sorted(MUSCLE_GROUPS))
        + "\n\nValid exerciseCategory values for WEIGHT/BODY_WEIGHT:\n"
        + ", ".join(sorted(EXERCISE_CATEGORIES))
        + "\nUse null exerciseCategory for COUNTUP/COUNTDOWN."
        + (
            "\n\nAvailable equipment context:\n" + equipment_context
            if equipment_context
            else ""
        )
        + "\n\nCandidate:\n"
        + json.dumps(candidate, indent=2, ensure_ascii=False)
    )
    return [
        {"role": "system", "content": DEFINITION_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]


def _definition_batch_messages(
    candidates: list[dict[str, Any]],
    equipment: dict[str, Any] | None,
    physical_plans=None,
) -> list[dict[str, str]]:
    candidate_rows = []
    for index, candidate in enumerate(candidates, start=1):
        row = {
            "candidateId": f"CANDIDATE_{index}",
            "candidate": candidate,
        }
        if equipment is not None:
            row["equipmentContext"] = _format_candidate_equipment_context(
                candidate,
                equipment,
            )
        plan = (physical_plans or {}).get(_candidate_key(candidate))
        if plan:
            row["physicalContext"] = plan["cues"]
        candidate_rows.append(row)
    system_prompt = (
        DEFINITION_SYSTEM_PROMPT
        + "\nYou will receive multiple candidates. Return JSON only as "
        '{"definitions":[{"candidateId":"CANDIDATE_1","definition":{...}}]}. '
        "Return exactly one definition for each candidateId, preserve every candidate-owned "
        "field exactly, and do not combine or omit candidates."
    )
    user_content = (
        "Valid muscle enum values:\n"
        + ", ".join(sorted(MUSCLE_GROUPS))
        + "\n\nValid exerciseCategory values for WEIGHT/BODY_WEIGHT:\n"
        + ", ".join(sorted(EXERCISE_CATEGORIES))
        + "\nUse null exerciseCategory for COUNTUP/COUNTDOWN."
        + "\n\nCandidates:\n"
        + json.dumps(candidate_rows, indent=2, ensure_ascii=False)
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_content},
    ]


def _parse_definition_batch(
    content: str | None,
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    payload = _json_object(content, "exercise definition batch")
    rows = payload.get("definitions")
    if not isinstance(rows, list) or len(rows) != len(candidates):
        raise ValueError("definition batch must return exactly one row per candidate")
    by_candidate_id: dict[str, dict[str, Any]] = {}
    for row in rows:
        if (
            not isinstance(row, dict)
            or set(row) != {"candidateId", "definition"}
            or not isinstance(row.get("candidateId"), str)
            or not isinstance(row.get("definition"), dict)
        ):
            raise ValueError("definition batch contains an invalid candidate row")
        candidate_id = row["candidateId"]
        if candidate_id in by_candidate_id:
            raise ValueError(f"definition batch duplicated {candidate_id}")
        by_candidate_id[candidate_id] = row["definition"]
    expected_ids = {f"CANDIDATE_{index}" for index in range(1, len(candidates) + 1)}
    if set(by_candidate_id) != expected_ids:
        raise ValueError("definition batch contains missing or unknown candidate IDs")
    return [
        _unwrap_definition_object(by_candidate_id[f"CANDIDATE_{index}"])
        for index in range(1, len(candidates) + 1)
    ]


def _plan_muscles(plan):
    """Only materialize unambiguous draft regions. Independent review replaces both arrays."""
    extra = plan.get("extension", {})
    stages = [plan, extra["following"]] if extra.get("kind") == "sequence" else [plan]
    regions = [AGGREGATE_MUSCLE_TAGS.get(stage.get("target"), ()) for stage in stages]
    if all(len(tags) == 1 for tags in regions):
        return list(dict.fromkeys(next(iter(tags)) for tags in regions))


def _muscle_messages(candidate, equipment, physical_plan):
    items = _all_equipment_items(equipment)
    gear = [_canonical_equipment_name(items[key]) for key in sorted(_linked_equipment_ids(candidate))]
    context = dict(equipment=gear, cues=physical_plan["cues"] if physical_plan else {},
                   allowedMuscleGroups=sorted(MUSCLE_GROUPS))
    movement = {k: candidate[k] for k in ("name", "exerciseType")}
    return [
        {"role": "system", "content": (
            "Return only a JSON object with muscleGroups and secondaryMuscleGroups arrays. "
            "Select direct targets and material assistants from allowedMuscleGroups. "
            "Exclude incidental stabilizers. Use an empty array for no assistants. " + MUSCLE_ROLE_GUIDANCE
        )},
        {"role": "user", "content": json.dumps(context) + "\nCandidate:\n" + json.dumps(movement)},
    ]


def _emit_definition(
    client: Any,
    candidate: dict[str, Any],
    *,
    equipment: dict[str, Any] | None = None,
    use_reasoner: bool,
    call_reasoner: Callable[..., str | None],
    call_chat: Callable[..., str | None],
    physical_plan=None,
    isolated=False,
) -> dict[str, Any]:
    if isolated:
        if physical_plan and (primary := _plan_muscles(physical_plan["plan"])):
            return _validate_definition(dict(candidate, muscleGroups=primary, secondaryMuscleGroups=[]),
                                        candidate, equipment)
        messages = _muscle_messages(candidate, equipment, physical_plan)
    else:
        messages = _definition_emitter_messages(candidate, equipment)
    if physical_plan and not isolated:
        messages[0]["content"] += "\nValidated movement context for muscle selection: " + json.dumps(physical_plan["cues"])
    caller = call_reasoner if use_reasoner else call_chat
    last_error = None
    for attempt in range(3):
        try:
            content = caller(client, messages, "", show_loading=False)
        except Exception as error:
            last_error = error
            if attempt < 2:
                time.sleep(2.0 * (attempt + 1))
            continue
        try:
            if isolated:
                from .mechanics import _unique
                fields = json.loads(content or "{}", object_pairs_hook=_unique)
                if (not isinstance(fields, dict) or set(fields) - {"muscleGroups", "secondaryMuscleGroups", "name", "exerciseType"}
                        or "secondaryMuscleGroups" not in fields):
                    raise ValueError("Return only both muscle arrays")
                return _validate_definition(dict(candidate, **fields), candidate, equipment)
            raw_definition = _unwrap_definition_object(
                _json_object(content, "exercise definition")
            )
            for _repair_attempt in range(3):
                try:
                    return _validate_definition(raw_definition, candidate, equipment)
                except DefinitionValidationError as error:
                    last_error = error
                    if not error.repair_paths:
                        break
                    raw_definition = _repair_definition_with_json_patch(
                        client,
                        raw_definition,
                        candidate,
                        error,
                        caller,
                    )
            return _validate_definition(raw_definition, candidate, equipment)
        except ValueError as error:
            last_error = error
            messages.append({"role": "assistant", "content": content or ""})
            messages.append(
                {
                    "role": "user",
                    "content": f"Validation failed: {error}. Return a corrected definition object only.",
                }
            )
    raise ValueError(f"Could not emit {candidate['name']}: {last_error}")


def _emit_definition_batch(
    client: Any,
    candidates: list[dict[str, Any]],
    *,
    equipment: dict[str, Any] | None,
    use_reasoner: bool,
    call_reasoner: Callable[..., str | None],
    call_chat: Callable[..., str | None],
    log_prefix: str = "Definition batch",
    physical_plans=None,
    isolated=False,
) -> tuple[list[dict[str, Any] | None], list[str]]:
    if isolated:
        candidate, = candidates
        try:
            row = _emit_definition(client, candidate, equipment=equipment, use_reasoner=use_reasoner,
                                   call_reasoner=call_reasoner, call_chat=call_chat, isolated=True,
                                   physical_plan=(physical_plans or {}).get(_candidate_key(candidate)))
            return [row], []
        except Exception as error:
            return [None], [f"{candidate['name']}: {error}"]
    caller = call_reasoner if use_reasoner else call_chat
    fallback_reason: str | None = None
    try:
        content = caller(
            client,
            _definition_batch_messages(candidates, equipment, physical_plans),
            "",
            show_loading=False,
        )
        raw_definitions = _parse_definition_batch(content, candidates)
    except Exception as error:
        raw_definitions = [None] * len(candidates)
        fallback_reason = str(error)

    emitted: list[dict[str, Any] | None] = []
    errors: list[str] = []
    fallback_count = 0
    fallback_details: list[str] = []
    for index, candidate in enumerate(candidates):
        raw_definition = raw_definitions[index]
        try:
            if raw_definition is not None:
                try:
                    emitted.append(
                        _validate_definition(raw_definition, candidate, equipment)
                    )
                    continue
                except ValueError as error:
                    fallback_details.append(f"{candidate['name']}: {error}")
            else:
                fallback_details.append(f"{candidate['name']}: missing or invalid batch row")
            fallback_count += 1
            emitted.append(
                _emit_definition(
                    client,
                    candidate,
                    equipment=equipment,
                    use_reasoner=use_reasoner,
                    call_reasoner=call_reasoner,
                    call_chat=call_chat,
                    physical_plan=(physical_plans or {}).get(_candidate_key(candidate)),
                )
            )
        except Exception as error:
            emitted.append(None)
            errors.append(f"{candidate['name']}: {error}")
    if fallback_count:
        reason = f" after batch response issue ({fallback_reason})" if fallback_reason else ""
        print(
            f"{log_prefix}: individual emission fallback for "
            f"{fallback_count}/{len(candidates)} candidate(s){reason}.\n"
            + "\n".join(f"  - {detail}" for detail in fallback_details[:5]),
            flush=True,
        )
    return emitted, errors


def _run_semantic_review(
    client: Any,
    definitions: list[dict[str, Any]],
    equipment: dict[str, Any],
    *,
    max_workers: int,
    semantic_review_call: Callable[..., str | None],
    batch_size: int = SEMANTIC_REVIEW_BATCH_SIZE,
    completed_batch_results: dict[int, tuple[list[dict[str, Any]], list[str]]] | None = None,
    batch_completed_callback: Callable[[int, list[dict[str, Any]], list[str]], None] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    batches = [
        definitions[index:index + batch_size]
        for index in range(0, len(definitions), batch_size)
    ]
    print(
        f"Stage 4/4: Independently reviewing {len(definitions)} definition(s) in "
        f"{len(batches)} batch(es).",
        flush=True,
    )
    ordered_results = dict(completed_batch_results or {})
    invalid_completed_indexes = set(ordered_results) - set(range(len(batches)))
    if invalid_completed_indexes:
        raise ValueError(f"Review checkpoint has invalid completed batch indexes: {sorted(invalid_completed_indexes)}")
    if ordered_results:
        print(
            f"Resuming with {len(ordered_results)}/{len(batches)} semantic review batch(es) already complete.",
            flush=True,
        )
    review_worker_count = min(max(1, max_workers), len(batches))
    review_started_at = time.monotonic()
    with ThreadPoolExecutor(max_workers=review_worker_count) as executor:
        future_to_index = {
            executor.submit(
                _review_definition_batch_resilient,
                client,
                batch,
                equipment,
                semantic_review_call,
                f"Review batch {index + 1}/{len(batches)}",
            ): index
            for index, batch in enumerate(batches)
            if index not in ordered_results
        }
        pending = set(future_to_index)
        completed_count = len(ordered_results)
        batch_errors: list[str] = []
        stop_scheduling = False
        while pending:
            completed, pending = wait(pending, timeout=30.0, return_when=FIRST_COMPLETED)
            if not completed:
                elapsed = int(time.monotonic() - review_started_at)
                active_batches = sorted(
                    future_to_index[future] + 1 for future in pending if future.running()
                )
                queued_count = sum(1 for future in pending if not future.running())
                print(
                    f"Semantic review still running: {completed_count}/{len(batches)} complete, "
                    f"active batches {active_batches}, {queued_count} queued ({elapsed}s elapsed).",
                    flush=True,
                )
                continue
            for future in completed:
                batch_index = future_to_index[future]
                if future.cancelled():
                    continue
                try:
                    ordered_results[batch_index] = future.result()
                except Exception as error:
                    failure = f"Semantic review batch {batch_index + 1} failed: {error}"
                    batch_errors.append(failure)
                    print(failure, flush=True)
                    if not stop_scheduling:
                        stop_scheduling = True
                        cancelled_count = 0
                        for queued_future in list(pending):
                            if queued_future.cancel():
                                pending.remove(queued_future)
                                cancelled_count += 1
                        if cancelled_count:
                            print(
                                f"Cancelled {cancelled_count} queued batch(es); waiting only for "
                                "requests already in flight so their successful results can be saved.",
                                flush=True,
                            )
                    continue
                completed_count += 1
                if batch_completed_callback is not None:
                    kept, discarded = ordered_results[batch_index]
                    batch_completed_callback(batch_index, kept, discarded)
                print(
                    f"Semantic review batches complete: {completed_count}/{len(batches)}",
                    flush=True,
                )
        if batch_errors:
            raise RuntimeError(
                f"{len(batch_errors)} semantic review batch(es) failed. Completed batches were "
                f"saved and will be skipped on retry. First failure: {batch_errors[0]}"
            )
    reviewed_definitions = []
    semantic_discards = []
    for batch_index in range(len(batches)):
        kept, discarded = ordered_results[batch_index]
        reviewed_definitions.extend(kept)
        semantic_discards.extend(discarded)
    reviewed_definitions, collision_discards = _deduplicate_reviewed_definitions(
        reviewed_definitions
    )
    semantic_discards.extend(collision_discards)
    print(
        f"Semantic review kept {len(reviewed_definitions)} definition(s) and discarded "
        f"{len(semantic_discards)} infeasible definition(s).",
        flush=True,
    )
    return reviewed_definitions, semantic_discards


def _request_complete_requirement_groups(
    client: Any,
    equipment_context: str,
    decisions: list[dict[str, Any]],
    call_json: Callable[..., str | None],
    batch_label: str,
) -> list[dict[str, Any]]:
    valid_ids = {decision["id"] for decision in decisions}
    system_prompt = (
        "Build a semantic physical-requirement matrix for every supplied exercise. Compare "
        "physical setup, execution, transition, finish, and unloading requirements even when "
        "names differ. Return JSON only as {\"groups\":[{\"setup\":string,"
        "\"memberIds\":[string],\"requirementClauses\":[{\"anyOf\":[string]}],"
        "\"missingEquipment\":[string],\"rationale\":string}]}. Every supplied definition "
        "must appear exactly once. Group equivalent setups together. Empty requirements mean "
        "the setup is feasible with declared equipment. Requirements must be physically "
        "mandatory, never optional, conventional, or a programming convenience. Do not directly "
        "choose keep/discard. Apply these capability meanings: "
        + json.dumps(CAPABILITY_SEMANTICS, ensure_ascii=False)
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": json.dumps(
                {"equipment": equipment_context, "decisions": decisions},
                ensure_ascii=False,
            ),
        },
    ]
    last_error: Exception | None = None
    for attempt in range(1, 4):
        content = call_json(client, messages, batch_label, show_loading=False)
        try:
            payload = _json_object(content, "global requirement matrix batch")
            groups = payload.get("groups")
            if not isinstance(groups, list):
                raise ValueError("Requirement matrix batch must contain a groups array")
            groups = [
                _normalize_matrix_group_requirements(group)
                if isinstance(group, dict)
                else group
                for group in groups
            ]
            grouped_ids = []
            for group in groups:
                if (
                    not isinstance(group, dict)
                    or set(group) != {
                        "setup", "memberIds", "requirementClauses",
                        "missingEquipment", "rationale",
                    }
                    or not isinstance(group.get("setup"), str)
                    or not group["setup"].strip()
                    or not isinstance(group.get("memberIds"), list)
                    or not group["memberIds"]
                    or any(member_id not in valid_ids for member_id in group["memberIds"])
                    or not isinstance(group.get("rationale"), str)
                    or not group["rationale"].strip()
                ):
                    raise ValueError("Requirement matrix batch contains an invalid group")
                _requirement_signature(
                    {
                        "requiredEquipmentIds": [],
                        "requirementClauses": group.get("requirementClauses"),
                        "missingEquipment": group.get("missingEquipment"),
                    }
                )
                _reject_contradictory_matrix_group(group)
                unknown = {
                    capability
                    for clause in group["requirementClauses"]
                    for capability in clause["anyOf"]
                    if capability not in EQUIPMENT_CAPABILITY_CATALOG
                }
                if unknown:
                    raise ValueError(f"Requirement matrix used unknown capabilities: {sorted(unknown)}")
                grouped_ids.extend(group["memberIds"])
            if len(grouped_ids) != len(set(grouped_ids)) or set(grouped_ids) != valid_ids:
                raise ValueError("Requirement matrix batch must cover every definition exactly once")
            return groups
        except (ValueError, json.JSONDecodeError) as error:
            last_error = error
            if attempt == 3:
                break
            messages.extend(
                [
                    {"role": "assistant", "content": content or ""},
                    {
                        "role": "user",
                        "content": f"Validation failed: {error}. Return a corrected object only.",
                    },
                ]
            )
    raise ValueError(
        f"Could not produce a complete {batch_label}: {last_error}"
    )


def _normalize_matrix_group_requirements(group: dict[str, Any]) -> dict[str, Any]:
    normalized_group = copy.deepcopy(group)
    clauses = normalized_group.get("requirementClauses")
    missing = normalized_group.get("missingEquipment")
    if not isinstance(clauses, list) or not isinstance(missing, list):
        return normalized_group
    normalized_missing = []
    for value in missing:
        if not isinstance(value, str):
            normalized_missing.append(value)
            continue
        token = re.sub(r"[^A-Z0-9]+", "_", value.strip().upper()).strip("_")
        capability = None
        if token in EQUIPMENT_CAPABILITY_CATALOG:
            capability = token
        else:
            suffix_matches = [
                candidate
                for candidate in EQUIPMENT_CAPABILITY_CATALOG
                if token.endswith(candidate)
                or (
                    "_" in candidate
                    and token.endswith("_".join(candidate.split("_")[-2:]))
                )
            ]
            if len(suffix_matches) == 1:
                capability = suffix_matches[0]
        if capability is None:
            normalized_missing.append(value)
        else:
            clauses.append({"anyOf": [capability]})
    deduplicated_clauses = []
    seen_clauses = set()
    for clause in clauses:
        if not isinstance(clause, dict) or not isinstance(clause.get("anyOf"), list):
            deduplicated_clauses.append(clause)
            continue
        normalized_alternatives = tuple(sorted(set(clause["anyOf"])))
        if normalized_alternatives and normalized_alternatives not in seen_clauses:
            seen_clauses.add(normalized_alternatives)
            deduplicated_clauses.append({"anyOf": list(normalized_alternatives)})
    normalized_group["requirementClauses"] = deduplicated_clauses
    normalized_group["missingEquipment"] = normalized_missing
    return normalized_group


def _reject_contradictory_matrix_group(group: dict[str, Any]) -> None:
    has_requirements = bool(group.get("requirementClauses") or group.get("missingEquipment"))
    rationale = str(group.get("rationale") or "")
    claims_requirements_are_available = re.search(
        r"\b(?:already (?:present|available|provided)|are present|is present|"
        r"no additional (?:equipment|capability|support) (?:is )?required)\b",
        rationale,
        re.I,
    )
    if has_requirements and claims_requirements_are_available:
        raise ValueError(
            "Requirement matrix group contradicts itself by declaring a requirement missing "
            "while its rationale says that requirement is present or unnecessary"
        )


def _run_global_semantic_consistency_review(
    client: Any,
    source_definitions: list[dict[str, Any]],
    reviewed_definitions: list[dict[str, Any]],
    semantic_discards: list[str],
    equipment: dict[str, Any],
    call_json: Callable[..., str | None],
    completed_matrix_batches: dict[int, list[dict[str, Any]]] | None = None,
    matrix_batch_completed_callback: Callable[[int, list[dict[str, Any]]], None] | None = None,
    verified_matrix_callback: Callable[[list[dict[str, Any]]], None] | None = None,
    matrix_max_workers: int = 2,
) -> tuple[list[dict[str, Any]], list[str]]:
    if len(source_definitions) < 2:
        return reviewed_definitions, semantic_discards
    equipment_context, _, id_to_reference = _review_equipment_context(equipment)
    referenced_sources = _definitions_with_equipment_references(
        source_definitions, id_to_reference
    )
    reviewed_by_id = {definition["id"]: definition for definition in reviewed_definitions}
    reviewed_by_name = {
        definition["name"].strip().casefold(): definition
        for definition in reviewed_definitions
    }
    discard_by_name = {}
    for reason in semantic_discards:
        name, separator, _ = reason.partition(":")
        if separator:
            discard_by_name[name.strip().casefold()] = reason

    decisions = []
    for definition in referenced_sources:
        source_id = definition["id"]
        normalized_name = definition["name"].strip().casefold()
        discard_reason = discard_by_name.get(normalized_name)
        decisions.append(
            {
                "id": source_id,
                "name": definition["name"],
                "equipmentId": definition.get("equipmentId"),
                "requiredAccessoryEquipmentIds": definition.get(
                    "requiredAccessoryEquipmentIds", []
                ),
                "currentDecision": "DISCARD" if discard_reason else "KEEP",
                "currentReason": discard_reason or "",
            }
        )

    valid_source_ids = {definition["id"] for definition in source_definitions}
    matrix_batch_size = 40
    decision_batches = [
        decisions[index:index + matrix_batch_size]
        for index in range(0, len(decisions), matrix_batch_size)
    ]
    completed_matrix_batches = dict(completed_matrix_batches or {})
    groups_by_batch = {
        index: copy.deepcopy(batch_groups)
        for index, batch_groups in completed_matrix_batches.items()
        if 0 <= index < len(decision_batches)
    }
    print(
        f"Building complete semantic requirement matrix in {len(decision_batches)} batch(es) "
        f"with up to {min(max(1, matrix_max_workers), len(decision_batches))} concurrent request(s).",
        flush=True,
    )
    pending_batches = [
        (index, decision_batch)
        for index, decision_batch in enumerate(decision_batches)
        if index not in groups_by_batch
    ]
    completed_count = len(groups_by_batch)
    if completed_count:
        print(
            f"Resuming with {completed_count}/{len(decision_batches)} global matrix batch(es) complete.",
            flush=True,
        )
    worker_count = min(max(1, matrix_max_workers), max(1, len(pending_batches)))
    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        future_to_index = {
            executor.submit(
                _request_complete_requirement_groups,
                client,
                equipment_context,
                decision_batch,
                call_json,
                f"Global matrix batch {index + 1}/{len(decision_batches)}",
            ): index
            for index, decision_batch in pending_batches
        }
        for future in as_completed(future_to_index):
            index = future_to_index[future]
            batch_groups = future.result()
            groups_by_batch[index] = copy.deepcopy(batch_groups)
            completed_count += 1
            if matrix_batch_completed_callback is not None:
                matrix_batch_completed_callback(index, batch_groups)
            print(
                f"Global matrix batches complete: {completed_count}/{len(decision_batches)}",
                flush=True,
            )
    groups = [
        group
        for index in range(len(decision_batches))
        for group in groups_by_batch[index]
    ]

    verification_messages = [
        {
            "role": "system",
            "content": (
                "Verify the global physical-requirement matrix. Return JSON only as "
                "{\"patch\":[RFC 6902 operations]}. Correct omissions, wrongly grouped "
                "definitions, and requirements that are optional rather than mandatory. Preserve "
                "exactly-once coverage of every supplied definition ID. Every "
                "path must be /groups or below it. Do not directly choose keep/discard. Apply "
                "the supplied capability semantics and return an empty patch if correct."
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {
                    "equipment": equipment_context,
                    "decisions": decisions,
                    "capabilitySemantics": CAPABILITY_SEMANTICS,
                    "matrix": {"groups": groups},
                },
                ensure_ascii=False,
            ),
        },
    ]
    print(
        "Matrix construction complete. Starting final cross-batch semantic verification.",
        flush=True,
    )
    verification_content = call_json(
        client,
        verification_messages,
        "Verifying global requirement matrix",
        show_loading=True,
    )
    verification_payload = _json_object(
        verification_content, "global requirement matrix verification"
    )
    operations = verification_payload.get("patch")
    if not isinstance(operations, list):
        raise ValueError("Global requirement matrix verification must contain a patch array")
    for operation in operations:
        path = operation.get("path") if isinstance(operation, dict) else None
        if not isinstance(path, str) or not (path == "/groups" or path.startswith("/groups/")):
            raise ValueError("Global requirement matrix verification used an out-of-scope path")
    verified_matrix = apply_json_patch({"groups": groups}, operations)
    if not isinstance(verified_matrix, dict) or not isinstance(verified_matrix.get("groups"), list):
        raise ValueError("Global requirement matrix verification produced an invalid matrix")
    groups = [
        _normalize_matrix_group_requirements(group)
        if isinstance(group, dict)
        else group
        for group in verified_matrix["groups"]
    ]
    if verified_matrix_callback is not None:
        verified_matrix_callback(groups)
    verified_member_ids = []
    for group in groups:
        if (
            not isinstance(group, dict)
            or set(group) != {
                "setup", "memberIds", "requirementClauses", "missingEquipment", "rationale"
            }
            or not isinstance(group.get("setup"), str)
            or not group["setup"].strip()
            or not isinstance(group.get("memberIds"), list)
            or not group["memberIds"]
            or any(member_id not in valid_source_ids for member_id in group["memberIds"])
            or not isinstance(group.get("rationale"), str)
            or not group["rationale"].strip()
        ):
            raise ValueError("Verified global requirement matrix contains an invalid group")
        _requirement_signature(
            {
                "requiredEquipmentIds": [],
                "requirementClauses": group.get("requirementClauses"),
                "missingEquipment": group.get("missingEquipment"),
            }
        )
        _reject_contradictory_matrix_group(group)
        unknown = {
            capability
            for clause in group["requirementClauses"]
            for capability in clause["anyOf"]
            if capability not in EQUIPMENT_CAPABILITY_CATALOG
        }
        if unknown:
            raise ValueError(
                f"Verified global matrix used unknown capabilities: {sorted(unknown)}"
            )
        verified_member_ids.extend(group["memberIds"])
    if len(verified_member_ids) != len(set(verified_member_ids)):
        raise ValueError("Verified global matrix assigned an ID to multiple groups")
    if set(verified_member_ids) != valid_source_ids:
        raise ValueError("Verified global matrix does not cover every definition exactly once")

    group_by_member = {
        member_id: group for group in groups for member_id in group.get("memberIds", [])
    }
    kept = []
    discarded = []
    for source in source_definitions:
        source_id = source["id"]
        normalized_name = source["name"].strip().casefold()
        existing = reviewed_by_id.get(source_id) or reviewed_by_name.get(normalized_name)
        was_feasible = existing is not None and normalized_name not in discard_by_name
        group = group_by_member[source_id]
        is_feasible = was_feasible
        reason = discard_by_name.get(normalized_name, "globally inconsistent or infeasible")
        declared_ids = {
            value
            for value in [
                source.get("equipmentId"),
                *source.get("requiredAccessoryEquipmentIds", []),
            ]
            if value is not None
        }
        available_capabilities = _capabilities_for_equipment_ids(equipment, declared_ids)
        unsatisfied = [
            clause["anyOf"]
            for clause in group["requirementClauses"]
            if not set(clause["anyOf"]).intersection(available_capabilities)
        ]
        missing = group["missingEquipment"]
        is_feasible = not unsatisfied and not missing
        reason = group["rationale"].strip()
        if unsatisfied:
            reason += f"; unsatisfied capability alternatives {unsatisfied}"
        if missing:
            reason += "; missing equipment " + ", ".join(missing)
        if is_feasible:
            kept.append(copy.deepcopy(existing or source))
        else:
            if reason.startswith(f"{source['name']}:"):
                discarded.append(reason)
            else:
                discarded.append(f"{source['name']}: {reason}")
    kept, collision_discards = _deduplicate_reviewed_definitions(kept)
    discarded.extend(collision_discards)
    print(
        f"Global consistency audit kept {len(kept)} definition(s) and discarded "
        f"{len(discarded)} definition(s).",
        flush=True,
    )
    return kept, discarded


def _library_payload(
    definitions: list[dict[str, Any]],
    equipment: dict[str, Any],
    generation_failures: list[str],
    semantic_discards: list[str],
    *,
    review_status: str | None = None,
) -> dict[str, Any]:
    canonical_definitions = []
    for definition in definitions:
        canonical = copy.deepcopy(definition)
        canonical.pop("instructions", None)
        canonical.pop("instructionEquipmentIds", None)
        canonical_definitions.append(canonical)
    payload = {
        "format": "myworkoutassistant.exercise-library",
        "schemaVersion": 2,
        "exerciseDefinitions": canonical_definitions,
        "exerciseMovements": [],
        "equipments": copy.deepcopy(equipment.get("equipments", [])),
        "accessoryEquipments": copy.deepcopy(equipment.get("accessoryEquipments", [])),
        "generationFailures": generation_failures,
        "semanticDiscards": semantic_discards,
    }
    if review_status is not None:
        payload["reviewStatus"] = review_status
    return payload


def _require_review_retention(
    payload: dict[str, Any],
    source_definitions: list[dict[str, Any]],
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    *,
    min_retention: float | None = None,
) -> None:
    retained_count = len(payload["exerciseDefinitions"])
    source_count = len(source_definitions)
    threshold = (1 - MAX_SEMANTIC_DISCARD_FRACTION) if min_retention is None else min_retention
    if retained_count and retained_count >= source_count * threshold:
        return
    failed = copy.deepcopy(payload)
    failed["reviewStatus"] = "FAILED"
    failed["sourceExerciseDefinitions"] = copy.deepcopy(source_definitions)
    failed["exerciseDefinitions"] = copy.deepcopy(source_definitions)
    if progress_callback is not None:
        progress_callback(failed)
    raise ValueError(
        f"Review retained {retained_count}/{source_count} definitions, below the "
        f"{int(threshold * 100)}% safety limit "
        "(at least one definition is required). Source definitions were preserved "
        "when a checkpoint callback was supplied."
    )


def _serialize_review_progress(
    definitions: list[dict[str, Any]],
    completed_results: dict[int, tuple[list[dict[str, Any]], list[str]]],
    batch_size: int = SEMANTIC_REVIEW_BATCH_SIZE,
) -> dict[str, Any]:
    return {
        "batchSize": batch_size,
        "sourceDefinitionIds": [definition["id"] for definition in definitions],
        "completedBatches": {
            str(index): {
                "keptDefinitions": copy.deepcopy(kept),
                "discards": list(discards),
            }
            for index, (kept, discards) in sorted(completed_results.items())
        },
    }


def _load_review_progress(
    checkpoint: dict[str, Any],
    definitions: list[dict[str, Any]],
    batch_size: int = SEMANTIC_REVIEW_BATCH_SIZE,
) -> dict[int, tuple[list[dict[str, Any]], list[str]]]:
    progress = checkpoint.get("reviewProgress")
    if progress is None:
        return {}
    if not isinstance(progress, dict):
        raise ValueError("Review checkpoint has invalid reviewProgress")
    if progress.get("batchSize") != batch_size:
        print(
            f"Review batch size changed from {progress.get('batchSize')} to {batch_size}; "
            "resetting only saved semantic-review progress.",
            flush=True,
        )
        return {}
    if progress.get("sourceDefinitionIds") != [definition["id"] for definition in definitions]:
        raise ValueError("Review checkpoint definitions changed after partial review")
    serialized_batches = progress.get("completedBatches")
    if not isinstance(serialized_batches, dict):
        raise ValueError("Review checkpoint has invalid completedBatches")
    completed = {}
    for raw_index, result in serialized_batches.items():
        if not str(raw_index).isdigit() or not isinstance(result, dict):
            raise ValueError("Review checkpoint contains an invalid completed batch")
        kept = result.get("keptDefinitions")
        discards = result.get("discards")
        if not isinstance(kept, list) or not isinstance(discards, list):
            raise ValueError("Review checkpoint contains invalid completed batch output")
        completed[int(raw_index)] = (copy.deepcopy(kept), list(map(str, discards)))
    return completed


def _fast_review(client, messages, *args, **kwargs):
    # Review repairs include the rejected response. Initial votes remain independent.
    caller = json_call_reasoner_only_with_loading if len(messages) > 2 else json_call_chat_max_with_loading
    return caller(client, messages, *args, **kwargs)


_fast_review.disputed = json_call_reasoner_only_with_loading


def generate_exercise_library(
    client: Any,
    equipment: dict[str, Any],
    request: str = "",
    *,
    inventory_client: Any = None,
    use_reasoner_for_emitters: bool = False,
    audit_passes: int = 1,
    max_workers: int = 4,
    definition_batch_size: int = DEFINITION_EMISSION_BATCH_SIZE,
    scope_inventory_by_equipment: bool = True,
    inventory_call: Callable[..., str | None] | None = None,
    reasoner_call: Callable[..., str | None] | None = None,
    chat_call: Callable[..., str | None] = json_call_chat_max_with_loading,
    semantic_review_call: Callable[..., str | None] | None = None,
    global_consistency_call: Callable[..., str | None] | None = None,
    review_checkpoint_callback: Callable[[dict[str, Any]], None] | None = None,
    max_definitions: int = 0,
    requested_candidates: list[dict[str, Any]] | None = None,
    planning_calls: tuple[Callable, Callable] | None = None,
    existing_definitions: tuple = (),
    use_catalogue: bool = True,
    movement_inventory: dict | None = None,
    inventory_archives: tuple = (),
    base_coverage: dict | None = None,
    inventory_cache: InventoryCache | None = None,
    coverage_report: dict | None = None,
    base_library: dict | None = None,
    aliases: dict | None = None,
    resume_planning_from: dict | None = None,
    identity_call: Callable | None = None,
    mechanics_call: Callable | None = None,
    trace_call: Callable | None = None,
    relation_call: Callable | None = None,
    transition_port: int | None = None,
    structured_discovery: bool = False,
    discovery_history: tuple = (),
    discovery_references: tuple = (),
    evidence_review: bool = True,
    isolated_reviews: bool = True,
    normalized_novelty: bool = True,
    recover_novelty: bool = True,
    previous_plans: dict | None = None,
    discovery_archives: tuple = (),
    legacy_estimates: dict | None = None,
    infer_legacy: bool = False,
    resolve_geometry: bool = False,
) -> dict[str, Any]:
    from .discovery import check_publication, configuration, discover, selection_key

    report = coverage_report if coverage_report is not None else {}
    report.clear()
    structured_discovery = structured_discovery and requested_candidates is None
    if structured_discovery and not scope_inventory_by_equipment:
        raise ValueError("Physical planning requires equipment-scoped discovery")
    report["structuredDiscovery"] = structured_discovery
    enabled = (
        use_catalogue and scope_inventory_by_equipment
        and requested_candidates is None and not request.strip()
    )
    seeds, exclusions = discover(equipment) if enabled else ([], [])
    from .incremental import persist_plans, restore_plans
    origins, restored, intents = {}, {}, {}
    if inventory_archives and movement_inventory is None:
        raise ValueError("Inventory plan archives require a movement inventory")
    if movement_inventory is not None:
        if not enabled or planning_calls is None:
            raise ValueError("Movement inventory requires full catalogue discovery and planning")
        from .incremental import reviewed_seeds
        seeds, origins = reviewed_seeds(movement_inventory, equipment, seeds, report)
        restored = restore_plans(movement_inventory, equipment, seeds, inventory_archives, report, intents=intents)
    report.update(catalogueEnabled=enabled, catalogueMatches=seeds, catalogueExclusions=exclusions,
                  inventoryScopes=[], filtered=[], capped=[])
    update = None
    if base_library is not None:
        from .incremental import Update
        if requested_candidates is not None or not scope_inventory_by_equipment or existing_definitions:
            raise ValueError("Incremental generation requires full equipment scopes")
        update = Update(base_library, equipment, aliases)
        report["update"] = update.report
    inventory_client = inventory_client or client
    review_call = reasoner_call or (json_call_reasoner_only_with_loading if use_reasoner_for_emitters else _fast_review)
    reasoner_call = reasoner_call or json_call_reasoner_only_with_loading
    routine_call = inventory_call or (reasoner_call if use_reasoner_for_emitters else chat_call)
    inventory_call = inventory_call or reasoner_call
    slots = BoundedSemaphore(max(1, max_workers))
    overlap = None
    if definition_batch_size < 1:
        raise ValueError("definition_batch_size must be at least one")
    isolated_reviews = structured_discovery and isolated_reviews
    if isolated_reviews:
        definition_batch_size = 1
        report["reviewMode"] = "isolated"
    if max_definitions < 0:
        raise ValueError("max_definitions must not be negative")
    # A planning retry must not ask discovery to sample a different inventory.
    frozen = (resume_planning_from or {}).get("discoverySnapshot")
    snapshot_key = None
    if frozen is not None or (review_checkpoint_callback and requested_candidates is None):
        snapshot_key = _digest([
            "selection-v1", equipment, request, base_library, aliases, existing_definitions,
            seeds, movement_inventory, inventory_archives, scope_inventory_by_equipment, use_catalogue,
            structured_discovery, audit_passes, max_definitions, requested_candidates, isolated_reviews,
            normalized_novelty, recover_novelty, evidence_review, discovery_history, discovery_references,
            discovery_archives, previous_plans, legacy_estimates, infer_legacy, resolve_geometry,
        ])
    def selection_binding(snapshot):
        values = [snapshot_key, snapshot["selection"]]
        if "movementRegistry" in snapshot:
            values.append(snapshot["movementRegistry"])
        return _digest(values)

    if frozen is not None:
        if (not isinstance(frozen, dict) or not frozen.get("selection")
                or frozen.get("binding") != selection_binding(frozen)):
            raise ValueError("Discovery checkpoint changed or does not match the current inputs")
        report["resumedDiscovery"] = True
    if scope_inventory_by_equipment:
        inventory_scopes = [
            (
                "exercises that require at least one listed accessory and use no primary "
                "weight-loaded equipment; equipmentId must be null and "
                "requiredAccessoryEquipmentIds must be non-empty. Do not include exercises "
                "that can be performed without any supplied equipment or accessory",
                set(),
                True,
            )
        ]
        inventory_scopes.extend(
            (
                f"exercises whose primary equipment is {item.get('name', item['id'])} "
                f"with exact equipmentId {item['id']}",
                {item["id"]},
                False,
            )
            for item in equipment.get("equipments", [])
            if isinstance(item, dict) and item.get("id")
        )
    else:
        inventory_scopes = [(None, None, False)]

    candidate_by_key: dict[CandidateKey, dict[str, Any]] = {}
    generation_failures: list[str] = []
    print(
        f"Stage 1/3: Enumerating exercises in {len(inventory_scopes)} bounded batch(es) "
        f"with up to {min(max(1, max_workers), len(inventory_scopes))} concurrent request(s).",
        flush=True,
    )

    scope_reports = [dict(scope=description, cacheHit=False, rejected=[])
                     for description, _, _ in inventory_scopes] if requested_candidates is None else []
    report["inventoryScopes"] = scope_reports

    historical = {}
    if structured_discovery and update and discovery_archives:
        from .historical_evidence import collect
        historical = collect(update.retained, equipment, discovery_archives)
        report["historicalEvidence"] = historical
    existing = update.retained if update else existing_definitions
    from . import history
    sources = [base_coverage, *(archive for _, archive in discovery_archives)]
    task_index = None
    solved = {}
    if structured_discovery and normalized_novelty:
        from .mechanical_novelty import TaskIndex
        from .incremental import retained_plans
        report["retainedMovementPlans"] = retained_plans(existing, sources, physical_out=solved)
        task_index = TaskIndex(equipment, discovery_history, sources=sources)
        report["normalizedMatches"] = []
        # Legacy caller-supplied records still require exact gear, cue and plan validation.
        legacy_plans = previous_plans if not (base_coverage or {}).get("planBindings") else None
        report["retainedPlans"] = task_index.retain(existing, {**(legacy_plans or {}), **solved})

    legacy = {}
    if structured_discovery and update and frozen is None:
        from .legacy_physics import reconstruct
        legacy = reconstruct(update.retained, equipment, historical, report.get("retainedPlans", {}))
        report["legacyPhysics"] = legacy

        def infer(messages):
            return inventory_call(inventory_client, messages, "Estimating legacy movement attributes",
                                  show_loading=False)

        if infer_legacy:
            from .legacy_estimates import estimate
            if legacy_estimates is not None:
                raise ValueError("Choose live legacy inference or saved estimates")
            legacy_estimates = estimate(update.retained, equipment, legacy, infer,
                                        resolve_llm_endpoint().model, workers=max(1, max_workers))
        if legacy_estimates is not None:
            from .legacy_estimates import attach
            attach(update.retained, equipment, legacy, legacy_estimates)
            report["legacyEstimates"] = legacy_estimates
        from .legacy_estimates import geometry
        paths = geometry(update.retained, equipment, legacy, infer if resolve_geometry else None,
                         resolve_llm_endpoint().model if resolve_geometry else None, workers=max(1, max_workers))
        for key, path in paths["records"].items():
            legacy[key]["effortGeometry"] = path

    def generate_scope(
        scope_index: int,
        scope_description: str | None,
        allowed_equipment_ids: set[str] | None,
        require_any_accessory: bool,
        show_loading: bool,
    ) -> tuple[dict[CandidateKey, dict[str, Any]], list[str]]:
        scope_failures: list[str] = []
        receipt = scope_reports[scope_index - 1]
        baseline = [row for row in seeds if row["equipmentId"] in (allowed_equipment_ids or {None})]
        previous = [
            row for row in update.retained if row.get("equipmentId") in (allowed_equipment_ids or {None})
        ] if update else []
        if previous:
            scope_description += (
                "\nPreviously reviewed movements in this scope are retained. Discover only genuinely "
                "new movements. Do not propose spelling, grip, programming or metadata changes.\n"
                + json.dumps([row["name"] for row in previous], ensure_ascii=False)
            )
        if baseline:
            scope_description += (
                "\nThese validated exercises are already included. Return only additional distinct "
                "movements or setups, or an empty exercises array:\n"
                + json.dumps([{k: row[k] for k in ("name", "requiredAccessoryEquipmentIds")}
                              for row in baseline], ensure_ascii=False)
            )
        if structured_discovery:
            from .structured_discovery import discover_scope

            def checked(messages, validate, disputed):
                reason = disputed or use_reasoner_for_emitters
                caller = inventory_call if reason else routine_call

                def fetch():
                    with slots:
                        return caller(inventory_client, messages, "Planning physical movements",
                                      show_loading=show_loading)

                if inventory_cache is None:
                    return fetch()
                return inventory_cache.discovery_call(messages, reason, fetch, validate=validate)

            def invoke(messages):
                # Direct calls adjudicate objections. Each vote retains its own prompt.
                return checked(messages, lambda raw: True, True)

            invoke.checked = checked

            # A bare inventory cache cannot attest to an approved physical plan.
            # Draft and review caches below still apply to exact inputs.
            by_key = {_candidate_key(row): row for row in baseline}
            for _ in range(1 + max(0, audit_passes)):
                planned = discover_scope(equipment, allowed_equipment_ids, request, scope_description,
                                         list(by_key.values()), invoke, receipt,
                                         retained=previous if update else existing_definitions,
                                         history=discovery_history, references=discovery_references,
                                         evidence_review=evidence_review, recover_novelty=recover_novelty,
                                         recovery_index=task_index, historical=historical, legacy=legacy,
                                         submit=overlap.submit if overlap else None)
                for row in planned:
                    by_key.setdefault(_candidate_key(row), row)
            return by_key, []
        cache_args = (equipment, allowed_equipment_ids,
                      json.dumps([request, scope_description], ensure_ascii=False), audit_passes)
        if inventory_cache is not None:
            cached = inventory_cache.get(*cache_args)
            if cached is not None:
                try:
                    visible = scoped_equipment(equipment, allowed_equipment_ids)
                    validated = [_validate_candidate(row, visible,
                                                     allowed_equipment_ids, require_any_accessory)
                                 for row in cached]
                    by_key = {_candidate_key(row): row for row in validated}
                    if all(by_key.get(_candidate_key(row)) == row for row in baseline):
                        receipt["cacheHit"] = True
                        return by_key, []
                except (ValueError, KeyError, TypeError):
                    pass  # Stale entry. Repeat discovery under the current rules.
        scope_name = ", ".join(
            _canonical_equipment_name(item) for item in equipment.get("equipments", [])
            if allowed_equipment_ids and item.get("id") in allowed_equipment_ids
        ) or ("accessory movements" if require_any_accessory else "all equipment")
        log_prefix = f"Inventory batch {scope_index}/{len(inventory_scopes)} ({scope_name})"
        try:
            scoped_candidates = _call_inventory(
                inventory_client,
                equipment,
                request,
                scope_description=scope_description,
                allowed_equipment_ids=allowed_equipment_ids,
                require_any_accessory=require_any_accessory,
                show_loading=show_loading,
                call_json=routine_call, retry_call=inventory_call,
                log_prefix=log_prefix,
                rejections=receipt["rejected"],
            )
        except Exception as error:
            failure = f"Inventory batch {scope_index} failed: {error}"
            return {}, [failure]
        scoped_by_key = {_candidate_key(row): row for row in baseline}
        for candidate in scoped_candidates:
            scoped_by_key.setdefault(_candidate_key(candidate), candidate)
        for audit_index in range(max(0, audit_passes)):
            try:
                missing = _call_inventory(
                    inventory_client,
                    equipment,
                    request,
                    audit_existing=list(scoped_by_key.values()),
                    rejections=receipt["rejected"],
                    scope_description=scope_description,
                    allowed_equipment_ids=allowed_equipment_ids,
                    require_any_accessory=require_any_accessory,
                    show_loading=show_loading,
                    call_json=routine_call, retry_call=inventory_call,
                    log_prefix=log_prefix,
                )
            except Exception as error:
                failure = f"Inventory batch {scope_index} audit {audit_index + 1} failed: {error}"
                scope_failures.append(failure)
                continue
            for candidate in missing:
                scoped_by_key.setdefault(_candidate_key(candidate), candidate)
        if inventory_cache is not None and not scope_failures and not receipt["rejected"]:
            inventory_cache.put(*cache_args, list(scoped_by_key.values()))
        return scoped_by_key, scope_failures

    def draft_path(candidate, plans):
        if isolated_reviews:
            plan = plans.get(_candidate_key(candidate))
            messages = ["local-draft", candidate, plan, _muscle_messages(candidate, equipment, plan)]
        else:
            messages = _definition_batch_messages([candidate], equipment, plans)
        return inventory_cache.draft_path(messages, use_reasoner_for_emitters)

    inventory_done = Event()

    def prepare_drafts(scope_index, scoped):
        # Only independent drafts may run ahead. Global filtering and final review
        # still consume the ordered inventory, revalidating the exact prompt match.
        plans = {_candidate_key(r["candidate"]): r
                 for r in scope_reports[scope_index - 1].get("renderedPlans", [])}
        for key, candidate in scoped.items():
            if inventory_done.is_set():
                break
            path = draft_path(candidate, plans)
            staged = path.with_suffix(".pending.json")
            if inventory_cache.get_draft(path) or inventory_cache.get_draft(staged):
                continue
            with slots:
                emitted, errors = _emit_definition_batch(
                    client, [candidate], equipment=equipment, use_reasoner=use_reasoner_for_emitters,
                    call_reasoner=reasoner_call, call_chat=chat_call, physical_plans=plans, isolated=True)
            if not errors and emitted[0] is not None:
                inventory_cache.put_draft(staged, emitted[0])

    inventory_worker_count = min(max(1, max_workers), len(inventory_scopes))
    if frozen is not None:
        scope_results = []
        report["inventoryScopes"] = copy.deepcopy(frozen.get("inventoryScopes", []))
        for row, plan in frozen["selection"]:
            candidate = _validate_candidate(row, equipment)
            key = _candidate_key(candidate)
            candidate_by_key[key] = candidate
            if plan is not None:
                restored[key] = copy.deepcopy(plan)
    elif requested_candidates is not None:
        # A prescription already identifies the movements. Skip catalog discovery,
        # not candidate validation, definition emission, or publication checks.
        scope_results = []
        for item in requested_candidates:
            candidate = _validate_candidate(item, equipment)
            candidate_by_key[_candidate_key(candidate)] = candidate
        if len(candidate_by_key) != len(requested_candidates):
            raise ValueError("Duplicate requested exercise identities")
    elif inventory_worker_count == 1:
        scope_results = []
        for scope_index, scope in enumerate(inventory_scopes, start=1):
            print(
                f"Inventory batch {scope_index}/{len(inventory_scopes)}: "
                f"{scope[0] or 'all equipment'}",
                flush=True,
            )
            scope_results.append(
                (scope_index, generate_scope(scope_index, *scope, show_loading=True))
            )
    else:
        scope_results = []
        with (ThreadPoolExecutor(max_workers=inventory_worker_count) as executor,
              ThreadPoolExecutor(max_workers=max_workers) as overlap):
            drafts = []
            future_to_scope = {
                executor.submit(generate_scope, scope_index, *scope, False): scope_index
                for scope_index, scope in enumerate(inventory_scopes, start=1)
            }
            for future in _completed_futures(future_to_scope, "Inventory"):
                scope_index = future_to_scope[future]
                try:
                    result = future.result()
                except Exception as error:
                    result = ({}, [f"Inventory batch {scope_index} failed: {error}"])
                scope_results.append((scope_index, result))
                if (isolated_reviews and not structured_discovery and inventory_cache is not None and not max_definitions
                        and not result[1] and len(scope_results) < len(inventory_scopes)):
                    drafts.append(overlap.submit(prepare_drafts, scope_index, result[0]))
                print(
                    f"Inventory batch {scope_index}/{len(inventory_scopes)} complete: "
                    f"{len(result[0])} distinct candidate(s).",
                    flush=True,
                )

            inventory_done.set()
            for job in drafts:
                job.result()

    for index, (scoped_by_key, scope_failures) in sorted(scope_results):
        scope_reports[index - 1]["count"] = len(scoped_by_key)
        candidate_by_key.update(scoped_by_key)
        generation_failures.extend(scope_failures)
    report["generationFailures"] = generation_failures
    if generation_failures:
        raise ValueError(
            "Inventory incomplete; no library will be emitted. "
            + "; ".join(generation_failures)
        )
    # Prefer catalogue metadata over punctuation/quantity aliases for the same setup.
    items = _all_equipment_items(equipment)
    # A resumed selection may contain disambiguated labels without their original seed.
    known = {configuration(row, items): row for row in seeds if _candidate_key(row) in candidate_by_key}
    for key, row in list(candidate_by_key.items()):
        prior = known.get(configuration(row, items))
        if prior and _candidate_key(prior) != key and prior["exerciseType"] == row["exerciseType"]:
            report["filtered"].append(f"{row['name']}: catalogue alias of {prior['name']}")
            del candidate_by_key[key]
    plan_by_fingerprint = {}
    if structured_discovery:
        for scope in scope_reports:
            for record in scope.get("renderedPlans", []):
                candidate = record["candidate"]
                key = _candidate_key(candidate)
                if candidate_by_key.get(key) == candidate and candidate not in seeds:
                    plan_by_fingerprint.setdefault(_movement_fingerprint(candidate), record)
        report["physicalPlans"] = solved
        if task_index:
            report["movementRegistry"] = (copy.deepcopy((frozen or {}).get("movementRegistry"))
                                          or task_index.record_offers(scope_reports))
    if frozen is None and requested_candidates is None and not structured_discovery:
        from .discovery import bind_resistance
        for key, row in candidate_by_key.items():
            candidate_by_key[key] = bind_resistance(row, items, equipment, report)
    candidates, semantic_filters = _normalize_and_filter_candidates(
        list(candidate_by_key.values()),
        equipment,
    )
    report["filtered"].extend(semantic_filters)
    if semantic_filters:
        print(
            f"Semantic validation removed {len(semantic_filters)} impractical or redundant "
            "candidate(s).",
            flush=True,
        )
    from .physical_requirements import issues
    report["equipmentFlags"] = []
    accepted = []
    selected_setups = {selection_key(row, items): row for row in existing_definitions}
    for row in candidates:
        reasons = issues(row, equipment)
        setup = selection_key(row, items)
        prior = selected_setups.get(setup)
        if prior and configuration(prior, items) != configuration(row, items):
            message = f"{row['name']}: possible alias of {prior['name']} on the same equipment"
            if requested_candidates is not None:
                raise ValueError(message)
            report["filtered"].append(message)
            continue
        if reasons:
            report["equipmentFlags"].append(dict(name=row["name"], reasons=reasons))
            if requested_candidates is not None:
                raise ValueError(f"{row['name']}: {' '.join(reasons)}")
            continue
        record = plan_by_fingerprint.get(_movement_fingerprint(row)) if task_index else None
        if record:
            task = dict(name=row["name"], equipmentId=row.get("equipmentId"), plan=record["plan"])
            match = task_index.match(task)
            if match:
                report["normalizedMatches"].append(match)
                report["filtered"].append(f"{row['name']}: equivalent physical plan to {match['previous']['name']}")
                continue
        if update is None or update.select(row):
            if record:
                task_index.add(task)
            selected_setups[setup] = row
            accepted.append(row)
    candidates = accepted
    identity_call = identity_call or mechanics_call

    def read_inventory(messages):
        return identity_call(client, messages, "Comparing movement proposals", show_loading=False)

    if (frozen is None and identity_call and requested_candidates is None and not structured_discovery
            and candidates and (existing or len(candidates) > 1)):
        from .discovery import canonical_inventory

        candidates = canonical_inventory(candidates, items, read_inventory, max_workers, report, existing=existing)
    if frozen is not None and candidates != [row for row, _ in frozen["selection"]]:
        raise ValueError("Discovery checkpoint no longer passes current selection checks")
    if not candidates:
        if update is None:
            raise ValueError("The model did not identify any exercises with a supported setup")
        report.update(selected=[], catalogueSelected=[], cataloguePublished=[], draftCacheHits=0,
                      semanticDiscards=[], published=[], unresolved=[])
        library = update.publish([])
        history.prepare([], existing, items, report, *sources)
        persist_plans(library, report, base_coverage)
        if review_checkpoint_callback:
            review_checkpoint_callback(dict(library, reviewStatus="COMPLETE", contentAuthorityVersion=CONTENT_AUTHORITY_VERSION))
        return library
    if max_definitions and len(candidates) > max_definitions:
        dropped = candidates[max_definitions:]
        report["capped"] = [row["name"] for row in dropped]
        candidates = candidates[:max_definitions]
        print(
            f"Definition cap applied: keeping the first {max_definitions} candidate(s) "
            f"in name order and dropping {len(dropped)}: "
            + ", ".join(candidate["name"] for candidate in dropped),
            flush=True,
        )

    report["selected"] = [row["name"] for row in candidates]
    catalogue_setups = {_movement_fingerprint(row) for row in seeds}
    report["catalogueSelected"] = [
        row["name"] for row in candidates if _movement_fingerprint(row) in catalogue_setups
    ]
    plans_by_key = {_candidate_key(row): plan_by_fingerprint[_movement_fingerprint(row)]
                    for row in candidates if _movement_fingerprint(row) in plan_by_fingerprint}

    plans_by_key.update(restored)
    if snapshot_key is not None and frozen is None:
        selection = [[row, plans_by_key.get(_candidate_key(row))] for row in candidates]
        frozen = dict(selection=copy.deepcopy(selection))
        if task_index:
            frozen["movementRegistry"] = copy.deepcopy(report["movementRegistry"])
        if report.get("inventoryScopes"):
            frozen["inventoryScopes"] = copy.deepcopy(report["inventoryScopes"])
        frozen["binding"] = selection_binding(frozen)
        if planning_calls:
            pending_selection = _library_payload([], equipment, [], [], review_status="PENDING")
            review_checkpoint_callback(dict(pending_selection, discoverySnapshot=copy.deepcopy(frozen)))

    def linked_plans(rows):
        return {row["id"]: plans_by_key[_candidate_key(row)] for row in rows
                if _candidate_key(row) in plans_by_key}

    definitions_by_index: dict[int, dict[str, Any]] = {}
    draft_paths = {}
    reviewed_drafts = set()
    if inventory_cache is not None:
        for index, candidate in enumerate(candidates):
            path = draft_path(candidate, plans_by_key)
            draft_paths[index] = path
            cached = inventory_cache.get_draft(path)
            reviewed = cached is not None
            if not reviewed and isolated_reviews:
                cached = inventory_cache.get_draft(path.with_suffix(".pending.json"))
            if cached is not None:
                try:
                    definitions_by_index[index] = _validate_definition(cached, candidate, equipment)
                    if reviewed:
                        reviewed_drafts.add(index)
                except (ValueError, KeyError, TypeError):
                    pass  # Regenerate drafts that no longer pass the current validator.
    pending = [index for index in range(len(candidates)) if index not in definitions_by_index]
    report["draftCacheHits"] = len(definitions_by_index)
    # In structured_discovery + isolated_reviews, Stage 3's independent muscle
    # reviewer replaces both muscle arrays from scratch, so skip throwaway Stage 2
    # LLM muscle emission and materialize deterministic skeletons locally.
    if structured_discovery and isolated_reviews and pending:
        for index in list(pending):
            candidate = candidates[index]
            plan_entry = plans_by_key.get(_candidate_key(candidate))
            provisional = _plan_muscles(plan_entry["plan"]) if plan_entry else None
            skeleton = dict(
                candidate,
                muscleGroups=provisional or [next(iter(sorted(MUSCLE_GROUPS)))],
                secondaryMuscleGroups=[],
            )
            skeleton = _validate_definition(skeleton, candidate, equipment)
            if not provisional:
                skeleton["_provisionalMuscles"] = True
            definitions_by_index[index] = skeleton
        pending = []
    definition_batches = [
        pending[index:index + definition_batch_size]
        for index in range(0, len(pending), definition_batch_size)
    ]
    definition_worker_count = max(1, min(max_workers, len(definition_batches)))
    print(
        f"Stage 2/3: Reusing {len(definitions_by_index)} validated drafts and emitting "
        f"{len(pending)} definition(s) in {len(definition_batches)} batch(es) "
        f"with {definition_worker_count} worker(s).",
        flush=True,
    )
    errors = []
    with ThreadPoolExecutor(max_workers=definition_worker_count) as executor:
        future_to_index = {
            executor.submit(
                _emit_definition_batch,
                client,
                [candidates[index] for index in batch],
                equipment=equipment,
                use_reasoner=use_reasoner_for_emitters,
                call_reasoner=reasoner_call,
                call_chat=chat_call,
                log_prefix=f"Definition batch {batch_index + 1}/{len(definition_batches)}",
                physical_plans=plans_by_key, isolated=isolated_reviews,
            ): batch_index
            for batch_index, batch in enumerate(definition_batches)
        }
        for completed_count, future in enumerate(_completed_futures(future_to_index, "Definition emission"), start=1):
            batch_index = future_to_index[future]
            try:
                emitted, batch_errors = future.result()
                errors.extend(batch_errors)
                for index, definition in zip(definition_batches[batch_index], emitted, strict=True):
                    if definition is not None:
                        definitions_by_index[index] = definition
                        if inventory_cache is not None and isolated_reviews:
                            inventory_cache.put_draft(draft_paths[index].with_suffix(".pending.json"), definition)
            except Exception as error:
                errors.extend(f"{candidates[i]['name']}: {error}" for i in definition_batches[batch_index])
            print(
                f"Definition batch {batch_index + 1}/{len(definition_batches)} finished; "
                f"{completed_count}/{len(definition_batches)} complete.",
                flush=True,
            )
    if errors:
        generation_failures.extend(errors)
        print(
            f"Warning: {len(errors)} definition(s) exhausted retries; "
            "checking whether the result is complete enough to save.",
            flush=True,
        )

    maximum_failed_definitions = max(1, int(len(candidates) * 0.10))
    if len(errors) > maximum_failed_definitions:
        raise ValueError(
            f"Definition emission rejected: {len(errors)}/{len(candidates)} definitions failed "
            f"(maximum allowed: {maximum_failed_definitions}). No incomplete library was saved. "
            f"First failures: {'; '.join(errors[:3])}"
        )

    definitions = [
        definitions_by_index[index]
        for index in range(len(candidates))
        if index in definitions_by_index
    ]
    if not definitions:
        details = "\n".join(f"- {error}" for error in generation_failures[:10])
        raise ValueError(f"No valid exercise definitions were generated:\n{details}")
    source_definitions = copy.deepcopy(definitions)
    for row in source_definitions:
        row.pop("_provisionalMuscles", None)

    def save_review_state(payload: dict[str, Any]) -> None:
        if review_checkpoint_callback is not None:
            snapshot = copy.deepcopy(payload)
            snapshot["sourceExerciseDefinitions"] = copy.deepcopy(source_definitions)
            if frozen is not None:
                snapshot["discoverySnapshot"] = copy.deepcopy(frozen)
            if isolated_reviews:
                snapshot["reviewMode"] = "isolated"
            if plans_by_key:
                snapshot["physicalPlans"] = linked_plans(snapshot["sourceExerciseDefinitions"])
                snapshot["cueReviews"] = copy.deepcopy(report.get("cueReviews", {}))
                snapshot["cueAdjudications"] = copy.deepcopy(report.get("cueAdjudications", {}))
            if update and snapshot.get("reviewStatus") == "COMPLETE":
                snapshot["sourceExerciseDefinitions"] = copy.deepcopy(update.retained) + snapshot["sourceExerciseDefinitions"]
            snapshot["generationFailures"] = list(generation_failures)
            review_checkpoint_callback(snapshot)

    save_review_state(
        _library_payload(definitions, equipment, generation_failures, [], review_status="PENDING")
    )
    print("Stage 3/3: Reviewing muscle semantics and physical feasibility.", flush=True)
    review_checkpoint = {
        "exerciseDefinitions": copy.deepcopy(definitions),
        "equipments": copy.deepcopy(equipment.get("equipments", [])),
        "accessoryEquipments": copy.deepcopy(
            equipment.get("accessoryEquipments", [])
        ),
    }
    review_worker_budget = max(1, max_workers)
    review_options = dict(review_call=review_call, review_cache=inventory_cache,
                          isolated_reviews=isolated_reviews)
    review_plans = linked_plans(definitions)

    def review_muscles(workers):
        result = review_library_muscle_semantics(
            client, review_checkpoint, physical_plans=review_plans, max_workers=workers, **review_options
        )
        return result["exerciseDefinitions"]

    def save_muscles(rows):
        save_review_state(_library_payload(rows, equipment, generation_failures, [], review_status="PENDING"))

    if structured_discovery:
        # Structured discovery already validates equipment capabilities
        # deterministically and against compiled/reviewed cues; skip the
        # redundant name-only two-vote feasibility stage.
        muscle_rows = review_muscles(review_worker_budget)
        save_muscles(muscle_rows)
        feasibility_payload = _library_payload(muscle_rows, equipment, [], [])
    elif review_worker_budget == 1:
        muscle_rows = review_muscles(1)
        save_muscles(muscle_rows)
        # Isolated reviews must both see the original definitions.
        if not isolated_reviews:
            review_checkpoint["exerciseDefinitions"] = copy.deepcopy(muscle_rows)
        feasibility_payload = review_library_feasibility(
            client, review_checkpoint, max_workers=1, progress_callback=save_review_state, **review_options
        )
    else:
        muscle_workers = (review_worker_budget + 1) // 2
        snapshots = []
        muscle_rows = None
        with ThreadPoolExecutor(max_workers=2) as executor:
            muscles = executor.submit(review_muscles, muscle_workers)
            feasibility = executor.submit(
                review_library_feasibility, client, review_checkpoint, **review_options,
                max_workers=review_worker_budget - muscle_workers, progress_callback=snapshots.append,
            )
            for future in _completed_futures((muscles, feasibility), "Muscle/feasibility review stages"):
                if future is muscles and future.exception() is None:
                    muscle_rows = muscles.result()
                    save_muscles(muscle_rows)

        # Preserve partial work before propagating either stage's failure.
        if snapshots:
            if muscle_rows is not None:
                snapshots[-1]["exerciseDefinitions"] = copy.deepcopy(muscle_rows)
            save_review_state(snapshots[-1])
        muscle_rows = muscles.result()
        feasibility_payload = feasibility.result()

    if feasibility_payload is None:
        raise RuntimeError("Physical feasibility review did not produce a result")
    if structured_discovery:
        definitions = copy.deepcopy(muscle_rows)
        for definition in definitions:
            definition["id"] = build_exercise_definition_id(definition)
    elif review_worker_budget > 1 or isolated_reviews:
        muscle_definitions_by_id = {
            definition["id"]: definition
            for definition in muscle_rows
        }
        definitions = copy.deepcopy(feasibility_payload["exerciseDefinitions"])
        for definition in definitions:
            muscle_reviewed = muscle_definitions_by_id.get(definition["id"])
            if muscle_reviewed is not None:
                for field in ('muscleGroups', 'secondaryMuscleGroups'):
                    if field in muscle_reviewed:
                        definition[field] = copy.deepcopy(muscle_reviewed[field])
                # Identity is content-derived; the merged muscles changed the
                # content, so the ID must be re-derived or it goes stale.
                definition["id"] = build_exercise_definition_id(definition)

    else:
        definitions = feasibility_payload["exerciseDefinitions"]
        for definition in definitions:
            definition["id"] = build_exercise_definition_id(definition)
    semantic_discards = list(feasibility_payload.get("semanticDiscards", []))
    additive_floor = 0.25 if (update and update.retained) else None
    _require_review_retention(feasibility_payload, source_definitions, save_review_state, min_retention=additive_floor)
    if review_checkpoint_callback is not None:
        save_review_state(
            _library_payload(
                definitions,
                equipment,
                generation_failures,
                semantic_discards,
                review_status="PENDING",
            )
        )
    if semantic_review_call is not None or requested_candidates is not None or planning_calls:
        def save_generated_deterministic_progress(
            completed_count: int,
            kept_definitions: list[dict[str, Any]],
            current_discards: list[str],
        ) -> None:
            if review_checkpoint_callback is None:
                return
            snapshot = _library_payload(
                definitions,
                equipment,
                generation_failures,
                current_discards,
                review_status="PENDING",
            )
            snapshot["deterministicValidationProgress"] = {
                "validatorVersion": CONTENT_AUTHORITY_VERSION,
                "sourceDefinitionIds": [definition["id"] for definition in definitions],
                "completedDefinitionCount": completed_count,
                "keptDefinitions": copy.deepcopy(kept_definitions),
                "discards": list(current_discards),
            }
            save_review_state(snapshot)

        definitions, semantic_discards = _run_deterministic_definition_validation(
            client,
            definitions,
            semantic_discards,
            equipment,
            chat_call,
            progress_callback=save_generated_deterministic_progress,
        )
        _require_review_retention(
            _library_payload(definitions, equipment, generation_failures, semantic_discards),
            source_definitions,
            save_review_state,
            min_retention=additive_floor,
        )
    report["semanticDiscards"] = semantic_discards
    check_publication(candidates, definitions, equipment)
    definition_ids = [definition["id"] for definition in definitions]
    if len(definition_ids) != len(set(definition_ids)):
        raise ValueError("Generated exercise definitions contain duplicate IDs")
    _validate_final_definition_semantics(definitions, equipment)
    library = _library_payload(definitions, equipment, generation_failures, semantic_discards)
    if inventory_cache is not None:
        published_keys = {_candidate_key(row) for row in library["exerciseDefinitions"]}
        for index in definitions_by_index.keys() - reviewed_drafts:
            if _candidate_key(candidates[index]) in published_keys:
                inventory_cache.put_draft(draft_paths[index], definitions_by_index[index])
    physical_plans = linked_plans(library["exerciseDefinitions"])
    if structured_discovery or physical_plans:
        report["physicalPlans"] = {**solved, **physical_plans}
        from .muscle_roles import apply_plan_roles
        for row in library["exerciseDefinitions"]:
            apply_plan_roles(row, physical_plans.get(row["id"], {}).get("plan"))
    if planning_calls:
        from .movement_contract import equipment_checks
        from .planning_profiles import INSTRUCTIONS, bind_requirements, complete_instructions, enrich_library

        reference_by_id = {row["id"]: origins[_candidate_key(row)] for row in library["exerciseDefinitions"]
                           if _candidate_key(row) in origins}
        fixed = {row["id"]: intents[_candidate_key(row)] for row in library["exerciseDefinitions"]
                 if _candidate_key(row) in intents}
        profile_paths = {}
        adjudications = report.setdefault("cueAdjudications", {}) if physical_plans else {}
        cue_reviews = report.setdefault("cueReviews", {})
        if inventory_cache is not None:
            for row in library["exerciseDefinitions"]:
                cache_row = dict(row, physicalPlan=physical_plans[row["id"]]) if row["id"] in physical_plans else row
                if row["id"] in reference_by_id:
                    cache_row = dict(cache_row, origin=reference_by_id[row["id"]])
                if row["id"] in fixed:
                    cache_row = dict(cache_row, fixedPlan=fixed[row["id"]])
                stage = "planning-intent-v5"
                if row["id"] in physical_plans:
                    stage = "planning-projection-v2" if evidence_review else "planning-projection-v1"
                    if isolated_reviews:
                        stage += "-isolated"
                path = inventory_cache.review_path(stage, cache_row, equipment)
                profile_paths[row["id"]] = path
                cached_profile = inventory_cache.get_draft(path)
                if cached_profile is not None:
                    if row["id"] in physical_plans:
                        if cached_profile.get("adjudication"):
                            adjudications[row["id"]] = cached_profile["adjudication"]
                        cue_reviews[row["id"]] = cached_profile.get("cueReview", {})
                        cached_profile = cached_profile.get("profile")
                    if cached_profile is not None:
                        row["planningProfile"] = cached_profile

        def save_planning_progress(snapshot):
            if inventory_cache is not None:
                for row in snapshot["exerciseDefinitions"]:
                    profile = row.get("planningProfile", {})
                    if profile.get("review") == "independent_pass" and row["id"] in profile_paths:
                        if row["id"] in physical_plans:
                            if row["id"] not in cue_reviews:
                                continue
                            profile = dict(profile=profile, cueReview=cue_reviews[row["id"]],
                                           adjudication=adjudications.get(row["id"]))
                        elif any(k not in profile["inferred"] for k in INSTRUCTIONS):
                            continue
                        inventory_cache.put_draft(profile_paths.pop(row["id"]), profile)
            save_review_state(dict(snapshot, reviewStatus="PENDING", contentAuthorityVersion=CONTENT_AUTHORITY_VERSION))

        if review_checkpoint_callback:
            save_planning_progress(library)
        library = enrich_library(library, client=client, calls=planning_calls,
            existing=update.retained if update else existing_definitions, generated=True,
            origins=reference_by_id, fixed_plans=fixed, batch_size=4 if structured_discovery else 5,
            max_workers=max(1, max_workers), resume_from=resume_planning_from, physical_plans=physical_plans,
            review_receipts=cue_reviews, evidence_review=evidence_review,
            isolated_reviews=isolated_reviews and not structured_discovery, adjudications=adjudications,
            progress=save_planning_progress if review_checkpoint_callback or inventory_cache else None)
        if physical_plans:
            from .structured_discovery import bind_profiles, missing_evidence
            bind_profiles(library, physical_plans)
        unlinked = [row for row in library["exerciseDefinitions"] if row["id"] not in physical_plans]

        def review_instructions(row):
            if problem := row["planningProfile"].get("planError"):
                return row["id"], {"movementPlan": problem}
            origin = reference_by_id.get(row["id"])
            cache_row = dict(row, origin=origin) if origin else row
            if inventory_cache is not None:
                path = inventory_cache.review_path("confirmed-instructions-v2", cache_row, equipment)
                cached = inventory_cache.get_draft(path)
                if cached == dict.fromkeys(INSTRUCTIONS, "ok"):
                    return row["id"], cached
            decisions = complete_instructions(row, items, client, planning_calls, origin=origin)
            if inventory_cache is not None and decisions == dict.fromkeys(INSTRUCTIONS, "ok"):
                path = inventory_cache.review_path("confirmed-instructions-v2", cache_row, equipment)
                inventory_cache.put_draft(path, decisions)
            return row["id"], decisions

        with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
            cue_reviews.update(pool.map(review_instructions, unlinked))
        if profile_paths:
            save_planning_progress(library)
        # Planning adds instructions after inventory validation, including on
        # cache hits and resumed reviews. Never publish contradictory cues.
        from .publication import record
        supported = []
        planned_rows = library["exerciseDefinitions"]
        for row in planned_rows:
            gaps = issues(row, equipment)
            conflicts = equipment_checks(row, items, pending=gaps)
            if row["id"] in physical_plans:
                missing = missing_evidence(row, physical_plans[row["id"]], equipment)
                if missing:
                    decisions = cue_reviews.get(row["id"], {})
                    details = [f"{k} ({decisions[k]})" if k in decisions and decisions[k] != "ok" else k
                               for k in missing]
                    gaps.append("Physical plan not confirmed: " + ", ".join(details))
            else:
                for field, decision in cue_reviews[row["id"]].items():
                    if decision != "ok":
                        gaps.append(f"{field} not confirmed: {decision}")
            reasons = conflicts + gaps
            if not reasons:
                supported.append(row)
                continue
            record(report, row, "REJECT" if conflicts else "REVIEW", reasons)
            report["equipmentFlags"].append(dict(name=row["name"], id=row["id"],
                                                 stage="planning", reasons=reasons))
            message = f"{row['name']}: {' '.join(reasons)}"
            if requested_candidates is not None:
                raise ValueError(message)
            semantic_discards.append(message)
        from .plan_metadata import coalesce_protocols, record_plans
        if requested_candidates is None:
            supported = list(coalesce_protocols(supported, report))
        dependencies = {_candidate_key(c): c.get("requiredCapabilities", ()) for c in candidates}
        for row in supported:
            bind_requirements(row, items, dependencies[_candidate_key(row)])
        record_plans(supported, physical_plans, report)
        library["exerciseDefinitions"] = supported
        library["semanticDiscards"] = semantic_discards
        _require_review_retention(library, source_definitions, save_review_state, min_retention=additive_floor)
    if mechanics_call:
        from . import catalogue_review

        def profile_call(messages):
            return mechanics_call(client, messages, "Profiling mechanics", show_loading=False)

        report.update(catalogue_review.review_library(
            library["exerciseDefinitions"], items, profile_call, max_workers,
            isolated=isolated_reviews, existing=update.retained if update else existing_definitions, trace_call=trace_call,
        ))
    if relation_call:
        from . import relation_review

        def read_relations(messages):
            return relation_call(client, messages, "Reading physical relationships", show_loading=False)

        report["relationReview"] = relation_review.audit(
            library["exerciseDefinitions"], read_relations, max_workers, report.get("catalogueReview", ()))
    if transition_port is not None:
        from functools import partial
        from . import transitions

        report["transitionReview"] = transitions.audit(
            library["exerciseDefinitions"], partial(transitions.request, transition_port),
            max_workers, report.get("catalogueReview", ()))
    if planning_calls or mechanics_call:
        from . import movement_cycle, publication
        rows = library["exerciseDefinitions"]
        if base_coverage:
            report["retainedCatalogueReview"] = base_coverage.get("catalogueReview", [])
        history.prepare(rows, existing, items, report, *sources)
        traces = None
        if planning_calls:
            def read_trace(messages):
                return planning_calls[1](client, messages, "Checking movement transitions", show_loading=False)
            if not structured_discovery:
                traces = movement_cycle.collect(rows, report, trace_call or read_trace, max_workers, inventory_cache)
            if trace_call is not None and identity_call:
                from . import movement_identity, spatial
                movement_identity.prepare(rows, existing, items, report, traces or {}, client, read_inventory,
                                          max_workers, inventory_cache, previous=base_coverage)
                spatial_targets = [r for r in rows if r["id"] not in physical_plans]
                report["spatialReadings"] = spatial.read(spatial_targets, client, max_workers, inventory_cache)
                report["spatialChecks"] = spatial.verify(spatial.disputed(spatial_targets, items, report), client,
                                                         max_workers, inventory_cache)

        def verify(disputed):
            from . import movement_trace
            return movement_trace.collect(disputed, trace_call or read_trace, max_workers,
                                          prompt=movement_trace._VERIFY)

        blocked = publication.screen(rows, existing, items, report, traces,
                                     verify=verify if traces is not None else None)
        history.remember(planned_rows if planning_calls else rows, items, report)
        if blocked:
            for row in rows:
                if reasons := blocked.get(row["id"]):
                    message = f"{row['name']}: {' '.join(reasons)}"
                    if requested_candidates is not None:
                        raise ValueError(message)
                    if report["publicationDecisions"][row["id"]] == "REJECT":
                        semantic_discards.append(message)
            library["exerciseDefinitions"] = [r for r in rows if r["id"] not in blocked]
            library["semanticDiscards"] = semantic_discards
            _require_review_retention(library, source_definitions, save_review_state, min_retention=additive_floor)
    report["published"] = [row["name"] for row in library["exerciseDefinitions"]]
    published = set(report["published"])
    report["unresolved"] = sorted(set(report["selected"]) - published)
    report["cataloguePublished"] = sorted(set(report["catalogueSelected"]) & published)
    if update:
        library = update.publish(library["exerciseDefinitions"])
        library.update(generationFailures=generation_failures, semanticDiscards=semantic_discards)
    persist_plans(library, report, base_coverage)
    if review_checkpoint_callback and (semantic_review_call is not None or requested_candidates is not None or planning_calls):
        save_review_state(dict(library, reviewStatus="COMPLETE", contentAuthorityVersion=CONTENT_AUTHORITY_VERSION))
    return library


def review_library_checkpoint(
    client: Any,
    checkpoint: dict[str, Any],
    *,
    max_workers: int,
    semantic_review_call: Callable[..., str | None] = json_call_chat_max_with_loading,
    global_consistency_call: Callable[..., str | None] | None = None,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    batch_size: int = 5,
) -> tuple[dict[str, Any], bool]:
    definitions = checkpoint.get("sourceExerciseDefinitions", checkpoint.get("exerciseDefinitions"))
    equipments = checkpoint.get("equipments")
    accessories = checkpoint.get("accessoryEquipments")
    if not isinstance(definitions, list) or not definitions:
        raise ValueError("Review checkpoint contains no exercise definitions")
    if not isinstance(equipments, list) or not isinstance(accessories, list):
        raise ValueError("Review checkpoint has invalid equipment collections")
    equipment = {"equipments": equipments, "accessoryEquipments": accessories}
    if batch_size <= 0:
        raise ValueError("Review batch size must be greater than zero")
    completed_results = _load_review_progress(checkpoint, definitions, batch_size)

    def save_batch_progress(
        batch_index: int,
        kept: list[dict[str, Any]],
        discards: list[str],
    ) -> None:
        completed_results[batch_index] = (copy.deepcopy(kept), list(discards))
        if progress_callback is None:
            return
        snapshot = _library_payload(
            copy.deepcopy(definitions),
            equipment,
            list(checkpoint.get("generationFailures", [])),
            [
                reason
                for _, batch_discards in completed_results.values()
                for reason in batch_discards
            ],
            review_status="PENDING",
        )
        snapshot["reviewProgress"] = _serialize_review_progress(
            definitions, completed_results, batch_size
        )
        progress_callback(snapshot)

    reviewed, discards = _run_semantic_review(
        client,
        definitions,
        equipment,
        max_workers=max_workers,
        semantic_review_call=semantic_review_call,
        batch_size=batch_size,
        completed_batch_results=completed_results,
        batch_completed_callback=save_batch_progress,
    )
    reviewed, discards = _run_global_semantic_consistency_review(
        client,
        definitions,
        reviewed,
        discards,
        equipment,
        global_consistency_call or semantic_review_call,
        matrix_max_workers=max_workers,
    )
    completed = (
        bool(reviewed)
        and len(reviewed) / len(definitions) >= 1.0 - MAX_SEMANTIC_DISCARD_FRACTION
    )
    payload = _library_payload(
        reviewed if completed else copy.deepcopy(definitions),
        equipment,
        list(checkpoint.get("generationFailures", [])),
        discards,
        review_status="COMPLETE" if completed else "FAILED",
    )
    payload["sourceExerciseDefinitions"] = copy.deepcopy(definitions)
    if completed:
        _validate_final_definition_semantics(reviewed, equipment)
    return payload, completed


def review_library_global_consistency(
    client: Any,
    checkpoint: dict[str, Any],
    *,
    semantic_review_call: Callable[..., str | None] = json_call_chat_max_with_loading,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    max_workers: int = 2,
) -> dict[str, Any]:
    source_definitions = checkpoint.get("sourceExerciseDefinitions")
    reviewed_definitions = checkpoint.get("exerciseDefinitions")
    equipments = checkpoint.get("equipments")
    accessories = checkpoint.get("accessoryEquipments")
    if not isinstance(source_definitions, list) or not source_definitions:
        raise ValueError(
            "Checkpoint has no preserved sourceExerciseDefinitions; global-only review cannot "
            "restore discarded definitions"
        )
    if not isinstance(reviewed_definitions, list):
        raise ValueError("Checkpoint has invalid reviewed exerciseDefinitions")
    if not isinstance(equipments, list) or not isinstance(accessories, list):
        raise ValueError("Checkpoint has invalid equipment collections")
    equipment = {"equipments": equipments, "accessoryEquipments": accessories}
    progress = checkpoint.get("globalConsistencyProgress")
    completed_batches: dict[int, list[dict[str, Any]]] = {}
    if isinstance(progress, dict):
        if (
            progress.get("batchSize") == 40
            and progress.get("sourceDefinitionIds")
            == [definition["id"] for definition in source_definitions]
            and isinstance(progress.get("completedBatches"), dict)
        ):
            for raw_index, groups in progress["completedBatches"].items():
                if str(raw_index).isdigit() and isinstance(groups, list):
                    completed_batches[int(raw_index)] = copy.deepcopy(groups)

    def save_progress(
        batch_index: int | None = None,
        groups: list[dict[str, Any]] | None = None,
        verified_groups: list[dict[str, Any]] | None = None,
    ) -> None:
        if batch_index is not None and groups is not None:
            completed_batches[batch_index] = copy.deepcopy(groups)
        if progress_callback is None:
            return
        snapshot = copy.deepcopy(checkpoint)
        snapshot["globalConsistencyProgress"] = {
            "batchSize": 40,
            "sourceDefinitionIds": [definition["id"] for definition in source_definitions],
            "completedBatches": {
                str(index): copy.deepcopy(batch_groups)
                for index, batch_groups in sorted(completed_batches.items())
            },
            "verifiedMatrix": copy.deepcopy(verified_groups),
        }
        progress_callback(snapshot)

    reviewed, discards = _run_global_semantic_consistency_review(
        client,
        source_definitions,
        reviewed_definitions,
        list(checkpoint.get("semanticDiscards", [])),
        equipment,
        semantic_review_call,
        completed_matrix_batches=completed_batches,
        matrix_batch_completed_callback=lambda index, groups: save_progress(index, groups),
        verified_matrix_callback=lambda groups: save_progress(verified_groups=groups),
        matrix_max_workers=max_workers,
    )
    _validate_final_definition_semantics(reviewed, equipment)
    payload = _library_payload(
        reviewed,
        equipment,
        list(checkpoint.get("generationFailures", [])),
        discards,
        review_status="COMPLETE",
    )
    payload["sourceExerciseDefinitions"] = copy.deepcopy(source_definitions)
    payload["globalConsistencyProgress"] = {
        "batchSize": 40,
        "sourceDefinitionIds": [definition["id"] for definition in source_definitions],
        "completedBatches": {
            str(index): copy.deepcopy(groups)
            for index, groups in sorted(completed_batches.items())
        },
    }
    return payload


def _equipment_natural_aliases(
    item: dict[str, Any], all_items: list[dict[str, Any]] | None = None
) -> set[str]:
    aliases = set()
    for raw_name in (item.get("name"), _canonical_equipment_name(item)):
        if not isinstance(raw_name, str) or not raw_name.strip():
            continue
        normalized = re.sub(r"\s+", " ", raw_name.strip().casefold())
        aliases.add(normalized)
        if normalized.endswith("s"):
            aliases.add(normalized[:-1])
        tokens = re.findall(r"[a-z0-9]+", normalized)
        terminal = tokens[-1] if tokens else ""
        if (
            all_items is not None
            and len(terminal) >= 4
            and terminal not in {"equipment", "machine", "pair", "single", "setup"}
        ):
            terminal_owners = sum(
                1
                for candidate in all_items
                if terminal in re.findall(
                    r"[a-z0-9]+",
                    str(candidate.get("name") or "").casefold(),
                )
            )
            if terminal_owners == 1:
                aliases.add(terminal)
    return aliases


def _repair_deterministic_definition_errors(
    client: Any,
    definition: dict[str, Any],
    equipment: dict[str, Any],
    errors: list[dict[str, Any]],
    caller: Callable[..., str | None],
) -> dict[str, Any]:
    repairable_paths = {error["path"] for error in errors if error.get("path")}
    if any(error.get("path") is None for error in errors):
        raise ValueError("definition contains a non-repairable structural error")
    messages = [
        {
            "role": "system",
            "content": (
                "Repair an ExerciseDefinition using RFC 6902 JSON Patch. Return JSON only as "
                "{\"patch\":[...]}. Fix exactly the supplied deterministic validation errors. "
                "Change only the allowed paths. Never change structural identity fields. Use only "
                "the supplied muscle and category enums and only declared equipment."
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {
                    "validationErrors": errors,
                    "allowedPatchPaths": sorted(repairable_paths),
                    "allowedMuscleGroups": sorted(MUSCLE_GROUPS),
                    "allowedExerciseCategories": sorted(EXERCISE_CATEGORIES),
                    "definition": definition,
                    "declaredEquipment": [
                        _all_equipment_items(equipment)[equipment_id]
                        for equipment_id in [
                            definition.get("equipmentId"),
                            *definition.get("requiredAccessoryEquipmentIds", []),
                        ]
                        if equipment_id in _all_equipment_items(equipment)
                    ],
                },
                ensure_ascii=False,
            ),
        },
    ]
    content = caller(client, messages, "", show_loading=False)
    payload = _json_object(content, "deterministic definition repair")
    operations = payload.get("patch")
    if not isinstance(operations, list):
        raise ValueError("deterministic definition repair must contain a patch array")
    validate_patch_operations_scope(operations, repairable_paths, repairable_paths)
    patched = apply_json_patch(definition, operations)
    validate_changed_paths_scope(
        collect_changed_json_paths(definition, patched), repairable_paths, repairable_paths
    )
    return _validate_reviewed_definition(patched, equipment)


def _structured_definition_errors(
    definition: dict[str, Any], equipment: dict[str, Any]
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []

    def add(path: str | None, code: str, message: str) -> None:
        errors.append({"path": path, "code": code, "message": message})

    if not isinstance(definition.get("name"), str) or not definition["name"].strip():
        add("/name", "INVALID_NAME", "name must be a non-empty string")
    if definition.get("exerciseType") not in EXERCISE_TYPES:
        add(None, "INVALID_EXERCISE_TYPE", "exerciseType is outside the closed enum")
    percentage_issue = _body_weight_percentage_issue(definition)
    if percentage_issue:
        add("/bodyWeightPercentage", "BODY_WEIGHT_PERCENTAGE", percentage_issue)
    primary_ids, _accessory_ids = _equipment_ids(equipment)
    equipment_id = definition.get("equipmentId")
    if equipment_id is not None and equipment_id not in primary_ids:
        add(None, "UNKNOWN_PRIMARY_EQUIPMENT", f"unknown equipmentId {equipment_id!r}")
    accessories = definition.get("requiredAccessoryEquipmentIds")
    if not isinstance(accessories, list) or set(accessories) - _accepted_support_ids(equipment):
        add(None, "UNKNOWN_ACCESSORY_EQUIPMENT", "requiredAccessoryEquipmentIds contains unknown IDs")
    primary_muscles = definition.get("muscleGroups")
    secondary_muscles = definition.get("secondaryMuscleGroups")
    if not isinstance(primary_muscles, list) or not primary_muscles:
        add("/muscleGroups", "INVALID_PRIMARY_MUSCLES", "muscleGroups must be a non-empty array")
    else:
        invalid = [value for value in primary_muscles if value not in MUSCLE_GROUPS]
        joint_values = [value for value in primary_muscles if value in NON_MUSCLE_PRIMARY_GROUPS]
        if invalid:
            add("/muscleGroups", "UNKNOWN_PRIMARY_MUSCLE", f"unknown primary muscle values: {invalid}")
        if joint_values:
            add("/muscleGroups", "NON_MUSCLE_PRIMARY", f"joints/extremities cannot be primary muscles: {joint_values}")
    if not isinstance(secondary_muscles, list):
        add("/secondaryMuscleGroups", "INVALID_SECONDARY_MUSCLES", "secondaryMuscleGroups must be an array")
    else:
        invalid = [value for value in secondary_muscles if value not in MUSCLE_GROUPS]
        duplicates = sorted(set(primary_muscles or []).intersection(secondary_muscles))
        if invalid:
            add("/secondaryMuscleGroups", "UNKNOWN_SECONDARY_MUSCLE", f"unknown secondary muscle values: {invalid}")
        if duplicates:
            add("/secondaryMuscleGroups", "DUPLICATE_MUSCLE_ROLE", f"muscles cannot be both primary and secondary: {duplicates}")
    category = definition.get("exerciseCategory")
    if definition.get("exerciseType") in {"COUNTUP", "COUNTDOWN"}:
        if category is not None:
            add("/exerciseCategory", "TIMED_CATEGORY", "timed definitions require null exerciseCategory")
    elif category not in EXERCISE_CATEGORIES:
        add("/exerciseCategory", "INVALID_CATEGORY", "exerciseCategory is outside the closed enum")
    if "instructions" in definition or "instructionEquipmentIds" in definition:
        add(None, "OBSOLETE_INSTRUCTION_FIELD", "definition contains removed instruction fields")
    return errors


def _run_deterministic_definition_validation(
    client: Any,
    definitions: list[dict[str, Any]],
    discards: list[str],
    equipment: dict[str, Any],
    caller: Callable[..., str | None],
    progress_callback: Callable[[int, list[dict[str, Any]], list[str]], None] | None = None,
    completed_definition_count: int = 0,
    resumed_kept: list[dict[str, Any]] | None = None,
    resumed_discards: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    kept = copy.deepcopy(resumed_kept) if resumed_kept is not None else []
    current_discards = (
        list(resumed_discards) if resumed_discards is not None else list(discards)
    )
    repaired_count = 0
    if completed_definition_count:
        print(
            f"Resuming deterministic validation with {completed_definition_count}/"
            f"{len(definitions)} definition(s) complete.",
            flush=True,
        )
    for definition_index, definition in enumerate(
        definitions[completed_definition_count:], start=completed_definition_count + 1
    ):
        current = copy.deepcopy(definition)
        current.pop("instructions", None)
        current.pop("instructionEquipmentIds", None)
        errors = _structured_definition_errors(current, equipment)
        for _ in range(3):
            if not errors:
                break
            if any(error.get("path") is None for error in errors):
                break
            try:
                current = _repair_deterministic_definition_errors(
                    client, current, equipment, errors, caller
                )
                repaired_count += 1
            except (IndexError, KeyError, TypeError, ValueError):
                continue
            errors = _structured_definition_errors(current, equipment)
        if errors:
            current_discards.append(
                f"{definition['name']}: deterministic validation failed: "
                + "; ".join(error["message"] for error in errors)
            )
        else:
            kept.append(current)
        if progress_callback is not None:
            progress_callback(definition_index, kept, current_discards)
    if repaired_count:
        print(f"Deterministic validation repaired {repaired_count} definition(s).", flush=True)
    print(
        f"Deterministic validation kept {len(kept)} definition(s) and excluded "
        f"{len(definitions) - len(kept)} unresolved definition(s).",
        flush=True,
    )
    return kept, current_discards


def _content_authority_prompt(
    definitions: list[dict[str, Any]],
    equipment: dict[str, Any],
    *,
    adversarial: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    equipment_context, _, id_to_reference = _review_equipment_context(equipment)
    definition_references: dict[str, str] = {}
    referenced_definitions = _definitions_with_equipment_references(
        definitions, id_to_reference
    )
    for index, definition in enumerate(referenced_definitions, start=1):
        reference = f"DEFINITION_{index}"
        definition_references[reference] = definitions[index - 1]["id"]
        definition["id"] = reference
        definition.pop("instructionEquipmentIds", None)
    messages = [
        {
            "role": "system",
            "content": (
                "You are the final semantic authority for reusable exercise definitions. "
                "Return JSON only as {\"reviews\":[...]}, exactly one review per supplied "
                "definition. Each review has exactly id, decision, checks, issues, patch, and "
                "discardReason. checks is an object containing exactly movementIdentity, "
                "primaryMuscles, secondaryMuscles, and exerciseCategory. Every check contains "
                "exactly the string PASS or FAIL. Put concise explanations for failures in "
                "issues rather than repeating prose for passing checks. "
                "decision is KEEP, REPAIR, or DISCARD. KEEP is allowed only when every check is "
                "PASS. REPAIR must fix every failed check that is content-owned; DISCARD is "
                "required for any failed structural check. issues is an array of "
                "short strings. patch is RFC 6902 and may change only "
                "/muscleGroups, /secondaryMuscleGroups, and /exerciseCategory. discardReason "
                "is null unless DISCARD. Never change name, exerciseType, equipmentId, "
                "accessory IDs, body-weight percentage, or id; if those structural fields do "
                "not describe the named movement or the movement needs undeclared equipment, "
                "DISCARD it so a new definition can be created. Judge the complete contract: "
                "the name must describe a single coherent movement and variation; "
                "muscleGroups contains only directly trained target regions, never joints or mere "
                "stabilizers; secondaryMuscleGroups contains meaningful assistants and "
                "loaded assistants without duplicating primary muscles; exerciseCategory must match "
                "the movement and must be null for COUNTUP or COUNTDOWN definitions. Optional "
                "equipment is valid only when the movement remains the "
                "same without it. Correct every "
                "repairable content error in one patch. Do not preserve a bad value merely "
                "because it was supplied. Treat every support surface, balance aid, raised edge, "
                "rack, seat, attachment, and hand-held implement implied by the name as equipment "
                "that must be declared. Verify that a pair "
                "definition is not storing a single-implement movement and that the declared load "
                "mechanically "
                "resists the named primary joint action rather than merely resting on an "
                "unrelated body segment. "
                "Do not make stylistic edits when the contract is already correct. Use only the "
                "allowed muscle and category enums."
                + MUSCLE_ROLE_GUIDANCE
                + (
                    " This is an independent adversarial verification of another review. Assume "
                    "it may have overlooked a subtle contradiction. Re-derive the movement and "
                    "equipment requirements from scratch and return KEEP only after actively "
                    "trying to falsify the complete contract."
                    if adversarial else ""
                )
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {
                    "equipment": equipment_context,
                    "allowedMuscleGroups": sorted(MUSCLE_GROUPS),
                    "allowedExerciseCategories": sorted(EXERCISE_CATEGORIES),
                    "definitions": referenced_definitions,
                },
                ensure_ascii=False,
            ),
        },
    ]
    return messages, definition_references


def _apply_content_authority_response(
    content: str | None,
    definitions: list[dict[str, Any]],
    equipment: dict[str, Any],
    definition_references: dict[str, str],
) -> tuple[list[dict[str, Any]], list[str]]:
    payload = _json_object(content, "content authority review")
    reviews = payload.get("reviews")
    if not isinstance(reviews, list) or any(not isinstance(item, dict) for item in reviews):
        raise ValueError("content authority response must contain a reviews array")
    reviews_by_id = {review.get("id"): review for review in reviews}
    if set(reviews_by_id) != set(definition_references) or len(reviews) != len(reviews_by_id):
        raise ValueError("content authority response must cover every definition exactly once")
    definitions_by_id = {definition["id"]: definition for definition in definitions}
    kept: list[dict[str, Any]] = []
    discards: list[str] = []
    for reference, definition_id in definition_references.items():
        definition = definitions_by_id[definition_id]
        review = reviews_by_id[reference]
        decision = review.get("decision")
        issues = review.get("issues")
        checks = review.get("checks")
        patch_operations = review.get("patch")
        discard_reason = review.get("discardReason")
        if decision not in {"KEEP", "REPAIR", "DISCARD"}:
            raise ValueError(f"{definition['name']}: invalid content authority decision")
        if not isinstance(checks, dict) or set(checks) != CONTENT_AUTHORITY_CHECKS:
            raise ValueError(f"{definition['name']}: content authority checks are incomplete")
        failed_checks = []
        for check_name, check in checks.items():
            if check not in {"PASS", "FAIL"}:
                raise ValueError(f"{definition['name']}: invalid {check_name} authority check")
            if check == "FAIL":
                failed_checks.append(check_name)
        if decision == "KEEP" and failed_checks:
            raise ValueError(
                f"{definition['name']}: KEEP has failed checks {sorted(failed_checks)}"
            )
        if decision == "DISCARD" and not failed_checks:
            raise ValueError(f"{definition['name']}: DISCARD requires a failed structural check")
        if not isinstance(issues, list) or any(not isinstance(item, str) for item in issues):
            raise ValueError(f"{definition['name']}: content authority issues must be strings")
        if not isinstance(patch_operations, list):
            raise ValueError(f"{definition['name']}: content authority patch must be an array")
        if decision == "DISCARD":
            if not isinstance(discard_reason, str) or not discard_reason.strip():
                raise ValueError(f"{definition['name']}: discard requires a reason")
            if patch_operations:
                raise ValueError(f"{definition['name']}: discarded definition cannot be patched")
            discards.append(f"{definition['name']}: content authority discarded: {discard_reason.strip()}")
            continue
        if discard_reason not in {None, ""}:
            raise ValueError(f"{definition['name']}: retained definition has discardReason")
        if decision == "KEEP" and patch_operations:
            raise ValueError(f"{definition['name']}: KEEP decision cannot contain a patch")
        if decision == "REPAIR" and not patch_operations:
            raise ValueError(f"{definition['name']}: REPAIR decision requires a patch")
        validate_patch_operations_scope(
            patch_operations, CONTENT_AUTHORITY_PATCH_PATHS, CONTENT_AUTHORITY_PATCH_PATHS
        )
        patched = apply_json_patch(definition, patch_operations)
        validate_changed_paths_scope(
            collect_changed_json_paths(definition, patched),
            CONTENT_AUTHORITY_PATCH_PATHS,
            CONTENT_AUTHORITY_PATCH_PATHS,
        )
        kept.append(_validate_reviewed_definition(patched, equipment))
    return kept, discards


def _run_content_authority_review(
    client: Any,
    definitions: list[dict[str, Any]],
    discards: list[str],
    equipment: dict[str, Any],
    caller: Callable[..., str | None],
    *,
    max_workers: int = 1,
    completed_batch_count: int = 0,
    resumed_kept: list[dict[str, Any]] | None = None,
    resumed_discards: list[str] | None = None,
    batch_completed_callback: Callable[[int, list[dict[str, Any]], list[str]], None] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    batches = [
        definitions[index:index + CONTENT_AUTHORITY_BATCH_SIZE]
        for index in range(0, len(definitions), CONTENT_AUTHORITY_BATCH_SIZE)
    ]
    kept = copy.deepcopy(resumed_kept) if resumed_kept is not None else []
    current_discards = list(resumed_discards) if resumed_discards is not None else list(discards)
    if completed_batch_count:
        print(
            f"Resuming final content authority with {completed_batch_count}/{len(batches)} "
            "batch(es) complete.", flush=True,
        )
    else:
        print(
            f"Auditing final definition field authority in {len(batches)} batch(es).",
            flush=True,
        )
    def review_batch(
        batch_index: int, batch: list[dict[str, Any]]
    ) -> tuple[int, list[dict[str, Any]], list[str]]:
        messages, references = _content_authority_prompt(batch, equipment)
        last_error: Exception | None = None
        for attempt in range(1, 4):
            content: str | None = None
            try:
                content = caller(client, messages, "", show_loading=False)
                batch_kept, batch_discards = _apply_content_authority_response(
                    content, batch, equipment, references
                )
                if batch_kept:
                    verifier_messages, verifier_references = _content_authority_prompt(
                        batch_kept, equipment, adversarial=True
                    )
                    verifier_content = caller(
                        client, verifier_messages, "", show_loading=False
                    )
                    batch_kept, verifier_discards = _apply_content_authority_response(
                        verifier_content, batch_kept, equipment, verifier_references
                    )
                    batch_discards.extend(verifier_discards)
                return batch_index, batch_kept, batch_discards
            except (ValueError, json.JSONDecodeError) as error:
                last_error = error
                if attempt < 3:
                    messages.append({"role": "assistant", "content": content or ""})
                    messages.append({
                        "role": "user",
                        "content": (
                            f"The structured response was invalid: {error}. Return the complete "
                            "corrected reviews object covering every requested definition exactly once."
                        ),
                    })
        if len(batch) > 1:
            isolated_kept: list[dict[str, Any]] = []
            isolated_discards: list[str] = []
            for definition in batch:
                _, single_kept, single_discards = review_batch(
                    batch_index, [definition]
                )
                isolated_kept.extend(single_kept)
                isolated_discards.extend(single_discards)
            return batch_index, isolated_kept, isolated_discards
        raise ValueError(
            f"{batch[0]['name']}: content authority remained invalid after 3 attempts: "
            f"{last_error}"
        ) from last_error

    pending = list(enumerate(batches[completed_batch_count:], start=completed_batch_count + 1))
    worker_count = min(max(1, max_workers), max(1, len(pending)))
    buffered_results: dict[int, tuple[list[dict[str, Any]], list[str]]] = {}
    next_commit_index = completed_batch_count + 1
    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        futures = {
            executor.submit(review_batch, batch_index, batch): batch_index
            for batch_index, batch in pending
        }
        for future in as_completed(futures):
            batch_index, batch_kept, batch_discards = future.result()
            buffered_results[batch_index] = (batch_kept, batch_discards)
            while next_commit_index in buffered_results:
                committed_kept, committed_discards = buffered_results.pop(next_commit_index)
                kept.extend(committed_kept)
                current_discards.extend(committed_discards)
                if batch_completed_callback is not None:
                    batch_completed_callback(next_commit_index, kept, current_discards)
                print(
                    f"Content authority batches complete: {next_commit_index}/{len(batches)}",
                    flush=True,
                )
                next_commit_index += 1
    return kept, current_discards


def _review_inputs(checkpoint: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    definitions = checkpoint.get("exerciseDefinitions")
    equipments = checkpoint.get("equipments")
    accessories = checkpoint.get("accessoryEquipments")
    if not isinstance(definitions, list) or not definitions:
        raise ValueError("Checkpoint contains no exerciseDefinitions")
    if not isinstance(equipments, list) or not isinstance(accessories, list):
        raise ValueError("Checkpoint has invalid equipment collections")
    equipment = {"equipments": equipments, "accessoryEquipments": accessories}
    return definitions, equipment


def review_library_deterministic_validation(
    client: Any,
    checkpoint: dict[str, Any],
    *,
    repair_call: Callable[..., str | None] = json_call_chat_max_with_loading,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    definitions, equipment = _review_inputs(checkpoint)
    # A deterministic revalidation starts a new diagnostic epoch. Older semantic and
    # instruction-review failures must not contaminate the canonical import artifact.
    baseline_discards: list[str] = []
    progress = checkpoint.get("deterministicValidationProgress")
    completed_count = 0
    resumed_kept: list[dict[str, Any]] | None = None
    resumed_discards: list[str] | None = None
    source_ids = [definition["id"] for definition in definitions]
    if (
        isinstance(progress, dict)
        and progress.get("validatorVersion") == CONTENT_AUTHORITY_VERSION
        and progress.get("sourceDefinitionIds") == source_ids
        and isinstance(progress.get("completedDefinitionCount"), int)
        and isinstance(progress.get("keptDefinitions"), list)
        and isinstance(progress.get("discards"), list)
    ):
        completed_count = progress["completedDefinitionCount"]
        resumed_kept = copy.deepcopy(progress["keptDefinitions"])
        resumed_discards = list(map(str, progress["discards"]))

    def save_progress(
        completed_definition_count: int,
        kept_definitions: list[dict[str, Any]],
        current_discards: list[str],
    ) -> None:
        if progress_callback is None:
            return
        snapshot = copy.deepcopy(checkpoint)
        snapshot["deterministicValidationProgress"] = {
            "validatorVersion": CONTENT_AUTHORITY_VERSION,
            "sourceDefinitionIds": source_ids,
            "completedDefinitionCount": completed_definition_count,
            "keptDefinitions": copy.deepcopy(kept_definitions),
            "discards": list(current_discards),
        }
        progress_callback(snapshot)

    reviewed, discards = _run_deterministic_definition_validation(
        client,
        definitions,
        baseline_discards,
        equipment,
        repair_call,
        progress_callback=save_progress,
        completed_definition_count=completed_count,
        resumed_kept=resumed_kept,
        resumed_discards=resumed_discards,
    )
    _validate_final_definition_semantics(reviewed, equipment)
    payload = _library_payload(
        reviewed,
        equipment,
        [],
        discards,
        review_status="COMPLETE",
    )
    _require_review_retention(payload, definitions, progress_callback)
    payload["contentAuthorityVersion"] = CONTENT_AUTHORITY_VERSION
    return payload


def _review_shape(references):
    if len(references) == 1:
        return "Return one JSON object with exactly "
    return 'Return {"reviews":[...]} with one object per supplied reference containing exactly reference, '


def _review_results(content, references, stage):
    payload = _json_object(content, stage)
    if len(references) == 1 and "reviews" not in payload and "reference" not in payload:
        key, = references
        return {key: dict(payload, reference=key)}
    reviews = payload.get("reviews")
    if not isinstance(reviews, list) or len(reviews) != len(references):
        raise ValueError(f"{stage} must cover every definition exactly once")
    by_reference = {r.get("reference"): r for r in reviews if isinstance(r, dict)}
    if set(by_reference) != set(references):
        raise ValueError(f"{stage} returned unknown, duplicate, or missing references")
    return by_reference


def _review_muscle_semantics_batch(
    client: Any,
    definitions: list[dict[str, Any]],
    equipment: dict[str, Any],
    caller: Callable[..., str | None],
) -> list[dict[str, Any]]:
    references = {}
    stages = {}
    owner = {}
    for index, definition in enumerate(definitions, 1):
        key = f"DEFINITION_{index}"
        if "_loadedStages" not in definition:
            owner[key] = index - 1
            references[key] = definition
            continue
        for number, stage in enumerate(definition["_loadedStages"], 1):
            reference = f"{key}_STAGE_{number}"
            owner[reference] = index - 1
            references[reference] = definition
            stages[reference] = stage
    review_input = [
        {
            "reference": reference,
            "name": definition["name"],
            "exerciseType": definition["exerciseType"],
            "equipment": _all_equipment_items(equipment).get(definition.get("equipmentId"), {}).get("name"),
            "accessories": [
                _all_equipment_items(equipment).get(item_id, {}).get("name", item_id)
                for item_id in definition.get("requiredAccessoryEquipmentIds", [])
            ],
            **({"loadedStage": {k: v for k, v in stages[reference].items() if k != "target"}}
               if reference in stages else (
                   {} if definition.get("_provisionalMuscles") else {
                       "currentMuscleGroups": definition.get("muscleGroups", []),
                       "currentSecondaryMuscleGroups": definition.get("secondaryMuscleGroups", []),
                   }
               )),
        }
        for reference, definition in references.items()
    ]
    messages = [
        {
            "role": "system",
            "content": (
                "Independently assign anatomical map regions for exercise definitions. "
                + _review_shape(references) + "muscleGroups and secondaryMuscleGroups. Do not "
                "rubber-stamp or merely truncate the current arrays. muscleGroups contains only the "
                "directly trained targets of the defining loaded action. secondaryMuscleGroups "
                "contains all regions materially trained as assistants. Exclude regions "
                "used only for posture, bracing, balance, grip, or contact. Never include joints, "
                "hands, feet, or incidental stabilizers. Use only the supplied enum values. "
                + MUSCLE_ROLE_GUIDANCE
                + ("\nEach loadedStage is one independently resisted effort in a sequence. "
                   "Review only the specified stage for its reference. Assign direct targets "
                   "and assistants separately for every stage, even when the name is shared."
                   if stages else "")
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {"allowedMuscleGroups": sorted(MUSCLE_GROUPS), "definitions": review_input},
                ensure_ascii=False,
            ),
        },
    ]
    last_error: Exception | None = None
    for attempt in range(3):
        content = caller(client, messages, "", show_loading=False)
        try:
            by_reference = _review_results(content, references, "muscle semantic review")
            reviewed = [dict(copy.deepcopy(row), muscleGroups=[], secondaryMuscleGroups=[]) for row in definitions]
            for reference in references:
                review = by_reference[reference]
                if set(review) != {"reference", "muscleGroups", "secondaryMuscleGroups"}:
                    raise ValueError(f"{reference} review has invalid fields")
                primary = review["muscleGroups"]
                secondary = review["secondaryMuscleGroups"]
                if not isinstance(primary, list) or not primary:
                    raise ValueError(f"{reference} needs a non-empty primary array")
                if not isinstance(secondary, list):
                    raise ValueError(f"{reference} needs a secondary array")
                if len(set(primary)) != len(primary) or len(set(secondary)) != len(secondary):
                    raise ValueError(f"{reference} contains duplicate muscle regions")
                if set(primary) & set(secondary):
                    raise ValueError(f"{reference} duplicates primary regions in secondary")
                unknown = (set(primary) | set(secondary)) - MUSCLE_GROUPS
                if unknown:
                    raise ValueError(f"{reference} used unknown muscle regions {sorted(unknown)}")
                invalid_primary = set(primary) & NON_MUSCLE_PRIMARY_GROUPS
                if invalid_primary:
                    raise ValueError(f"{reference} used non-muscle primary regions {sorted(invalid_primary)}")
                if reference in stages and "target" in stages[reference]:
                    target = stages[reference]["target"]
                    if not AGGREGATE_MUSCLE_TAGS[target].intersection(primary):
                        raise ValueError(f"{reference} direct regions conflict with its loaded action")
                # A muscle directly trained in one effort remains direct for the
                # sequence even when it assists a different effort.
                updated = reviewed[owner[reference]]
                updated["muscleGroups"] = list(dict.fromkeys(updated["muscleGroups"] + primary))
                updated["secondaryMuscleGroups"] = [
                    m for m in dict.fromkeys(updated["secondaryMuscleGroups"] + secondary)
                    if m not in updated["muscleGroups"]
                ]
            return reviewed
        except (KeyError, TypeError, ValueError) as error:
            last_error = error
            messages.extend(
                [
                    {"role": "assistant", "content": content or ""},
                    {
                        "role": "user",
                        "content": f"Repair and return the complete response. Validation error: {error}",
                    },
                ]
            )
    raise ValueError(f"invalid muscle semantic review after 3 attempts: {last_error}")


def _review_muscle_semantics_resilient(
    client: Any,
    definitions: list[dict[str, Any]],
    equipment: dict[str, Any],
    caller: Callable[..., str | None],
) -> list[dict[str, Any]]:
    try:
        return _review_muscle_semantics_batch(client, definitions, equipment, caller)
    except Exception:
        if len(definitions) == 1:
            raise
        midpoint = len(definitions) // 2
        return [
            *_review_muscle_semantics_resilient(client, definitions[:midpoint], equipment, caller),
            *_review_muscle_semantics_resilient(client, definitions[midpoint:], equipment, caller),
        ]


def _review_batches(stage, review, client, rows, equipment, caller, *, workers, cache, isolated):
    """Run independent reviews concurrently and return batches in input order."""
    size = min(6, LIBRARY_REVIEW_BATCH_SIZE) if (isolated and stage == "muscles") else (1 if isolated else LIBRARY_REVIEW_BATCH_SIZE)
    batches = [rows[i:i + size] for i in range(0, len(rows), size)]
    workers = max(1, workers)
    label = "muscle semantics" if stage == "muscles" else "physical feasibility by two-review consensus"
    print(f"Reviewing {label} in {len(batches)} batch(es) with up to {workers} concurrent batch(es).",
          flush=True)

    def run(batch):
        if cache is None:
            return review(client, batch, equipment, caller)
        return cache.review_batch(stage, review, client, batch, equipment, caller, isolated=isolated)

    results = [None] * len(batches)
    with ThreadPoolExecutor(max_workers=workers) as executor:
        indices = {executor.submit(run, batch): i for i, batch in enumerate(batches)}
        for completed, future in enumerate(as_completed(indices), 1):
            results[indices[future]] = future.result()
            print(f"{stage.capitalize()} batches complete: {completed}/{len(batches)}", flush=True)
    return results


def review_library_muscle_semantics(
    client: Any,
    checkpoint: dict[str, Any],
    *,
    review_call: Callable[..., str | None] = json_call_reasoner_only_with_loading,
    max_workers: int = 2,
    review_cache: InventoryCache | None = None,
    isolated_reviews: bool = False,
    physical_plans: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    definitions, equipment = _review_inputs(checkpoint)
    # Include the evidence in each review cache key, never in the exported definition.
    rows = []
    for definition in definitions:
        if "_loadedStages" in definition:
            raise ValueError("Internal stage data cannot be supplied in an exercise definition")
        plan = (physical_plans or {}).get(definition.get("id"), {}).get("plan", {})
        extension = plan.get("extension", {})
        fields = ("pattern", "joint", "motion", "plane", "travel", "laterality")
        if extension.get("kind") == "sequence":
            stages = [{key: effort[key] for key in (*fields, "target")} for effort in (plan, extension["following"])]
            definition = dict(definition, _loadedStages=stages)
        elif isolated_reviews and _plan_muscles(plan):
            # The provisional map is never evidence for its own review. A
            # disagreement stays visible to the later plan consistency check.
            definition = dict(definition, _loadedStages=[{key: plan[key] for key in fields}])
        rows.append(definition)
    results = _review_batches(
        "muscles", _review_muscle_semantics_resilient, client, rows, equipment, review_call,
        workers=max_workers, cache=review_cache, isolated=isolated_reviews,
    )
    reviewed = [row for batch in results for row in batch]
    for row in reviewed:
        row.pop("_loadedStages", None)
        row.pop("_provisionalMuscles", None)
    _validate_final_definition_semantics(reviewed, equipment)
    return _library_payload(reviewed, equipment, [], [])


def _review_feasibility_batch(
    client: Any,
    definitions: list[dict[str, Any]],
    equipment: dict[str, Any],
    caller: Callable[..., str | None],
    *, independent_check: bool = False,
) -> tuple[list[dict[str, Any]], list[str]]:
    all_items = _all_equipment_items(equipment)
    references = {f"DEFINITION_{index}": definition for index, definition in enumerate(definitions, 1)}
    review_input = []
    for reference, definition in references.items():
        linked_ids = {
            item_id
            for item_id in [
                definition.get("equipmentId"),
                *definition.get("requiredAccessoryEquipmentIds", []),
            ]
            if item_id is not None
        }
        review_input.append(
            {
                "reference": reference,
                "name": definition["name"],
                "exerciseType": definition["exerciseType"],
                "declaredEquipment": [
                    all_items[item_id].get("name", item_id)
                    for item_id in sorted(linked_ids)
                    if item_id in all_items
                ],
                "availableCapabilities": sorted(
                    _capabilities_for_equipment_ids(equipment, linked_ids)
                ),
            }
        )
    messages = [
        {
            "role": "system",
            "content": (
                "Judge whether each exercise is physically executable using only its declared "
                "equipment and available capabilities. " + _review_shape(references) +
                "decision, missingCapabilities, and reason. decision is KEEP or DISCARD. DISCARD "
                "only when a mandatory special physical feature is absent, and list every missing "
                "feature using only the supplied capability catalog. Treat supplied accessories "
                "as installed and usable for their ordinary purpose. Do not require ordinary floor "
                "space, room overhead, optional spotting, comfort, or programming conveniences. "
                "Require rack or handoff support when a loaded bar must begin or end at bench, back, "
                "or seated shoulder height and the named exercise does not include a clean or other "
                "self-setup. Require transition clearance for actual bar/ring muscle-ups. Require a "
                "second cable station or dual-handle supply when an unambiguously bilateral cable "
                "movement needs two independently opposed handles. KEEP whenever a normal safe "
                "self-setup is inherent in the named movement."
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {
                    "capabilityCatalog": sorted(EQUIPMENT_CAPABILITY_CATALOG),
                    "definitions": review_input,
                },
                ensure_ascii=False,
            ),
        },
    ]
    if independent_check:
        # Distinguish the two judgments even for a prompt-caching caller.
        messages[0]["content"] += "\nIndependently verify the required features starting from the setup and return."
    last_error: Exception | None = None
    for _ in range(3):
        content = caller(client, messages, "", show_loading=False)
        try:
            by_reference = _review_results(content, references, "definition feasibility review")
            kept: list[dict[str, Any]] = []
            discards: list[str] = []
            for reference, definition in references.items():
                review = by_reference[reference]
                if set(review) != {"reference", "decision", "missingCapabilities", "reason"}:
                    raise ValueError(f"{reference} feasibility review has invalid fields")
                decision = review["decision"]
                missing = review["missingCapabilities"]
                reason = review["reason"]
                if decision not in {"KEEP", "DISCARD"}:
                    raise ValueError(f"{reference} has invalid feasibility decision")
                if not isinstance(missing, list) or len(missing) != len(set(missing)):
                    raise ValueError(f"{reference} has invalid missingCapabilities")
                if set(missing) - EQUIPMENT_CAPABILITY_CATALOG:
                    raise ValueError(f"{reference} used unknown capabilities")
                actually_available = _capabilities_for_equipment_ids(
                    equipment, _linked_equipment_ids(definition)
                )
                if set(missing) & actually_available:
                    raise ValueError(
                        f"{reference} marked available capabilities as missing: "
                        f"{sorted(set(missing) & actually_available)}"
                    )
                if not isinstance(reason, str) or not reason.strip():
                    raise ValueError(f"{reference} needs a reason")
                if decision == "KEEP" and missing:
                    raise ValueError(f"{reference} cannot KEEP with missing capabilities")
                if decision == "DISCARD" and not missing:
                    raise ValueError(f"{reference} cannot DISCARD without a missing capability")
                if decision == "KEEP":
                    kept.append(copy.deepcopy(definition))
                else:
                    discards.append(
                        f"{definition['name']}: missing mandatory capabilities {missing}; {reason.strip()}"
                    )
            return kept, discards
        except (KeyError, TypeError, ValueError) as error:
            last_error = error
            messages.extend(
                [
                    {"role": "assistant", "content": content or ""},
                    {
                        "role": "user",
                        "content": f"Repair and return the complete response. Validation error: {error}",
                    },
                ]
            )
    raise ValueError(f"invalid feasibility review after 3 attempts: {last_error}")


def _review_feasibility_resilient(
    client: Any,
    definitions: list[dict[str, Any]],
    equipment: dict[str, Any],
    caller: Callable[..., str | None],
    *, independent_check: bool = False,
) -> tuple[list[dict[str, Any]], list[str]]:
    try:
        # Both votes follow input order. Match reasons by ID, never by parsing a display name.
        votes = []
        for independent in (False, independent_check):
            accepted, reasons = _review_feasibility_batch(
                client, definitions, equipment, caller, independent_check=independent
            )
            kept_ids = {row["id"] for row in accepted}
            rejected = (row["id"] for row in definitions if row["id"] not in kept_ids)
            votes.append(dict(zip(rejected, reasons, strict=True)))

        first, second = votes
        rejected_ids = first.keys() & second.keys()
        kept = [copy.deepcopy(row) for row in definitions if row["id"] not in rejected_ids]
        discards = [
            f"{first[key]} | independently confirmed: {second[key]}"
            for key in first if key in rejected_ids
        ]
        return kept, discards
    except Exception:
        if len(definitions) == 1:
            raise
        midpoint = len(definitions) // 2
        left_kept, left_discards = _review_feasibility_resilient(
            client, definitions[:midpoint], equipment, caller, independent_check=independent_check
        )
        right_kept, right_discards = _review_feasibility_resilient(
            client, definitions[midpoint:], equipment, caller, independent_check=independent_check
        )
        return left_kept + right_kept, left_discards + right_discards


def review_library_feasibility(
    client: Any,
    checkpoint: dict[str, Any],
    *,
    review_call: Callable[..., str | None] = json_call_reasoner_only_with_loading,
    max_workers: int = 2,
    review_cache: InventoryCache | None = None,
    isolated_reviews: bool = False,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    definitions, equipment = _review_inputs(checkpoint)
    review = _review_feasibility_resilient
    if isolated_reviews:
        from functools import partial
        review = partial(review, independent_check=True)
    results = _review_batches(
        "feasibility", review, client, definitions, equipment, review_call,
        workers=max_workers, cache=review_cache, isolated=isolated_reviews,
    )
    kept = [row for batch, _ in results for row in batch]
    discards = [reason for _, reasons in results for reason in reasons]
    print(
        f"Physical feasibility kept {len(kept)} definition(s) and discarded "
        f"{len(definitions) - len(kept)} definition(s).",
        flush=True,
    )
    payload = _library_payload(kept, equipment, [], discards)
    _require_review_retention(payload, definitions, progress_callback)
    return payload


def _save_library_atomic(payload: dict[str, Any], destination: Path) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, destination)
    return destination


def _parse_capability_suggestions(
    payload: str | dict[str, Any],
    equipment: dict[str, Any],
) -> list[dict[str, str]]:
    parsed = json.loads(payload) if isinstance(payload, str) else payload
    if not isinstance(parsed, dict) or not isinstance(parsed.get("suggestions"), list):
        raise ValueError('Capability response must be an object containing a "suggestions" array')
    known_items = _all_equipment_items(equipment)
    suggestions: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for index, suggestion in enumerate(parsed["suggestions"]):
        if not isinstance(suggestion, dict) or set(suggestion) != {
            "equipmentId", "capability", "reason", "confidence"
        }:
            raise ValueError(f"Capability suggestion {index + 1} has invalid fields")
        equipment_id = suggestion.get("equipmentId")
        capability = suggestion.get("capability")
        reason = suggestion.get("reason")
        confidence = suggestion.get("confidence")
        if equipment_id not in known_items:
            raise ValueError(f"Capability suggestion has unknown equipmentId {equipment_id!r}")
        if not isinstance(capability, str) or not CAPABILITY_NAME_PATTERN.fullmatch(capability):
            raise ValueError(f"Capability {capability!r} must be UPPER_SNAKE_CASE")
        if capability.startswith("USE_EQUIPMENT"):
            raise ValueError("USE_EQUIPMENT capabilities are generated internally")
        if capability not in EQUIPMENT_CAPABILITY_CATALOG:
            raise ValueError(
                f"Capability {capability!r} is outside the supported capability catalog"
            )
        item = known_items[equipment_id]
        if capability in {"LOADABLE_PLATES", "SUPPORTS_PLATES"} and not isinstance(
            item.get("availablePlates"), list
        ):
            raise ValueError(
                f"Capability {capability!r} for {equipment_id!r} lacks availablePlates evidence"
            )
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"Capability {capability} requires a non-empty reason")
        if confidence not in CAPABILITY_CONFIDENCE_LEVELS:
            raise ValueError(f"Capability {capability} has invalid confidence {confidence!r}")
        key = (equipment_id, capability)
        if key in seen:
            continue
        seen.add(key)
        suggestions.append(
            {
                "equipmentId": equipment_id,
                "capability": capability,
                "reason": reason.strip(),
                "confidence": confidence,
            }
        )
    return suggestions


def _add_confirmation_only_capability_questions(
    equipment: dict[str, Any],
    suggestions: list[dict[str, str]],
) -> list[dict[str, str]]:
    expanded = list(suggestions)
    seen = {(value["equipmentId"], value["capability"]) for value in expanded}
    for item_id, item in _all_equipment_items(equipment).items():
        proposed_for_item = {
            value["capability"] for value in expanded if value["equipmentId"] == item_id
        }
        questions = set()
        if item.get("type") == "PLATELOADEDCABLE":
            questions.update(
                PULLEY_POSITION_CAPABILITIES
                | CABLE_ATTACHMENT_CAPABILITIES
                | {"ROW_FOOT_BRACE", "THIGH_HOLD_DOWN"}
            )
        if "CORE_ROLLER" in proposed_for_item:
            questions.add("ROLLER_FOOT_STRAPS")
        if proposed_for_item.intersection({"BENCH", "ADJUSTABLE_BENCH", "FLAT_BENCH"}):
            questions.add("IMPACT_RATED_PLATFORM")
        if "BENCH" in proposed_for_item:
            questions.update({"FLAT_BENCH", "ADJUSTABLE_BENCH", "INCLINE_BENCH", "DECLINE_BENCH"})
        if proposed_for_item.intersection({"GYMNASTIC_RINGS", "PULL_UP_BAR"}):
            questions.add("MUSCLE_UP_CLEARANCE")
        for capability in sorted(questions):
            key = (item_id, capability)
            if key in seen:
                continue
            seen.add(key)
            expanded.append(
                {
                    "equipmentId": item_id,
                    "capability": capability,
                    "reason": "This physical feature cannot be proven from the equipment file; confirm it only if present.",
                    "confidence": "LOW",
                }
            )
    return expanded


def _generate_capability_suggestions(
    client: OpenAI,
    equipment: dict[str, Any],
    call_json: Callable[..., str | None] = json_call_chat_max_with_loading,
) -> list[dict[str, str]]:
    primary_context, accessory_context = _equipment_context_lists(equipment)
    equipment_context = [
        {key: value for key, value in item.items() if key != "capabilities"}
        for item in [*primary_context, *accessory_context]
    ]
    messages = [
        {"role": "system", "content": CAPABILITY_GENERATION_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": json.dumps(
                {
                    "allowedCapabilities": sorted(EQUIPMENT_CAPABILITY_CATALOG),
                    "equipment": equipment_context,
                },
                ensure_ascii=False,
            ),
        },
    ]
    last_error: Exception | None = None
    for attempt in range(1, 4):
        response = call_json(
            client,
            messages,
            f"Generating equipment capabilities (attempt {attempt}/3)",
        )
        if response is None:
            raise ValueError("Capability generation was cancelled")
        try:
            return _parse_capability_suggestions(response, equipment)
        except (ValueError, json.JSONDecodeError) as error:
            last_error = error
            messages.extend(
                [
                    {"role": "assistant", "content": response},
                    {
                        "role": "user",
                        "content": f"Repair the complete JSON response. Validation error: {error}",
                    },
                ]
            )
    raise ValueError(f"Could not generate valid equipment capabilities: {last_error}")


def _confirm_capability_suggestions(
    equipment: dict[str, Any],
    suggestions: list[dict[str, str]],
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
) -> dict[str, dict[str, list[str]]]:
    items = _all_equipment_items(equipment)
    accepted: dict[str, list[str]] = {}
    if not suggestions:
        output_fn("The model suggested no additional capabilities.")
    for index, suggestion in enumerate(suggestions, start=1):
        item = items[suggestion["equipmentId"]]
        output_fn(
            f"\nCapability {index}/{len(suggestions)}: {item.get('name', item['id'])}\n"
            f"  {suggestion['capability']} [{suggestion['confidence']}]\n"
            f"  Reason: {suggestion['reason']}"
        )
        if input_fn("Accept this capability? [y/N]: ").strip().lower() in {"y", "yes"}:
            accepted.setdefault(suggestion["equipmentId"], []).append(suggestion["capability"])
    return {"capabilitiesByEquipmentId": accepted}


def _apply_capability_file(
    equipment: dict[str, Any],
    capability_file: str | None,
) -> dict[str, Any]:
    if not capability_file:
        return equipment
    path = Path(capability_file).expanduser().resolve()
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict) and isinstance(payload.get("capabilitiesByEquipmentId"), dict):
        capability_mapping = payload["capabilitiesByEquipmentId"]
    elif isinstance(payload, dict):
        capability_mapping = payload
    else:
        raise ValueError("Capability file must be an object keyed by equipment ID")
    merged = copy.deepcopy(equipment)
    items = _all_equipment_items(merged)
    unknown_ids = set(capability_mapping) - set(items)
    if unknown_ids:
        raise ValueError(f"Capability file contains unknown equipment IDs: {sorted(unknown_ids)}")
    for item_id, capabilities in capability_mapping.items():
        if (
            not isinstance(capabilities, list)
            or any(not isinstance(capability, str) or not capability.strip() for capability in capabilities)
        ):
            raise ValueError(f"Capabilities for {item_id} must be a non-empty-string array")
        existing = items[item_id].get("capabilities", [])
        if not isinstance(existing, list):
            raise ValueError(f"Existing capabilities for {item_id} must be an array")
        items[item_id]["capabilities"] = list(
            dict.fromkeys(
                [capability.strip() for capability in existing]
                + [capability.strip() for capability in capabilities]
            )
        )
    return merged


def _default_output_path() -> Path:
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    return Path(__file__).resolve().parents[1] / "exercise_libraries" / f"exercise_library_{timestamp}.json"


def _default_capabilities_output_path() -> Path:
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    return (
        Path(__file__).resolve().parents[1]
        / "equipment_capabilities"
        / f"equipment_capabilities_{timestamp}.json"
    )


def _default_review_checkpoint_path() -> Path:
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    return (
        Path(__file__).resolve().parents[1]
        / "exercise_libraries"
        / "review_checkpoints"
        / f"exercise_library_review_{timestamp}.json"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Exercise Library Generator")
    parser.add_argument("--equipment-file", required=True, help="Equipment JSON used by workout_generator.py")
    parser.add_argument(
        "--capabilities-file",
        help=(
            "Optional JSON object mapping equipment IDs to explicit capability strings "
            "(rack, bench positions, cable attachments, etc.)"
        ),
    )
    capability_group = parser.add_mutually_exclusive_group()
    capability_group.add_argument(
        "--generate-capabilities",
        action="store_true",
        default=None,
        help="Ask for capabilities interactively (default when none are declared and no capability file is supplied)",
    )
    capability_group.add_argument(
        "--skip-capabilities",
        dest="generate_capabilities",
        action="store_false",
        help="Skip interactive capability generation",
    )
    parser.add_argument(
        "--capabilities-output-file",
        help="Destination for approved generated capabilities (default: equipment_capabilities/<timestamp>.json)",
    )
    parser.add_argument("--output-file", help="Destination JSON path (default: exercise_libraries/<timestamp>.json)")
    parser.add_argument(
        "--review-checkpoint-file",
        help="Pre-review checkpoint path (default: exercise_libraries/review_checkpoints/<timestamp>.json)",
    )
    parser.add_argument("--resolve-geometry", action="store_true",
                        help="Ask two reviewers to choose only among ambiguous solver paths")
    estimates = parser.add_mutually_exclusive_group()
    estimates.add_argument("--infer-legacy", action="store_true", help="Run two advisory legacy reconstruction passes")
    estimates.add_argument("--legacy-estimates", help="Reuse saved advisory legacy estimates or coverage report")
    parser.add_argument("--discovery-archive", action="append", default=[],
                        help="Candidate cache or reviewed library for structured alias review (repeatable)")
    parser.add_argument("--base-library", help="Preserve compatible definitions and IDs from this library")
    parser.add_argument("--merge-reviewed", help="Merge a second reviewed library into the base offline")
    parser.add_argument("--aliases-file", help="JSON mapping base names to reviewed aliases for the same implement")
    parser.add_argument("--resume-planning-from", help="Resume the saved inventory and matching planning profiles from a checkpoint")
    parser.add_argument("--preview-catalogue", action="store_true",
                        help="Print matched setups and missing requirements as JSON without model calls")
    parser.add_argument("--movement-inventory", help="Reviewed schema-v2 subset to regenerate from approved movement intent")
    parser.add_argument("--inventory-archive", action="append", default=[],
                        help="Coverage sidecar for reviewed inventory plans (repeatable)")
    parser.add_argument("--no-catalogue", action="store_true", help="Use model-only discovery")
    parser.add_argument("--structured-discovery", action="store_true",
                        help="Experimental: validate physical plans before naming new movements.")
    parser.add_argument("--direct", action="store_true",
                        help="Use the streamlined 3-stage direct-structured pipeline (~25-35 LLM calls).")
    parser.add_argument("--transition-port", type=int, help="Audit transitions with a local llama.cpp server on this port")
    parser.add_argument("--audit-relations", action="store_true",
                        help="Report structured physical conflicts with extra model calls, without changing selection")
    parser.add_argument("--audit-mechanics", action="store_true",
                        help="Audit new definitions with extra model calls and hold rejections and confirmed duplicates")
    parser.add_argument("--inventory-cache-dir", help="Reuse successful inventory scopes and validated drafts in this directory")
    parser.add_argument("--request", default="", help="Optional inclusion/exclusion or training-scope guidance")
    parser.add_argument("--audit-passes", type=int, default=1, help="LLM missing-exercise audit passes (default: 1)")
    parser.add_argument(
        "--max-definitions",
        type=int,
        default=0,
        help="Hard cap on emitted exercise definitions; 0 disables the cap (default: 0)",
    )
    parser.add_argument("--max-workers", type=int, default=4, help="Concurrent definition emitters (default: 4)")
    parser.add_argument(
        "--definition-batch-size",
        type=int,
        default=DEFINITION_EMISSION_BATCH_SIZE,
        help=(
            "Exercise definitions requested per model call (default: "
            f"{DEFINITION_EMISSION_BATCH_SIZE}; invalid batch rows fall back to individual calls)"
        ),
    )
    parser.add_argument(
        "--request-timeout-seconds",
        type=float,
        default=180.0,
        help="Network inactivity timeout for definition-emitter requests (default: 180 seconds; not a total deadline)",
    )
    parser.add_argument(
        "--inventory-timeout-seconds",
        type=float,
        default=900.0,
        help="Network inactivity timeout for inventory/audit requests (default: 900 seconds; not a total deadline)",
    )
    model_group = parser.add_mutually_exclusive_group()
    model_group.add_argument("--use-reasoner", action="store_true", help="Use reasoner for inventory and definitions")
    model_group.add_argument("--hybrid-fast", action="store_true", help="Use reasoner inventory and chat definition emitters (default)")
    args = parser.parse_args()

    if (args.infer_legacy or args.legacy_estimates or args.resolve_geometry) and (
            not args.base_library or not args.structured_discovery or args.merge_reviewed):
        parser.error("Legacy reconstruction requires structured discovery with a base library")
    if args.discovery_archive and (not args.base_library or not args.structured_discovery or args.merge_reviewed):
        parser.error("--discovery-archive requires structured discovery with a base library")
    if (args.merge_reviewed or args.aliases_file) and not args.base_library:
        parser.error("--merge-reviewed and --aliases-file require --base-library")
    if args.merge_reviewed and (args.generate_capabilities or args.request or args.max_definitions
                                or args.preview_catalogue or args.resume_planning_from):
        parser.error("Offline merge requires preconfigured equipment and unrestricted reviewed inputs")
    if args.base_library and args.preview_catalogue:
        parser.error("Catalogue preview does not apply library updates")
    if args.inventory_archive and not args.movement_inventory:
        parser.error("--inventory-archive requires --movement-inventory")
    if args.base_library or args.resume_planning_from or args.movement_inventory:
        sources = {Path(path).expanduser().resolve() for path in
                   (args.base_library, args.merge_reviewed, args.equipment_file, args.aliases_file,
                    args.resume_planning_from, args.capabilities_file, args.legacy_estimates, args.movement_inventory, *args.inventory_archive, *args.discovery_archive) if path}
        if args.movement_inventory:
            sources.add(Path(args.movement_inventory).expanduser().with_suffix(".coverage.json").resolve())
        for path in (args.output_file, args.review_checkpoint_file, args.capabilities_output_file):
            if path:
                target = Path(path).expanduser().resolve()
                if target in sources or target.with_suffix(".coverage.json") in sources:
                    parser.error("Choose separate output paths to preserve input libraries")

    def load_optional(path):
        return json.loads(Path(path).expanduser().read_text(encoding="utf-8")) if path else None

    if args.capabilities_file and args.generate_capabilities:
        parser.error("--capabilities-file and --generate-capabilities cannot be used together")

    def discovery_archive(path):
        library = load_optional(path)
        companion = Path(path).expanduser().with_suffix(".coverage.json")
        if "exerciseDefinitions" in library and companion.is_file():
            library = dict(load_optional(companion), **library)
        return Path(path).name, library

    try:
        equipment = _apply_capability_file(
            load_equipment_from_file(args.equipment_file),
            args.capabilities_file,
        )
        base = load_optional(args.base_library)
        estimates_input = load_optional(args.legacy_estimates)
        if estimates_input is not None:
            estimates_input = estimates_input.get("legacyEstimates", estimates_input)
        inventory = load_optional(args.movement_inventory)
        paths = [Path(path).expanduser() for path in args.inventory_archive]
        if inventory is not None:
            companion = Path(args.movement_inventory).expanduser().with_suffix(".coverage.json")
            if companion.is_file() and companion not in paths:
                paths.append(companion)
        archives = []
        for path in paths:
            archive = load_optional(path)
            source = path.with_suffix("").with_suffix(".json")
            if "planBindings" not in archive and source != path and source.is_file():
                archive["exerciseDefinitions"] = load_optional(source)["exerciseDefinitions"]
            archives.append((f"{len(archives)}:{path.name}", archive))
        previous_plans, prior = {}, None
        if base:
            sidecar = Path(args.base_library).expanduser().with_suffix(".coverage.json")
            if sidecar.is_file():
                prior = load_optional(sidecar)
                if "planBindings" not in prior:
                    prior["exerciseDefinitions"] = base["exerciseDefinitions"]
                for key in ("retainedPlans", "physicalPlans"):
                    if isinstance(prior, dict) and isinstance(prior.get(key), dict):
                        previous_plans.update(prior[key])
        aliases = load_optional(args.aliases_file)
        resume = load_optional(args.resume_planning_from)
        if args.merge_reviewed:
            from .incremental import Update, persist_plans
            update = Update(base, equipment, aliases)
            library = update.merge(load_optional(args.merge_reviewed))
            companion = Path(args.merge_reviewed).expanduser().with_suffix(".coverage.json")
            for source in (prior, load_optional(companion) if companion.is_file() else None):
                if source and ("planBindings" in source or "identityBindings" in source):
                    persist_plans(library, update.report, source)
            destination = Path(args.output_file).expanduser().resolve() if args.output_file else _default_output_path()
            _save_library_atomic(library, destination)
            _save_library_atomic(update.report, destination.with_suffix(".coverage.json"))
            print(f"Retained {len(update.retained)}, added {len(update.report['added'])}, "
                  f"held {len(update.report['needsReview'])} for review. Saved {destination}")
            return
        if args.preview_catalogue:
            if args.request or args.no_catalogue or args.generate_capabilities:
                parser.error("Catalogue preview requires unrestricted, preconfigured equipment")
            from .discovery import discover
            matches, exclusions = discover(equipment)
            info = {}
            if args.movement_inventory:
                from .incremental import reviewed_seeds
                matches, _ = reviewed_seeds(inventory, equipment, matches, info)
                from .incremental import restore_plans
                restore_plans(inventory, equipment, matches, archives, info)
            print(json.dumps(dict(matches=matches, exclusions=exclusions, **info), indent=2, ensure_ascii=False))
            return
        api_key = _resolve_api_key()
    except Exception as error:
        print(f"Error: {error}", file=sys.stderr)
        raise SystemExit(1) from error

    print(f"Loaded {len(equipment['equipments'])} equipment item(s) and "
          f"{len(equipment['accessoryEquipments'])} accessory item(s).")
    explicit_capability_count = sum(
        len(item.get("capabilities", []))
        for item in _all_equipment_items(equipment).values()
        if isinstance(item.get("capabilities", []), list)
    )
    if args.generate_capabilities is None:
        args.generate_capabilities = not args.capabilities_file and explicit_capability_count == 0
    if args.capabilities_output_file and not args.generate_capabilities:
        parser.error("--capabilities-output-file requires capability generation")
    print(
        f"Loaded {explicit_capability_count} explicit equipment capability declaration(s)."
    )
    print(f"LLM model: {resolve_llm_endpoint().model}")
    if not args.use_reasoner:
        print("Using fast discovery with reasoning for disputes and retries.")

    if args.request_timeout_seconds <= 0:
        parser.error("--request-timeout-seconds must be greater than zero")
    if args.inventory_timeout_seconds <= 0:
        parser.error("--inventory-timeout-seconds must be greater than zero")
    if args.definition_batch_size <= 0:
        parser.error("--definition-batch-size must be greater than zero")
    definition_timeout = httpx.Timeout(args.request_timeout_seconds, connect=60.0)
    inventory_timeout = httpx.Timeout(args.inventory_timeout_seconds, connect=60.0)
    endpoint = resolve_llm_endpoint()
    with httpx.Client(timeout=definition_timeout) as definition_http_client, httpx.Client(
        timeout=inventory_timeout
    ) as inventory_http_client:
        session_headers = llm_session_headers(endpoint)
        definition_client = OpenAI(
            api_key=api_key,
            base_url=endpoint.base_url,
            default_headers=session_headers,
            http_client=definition_http_client,
        )
        inventory_client = OpenAI(
            api_key=api_key,
            base_url=endpoint.base_url,
            default_headers=session_headers,
            http_client=inventory_http_client,
        )
        success, error_message = test_connection(definition_client, show_message=True, model=endpoint.model)
        if not success:
            print(f"Connection test failed: {error_message}", file=sys.stderr)
            raise SystemExit(1)
        coverage = {}
        try:
            if args.generate_capabilities:
                suggestions = _add_confirmation_only_capability_questions(
                    equipment,
                    _generate_capability_suggestions(definition_client, equipment),
                )
                print(f"The model proposed {len(suggestions)} capability declaration(s).")
                capability_payload = _confirm_capability_suggestions(equipment, suggestions)
                capability_destination = (
                    Path(args.capabilities_output_file)
                    if args.capabilities_output_file
                    else _default_capabilities_output_path()
                )
                saved_capabilities = _save_library_atomic(
                    capability_payload,
                    capability_destination.expanduser().resolve(),
                )
                equipment = _apply_capability_file(equipment, str(saved_capabilities))
                accepted_count = sum(
                    len(values)
                    for values in capability_payload["capabilitiesByEquipmentId"].values()
                )
                print(f"Accepted {accepted_count} capability declaration(s).")
                print(f"Saved equipment capabilities to: {saved_capabilities}")
            checkpoint_destination = (
                Path(args.review_checkpoint_file)
                if args.review_checkpoint_file
                else _default_review_checkpoint_path()
            ).expanduser().resolve()
            checkpoint_announced = False

            def save_review_checkpoint(payload: dict[str, Any]) -> None:
                nonlocal checkpoint_announced
                saved_checkpoint = _save_library_atomic(payload, checkpoint_destination)
                if not checkpoint_announced:
                    print(f"Saved pre-review checkpoint to: {saved_checkpoint}")
                    checkpoint_announced = True

            cache_dir = args.inventory_cache_dir
            if args.structured_discovery and not cache_dir:
                cache_dir = Path(args.output_file or checkpoint_destination).with_suffix(".cache")
                print(f"Discovery checkpoints: {cache_dir}")
            cache = InventoryCache(cache_dir, [endpoint.base_url, endpoint.model, args.use_reasoner]) if cache_dir else None
            if args.direct:
                from .direct_pipeline import generate_direct_library
                library = generate_direct_library(
                    definition_client,
                    equipment,
                    args.request,
                    base_library=base,
                    aliases=aliases,
                    max_workers=args.max_workers,
                    max_definitions=args.max_definitions,
                    coverage_report=coverage,
                )
            else:
                from .movement_trace import TraceReader
                library = generate_exercise_library(
                    definition_client,
                    equipment,
                    args.request,
                    use_catalogue=not args.no_catalogue,
                    movement_inventory=inventory, inventory_archives=archives, base_coverage=prior,
                    structured_discovery=args.structured_discovery, previous_plans=previous_plans,
                    resolve_geometry=args.resolve_geometry, infer_legacy=args.infer_legacy, legacy_estimates=estimates_input,
                    discovery_archives=tuple(discovery_archive(path) for path in args.discovery_archive),
                    identity_call=json_call_chat_max_with_loading,
                    trace_call=TraceReader(definition_client),
                    mechanics_call=json_call_chat_max_with_loading if args.audit_mechanics else None,
                    relation_call=json_call_chat_max_with_loading if args.audit_relations else None,
                    transition_port=args.transition_port,
                    base_library=base, aliases=aliases, resume_planning_from=resume,
                    inventory_cache=cache,
                    coverage_report=coverage,
                    inventory_client=inventory_client,
                    use_reasoner_for_emitters=args.use_reasoner,
                    audit_passes=args.audit_passes,
                    max_workers=args.max_workers,
                    definition_batch_size=args.definition_batch_size,
                    semantic_review_call=json_call_chat_max_with_loading,
                    review_checkpoint_callback=save_review_checkpoint,
                    max_definitions=args.max_definitions,
                    planning_calls=(json_call_chat_max_with_loading,
                                    json_call_reasoner_only_with_loading if args.use_reasoner else _fast_review),
                )
        except Exception as error:
            if coverage:
                coverage["error"] = str(error)
                failed_report = _save_library_atomic(coverage, checkpoint_destination.with_suffix(".coverage.json"))
                print(f"Saved failure report to: {failed_report}", file=sys.stderr)
            print(f"Generation failed: {error}", file=sys.stderr)
            raise SystemExit(1) from error

    canonical_library = copy.deepcopy(library)
    canonical_library.pop("generationFailures", None)
    canonical_library.pop("semanticDiscards", None)
    destination = Path(args.output_file) if args.output_file else _default_output_path()
    saved_path = _save_library_atomic(canonical_library, destination.resolve())
    report_path = _save_library_atomic(coverage, saved_path.with_suffix(".coverage.json"))
    print(f"Saved discovery and review report to: {report_path}")
    if coverage.get("update"):
        print(f"Retained {len(coverage['update']['retained'])} existing definitions. Added {len(coverage['published'])}.")
    elif coverage.get("catalogueEnabled"):
        print(f"Published {len(coverage['cataloguePublished'])}/{len(coverage['catalogueMatches'])} "
              f"matched catalogue setups. {len(coverage['unresolved'])} selected exercises unresolved.")
    print(f"Generated {len(canonical_library['exerciseDefinitions'])} exercise definition(s).")
    print(f"Saved schema-v2 exercise library to: {saved_path}")
    print("Use it with: python workout_generator.py --exercise-library-file <that-file>")


if __name__ == "__main__":
    main()
